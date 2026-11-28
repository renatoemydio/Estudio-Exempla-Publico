// Complemento de leitura: não interfere no agente de controle já em execução.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {handleCommand,loadCredential,openJournal,flush} from './local-agent.mjs';

const here=path.dirname(fileURLToPath(import.meta.url)),root=path.resolve(here,'..');
const data=path.resolve(root,'..','Estado_Operacao_Local'),credentials=loadCredential();
const privateDir=path.join(root,'.private'),lock=path.join(privateDir,'inventario-agent.lock');
fs.mkdirSync(privateDir,{recursive:true});
const fd=fs.openSync(lock,'wx');fs.writeFileSync(fd,String(process.pid));fs.closeSync(fd);
const db=openJournal(path.join(privateDir,'inventario'));
async function send(route,value,method='POST'){
  const response=await fetch(credentials.site+route,{method,redirect:'error',
    headers:{'OAI-Sites-Authorization':'Bearer '+credentials.dispatch,
      'X-Exempla-Agent':credentials.agent,'X-Exempla-Agent-Role':'inventario_v1',
      'content-type':value instanceof Uint8Array?'application/octet-stream':'application/json'},
    body:value instanceof Uint8Array?value:JSON.stringify(value),signal:AbortSignal.timeout(60000)});
  const parsed=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error('A conexão recusou a operação: '+response.status);
  return parsed;
}
let stop=false;
process.on('SIGINT',()=>{stop=true});process.on('SIGTERM',()=>{stop=true});
try{
  while(!stop){
    try{
      await flush(db,send);
      const {comando}=await send('/agent/next',{});
      if(comando){
        if(!/^[a-f0-9-]{36}$/.test(comando.id||'')||comando.tipo!=='INVENTARIAR_ACERVO')
          throw new Error('Ordem fora do escopo do inventário.');
        if(db.prepare('SELECT id FROM receipts WHERE id=?').get(comando.id))
          throw new Error('Ordem já observada; não reenviar.');
        db.prepare("INSERT INTO receipts(id,kind,state) VALUES(?,?,'INTENCAO')").run(comando.id,comando.tipo);
        let state='CONCLUIDO',result;
        try{result=await handleCommand(data,comando,send);}
        catch(e){state=e?.uncertain?'INCERTO':'ERRO';result={erro:e instanceof Error?e.message:'Falha no inventário.'};}
        db.prepare('UPDATE receipts SET state=?,result_json=? WHERE id=?').run(state,JSON.stringify(result),comando.id);
        await flush(db,send);
      }
    }catch(e){console.error(new Date().toISOString(),e instanceof Error?e.message:'Falha na conexão de inventário.');}
    await new Promise(resolve=>setTimeout(resolve,5000));
  }
}finally{
  db.close();
  try{if(fs.readFileSync(lock,'utf8')===String(process.pid))fs.unlinkSync(lock)}catch{}
}
