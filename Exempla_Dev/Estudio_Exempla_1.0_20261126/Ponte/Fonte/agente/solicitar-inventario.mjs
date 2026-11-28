// Envia uma única ordem de leitura com identificador idempotente.
import {loadCredential} from './local-agent.mjs';
const id=process.argv[2];
if(!/^[a-f0-9-]{36}$/.test(id||''))throw new Error('Identificador da ordem inválido.');
const credentials=loadCredential();
const response=await fetch(credentials.site+'/agent/inventory-request',{
  method:'POST',redirect:'error',signal:AbortSignal.timeout(30000),
  headers:{'OAI-Sites-Authorization':'Bearer '+credentials.dispatch,
    'X-Exempla-Agent':credentials.agent,'X-Exempla-Agent-Role':'inventario_v1',
    'content-type':'application/json'},body:JSON.stringify({id})});
const value=await response.json().catch(()=>({}));
if(!response.ok||value.id!==id)throw new Error('Ordem não confirmada; verificar pelo identificador antes de repetir.');
console.log(JSON.stringify(value));
