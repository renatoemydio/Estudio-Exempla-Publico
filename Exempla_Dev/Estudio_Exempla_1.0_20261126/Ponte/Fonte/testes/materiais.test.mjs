import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {createHash,randomUUID} from 'node:crypto';
import {criarTransferencia} from '../agente/materiais-demanda.mjs';
import {anunciar,guardar,abrir,bloco} from '../worker/materiais-demanda.mjs';
import {reservarProcesso,acquireAgent,openJournal,flush} from '../agente/local-agent.mjs';

const hash=b=>createHash('sha256').update(b).digest('hex');
test('resposta recuperada após interrupção e perda do recibo remoto só produz um efeito', async()=>{
  const pasta=await fs.mkdtemp(path.join(os.tmpdir(),'recibo-editorial-'));
  let db=openJournal(pasta), leituras=0;
  const pedido={id:randomUUID(),versao:hash('versao de teste'),acao:'RESPONDER'};
  const comando=randomUUID(), efeitos=new Set([pedido.id]);
  const recibo={id:pedido.id,versao:pedido.versao,estado:'APLICADA'};
  const tratar=async p=>{assert.deepEqual(p,pedido);leituras++;efeitos.add(p.id);return recibo;};
  try{
    db.prepare("INSERT INTO receipts VALUES(?,?,'INTENCAO',?)").run(comando,'RESPOSTA_DEMANDA',JSON.stringify({pedido_editorial:pedido,tentativas:1}));
    db.close();db=openJournal(pasta);
    await assert.rejects(flush(db,async()=>{throw new Error('rede interrompida');},tratar),/interrompida/);
    assert.equal(db.prepare('SELECT state FROM receipts').get().state,'CONCLUIDO');
    db.close();db=openJournal(pasta);
    const chamados=[];
    const enviar=async(_route,c)=>chamados.push(c);
    await flush(db,enviar,tratar);await flush(db,enviar,tratar);
    assert.deepEqual(chamados,[{id:comando,estado:'CONCLUIDO',resultado:recibo}]);
    assert.equal(leituras,1);assert.equal(efeitos.size,1);
  }finally{db.close();await fs.rm(pasta,{recursive:true,force:true});}
});
test('resposta interrompida para no terceiro erro e preserva o pedido para conferência',async()=>{
  const pasta=await fs.mkdtemp(path.join(os.tmpdir(),'limite-editorial-'));
  const db=openJournal(pasta), pedido={id:randomUUID(),versao:hash('limite')};
  try{
    db.prepare("INSERT INTO receipts VALUES(?,?,'INTENCAO',?)").run(randomUUID(),'RESPOSTA_DEMANDA',JSON.stringify({pedido_editorial:pedido,tentativas:0}));
    let tentativas=0;const enviados=[];
    for(let i=0;i<5;i++) await flush(db,async(_r,c)=>enviados.push(c),async()=>{tentativas++;throw new Error('serviço indisponível');});
    assert.equal(tentativas,3);assert.equal(enviados.length,1);assert.equal(enviados[0].estado,'INCERTO');
    assert.deepEqual(enviados[0].resultado.pedido_editorial,pedido);
  }finally{db.close();await fs.rm(pasta,{recursive:true,force:true});}
});
class Armazenamento {
  itens=new Map();
  async get(k){const b=this.itens.get(k); return b ? {text:async()=>b.toString(),arrayBuffer:async()=>Uint8Array.from(b).buffer} : null;}
  async put(k,b){this.itens.set(k,Buffer.from(b));}
  async head(k){return this.itens.has(k)?{}:null;}
}
test('o Windows exclui outra instância e a reabertura recupera o registro após queda',async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'reserva_'));
  const lock=path.join(dir,'ensaio.lock'),db=openJournal(dir);
  let libera=await reservarProcesso(lock);
  try{
    assert.equal(acquireAgent(db,lock,true),true);
    assert.equal(await reservarProcesso(lock),null);
    await libera();libera=await reservarProcesso(lock);
    assert.equal(typeof libera,'function');
    assert.equal(acquireAgent(db,lock,true),true);
  } finally {await libera();db.close();await fs.rm(dir,{recursive:true,force:true});}
});
test('queda após armazenar os bytes, reinício e leitura da mesma revisão',async()=>{
  const area=await fs.mkdtemp(path.join(os.tmpdir(),'materiais_'));
  const bucket=new Armazenamento();
  let db=new DatabaseSync(path.join(area,'fila.sqlite'));
  try{
    const b=Buffer.from('Uma maquete fictícia.'); const sha=hash(b);
    const partes=[{papel:'roteiro',sha256:sha,nome:'roteiro.txt',mime:'text/plain',bytes:b.length}];
    const assinavel=JSON.stringify({episodio:'EP999',arquivos:partes.map(({papel,sha256})=>({papel,sha256}))});
    const item={id:randomUUID(),versao:hash(assinavel)},key=item.id+'/'+item.versao;
    const local=path.join(area,'roteiro.txt'); await fs.writeFile(local,b);
    let enviado=0, enviadosBytes=0, falha=true;
    const localRpc=async(acao,args)=>{
      assert.deepEqual(args,item);
      if(acao==='enviado'){enviado++;return;}
      return {assinavel,materiais:partes.map(p=>({...p,local}))};
    };
    const remoto=async(route,obj,metodo)=>{
      if(metodo==='POST')return anunciar(bucket,key,obj);
      const result=await guardar(bucket,key,sha,new Request('https://example.test',{method:'PUT',body:obj}));
      enviadosBytes++;
      if(falha){falha=false;throw new Error('resposta interrompida');}
      return result;
    };
    let agent=criarTransferencia(db,localRpc,remoto);
    await agent.ciclo([item]);
    assert.equal(agent.disponivel(item),false);
    assert.equal(enviado,0);
    db.close();db=new DatabaseSync(path.join(area,'fila.sqlite'));
    agent=criarTransferencia(db,localRpc,remoto);
    agent.reconectar(); await agent.ciclo([item]); await agent.ciclo([item]);
    assert.equal(agent.disponivel(item),true);assert.equal(enviado,1);assert.equal(enviadosBytes,1);
    const pacote=await abrir(bucket,key,'https://example.test');
    assert.equal(pacote.materiais[0].sha256,sha);
    assert.equal((await bloco(bucket,key,sha)).text,b.toString());
    await assert.rejects(guardar(bucket,key,sha,new Request('https://example.test',{method:'PUT',body:'outro'})),/diverge/);
    assert.equal((await bloco(bucket,key,sha)).text,b.toString());
    assert.equal(agent.disponivel({...item,versao:'f'.repeat(64)}),false);
  }finally{
    db.close();await fs.rm(area,{recursive:true,force:true});
  }
});
