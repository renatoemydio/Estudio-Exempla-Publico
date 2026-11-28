import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import {execFile, spawnSync} from 'node:child_process';
import {createHash, randomUUID} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {promisify} from 'node:util';
import {Worker, isMainThread, parentPort, workerData} from 'node:worker_threads';
import {inventory} from './inventario-acervo.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const mobileRoot = path.resolve(here,'..');
const integrationRoot = path.resolve(mobileRoot,'..');
const exe = path.join(integrationRoot,'Distribuicao_Operacional','Estudio_Exempla_Operacao.exe');
const dataDefault = path.join(integrationRoot,'Estado_Operacao_Local');
const projectRoot = path.resolve(process.env.ESTUDIO_EXEMPLA_RAIZ || path.resolve(integrationRoot, '../..'));
const profilePath = path.join(projectRoot,'perfil_estudio.json');
const profile = fs.existsSync(profilePath) ? JSON.parse(fs.readFileSync(profilePath,'utf8')) : {};
const oficial = !!process.env.ESTUDIO_EXEMPLA_RAIZ || fs.existsSync(profilePath);
const productionData = path.resolve(projectRoot, profile.dados || '99_Work/01_Controle/Estudio');
const operatorScript = path.join(projectRoot,'99_Teste_Estudio','Estudio_Exempla_v0.54','controle_operador.py');
const pythonSuffix = path.join('Python','pythoncore-3.10-64','python.exe');
const operatorPython = process.env.ESTUDIO_EXEMPLA_PYTHON || (profile.python && path.resolve(projectRoot,profile.python)) || [process.env.LOCALAPPDATA, path.join(os.homedir(),'AppData','Local')]
  .filter(Boolean).map(folder=>path.join(folder,pythonSuffix)).find(file=>fs.existsSync(file));
const execute = promisify(execFile);
const idPattern = /^[a-f0-9-]{36}$/;
const episodePattern = /^EP[A-Z0-9_]{1,90}$/;
const queuePattern = /^[A-Za-z0-9_-]{1,48}$/;
const hashPattern = /^[a-f0-9]{64}$/;
const gates = new Set(['SCRIPT_APPROVAL','AUDIOVISUAL_APPROVAL']);
const digest = buf => createHash('sha256').update(buf).digest('hex');
const byExt = {'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
  '.mp3':'audio/mpeg','.wav':'audio/wav','.txt':'text/plain'};
const within = (parent, target) => {
  const relative = path.relative(parent,target);
  return !!relative && !relative.startsWith('..'+path.sep) && relative !== '..' && !path.isAbsolute(relative);
};
function bounded(pathname, label) {
  const parent = fs.realpathSync(integrationRoot), resolved = fs.realpathSync(pathname);
  if (!within(parent,resolved)) throw new Error(label+' fora da candidata isolada.');
  return resolved;
}
function runCli(data, args) {
  const result = spawnSync(exe,['--data',data,...args],{
    cwd:path.dirname(exe),windowsHide:true,encoding:'utf8',timeout:45000,maxBuffer:6*1024*1024
  });
  if (result.error || result.status !== 0) throw new Error('Operação local falhou ou ficou incerta.');
  try { return JSON.parse(result.stdout); } catch { throw new Error('Resposta local inválida.'); }
}
function mutate(run,data,args) {
  try {return run(data,args);}
  catch {
    const e=new Error('Não foi possível confirmar o resultado local; não reenviar automaticamente.');
    e.uncertain=true;
    throw e;
  }
}
function loadCredential() {
  const script = path.join(here,'ler-credencial.ps1');
  const r = spawnSync('powershell.exe',['-NoProfile','-NonInteractive','-File',script],{
    cwd:mobileRoot,windowsHide:true,encoding:'utf8',timeout:10000,maxBuffer:20000
  });
  if (r.error || r.status !== 0) throw new Error('Credencial protegida indisponível.');
  const value = JSON.parse(r.stdout);
  if (!value.site || !value.agent || !value.dispatch) throw new Error('Credencial incompleta.');
  const url = new URL(value.site);
  if (url.protocol !== 'https:' || !url.hostname.endsWith('.chatgpt.site') ||
      url.pathname !== '/' || url.search || url.hash || url.username || url.password)
    throw new Error('Endereço privado inválido.');
  return {...value,site:url.origin};
}
async function production(args) {
  if (!operatorPython) throw new Error('Python do Estúdio não localizado.');
  const {stdout} = await execute(operatorPython,['-B','-u',operatorScript,'--data',productionData,...args],
    {windowsHide:true,encoding:'utf8',env:{...process.env,PYTHONUTF8:'1',ESTUDIO_EXEMPLA_DATA_DIR:productionData},timeout:14000,maxBuffer:256*1024});
  return JSON.parse(stdout);
}
async function canonica(action, value) {
  if (!operatorPython) throw new Error('Python do Estúdio não localizado.');
  const script=path.join(path.dirname(operatorScript),'ponte_canonica.py');
  const {spawn}=await import('node:child_process');
  return new Promise((resolve,reject)=>{
    const proc=spawn(operatorPython,['-X','utf8','-B',script,action],{cwd:path.dirname(script),windowsHide:true,stdio:['pipe','pipe','pipe'],env:{...process.env,ESTUDIO_EXEMPLA_DATA_DIR:productionData}});
    let out='',err=''; const timer=setTimeout(()=>proc.kill(),30000);
    proc.stdout.setEncoding('utf8');proc.stderr.setEncoding('utf8');
    proc.stdout.on('data',v=>{out+=v;if(out.length>800000)proc.kill();});
    proc.stderr.on('data',v=>{err=(err+v).slice(-1000);});
    proc.on('error',e=>{clearTimeout(timer);reject(e);});
    proc.on('close',code=>{clearTimeout(timer);if(code!==0)return reject(new Error(err||'Estúdio indisponível.'));
      try {resolve(JSON.parse(out));} catch(e) {reject(e);} });
    proc.stdin.on('error',()=>{});proc.stdin.end(JSON.stringify(value));
  });
}
function operationSummary(value) {
  const {ponte, ...summary} = value;
  if (summary.desktop) {
    const {ativo, ultima_chamada} = summary.desktop;
    summary.desktop = {ativo, ultima_chamada};
  }
  if (ponte?.avisos_disponiveis) {
    const {assinaturas, aviso_entregue, destinatarios, entregues, aviso_indisponivel} = ponte;
    summary.avisos = {assinaturas, aviso_entregue, destinatarios, entregues, aviso_indisponivel};
  }
  return summary;
}
function heartbeatPayload(candidate, value) {
  if (typeof value?.controle?.pausado !== 'boolean' || !Number.isSafeInteger(value.controle.revisao))
    throw new Error('Estado operacional inválido; não publicar um estado presumido.');
  const episodios=value.episodios_operacionais;
  return {...candidate,...(Array.isArray(episodios) ? {episodios,filas:value.filas_operacionais||[]} : {}),
    candidata: {pausado_global:candidate.pausado_global ?? null,
      trabalhador_ativo:candidate.trabalhador_ativo ?? null,
      reserva_gpu_ocupada:candidate.reserva_gpu_ocupada ?? null},
    pausado_global:value.controle.pausado,
    trabalhador_ativo:Number(value.visual?.executando || 0)>0,
    reserva_gpu_ocupada:value.gpu?.reserva_estudio===true,
    preservar_registros:true,
    producao:operationSummary(value)};
}
function writeConnection(value) {
  const file=path.join(productionData,'ponte_operacao_local.json');
  const temporary=file+'.'+process.pid+'.tmp';
  try {
    fs.writeFileSync(temporary,JSON.stringify(value),'utf8');
    fs.renameSync(temporary,file);
  } finally {
    fs.rmSync(temporary,{force:true});
  }
}
function getCliStatus(data, run=runCli) {
  const cfg = JSON.parse(fs.readFileSync(path.join(data,'pipeline_config.json'),'utf8'));
  const ids = Object.keys(cfg.episodes || {});
  if (ids.some(e => !episodePattern.test(e))) throw new Error('Configuração local de episódios inválida.');
  const value = run(data,['status']);
  const folder = path.join(data,'filas_episodios_v21');
  const names = fs.existsSync(folder) ? fs.readdirSync(folder,{withFileTypes:true})
    .filter(x=>x.isDirectory() && queuePattern.test(x.name)).map(x=>x.name) : [];
  const filas = names.map(name => {
    try {
      const x = run(data,['fila-episodios','status',name]);
      return {nome:name,estado:String(x.estado),pausa_solicitada:!!x.pausa_solicitada,
        itens:(x.episodios||[]).map(y=>({episodio:y.episodio,estado:y.estado}))};
    } catch { return {nome:name,estado:'CONSULTA_INDISPONIVEL'}; }
  });
  const episodios=ids.map(episodio=>{
    try {
      const ep=run(data,['episodio',episodio]);
      return {episodio,estado:String(ep.estado),pausado:!!ep.pausado,
        aprovacoes:(ep.aprovacoes||[]).map(x=>({gate:x.gate,resultado:x.resultado,origem:x.origem}))};
    } catch {return {episodio,estado:'CONSULTA_INDISPONIVEL',pausado:null,aprovacoes:[]};}
  });
  return {schema:'EXEMPLA_PONTE_STATUS_V1',filas,episodios,
    pausado_global:!!value.estudio?.pausado_global,
    trabalhador_ativo:!!value.gpu?.runtime?.worker_ativo,
    reserva_gpu_ocupada:!!value.gpu?.gpu_global?.busy};
}
function refreshCandidate(data) {
  return new Promise((resolve,reject)=>{
    const worker = new Worker(new URL(import.meta.url),{workerData:data});
    worker.once('message',resolve);
    worker.once('error',reject);
    worker.once('exit',code=>{ if (code!==0) reject(new Error('Consulta da candidata indisponível.')); });
  });
}
function requiredHashes(snapshot, gate) {
  if (snapshot?.gate !== gate) throw new Error('O portão retornado não corresponde ao solicitado.');
  const hashes = gate === 'SCRIPT_APPROVAL' ? [snapshot.roteiro] :
    [snapshot.audio,snapshot.prancha,...(snapshot.quadros || []).map(x=>x[1])];
  if (!hashes.length || hashes.some(x=>!hashPattern.test(x || ''))) throw new Error('Snapshot incompleto.');
  return [...new Set(hashes)];
}
function reviewFiles(data, episode, gate, run=runCli) {
  const ep = run(data,['episodio',episode]);
  const expectedState = gate === 'SCRIPT_APPROVAL' ? 'ROTEIRO_AGUARDANDO_RENATO' : 'AGUARDANDO_APROVACAO_AV';
  if (ep.estado !== expectedState) throw new Error('O portão ainda não está disponível para decisão.');
  const snap = run(data,['snapshot',episode,gate]);
  if (!['REAL','FIXTURE_SINTETICA'].includes(ep.escopo) || !hashPattern.test(snap.snapshot_sha256 || ''))
    throw new Error('Escopo ou snapshot inválido.');
  const hashes = requiredHashes(snap.snapshot,gate);
  const items = hashes.map(hash => {
    const matches = (ep.artefatos||[]).filter(x=>x.checksum===hash && typeof x.caminho_relativo==='string');
    if (!matches.length) throw new Error('Arquivo do snapshot não está registrado.');
    for (const item of matches) {
      const relative = item.caminho_relativo;
      if (path.isAbsolute(relative) || relative.split(/[\\/]/).includes('..')) continue;
      let candidate;
      try {candidate=bounded(path.join(integrationRoot,relative),'Arquivo');} catch {continue;}
      const ext = path.extname(candidate).toLowerCase(), mime = byExt[ext];
      if (!mime) continue;
      const stat = fs.statSync(candidate);
      if (!stat.isFile() || stat.size<1 || stat.size>30*1024*1024) continue;
      const bytes = fs.readFileSync(candidate);
      if (digest(bytes)!==hash) continue;
      return {sha256:hash,mime,nome:String(item.tipo).slice(0,120),bytes:bytes.length,local:candidate};
    }
    throw new Error('Arquivo do snapshot ausente ou divergente.');
  });
  return {ep,snapshot:snap.snapshot,snapshot_hash:snap.snapshot_sha256,items};
}
async function post(origin, token, route, object, method='POST', role='painel_v055') {
  const response = await fetch(origin+route,{
    method,redirect:'error',
    headers:{'OAI-Sites-Authorization':'Bearer '+token.dispatch,'X-Exempla-Agent':token.agent,
      'X-Exempla-Agent-Role':role,
      ...(object instanceof Uint8Array ? {'content-type':'application/octet-stream'} : {'content-type':'application/json'})},
    body:object instanceof Uint8Array ? object : JSON.stringify(object),
    signal:AbortSignal.timeout(object instanceof Uint8Array ? 45000 : 12000)
  });
  const value=await response.json().catch(()=>({}));
  if (!response.ok) {
    const failure = new Error('Ponte remota recusou a operação: '+String(value.erro||response.status));
    failure.status = response.status;
    throw failure;
  }
  return value;
}
async function handleCommand(data, cmd, send, run=runCli, inventoryFn=inventory, control=production) {
  if (!idPattern.test(cmd?.id||'') || !Number.isSafeInteger(cmd.expira) || cmd.expira<Date.now() ||
      !cmd.argumentos || typeof cmd.argumentos!=='object') throw new Error('Comando expirado ou inválido.');
  const a=cmd.argumentos;
  if(cmd.tipo==='RESPOSTA_DEMANDA') return canonica('tratar',a);
  if (cmd.tipo==='CONTROLE_PRODUCAO') {
    if (Object.keys(a).length!==2 || typeof a.pausado!=='boolean' ||
        !Number.isSafeInteger(a.revisao) || a.revisao<0) throw new Error('Controle de produção inválido.');
    try {
      const value=await control(['controle',a.pausado?'pausar':'retomar','chatgpt',String(a.revisao)]);
      return {pausado:value.pausado,revisao:value.revisao,registrado_em:value.quando||null};
    } catch (error) {
      if (error?.stderr?.includes('O estado mudou.'))
        throw new Error('O estado mudou. Consulte a fila e confirme a operação novamente.');
      const failure=new Error('Resultado local incerto. Consulte o estado do painel antes de reenviar.');
      failure.uncertain=true;
      throw failure;
    }
  }
  if (cmd.tipo==='INVENTARIAR_ACERVO') {
    if (Object.keys(a).length!==0) throw new Error('A ordem de inventário não recebe caminhos ou comandos.');
    const data=inventoryFn(),bytes=Buffer.from(JSON.stringify(data),'utf8'),hash=digest(bytes);
    const uploaded=await send('/agent/inventory/'+cmd.id,bytes,'PUT');
    if (uploaded.sha256!==hash) throw new Error('A cópia do inventário não foi confirmada.');
    const secoes=data.secoes.map(s=>({escopo:s.escopo,pasta:s.pasta,outras_pastas:s.outras_pastas,
      avisos:s.avisos,episodios:s.episodios.map(e=>({id:e.id,pasta:e.pasta,fase_observada:e.fase_observada,
        contagem_arquivos:e.contagem_arquivos,contagens:e.contagens,nao_localizados:e.nao_localizados,
        verificacao_incompleta:e.verificacao_incompleta}))}));
    return {inventario_id:cmd.id,inventario_disponivel:true,inventario_sha256:hash,
      gerado_em:data.gerado_em,resumo:data.resumo,secoes,limites:data.limites};
  }
  if (cmd.tipo==='PAUSAR_FILA') {
    if (Object.keys(a).join()!=='fila' || !queuePattern.test(a.fila||'')) throw new Error('Fila inválida.');
    if (oficial) return canonica('pausar_fila', {fila:a.fila, comando:cmd.id});
    const value=mutate(run,data,['fila-episodios','pausar',a.fila]);
    return {fila:a.fila,pausa:value.pausa,efeito:value.efeito};
  }
  if (cmd.tipo==='PREPARAR_REVISAO') {
    if (!episodePattern.test(a.episodio||'') || !gates.has(a.gate) || Object.keys(a).length!==2)
      throw new Error('Revisão inválida.');
    const p=/^EP[0-9]{3}$/.test(a.episodio) ? await canonica('preparar',a) : reviewFiles(data,a.episodio,a.gate,run);
    const review=await send('/agent/review',{comando:cmd.id,episodio:a.episodio,gate:a.gate,
      escopo:p.ep.escopo,snapshot_hash:p.snapshot_hash,snapshot:p.snapshot,
      arquivos:p.items.map(({local,...x})=>x)});
    if (!idPattern.test(review.revisao||'')) throw new Error('Identificador de revisão inválido.');
    for (const item of p.items) {
      const bytes=fs.readFileSync(item.local);
      if (bytes.length!==item.bytes || digest(bytes)!==item.sha256) throw new Error('Arquivo mudou antes do envio.');
      await send('/agent/review/'+review.revisao+'/asset/'+item.sha256,bytes,'PUT');
    }
    const ready=await send('/agent/review/'+review.revisao+'/ready',{});
    if (ready.url!=='/review/'+review.revisao) throw new Error('Endereço de revisão inválido.');
    return {revisao:review.revisao,url:ready.url,escopo:p.ep.escopo,aprovacao_registrada:false};
  }
  if (cmd.tipo==='DECIDIR') {
    if (!episodePattern.test(a.episodio||'') || !gates.has(a.gate) ||
        !['APROVADO','REJEITADO','AJUSTES_SOLICITADOS'].includes(a.resultado) || !hashPattern.test(a.snapshot_sha256||'') ||
        !['REAL','FIXTURE_SINTETICA'].includes(a.escopo) || typeof a.declaracao!=='string' ||
        a.declaracao.trim().length<10 || a.declaracao.length>2000 || Object.keys(a).length!==6)
      throw new Error('Decisão inválida.');
    if((oficial || a.escopo==='REAL') && /^EP[0-9]{3}$/.test(a.episodio)){
      const receipt=await canonica('decidir',{...a,id_comando:cmd.id});
      if(receipt.estado!=='APLICADA')throw new Error(receipt.erro||'Decisão aguardando aplicação.');
      return {episodio:a.episodio,gate:a.gate,resultado:a.resultado,escopo:'REAL',registrada:true,recibo:receipt.recibo};
    }
    const ep=run(data,['episodio',a.episodio]);
    if (ep.escopo!==a.escopo) throw new Error('Escopo da decisão divergente.');
    const current=run(data,['snapshot',a.episodio,a.gate]);
    if (current.snapshot_sha256!==a.snapshot_sha256) throw new Error('Arquivos mudaram após a revisão.');
    mutate(run,data,['decidir',a.episodio,a.gate,a.resultado,'--snapshot='+a.snapshot_sha256,
      '--declaracao='+a.declaracao]);
    return {episodio:a.episodio,gate:a.gate,resultado:a.resultado,escopo:ep.escopo,registrada:true};
  }
  throw new Error('Operação não permitida.');
}
function openJournal(dir) {
  fs.mkdirSync(dir,{recursive:true});
  const db=new DatabaseSync(path.join(dir,'journal.sqlite'));
  db.exec('PRAGMA busy_timeout=3000');
  db.exec('CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY, kind TEXT NOT NULL, state TEXT NOT NULL, result_json TEXT)');
  return db;
}
function running(pid) {
  if (!Number.isSafeInteger(pid) || pid<1) return false;
  try { process.kill(pid,0); return true; }
  catch(error) { return error.code!=='ESRCH'; }
}
async function reservarProcesso(lock) {
  const nome=process.platform==='win32' ? '\\\\.\\pipe\\Exempla_Ponte_'+digest(Buffer.from(path.resolve(lock).toLowerCase())).slice(0,24) : lock+'.sock';
  const servidor=net.createServer(socket=>socket.destroy());
  try {
    await new Promise((ok,erro)=>{servidor.once('error',erro);servidor.listen(nome,ok);});
  } catch(e) {
    if(e.code==='EADDRINUSE')return null;
    throw e;
  }
  return ()=>new Promise(resolve=>servidor.close(resolve));
}
function acquireAgent(db, lock, reserva=false) {
  db.exec('CREATE TABLE IF NOT EXISTS agent_instance(id INTEGER PRIMARY KEY CHECK(id=1), pid INTEGER NOT NULL)');
  db.exec('CREATE TABLE IF NOT EXISTS agent_reserva(id INTEGER PRIMARY KEY CHECK(id=1), pid INTEGER NOT NULL)');
  db.exec('BEGIN IMMEDIATE');
  try {
    const fresh=db.prepare('SELECT pid FROM agent_instance WHERE id=1').get();
    let legacy=0;
    try { legacy=Number(fs.readFileSync(lock,'utf8').trim()); }
    catch(error) { if(error.code!=='ENOENT') throw error; }
    const antigo=db.prepare('SELECT pid FROM agent_reserva WHERE id=1').get();
    const processoTinhaReserva=reserva && antigo && antigo.pid===fresh?.pid && (!legacy || legacy===antigo.pid);
    if (!processoTinhaReserva && (running(fresh?.pid) || running(legacy))) { db.exec('ROLLBACK'); return false; }
    db.prepare('INSERT INTO agent_instance VALUES(1,?) ON CONFLICT(id) DO UPDATE SET pid=excluded.pid').run(process.pid);
    if(reserva) db.prepare('INSERT OR REPLACE INTO agent_reserva VALUES(1,?)').run(process.pid);
    // Keep the legacy lock for older launch scripts while the journal arbitrates new starts.
    fs.writeFileSync(lock,String(process.pid),'utf8');
    db.exec('COMMIT');
    return true;
  } catch(error) { db.exec('ROLLBACK'); throw error; }
}
async function flush(db, send, tratarEditorial = pedido => canonica('tratar',pedido)) {
  const pending=db.prepare("SELECT * FROM receipts WHERE state IN ('INTENCAO','CONCLUIDO','ERRO','INCERTO')").all();
  for (const r of pending) {
    let state=r.state, value=JSON.parse(r.result_json||'null');
    if(state==='INTENCAO'){
      if(r.kind==='RESPOSTA_DEMANDA' && value?.pedido_editorial){
        const pedido=value.pedido_editorial;
        if(value.tentativas<3){
          const tentativa={pedido_editorial:pedido,tentativas:value.tentativas+1};
          db.prepare('UPDATE receipts SET result_json=? WHERE id=?').run(JSON.stringify(tentativa),r.id);
          try{
            value=await tratarEditorial(pedido);
            if(value?.id!==pedido.id || value?.versao!==pedido.versao)
              throw new Error('O recibo local corresponde a outra demanda ou versão.');
            state='CONCLUIDO';
          }catch(error){
            if(tentativa.tentativas<3) continue;
            state='INCERTO';
            value={...tentativa,aviso:'Conferência da resposta pendente após três tentativas.',erro:String(error.message).slice(0,250)};
          }
        }else{
          state='INCERTO';
          value={...value,aviso:'Última tentativa interrompida. Conferir o recibo local.'};
        }
      }else{
        state='INCERTO';
        value={aviso:'A operação pode ter sido interrompida; revisar antes de tentar novamente.'};
      }
      db.prepare('UPDATE receipts SET state=?,result_json=? WHERE id=?').run(state,JSON.stringify(value),r.id);
    }
    try {
      await send('/agent/done',{id:r.id,estado:state,resultado:value});
    } catch (error) {
      if (error.status !== 409) throw error;
      db.prepare("UPDATE receipts SET state='CONFLITO' WHERE id=?").run(r.id);
      console.error('Recibo remoto em conflito. Resultado preservado para conferência.', r.id);
      continue;
    }
    db.prepare("UPDATE receipts SET state='ENTREGUE' WHERE id=?").run(r.id);
  }
}
async function main() {
  const privateDir=path.join(mobileRoot,'.private');
  fs.mkdirSync(privateDir,{recursive:true});
  const lock=path.join(privateDir,'agente.lock');
  const liberar=await reservarProcesso(lock);
  if(!liberar)return;
  const db=openJournal(privateDir);
  if (!acquireAgent(db,lock,true)) { db.close(); await liberar(); return; }
  const instancia=randomUUID(), boot=Math.round((Date.now()/1000-os.uptime())/10)*10;
  let stop=false;
  let credential, role;
  let connection={}, candidate={schema:'EXEMPLA_PONTE_STATUS_V1',filas:[],episodios:[]};
  let pendingCandidate, nextCandidate=0;
  process.on('SIGINT',()=>{stop=true});process.on('SIGTERM',()=>{stop=true});
  const delay=()=>new Promise(resolve=>setTimeout(resolve,9000));
  const send=(route,obj,method,requestRole=role)=>post(credential.site,credential,route,obj,method,requestRole);
  const {criarTransferencia}=await import('./materiais-demanda.mjs');
  const materiais=criarTransferencia(db,canonica,(r,o,m)=>send(r,o,m,'painel_v055'));
  async function heartbeat() {
    while(!stop) {
      try {
        credential ??= loadCredential();
        if (!oficial && !pendingCandidate && Date.now()>=nextCandidate) {
          pendingCandidate=refreshCandidate(dataDefault)
            .then(value=>{ candidate=value; })
            .catch(()=>{ candidate={...candidate,candidata_indisponivel:true}; })
            .finally(()=>{ pendingCandidate=null;nextCandidate=Date.now()+60000; });
        }
        const value=await production(['status']);
        for (const item of value.intercambio?.pendentes || []) {
          item.materiais_disponiveis=materiais.disponivel(item);
        }
        const published=await send('/agent/heartbeat',heartbeatPayload(candidate,value),'POST','painel_v055');
        if (published.ok!==true) throw new Error('O controle privado devolveu um sinal inválido.');
        if(oficial && (published.operacao_protocolo!==1 || published.editorial_protocolo!==1))
          throw new Error('O controle privado devolveu protocolos incompatíveis com este agente.');
        role=published.operacao_protocolo===1 ? 'painel_v055' : 'tudo_v2';
          const fila=value.intercambio?.pendentes||[];
          if(connection.erro) materiais.reconectar();
          if(published.editorial_protocolo===1) {
            const autorizadas = fila.filter(item => !value.controle.pausado ||
              (item.escopo === 'SERVICO' && item.etapa === 'DIAGNOSTICO_DA_PONTE'
                && item.episodio === null && item.responsavel === 'CHATGPT'));
            void materiais.ciclo(autorizadas).catch(e=>console.error('Transferência editorial:',e.message));
          }
        connection={instancia,boot,pid:process.pid,contrato:2,ultimo_ok:new Date().toISOString(),erro:null,assinaturas:published.assinaturas??0,
            operacao_protocolo:published.operacao_protocolo||0,editorial_protocolo:published.editorial_protocolo||0,avisos_editoriais:published.avisos_editoriais||null,
            falhas_materiais:materiais.resumo(fila),
          aviso_entregue:published.aviso_entregue??null, avisos_disponiveis:published.operacao_protocolo===1,
          destinatarios:published.destinatarios??0, entregues:published.entregues??0,
          aviso_indisponivel:published.aviso_indisponivel===true};
        writeConnection(connection);
      } catch(e) {
        role=undefined;
        const error=e instanceof Error?e.message:'Falha na ponte.';
        const code=e?.cause?.code||e?.code;
        const message=/^(Credencial|Python do Estúdio|Ponte remota recusou|O controle privado devolveu)/.test(error) ? error :
          ['ENOTFOUND','EAI_AGAIN'].includes(code) ? 'O Windows não resolveu o endereço do controle privado.' :
          ['EACCES','EPERM'].includes(code) ? 'O Windows negou acesso à conexão ou a um recurso local.' :
          e?.name==='TimeoutError' ? 'O controle privado demorou demais para responder.' :
          'Sem resposta do computador ou do serviço privado'+(code ? ' ('+code+').' : '.');
        try { writeConnection({...connection,erro:message}); } catch {}
        console.error(new Date().toISOString(),message);
      }
      if (!stop) await delay();
    }
  }
  async function receiveCommand() {
    const requestRole=role;
    if (!requestRole) return;
    const sendCommand=(route,obj,method)=>send(route,obj,method,requestRole);
    await flush(db,sendCommand);
    const {comando}=await sendCommand('/agent/next',{});
    if (!comando) return;
    if (!idPattern.test(comando.id||'')) throw new Error('Identificador remoto inválido.');
    const existing=db.prepare('SELECT * FROM receipts WHERE id=?').get(comando.id);
    if(comando.tipo==='RESPOSTA_DEMANDA'){
      if(!existing){
        const intencao={pedido_editorial:comando.argumentos,tentativas:0};
        db.prepare("INSERT INTO receipts(id,kind,state,result_json) VALUES(?,?,'INTENCAO',?)")
          .run(comando.id,comando.tipo,JSON.stringify(intencao));
      }else if(existing.state==='ENTREGUE'){
        // O servidor pode reatribuir o mesmo ID depois de perder seu recibo.
        const anterior=JSON.parse(existing.result_json||'null');
        if(anterior?.id===comando.argumentos.id && anterior?.versao===comando.argumentos.versao)
          await sendCommand('/agent/done',{id:comando.id,estado:'CONCLUIDO',resultado:anterior});
      }
      await flush(db,sendCommand);return;
    }
    if (existing) throw new Error('Comando já observado; não executar novamente.');
    db.prepare("INSERT INTO receipts(id,kind,state) VALUES(?,?,'INTENCAO')").run(comando.id,String(comando.tipo));
    let state='CONCLUIDO',result;
    try {
      const usesCandidate=['PAUSAR_FILA','PREPARAR_REVISAO','DECIDIR'].includes(comando.tipo);
      result=await handleCommand(usesCandidate && !oficial ? bounded(dataDefault,'Estado') : null,comando,sendCommand);
    } catch (error) {
      state=error?.uncertain?'INCERTO':'ERRO';
      result={erro:error instanceof Error?error.message:'Falha local.'};
    }
    db.prepare('UPDATE receipts SET state=?,result_json=? WHERE id=?').run(state,JSON.stringify(result),comando.id);
    await flush(db,sendCommand);
  }
  const signals=heartbeat();
  try {
    while(!stop) {
      try { await receiveCommand(); }
      catch (error) { console.error(new Date().toISOString(),'A fila remota está indisponível:',error.message); }
      if (!stop) await delay();
    }
  } finally {
    stop=true;
    await signals;
    try {if(fs.readFileSync(lock,'utf8')===String(process.pid))fs.unlinkSync(lock);} catch {}
    db.prepare('DELETE FROM agent_instance WHERE id=1 AND pid=?').run(process.pid);
    db.prepare('DELETE FROM agent_reserva WHERE id=1 AND pid=?').run(process.pid);
    writeConnection({...connection,instancia,boot,pid:process.pid,encerrado:true,erro:'Agente encerrado.'});
    db.close();
    await liberar();
  }
}
if (!isMainThread) parentPort.postMessage(getCliStatus(bounded(workerData,'Estado')));
else if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  main().catch(e=>{
    try { writeConnection({erro:'Não foi possível iniciar a conexão privada.'}); } catch {}
    console.error(e.message);
    process.exitCode=1;
  });
export {handleCommand,getCliStatus,reviewFiles,requiredHashes,openJournal,flush,runCli,loadCredential,acquireAgent,production,heartbeatPayload,reservarProcesso};
