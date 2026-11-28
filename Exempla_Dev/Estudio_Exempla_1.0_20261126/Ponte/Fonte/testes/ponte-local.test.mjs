import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {DatabaseSync} from 'node:sqlite';
import {createHash,createHmac,randomBytes} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import worker from '../worker/mobile-bridge.mjs';
import {handleCommand,getCliStatus,reviewFiles,runCli,flush,heartbeatPayload} from '../agente/local-agent.mjs';
import {inventoryFromRoots} from '../agente/inventario-acervo.mjs';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const integration=path.resolve(root,'..');
const fixtureId='EP_FIXTURE_PONTE_'+randomBytes(6).toString('hex').toUpperCase();
const fixtureRun=path.join(root,'Ensaios',fixtureId);
const fixtureData=path.join(fixtureRun,'Estado');
fs.mkdirSync(fixtureData,{recursive:true});
fs.writeFileSync(path.join(fixtureData,'pipeline_config.json'),'{"episodes":{}}',{flag:'wx'});
const fixtureScript=path.join(fixtureRun,'ROTEIRO_FIXTURE.txt');
fs.writeFileSync(fixtureScript,'SIMULAÇÃO. Este roteiro existe apenas para teste técnico.',{flag:'wx'});
runCli(fixtureData,['receber',fixtureId,fixtureScript,'--titulo','Simulação da conexão móvel','--fixture']);
runCli(fixtureData,['fila-episodios','preparar','FILA_SIMULADA',fixtureId,'--fixture']);
const realFile=path.join(integration,'Estado_Operacao_Local','controle_local_v21','EP_TESTE_030.json');
const hashIfPresent=file=>fs.existsSync(file)?createHash('sha256').update(fs.readFileSync(file)).digest('hex'):null;
const realBefore=hashIfPresent(realFile);
const db=new DatabaseSync(':memory:');
const migration=fs.readFileSync(path.join(root,'drizzle','0000_ponte_movel.sql'),'utf8');
for(const statement of migration.split('--> statement-breakpoint')) if(statement.trim()) db.exec(statement);
db.exec(fs.readFileSync(path.join(root,'drizzle','0001_inventarios.sql'),'utf8'));
db.exec(fs.readFileSync(path.join(root,'drizzle','0002_operation_subscriptions.sql'),'utf8'));
db.exec(fs.readFileSync(path.join(root,'drizzle','0003_intercambio.sql'),'utf8'));
db.exec(fs.readFileSync(path.join(root,'drizzle','0004_reentrega.sql'),'utf8'));
db.exec(fs.readFileSync(path.join(root,'drizzle','0005_retencao.sql'),'utf8'));
class Statement {
  constructor(query){this.query=query;this.args=[]}
  bind(...args){this.args=args;return this}
  async first(){return db.prepare(this.query).get(...this.args)||null}
  async all(){return {results:db.prepare(this.query).all(...this.args)}}
  async run(){return {meta:{changes:Number(db.prepare(this.query).run(...this.args).changes)}}}
}
const DB={prepare:q=>new Statement(q),async batch(statements){
  db.exec('BEGIN IMMEDIATE');try{const r=[];for(const s of statements)r.push(await s.run());db.exec('COMMIT');return r;}
  catch(e){db.exec('ROLLBACK');throw e;}
}};
const objects=new Map();
const BUCKET={
  async put(k,b){objects.set(k,Buffer.from(b));},
  async head(k){return objects.has(k)?{size:objects.get(k).length}:null},
  async get(k,opts){let b=objects.get(k);if(!b)return null;if(opts?.range)b=b.subarray(opts.range.offset,opts.range.offset+opts.range.length);return {body:b}},
  async delete(k){objects.delete(k)}
};
const env={DB,BUCKET,AGENT_TOKEN:'test-only-agent-secret',CSRF_SECRET:'test-only-csrf-secret'};
const host='https://private.example';
const visitor={'oai-authenticated-user-id':'SIMULACAO_USUARIO'};
const agent={'x-exempla-agent':'test-only-agent-secret'};
async function request(route,{method='GET',headers={},value,bytes}={}){
  const init={method,headers:{...headers}};
  if(value!==undefined){init.headers['content-type']='application/json';init.body=JSON.stringify(value)}
  if(bytes!==undefined)init.body=bytes;
  return worker.fetch(new Request(host+route,init),env);
}
async function callTool(name,args={},auth=visitor){
  const r=await request('/mcp',{method:'POST',headers:auth,value:{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}}});
  const j=await r.json(), content=j.result?.content?.[0]?.text;
  return {status:r.status,isError:j.result?.isError===true,data:content && !j.result.isError ? JSON.parse(content) : content || j};
}
async function sendAgent(route,value,method='POST'){
  const r=await request(route,{method,headers:agent,...(value instanceof Uint8Array?{bytes:value}:{value})});
  const j=await r.json();if(!r.ok)throw new Error(j.erro||String(r.status));return j;
}
async function sendInventoryAgent(route,value,method='POST'){
  const r=await request(route,{method,headers:{...agent,'x-exempla-agent-role':'inventario_v1'},
    ...(value instanceof Uint8Array?{bytes:value}:{value})});
  const j=await r.json();if(!r.ok)throw new Error(j.erro||String(r.status));return j;
}
async function controlAgent(route,value){
  const r=await request(route,{method:'POST',headers:{...agent,'x-exempla-agent-role':'painel_v055'},value});
  const j=await r.json();if(!r.ok)throw new Error(j.erro||String(r.status));return j;
}

test('reconexão publica pausa operacional sem confundir a candidata e conserva registros vencidos',async()=>{
  const previous=db.prepare('SELECT updated,status_json FROM bridge_state WHERE id=1').get();
  const id=crypto.randomUUID(),raw=Buffer.from('{"inventario":"historico de teste"}');
  try {
  db.prepare('INSERT INTO inventories(id,sha256,bytes,created,expires) VALUES(?,?,?,?,?)')
    .run(id,createHash('sha256').update(raw).digest('hex'),raw.length,1,2);
  objects.set('inventarios/'+id+'.json',raw);
  const candidate={schema:'EXEMPLA_PONTE_STATUS_V1',filas:[],episodios:[],pausado_global:false,
    trabalhador_ativo:true,reserva_gpu_ocupada:true};
  const live={versao:'0.57',controle:{pausado:true,revisao:11,eventos:[]},
    visual:{executando:0,pendentes:0},gpu:{reserva_estudio:false}};
  const payload=heartbeatPayload(candidate,live);
  assert.equal(payload.pausado_global,true);
  assert.equal(payload.trabalhador_ativo,false);
  assert.equal(payload.reserva_gpu_ocupada,false);
  assert.equal(payload.candidata.pausado_global,false);
  assert.equal(candidate.pausado_global,false);
  assert.throws(()=>heartbeatPayload(candidate,{}),/Estado operacional inválido/);
  await controlAgent('/agent/heartbeat',payload);
  const readback=(await callTool('consultar_estudio')).data;
  assert.equal(readback.dados.pausado_global,true);
  assert.equal(readback.dados.producao.controle.revisao,11);
  assert.ok(db.prepare('SELECT id FROM inventories WHERE id=?').get(id));
  assert.ok(objects.has('inventarios/'+id+'.json'));
  assert.equal((await callTool('consultar_inventario',{id})).isError,true,'preservação não reabre acesso vencido');
  } finally {
    if(previous) db.prepare('UPDATE bridge_state SET updated=?,status_json=? WHERE id=1').run(previous.updated,previous.status_json);
    else db.prepare('DELETE FROM bridge_state WHERE id=1').run();
    db.prepare('DELETE FROM inventories WHERE id=?').run(id);
    objects.delete('inventarios/'+id+'.json');
  }
});

test('retomada confirmada pelo mesmo estado local, com aviso assinado e sem duplicação',async()=>{
  const previous=await DB.prepare('SELECT updated,status_json FROM bridge_state WHERE id=1').first();
  const restoreFetch=globalThis.fetch;
  const callback='https://chatgpt.com/api/evento-simulado';
  const key=randomBytes(32);
  let messages=0,attempts=0, duplicateId;
  globalThis.fetch=async (url, init)=>{
    assert.equal(url,callback);
    const headers=new Headers(init.headers);
    const webhookId=headers.get('webhook-id');
    const signature=createHmac('sha256',key)
      .update(webhookId+'.'+headers.get('webhook-timestamp')+'.'+init.body).digest('base64');
    assert.equal(headers.get('webhook-signature'),'v1,'+signature);
    assert.match(headers.get('x-mcp-subscription-id'),/^sub_/);
    const payload=JSON.parse(init.body);
    if(payload.type==='verification')return Response.json({challenge:payload.challenge});
    attempts++;
    if (attempts===1) {duplicateId=webhookId;return new Response(null,{status:503});}
    assert.equal(webhookId,duplicateId);
    assert.equal(payload.name,'estudio.retomado');
    assert.deepEqual(payload.data,{revisao:2,origem:'painel'});
    messages++;
    return new Response(null,{status:204});
  };
  async function rpc(method,params={},headers=visitor){
    const r=await request('/mcp',{method:'POST',headers,value:{jsonrpc:'2.0',id:7,method,params}});
    return r.json();
  }
  const status={schema:'EXEMPLA_PONTE_STATUS_V1',filas:[],episodios:[],
    producao:{episodios:30,controle:{revisao:1,pausado:true,eventos:[]}}};
  try{
    await controlAgent('/agent/heartbeat',status);
    assert.equal((await callTool('consultar_estudio')).data.dados.producao.controle.pausado,true);
    assert.match((await callTool('definir_pausa',{pausado:false,revisao:0})).data,/painel foi atualizado/i);
    assert.equal((await callTool('definir_pausa',{pausado:true,revisao:1})).data.estado,'JA_REGISTRADA');
    const requested=(await callTool('definir_pausa',{pausado:false,revisao:1})).data;
    assert.equal(requested.estado,'SOLICITADA');
    assert.equal((await sendAgent('/agent/next',{})).comando,null);
    const {comando}=await controlAgent('/agent/next',{});
    assert.equal(comando.id,requested.id);
    const answer=await handleCommand(fixtureData,comando,controlAgent,runCli,undefined,async(args)=>{
      assert.deepEqual(args,['controle','retomar','chatgpt','1']);
      return {pausado:false,revisao:2};
    });
    await controlAgent('/agent/done',{id:comando.id,estado:'CONCLUIDO',resultado:answer});
    assert.equal((await callTool('consultar_comando',{id:comando.id})).data.result.revisao,2);
    assert.ok((await rpc('server/discover')).result.capabilities.events);
    assert.equal((await rpc('events/list')).result.events[0].name,'estudio.retomado');
    const params={name:'estudio.retomado',arguments:{},
      delivery:{mode:'webhook',url:callback,secret:'whsec_'+key.toString('base64'),cursor:null}};
    assert.equal((await rpc('events/subscribe',params,{})).error.code,-32000);
    assert.equal((await rpc('events/subscribe',{...params,delivery:{...params.delivery,url:'https://localhost'}})).error.code,-32602);
    const subscription=await rpc('events/subscribe',params);
    assert.ok(subscription.result.id);
    assert.equal((await rpc('events/subscribe',params)).result.id,subscription.result.id);
    const cancel={name:params.name,arguments:{},delivery:{mode:'webhook',url:callback}};
    assert.deepEqual((await rpc('events/unsubscribe',cancel,{'oai-authenticated-user-id':'outro'})).result,{});
    status.producao.controle={pausado:false,revisao:2,eventos:[
      {id:crypto.randomUUID(),revisao:2,pausado:false,quando:new Date().toISOString(),origem:'painel'}]};
    assert.equal((await controlAgent('/agent/heartbeat',status)).aviso_entregue,null);
    assert.equal((await controlAgent('/agent/heartbeat',status)).aviso_entregue,null);
    assert.equal(attempts,1,'nova tentativa deve respeitar o intervalo');
    await DB.prepare('UPDATE operation_subscriptions SET next_attempt=0 WHERE id=?').bind(subscription.result.id).run();
    const retry=await controlAgent('/agent/heartbeat',status);
    assert.equal(retry.aviso_entregue,2);
    assert.equal(retry.destinatarios,1);
    assert.equal(retry.entregues,1);
    assert.equal((await controlAgent('/agent/heartbeat',status)).aviso_entregue,2);
    assert.equal(messages,1);
    assert.deepEqual((await rpc('events/unsubscribe',cancel)).result,{});
    assert.deepEqual((await rpc('events/unsubscribe',cancel)).result,{});
    assert.equal((await controlAgent('/agent/heartbeat',status)).assinaturas,0);
    await DB.prepare('UPDATE bridge_state SET updated=? WHERE id=1').bind(Date.now()-46000).run();
    assert.equal((await callTool('consultar_estudio')).data.conectado,false);
  }finally{
    globalThis.fetch=restoreFetch;
    if (previous) await DB.prepare('UPDATE bridge_state SET updated=?,status_json=? WHERE id=1')
      .bind(previous.updated,previous.status_json).run();
    else await DB.prepare('DELETE FROM bridge_state WHERE id=1').run();
  }
});

test('painel Web só habilita controle autenticado para estado atual', async () => {
  const previous = await DB.prepare('SELECT updated,status_json FROM bridge_state WHERE id=1').first();
  assert.equal((await request('/')).status,401);
  const status = {schema:'EXEMPLA_PONTE_STATUS_V1',filas:[],episodios:[],producao:{
    controle:{revisao:7,pausado:false,eventos:[]}, visual:{estado:'disponivel',executando:0,pendentes:0},
    tarefas:[{id:'<Tarefa fictícia>',episodio:'EP000',status:'EM_EXECUCAO'}],
  }};
  try {
    await controlAgent('/agent/heartbeat',status);
    const page = await (await request('/',{headers:visitor})).text();
    const token = page.match(/name="token" value="([a-f0-9]+)"/)[1];
    assert.match(page,/Computador conectado/);
    assert.match(page,/&lt;Tarefa fictícia&gt;.*Atribuída/);
    assert.doesNotMatch(page,/<Tarefa fictícia>/);
    status.producao.visual.pendentes=1;
    await controlAgent('/agent/heartbeat',status);
    const queued=await (await request('/',{headers:visitor})).text();
    assert.match(queued,/Fila visual aguardando/);
    assert.doesNotMatch(queued,/Operação em andamento/);
    const form = new URLSearchParams({token,revisao:'7',acao:'pausar'});
    const post = origin => request('/operacao',{method:'POST',headers:{...visitor,origin,
      'content-type':'application/x-www-form-urlencoded'},bytes:form.toString()});
    assert.equal((await post('https://other.example')).status,403);
    const response = await post(host);
    assert.equal(response.status,303);
    const {comando} = await controlAgent('/agent/next',{});
    assert.deepEqual(comando.argumentos,{pausado:true,revisao:7});
    assert.equal(response.headers.get('location'),'/?comando='+comando.id);
    await controlAgent('/agent/done',{id:comando.id,estado:'CONCLUIDO',resultado:{pausado:true,revisao:8}});
    assert.match(await (await request(response.headers.get('location'),{headers:visitor})).text(),/Pausa registrada no computador/);
    await DB.prepare('UPDATE bridge_state SET updated=? WHERE id=1').bind(Date.now()-46000).run();
    assert.match(await (await request('/',{headers:visitor})).text(),/value="pausar" disabled/);
    assert.equal((await callTool('definir_pausa',{pausado:true,revisao:7})).isError,true);
  } finally {
    if (previous) await DB.prepare('UPDATE bridge_state SET updated=?,status_json=? WHERE id=1')
      .bind(previous.updated,previous.status_json).run();
    else await DB.prepare('DELETE FROM bridge_state WHERE id=1').run();
  }
});

test('recibo em conflito não impede a entrega dos outros resultados', async () => {
  const journal = new DatabaseSync(':memory:');
  journal.exec('CREATE TABLE receipts(id TEXT PRIMARY KEY, state TEXT, result_json TEXT)');
  journal.exec("INSERT INTO receipts VALUES('conflito','CONCLUIDO','{}'),('segundo','CONCLUIDO','{}')");
  try {
    await flush(journal,async(route,command)=>{
      assert.equal(route,'/agent/done');
      if (command.id==='conflito') throw Object.assign(new Error('Recibo expirou'),{status:409});
    });
    assert.deepEqual(journal.prepare('SELECT state FROM receipts ORDER BY id').all().map(r=>r.state),['CONFLITO','ENTREGUE']);
  } finally { journal.close(); }
});

test('ponte preserva portões e opera somente em fixture sintética',async()=>{
  let r=await request('/agent/heartbeat',{method:'POST',value:{}});assert.equal(r.status,401);
  r=await request('/review/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa');assert.equal(r.status,401);
  r=await request('/mcp',{method:'POST',value:{jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'consultar_estudio',arguments:{}}}});
  const unauth=await r.json();assert.equal(unauth.result.isError,true);
  const before=await callTool('consultar_estudio');assert.equal(before.data.conectado,false);
  const status=getCliStatus(fixtureData);
  assert.deepEqual(status.episodios.map(e=>e.episodio),[fixtureId]);
  assert.equal(status.episodios[0].estado,'ROTEIRO_AGUARDANDO_RENATO');
  assert.equal(status.filas[0].nome,'FILA_SIMULADA');
  await sendAgent('/agent/heartbeat',status);
  const live=await callTool('consultar_estudio');assert.equal(live.data.conectado,true);
  const denied=await callTool('executar',{episodio:'EP_TESTE_030'});assert.equal(denied.isError,true);
  const approveByChat=await callTool('aprovar',{episodio:'EP_TESTE_030'});assert.equal(approveByChat.isError,true);
  await assert.rejects(handleCommand(fixtureData,{id:crypto.randomUUID(),tipo:'EXECUTAR',argumentos:{},expira:Date.now()+10000},sendAgent),
    /não permitida/);
  const nonexist=await callTool('pausar_fila',{fila:'FILA_INEXISTENTE'});assert.equal(nonexist.isError,true);
  const traversal=await callTool('pausar_fila',{fila:'../FILA_SIMULADA'});assert.equal(traversal.isError,true);
  await assert.rejects(
    handleCommand(fixtureData,{id:crypto.randomUUID(),tipo:'PAUSAR_FILA',argumentos:{fila:'FILA_SIMULADA'},expira:Date.now()+10000},
      sendAgent,()=>{throw new Error('tempo esgotado')}),
    e=>e.uncertain===true
  );

  const pause=await callTool('pausar_fila',{fila:'FILA_SIMULADA'});assert.equal(pause.data.estado,'SOLICITADA');
  let cmd=(await sendAgent('/agent/next',{})).comando;assert.equal(cmd.tipo,'PAUSAR_FILA');
  assert.equal((await sendAgent('/agent/next',{})).comando,null);
  const pauseResult=await handleCommand(fixtureData,cmd,sendAgent);
  assert.equal(pauseResult.pausa,'SOLICITADA');
  await sendAgent('/agent/done',{id:cmd.id,estado:'CONCLUIDO',resultado:pauseResult});
  assert.equal(runCli(fixtureData,['fila-episodios','status','FILA_SIMULADA']).pausa_solicitada,true);

  const prep=await callTool('preparar_revisao',{episodio:fixtureId,gate:'SCRIPT_APPROVAL'});
  assert.equal(prep.data.aprovacao_registrada,false);
  cmd=(await sendAgent('/agent/next',{})).comando;assert.equal(cmd.tipo,'PREPARAR_REVISAO');
  let attacked=false;
  const attackThenSend=async(route,value,method)=>{
    if(route.includes('/asset/')&&!attacked){
      attacked=true;
      const bad=await request(route,{method:'PUT',headers:agent,bytes:Buffer.from('arquivo adulterado')});
      assert.equal(bad.status,409);
    }
    return sendAgent(route,value,method);
  };
  const prepared=await handleCommand(fixtureData,cmd,attackThenSend);
  assert.equal(attacked,true);
  await sendAgent('/agent/done',{id:cmd.id,estado:'CONCLUIDO',resultado:prepared});
  r=await request(prepared.url,{headers:visitor});assert.equal(r.status,200);
  const page=await r.text();assert.match(page,/SIMULAÇÃO/);
  const csrf=/const token="([a-f0-9]{64})"/.exec(page)?.[1];assert.ok(csrf);
  const review=await DB.prepare('SELECT * FROM reviews WHERE id=?').bind(prepared.revisao).first();
  const file=JSON.parse(review.files_json)[0];
  r=await request('/media/'+prepared.revisao+'/'+file.sha256,{headers:visitor});assert.equal(r.status,200);
  assert.match(await r.text(),/SIMULAÇÃO/);
  r=await request('/api/review/'+prepared.revisao+'/decide',{method:'POST',headers:{...visitor,origin:'https://evil.example','x-review-token':csrf},
    value:{resultado:'APROVADO',declaracao:'SIMULAÇÃO de decisão humana para teste.'}});assert.equal(r.status,403);
  r=await request('/api/review/'+prepared.revisao+'/decide',{method:'POST',headers:{...visitor,origin:host,'x-review-token':'forged'},
    value:{resultado:'APROVADO',declaracao:'SIMULAÇÃO de decisão humana para teste.'}});assert.equal(r.status,403);
  assert.equal((await sendAgent('/agent/next',{})).comando,null);

  r=await request('/api/review/'+prepared.revisao+'/decide',{method:'POST',headers:{...visitor,origin:host,'x-review-token':csrf},
    value:{resultado:'APROVADO',declaracao:'SIMULAÇÃO de decisão humana para teste técnico.'}});
  assert.equal(r.status,200);
  const decision=await r.json();assert.equal(decision.estado,'SOLICITADA');
  r=await request('/api/review/'+prepared.revisao+'/decide',{method:'POST',headers:{...visitor,origin:host,'x-review-token':csrf},
    value:{resultado:'APROVADO',declaracao:'SIMULAÇÃO de decisão humana para teste técnico.'}});
  assert.equal(r.status,409);
  cmd=(await sendAgent('/agent/next',{})).comando;assert.equal(cmd.tipo,'DECIDIR');
  const decided=await handleCommand(fixtureData,cmd,sendAgent);
  await sendAgent('/agent/done',{id:cmd.id,estado:'CONCLUIDO',resultado:decided});
  const ep=runCli(fixtureData,['episodio',fixtureId]);
  assert.equal(ep.aprovacoes.at(-1).origem,'SIMULACAO_FIXTURE');
  assert.equal(ep.aprovacoes.at(-1).gate,'SCRIPT_APPROVAL');
  const realAfter=hashIfPresent(realFile);
  assert.equal(realBefore,realAfter,'o episódio real não deve ser alterado');
});

test('revisão audiovisual sintética inclui áudio, imagens e decisão expressa',async()=>{
  const id='EP_FIXTURE_PONTE_'+randomBytes(6).toString('hex').toUpperCase();
  const python=path.join(path.dirname(path.dirname(path.dirname(process.execPath))),'python','python.exe');
  const helper=spawnSync(python,[path.join(root,'testes','preparar_fixture_av.py'),id],{encoding:'utf8',windowsHide:true});
  assert.equal(helper.status,0,helper.stderr);
  const data=JSON.parse(helper.stdout).estado;
  assert.throws(()=>reviewFiles(fixtureData,fixtureId,'AUDIOVISUAL_APPROVAL'),
    /portão ainda não está disponível/);
  await sendAgent('/agent/heartbeat',getCliStatus(data));
  const prep=await callTool('preparar_revisao',{episodio:id,gate:'AUDIOVISUAL_APPROVAL'});
  const cmd=(await sendAgent('/agent/next',{})).comando;
  assert.equal(cmd.id,prep.data.id);
  const prepared=await handleCommand(data,cmd,sendAgent);
  await sendAgent('/agent/done',{id:cmd.id,estado:'CONCLUIDO',resultado:prepared});
  const review=await DB.prepare('SELECT * FROM reviews WHERE id=?').bind(prepared.revisao).first();
  const files=JSON.parse(review.files_json);
  assert.equal(files.length,5);
  assert.equal(files.filter(f=>f.mime==='audio/wav').length,1);
  assert.equal(files.filter(f=>f.mime==='image/png').length,4);
  const audio=files.find(f=>f.mime==='audio/wav');
  let r=await request('/media/'+review.id+'/'+audio.sha256,{headers:{...visitor,range:'bytes=0-43'}});
  assert.equal(r.status,206);assert.equal(r.headers.get('content-range'),'bytes 0-43/'+audio.bytes);
  assert.equal((await r.arrayBuffer()).byteLength,44);
  r=await request(prepared.url,{headers:visitor});
  const page=await r.text();assert.match(page,/SIMULAÇÃO/);assert.match(page,/<audio controls/);
  assert.match(page,/Legendas e mapa de montagem não estão incluídos automaticamente/);
  const csrf=/const token="([a-f0-9]{64})"/.exec(page)?.[1];assert.ok(csrf);
  let mutationCalled=false;
  const staleDecision={id:crypto.randomUUID(),tipo:'DECIDIR',expira:Date.now()+10000,argumentos:{
    episodio:id,gate:'AUDIOVISUAL_APPROVAL',resultado:'APROVADO',declaracao:'SIMULACAO APENAS PARA TESTE',
    snapshot_sha256:'0'.repeat(64),escopo:'FIXTURE_SINTETICA'}};
  await assert.rejects(handleCommand(data,staleDecision,sendAgent,(_d,args)=>{
    if(args[0]==='episodio')return {escopo:'FIXTURE_SINTETICA'};
    if(args[0]==='snapshot')return {snapshot_sha256:'1'.repeat(64)};
    mutationCalled=true;throw new Error('não deveria executar');
  }),/Arquivos mudaram/);
  assert.equal(mutationCalled,false);
  r=await request('/api/review/'+review.id+'/decide',{method:'POST',
    headers:{...visitor,origin:host,'x-review-token':csrf},
    value:{resultado:'APROVADO',declaracao:'SIMULACAO: revisei o material audiovisual de teste.'}});
  assert.equal(r.status,200);
  const decision=(await sendAgent('/agent/next',{})).comando;
  const result=await handleCommand(data,decision,sendAgent);
  await sendAgent('/agent/done',{id:decision.id,estado:'CONCLUIDO',resultado:result});
  const ep=runCli(data,['episodio',id]);
  assert.equal(ep.aprovacoes.at(-1).origem,'SIMULACAO_FIXTURE');
  assert.equal(ep.aprovacoes.at(-1).gate,'AUDIOVISUAL_APPROVAL');
  assert.equal(hashIfPresent(realFile),realBefore);
  db.prepare('UPDATE reviews SET expires=0 WHERE id=?').run(review.id);
  await sendAgent('/agent/heartbeat',getCliStatus(data));
  assert.equal((await DB.prepare('SELECT * FROM reviews WHERE id=?').bind(review.id).first()),null);
  assert.equal((await DB.prepare("SELECT sha256 FROM historico_expiracao WHERE tipo='REVISAO' AND id=?").bind(review.id).first()).sha256,review.snapshot_hash);
  assert.equal([...objects.keys()].some(k=>k.startsWith(review.id+'/')),false);
});

test('ordem remota inventaria e devolve arquivos sem executar produção',async()=>{
  const base=path.join(root,'Ensaios','INVENTARIO_'+randomBytes(6).toString('hex').toUpperCase());
  const p=path.join(base,'01_Episódios em Produção'),pub=path.join(base,'02_Episódios Publicados');
  const ep=path.join(p,'EP099_Exemplo');
  for(const d of [path.join(ep,'02_Imagens','01_Masters'),path.join(ep,'03_Audio'),
    path.join(ep,'04_Legendas'),path.join(ep,'05_Edicao'),path.join(ep,'07_Final'),
    path.join(pub,'EP001_Exemplo'),path.join(p,'@Fundamentos')])fs.mkdirSync(d,{recursive:true});
  fs.writeFileSync(path.join(ep,'02_Imagens','01_Masters','cena_MASTER.png'),'imagem sintética');
  fs.writeFileSync(path.join(ep,'03_Audio','audio.wav'),'áudio sintético');
  fs.writeFileSync(path.join(ep,'04_Legendas','legenda.srt'),'legenda sintética');
  fs.writeFileSync(path.join(ep,'05_Edicao','mapa.csv'),'mapa sintético');
  fs.writeFileSync(path.join(ep,'07_Final','auditoria-final.md'),'Portão 2 ainda não foi aprovado.\n');
  const fixture=inventoryFromRoots({producao:p,publicados:pub});
  assert.equal(fixture.resumo.episodios,2);
  assert.equal(fixture.secoes[0].episodios[0].contagem_arquivos,5);
  assert.match(fixture.secoes[0].episodios[0].evidencias_documentais[0].trecho,/não foi aprovado/);
  assert.equal(fixture.secoes[0].episodios[0].fase_observada,'MATERIAIS_DE_MONTAGEM_LOCALIZADOS');
  assert.deepEqual(fixture.secoes[0].outras_pastas,['@Fundamentos']);
  await sendAgent('/agent/heartbeat',getCliStatus(fixtureData));
  const order=await callTool('inventariar_acervo');
  assert.equal(order.data.estado,'SOLICITADA');
  assert.equal((await sendAgent('/agent/next',{})).comando,null);
  const cmd=(await sendInventoryAgent('/agent/next',{})).comando;
  assert.equal(cmd.tipo,'INVENTARIAR_ACERVO');
  const result=await handleCommand(fixtureData,cmd,sendInventoryAgent,runCli,()=>fixture);
  await sendInventoryAgent('/agent/done',{id:cmd.id,estado:'CONCLUIDO',resultado:result});
  const latest=await callTool('consultar_estudio');
  assert.equal(latest.data.ultimo_inventario.id,cmd.id);
  assert.equal(latest.data.ultimo_inventario.resumo.episodios,2);
  assert.match(latest.data.ultimo_inventario.consulta_detalhada,/consultar_comando/);
  const summary=await callTool('consultar_inventario',{id:cmd.id});
  assert.equal(summary.data.resumo.episodios,2);
  const detail=await callTool('consultar_inventario',{id:cmd.id,episodio:'EP099',escopo:'producao'});
  assert.equal(detail.data.arquivos.length,5);
  assert.equal(detail.data.episodio.evidencias_documentais[0].trecho,'Portão 2 ainda não foi aprovado.');
  const compat=await callTool('consultar_comando',{id:cmd.id+'::producao::EP099::0'});
  assert.deepEqual(compat.data,detail.data);
  const compatInvalid=await callTool('consultar_comando',{id:cmd.id+'::producao::EP099::10001'});
  assert.equal(compatInvalid.isError,true);
  const invalid=await callTool('consultar_inventario',{id:cmd.id,episodio:'../../EP099'});
  assert.equal(invalid.isError,true);
  const newId=crypto.randomUUID();
  const denied=await request('/agent/inventory-request',{method:'POST',headers:agent,value:{id:newId}});
  assert.equal(denied.status,403);
  const queued=await sendInventoryAgent('/agent/inventory-request',{id:newId});
  const repeated=await sendInventoryAgent('/agent/inventory-request',{id:newId});
  assert.equal(queued.id,newId);assert.equal(repeated.id,newId);
  assert.equal((await DB.prepare('SELECT count(*) AS n FROM commands WHERE id=?').bind(newId).first()).n,1);
  assert.equal(hashIfPresent(realFile),realBefore);
});
