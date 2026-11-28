import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {randomBytes} from 'node:crypto';
import worker from '../worker/mobile-bridge.mjs';

const db=new DatabaseSync(':memory:');
for(const name of fs.readdirSync(new URL('../drizzle/',import.meta.url)).filter(x=>x.endsWith('.sql')).sort())
  db.exec(fs.readFileSync(new URL('../drizzle/'+name,import.meta.url),'utf8').replaceAll('--> statement-breakpoint',''));
class St {
  constructor(q){this.q=q;this.a=[];}
  bind(...a){this.a=a;return this;}
  async first(){return db.prepare(this.q).get(...this.a)||null;}
  async all(){return {results:db.prepare(this.q).all(...this.a)};}
  async run(){return {meta:{changes:Number(db.prepare(this.q).run(...this.a).changes)}};}
}
const env={DB:{prepare:q=>new St(q),async batch(s){db.exec('BEGIN');try{const out=[];for(const st of s)out.push(await st.run());db.exec('COMMIT');return out;}catch(e){db.exec('ROLLBACK');throw e;}}},AGENT_TOKEN:'isolado',CSRF_SECRET:'isolado'};
const host='https://example.test', headers={'oai-authenticated-user-id':'operador-ficticio'}, auth={'x-exempla-agent':'isolado','x-exempla-agent-role':'painel_v055'};
async function post(url,value,h){const res=await worker.fetch(new Request(host+url,{method:'POST',headers:{'content-type':'application/json',...h},body:JSON.stringify(value)}),env);return res.json();}
const rpc=(method,params)=>post('/mcp',{jsonrpc:'2.0',id:1,method,params},headers);
const tool=(name,args)=>rpc('tools/call',{name,arguments:args});
const ident='5012f661-3cf7-4a8a-83bc-2c6bf10fac28',versao='a'.repeat(64);
const pending={id:ident,versao,episodio:'EP_FIXTURE_CANAL',marca:'PREPARADO',responsavel:'CHATGPT',materiais_disponiveis:true};
const beat={schema:'EXEMPLA_PONTE_STATUS_V1',episodios:[],filas:[],preservar_registros:true,
  producao:{controle:{pausado:false,revisao:0,eventos:[]},intercambio:{pendentes:[pending]}}};

test('o sinal autenticado comporta os recibos consolidados dos trinta episódios', async()=>{
  const completo=structuredClone(beat);
  completo.producao.intercambio.recibos=Array.from({length:30},(_,i)=>({episodio:'EP'+(100+i),evidencia:'a'.repeat(3000)}));
  assert.equal((await post('/agent/heartbeat',completo,auth)).ok,true);
});

test('demanda, assinatura, recepção, replay e conflito usam os contratos públicos',async()=>{
  const events=await rpc('events/list',{});
  assert(events.result.events.some(x=>x.name==='estudio.pendencia'));
  const none=await post('/agent/heartbeat',beat,auth);
  assert.equal(none.avisos_editoriais.assinaturas,0);
  let deliveries=0, fail=true;
  const bodies=[];
  const original=globalThis.fetch;
  globalThis.fetch=async(url,init)=>{
    const v=JSON.parse(init.body);
    if(v.type==='verification')return Response.json({challenge:v.challenge});
    assert.ok([ident,'9baf84b1-c96e-4bf6-b5e1-ca5b378fac76'].includes(v.data.id));assert(init.headers['webhook-signature']);
    deliveries++;bodies.push(init.body);return new Response('',{status:fail?503:200});
  };
  try{
    const sub=await rpc('events/subscribe',{name:'estudio.pendencia',arguments:{},delivery:{mode:'webhook',url:'https://chatgpt.com/callback',secret:'whsec_'+randomBytes(32).toString('base64')}});
    assert.ok(sub.result?.id,JSON.stringify(sub));
    const semMateriais=structuredClone(beat);
    semMateriais.producao.intercambio.pendentes[0].materiais_disponiveis=false;
    const aguardando=await post('/agent/heartbeat',semMateriais,auth);
    assert.equal(aguardando.avisos_editoriais.materiais_pendentes,1);
    assert.equal(deliveries,0);
    await post('/agent/heartbeat',beat,auth);assert.equal(deliveries,1);
    await post('/agent/heartbeat',beat,auth);assert.equal(deliveries,1);
    db.exec('update demanda_envios set proxima=0');fail=false;
    const retry=await post('/agent/heartbeat',beat,auth);assert.equal(retry.avisos_editoriais.aceites_callback,1);
    await post('/agent/heartbeat',beat,auth);assert.equal(deliveries,2);
    assert.equal(retry.avisos_editoriais.aguardam_recebimento,1);
    db.exec('update demanda_envios set proxima=0');
    await post('/agent/heartbeat',beat,auth);
    assert.equal(deliveries,3);
    assert.equal(new Set(bodies).size,1);
    const chegou=structuredClone(beat);chegou.producao.intercambio.pendentes[0].marca='RECEBIDO';
    assert.equal((await post('/agent/heartbeat',chegou,auth)).avisos_editoriais.aguardam_recebimento,0);
    db.exec('update demanda_envios set proxima=0,tentativas=5');
    assert.equal((await post('/agent/heartbeat',beat,auth)).avisos_editoriais.tentativas_esgotadas,1);
    assert.equal(deliveries,3);
    const pausa=structuredClone(beat);pausa.producao.controle.pausado=true;
    assert.equal((await post('/agent/heartbeat',pausa,auth)).avisos_editoriais.pendentes,0);
    const servico={...pending,id:'9baf84b1-c96e-4bf6-b5e1-ca5b378fac76',escopo:'SERVICO',episodio:null,etapa:'DIAGNOSTICO_DA_PONTE'};
    pausa.producao.intercambio.pendentes.push(servico);
    const avisoServico=(await post('/agent/heartbeat',pausa,auth)).avisos_editoriais;
    assert.equal(avisoServico.pendentes,1);assert.equal(avisoServico.aceites_callback,1);
    assert.equal(JSON.parse(bodies.at(-1)).data.episodio,'Estúdio');
    await post('/agent/heartbeat',beat,auth);
    const listed=await tool('listar_demandas',{});
    assert.equal(JSON.parse(listed.result.content[0].text).intercambio.pendentes[0].marca,'PREPARADO');
    const ack={id:ident,versao,acao:'RECEBIDO',prova:'fixture na conversa'};
    let a=JSON.parse((await tool('tratar_demanda',ack)).result.content[0].text);
    let b=JSON.parse((await tool('tratar_demanda',ack)).result.content[0].text);
    assert.equal(a.id,b.id);
    assert.equal((await tool('tratar_demanda',{...ack,prova:'conflito'})).result.isError,true);
    const job=(await post('/agent/next',{},auth)).comando;assert.equal(job.id,a.id);
    assert.equal(job.tipo,'RESPOSTA_DEMANDA');
    await post('/agent/done',{id:a.id,estado:'CONCLUIDO',resultado:{id:ident,recebido:true}},auth);
    assert.equal(JSON.parse((await tool('consultar_comando',{id:a.id})).result.content[0].text).state,'CONCLUIDO');
  }finally{globalThis.fetch=original;}
});
