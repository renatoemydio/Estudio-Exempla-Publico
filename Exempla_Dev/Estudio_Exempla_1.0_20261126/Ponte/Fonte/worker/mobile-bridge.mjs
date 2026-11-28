// Ponte privada entre o painel local, o ChatGPT e a candidata v2.1.
import {operationPage, safeText} from './operation-page.mjs';
import {anunciar,guardar,abrir,material,bloco} from './materiais-demanda.mjs';
const encoder = new TextEncoder();
const episodePattern = /^EP[A-Z0-9_]{1,90}$/;
const queuePattern = /^[A-Za-z0-9_-]{1,48}$/;
const idPattern = /^[a-f0-9-]{36}$/;
const hashPattern = /^[a-f0-9]{64}$/;
const gates = new Set(['SCRIPT_APPROVAL', 'AUDIOVISUAL_APPROVAL']);
const utf8 = x => new TextDecoder().decode(x);
const asHex = bytes => Array.from(bytes, x => x.toString(16).padStart(2, '0')).join('');
const sha = async bytes => asHex(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)));
const json = (value, status = 200) => new Response(JSON.stringify(value), {
  status, headers: {'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store',
    'x-content-type-options': 'nosniff'}
});
const error = (message, status = 400) => json({erro: message}, status);
const allowedMime = new Set(['image/png','image/jpeg','audio/mpeg','audio/wav','text/plain']);
const maxAsset = 30 * 1024 * 1024;

function canonical(value) {
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (value && typeof value === 'object')
    return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + canonical(value[k])).join(',') + '}';
  return JSON.stringify(value);
}
async function constantEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || !a || !b) return false;
  const aa = new Uint8Array(await crypto.subtle.digest('SHA-256', encoder.encode(a)));
  const bb = new Uint8Array(await crypto.subtle.digest('SHA-256', encoder.encode(b)));
  let difference = 0;
  for (let i = 0; i < aa.length; i++) difference |= aa[i] ^ bb[i];
  return difference === 0;
}
async function csrf(secret, review, user) {
  if (!secret) throw new Error('Proteção da decisão não configurada.');
  const key = await crypto.subtle.importKey('raw', encoder.encode(secret),
    {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  return asHex(new Uint8Array(await crypto.subtle.sign('HMAC', key, encoder.encode(review + ':' + user))));
}
function identity(req) {
  const id = req.headers.get('oai-authenticated-user-id');
  return id && id.length <= 200 ? id : null;
}
async function agent(req, env) {
  return constantEqual(req.headers.get('x-exempla-agent'), env.AGENT_TOKEN);
}
async function body(req, limit = 65536) {
  const length = Number(req.headers.get('content-length') || 0);
  if (length > limit) throw new Error('Conteúdo grande demais.');
  const bytes = await req.arrayBuffer();
  if (bytes.byteLength > limit) throw new Error('Conteúdo grande demais.');
  return JSON.parse(utf8(bytes));
}
async function getState(env) {
  const row = await env.DB.prepare('SELECT updated, status_json FROM bridge_state WHERE id = 1').first();
  if (!row) return {conectado: false, motivo: 'Computador ainda não conectado.'};
  const dados = JSON.parse(row.status_json);
  const idade = Date.now() - row.updated;
  const prazo = dados.producao ? 45000 : 120000;
  const conectado = idade >= 0 && idade < prazo;
  return {conectado, idade_ms:idade, prazo_ms:prazo, motivo:conectado ? null : 'Sinal do agente vencido.',
    atualizado:row.updated, dados};
}
async function removeExpired(env) {
  const rows = await env.DB.prepare('SELECT id,files_json,snapshot_hash,expires FROM reviews WHERE expires<? LIMIT 3').bind(Date.now()).all();
  for (const row of rows.results || []) {
    await env.DB.prepare('INSERT OR IGNORE INTO historico_expiracao VALUES(?,?,?,?)').bind('REVISAO',row.id,row.snapshot_hash,row.expires).run();
    for (const f of JSON.parse(row.files_json)) await env.BUCKET.delete(row.id+'/'+f.sha256);
    await env.DB.prepare('DELETE FROM reviews WHERE id=? AND expires<?').bind(row.id,Date.now()).run();
  }
  const inventories = await env.DB.prepare('SELECT id,sha256,expires FROM inventories WHERE expires<? LIMIT 3').bind(Date.now()).all();
  for (const row of inventories.results || []) {
    await env.DB.prepare('INSERT OR IGNORE INTO historico_expiracao VALUES(?,?,?,?)').bind('INVENTARIO',row.id,row.sha256,row.expires).run();
    await env.BUCKET.delete('inventarios/'+row.id+'.json');
    await env.DB.prepare('DELETE FROM inventories WHERE id=? AND expires<?').bind(row.id,Date.now()).run();
  }
}
async function enqueue(env, kind, args, ttl = 10 * 60 * 1000) {
  const id = crypto.randomUUID(), created = Date.now();
  await env.DB.prepare('INSERT INTO commands(id,kind,args_json,state,created,expires) VALUES(?,?,?,?,?,?)')
    .bind(id, kind, JSON.stringify(args), 'PENDENTE', created, created + ttl).run();
  return id;
}
async function requestControl(env, paused, revision) {
  const state = await getState(env);
  const control = state.dados?.producao?.controle;
  if (!state.conectado || !control) throw new Error('O painel de produção está desconectado.');
  if (control.revisao !== revision) throw new Error('O painel foi atualizado. Consulte o estado novamente.');
  if (control.pausado === paused) return {estado:'JA_REGISTRADA',pausado:paused,revisao:revision};
  const args = {pausado:paused,revisao:revision};
  return {estado:'SOLICITADA',id:await enqueue(env,'CONTROLE_PRODUCAO',args,45000)};
}
async function getCommand(env, id) {
  const row = await env.DB.prepare('SELECT id,kind,state,created,expires,finished,result_json FROM commands WHERE id=?').bind(id).first();
  if (!row) return null;
  const {result_json, ...fields} = row;
  const result = result_json ? JSON.parse(result_json) : null;
  if (result?.url && /^\/review\/[a-f0-9-]{36}$/.test(result.url) && env.PUBLIC_ORIGIN)
    result.url = new URL(result.url,env.PUBLIC_ORIGIN).href;
  if (row.state === 'PENDENTE' && Date.now() > row.expires) fields.state = 'EXPIRADO';
  if (row.kind === 'CONTROLE_PRODUCAO' && row.state === 'ATRIBUIDO' && Date.now() > row.expires)
    fields.state = 'INCERTO';
  return {...fields,result};
}
async function handleOperationPage(req, env, url) {
  const user = identity(req);
  if (!user) return error('Usuário autenticado necessário.',401);
  if (req.method === 'GET' && url.pathname === '/') {
    const state = await getState(env);
    const requested = url.searchParams.get('comando');
    const command = idPattern.test(requested || '') ? await getCommand(env,requested) : null;
    const token = env.CSRF_SECRET ? await csrf(env.CSRF_SECRET,'operacao',user) : null;
    return new Response(operationPage(state,token,command?.kind === 'CONTROLE_PRODUCAO' ? command : null), {
      headers:{'content-type':'text/html; charset=utf-8','cache-control':'no-store',
        'x-content-type-options':'nosniff','referrer-policy':'same-origin',
        'content-security-policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}
    });
  }
  if (req.method !== 'POST' || url.pathname !== '/operacao') return error('Rota indisponível.',404);
  if (req.headers.get('origin') !== url.origin || !env.CSRF_SECRET ||
      !req.headers.get('content-type')?.startsWith('application/x-www-form-urlencoded'))
    return error('Origem ou proteção do controle inválida.',403);
  if (Number(req.headers.get('content-length')) > 4096) return error('Pedido grande demais.',413);
  const bytes = await req.arrayBuffer();
  if (bytes.byteLength > 4096) return error('Pedido grande demais.',413);
  const form = new URLSearchParams(utf8(bytes));
  if (!await constantEqual(form.get('token'),await csrf(env.CSRF_SECRET,'operacao',user)))
    return error('Proteção do controle inválida.',403);
  const action = form.get('acao'), revision = form.get('revisao');
  if (!['pausar','retomar'].includes(action) || !/^\d{1,15}$/.test(revision || ''))
    return error('Controle ou revisão inválidos.');
  const control = await requestControl(env,action === 'pausar',Number(revision));
  return new Response(null,{status:303,headers:{location:control.id ? '/?comando='+control.id : '/', 'cache-control':'no-store'}});
}
function manifestHashes(snapshot, gate) {
  if (gate === 'SCRIPT_APPROVAL') {
    if (!hashPattern.test(snapshot?.roteiro || '')) throw new Error('Snapshot de roteiro inválido.');
    return [snapshot.roteiro];
  }
  if (!hashPattern.test(snapshot?.audio || '') || !hashPattern.test(snapshot?.prancha || '') ||
      !Array.isArray(snapshot?.quadros) || snapshot.quadros.length < 1 || snapshot.quadros.length > 100 ||
      snapshot.quadros.some(x => !Array.isArray(x) || x.length !== 2 || !hashPattern.test(x[1] || '')))
    throw new Error('Snapshot audiovisual inválido.');
  return [snapshot.audio, snapshot.prancha, ...snapshot.quadros.map(x => x[1])];
}
async function readInventory(env,args) {
  const record=await env.DB.prepare('SELECT * FROM inventories WHERE id=?').bind(args.id).first();
  if(!record||record.expires<Date.now())throw new Error('Inventário indisponível ou expirado.');
  const object=await env.BUCKET.get('inventarios/'+args.id+'.json');
  if(!object)throw new Error('Arquivo do inventário indisponível.');
  const raw=await new Response(object.body).arrayBuffer();
  if(raw.byteLength!==record.bytes||await sha(raw)!==record.sha256)throw new Error('Integridade do inventário divergente.');
  const doc=JSON.parse(utf8(raw)),section=doc.secoes.filter(s=>!args.escopo||s.escopo===args.escopo);
  if(args.episodio){
    const matches=section.flatMap(s=>s.episodios).filter(e=>e.id===args.episodio.toUpperCase());
    if(matches.length===0)throw new Error('Episódio não encontrado no inventário.');
    if(matches.length>1)return {inventario_id:args.id,multiplas_ocorrencias:matches.map(e=>({id:e.id,pasta:e.pasta,escopo:e.escopo})),
      instrucao:'Informe o escopo para escolher a ocorrência.'};
    const ep=matches[0],page=args.pagina||0,pageSize=75,start=page*pageSize;
    if(start>=ep.arquivos.length&&page>0)throw new Error('Página de arquivos inexistente.');
    const {arquivos,...detail}=ep;
    return {inventario_id:args.id,episodio:detail,arquivos:arquivos.slice(start,start+pageSize),
      pagina:page,proxima_pagina:start+pageSize<arquivos.length?page+1:null};
  }
  const episodes=section.flatMap(s=>s.episodios.map(({arquivos,...ep})=>({...ep,evidencias_documentais:ep.evidencias_documentais.slice(0,3)})));
  const page=args.pagina||0,pageSize=12,start=page*pageSize;
  if(start>=episodes.length&&page>0)throw new Error('Página de episódios inexistente.');
  return {inventario_id:args.id,gerado_em:doc.gerado_em,resumo:doc.resumo,limites:doc.limites,
    secoes:section.map(s=>({escopo:s.escopo,pasta:s.pasta,outras_pastas:s.outras_pastas,avisos:s.avisos})),
    episodios:episodes.slice(start,start+pageSize),pagina:page,proxima_pagina:start+pageSize<episodes.length?page+1:null};
}
const toolDefs = [
  {name:'consultar_estudio',description:'Consulte antes de operar o Estúdio e depois de receber um aviso de retomada. A produção atual está em dados.producao e só é atual quando conectado é true. Informe a pausa, a fila, o motor visual e a memória da placa. Uma tarefa atribuída pode estar aguardando trabalho. O último inventário é um registro histórico.',
    annotations:{readOnlyHint:true},
    inputSchema:{type:'object',properties:{},additionalProperties:false}},
  {name:'definir_pausa',description:'Registra a pausa ou libera a fila de produção existente a pedido explícito do operador. Antes, consulte consultar_estudio e use a revisão atual em dados.producao.controle.revisao. A pausa deixa a cena em curso terminar. A retomada libera novas operações e registra um aviso. Consulte o comando para confirmação.',
    annotations:{readOnlyHint:false,destructiveHint:false,idempotentHint:true,openWorldHint:false},
    inputSchema:{type:'object',properties:{pausado:{type:'boolean'},revisao:{type:'integer',minimum:0}},
      required:['pausado','revisao'],additionalProperties:false}},
  {name:'listar_demandas',description:'Lista as pendências reais. O estado distingue espera, recebimento e aplicação.',annotations:{readOnlyHint:true},
    inputSchema:{type:'object',properties:{},additionalProperties:false}},
  {name:'abrir_demanda',description:'Lê o pedido literal, seus documentos e os links privados dos materiais conferidos no computador.',annotations:{readOnlyHint:true},
    inputSchema:{type:'object',properties:{id:{type:'string'},versao:{type:'string'}},required:['id','versao'],additionalProperties:false}},
  {name:'ler_material_demanda',description:'Abre um material da demanda pelo conteúdo identificado, inclusive imagem ou áudio.',annotations:{readOnlyHint:true},
    inputSchema:{type:'object',properties:{id:{type:'string'},versao:{type:'string'},sha256:{type:'string'}},required:['id','versao','sha256'],additionalProperties:false}},
  {name:'tratar_demanda',description:'Encaminha recebimento, apresentação ou resposta a uma demanda. Confira o recibo do computador.',
    inputSchema:{type:'object',properties:{id:{type:'string'},versao:{type:'string'},acao:{enum:['RECEBIDO','APRESENTADO','RESPONDER']},prova:{type:'string'},apresentacao:{type:'object'},resposta:{type:'object'},origem:{type:'string'}},required:['id','versao','acao'],additionalProperties:false}},
  {name:'consultar_comando',description:'Consulta o resultado de um comando anteriormente solicitado.',
    annotations:{readOnlyHint:true},
    inputSchema:{type:'object',properties:{id:{type:'string'}},required:['id'],additionalProperties:false}},
  {name:'pausar_fila',description:'Solicita a pausa de uma fila existente. Não interrompe a operação atual nem inicia produção.',
    inputSchema:{type:'object',properties:{fila:{type:'string'}},required:['fila'],additionalProperties:false}},
  {name:'preparar_revisao',description:'Pede os arquivos vinculados ao portão para revisão humana. Não aprova.',
    inputSchema:{type:'object',properties:{episodio:{type:'string'},gate:{type:'string',enum:['SCRIPT_APPROVAL','AUDIOVISUAL_APPROVAL']}},
      required:['episodio','gate'],additionalProperties:false}},
  {name:'inventariar_acervo',description:'Envia ao computador uma ordem de trabalho somente de leitura para inventariar as pastas de episódios em produção e publicados, identificar materiais e apontar pendências. Não inicia produção. Depois consulte o comando até concluir e apresente o resumo ao usuário sem pedir outra ordem.',
    inputSchema:{type:'object',properties:{},additionalProperties:false}},
  {name:'consultar_inventario',description:'Consulta um inventário concluído. Sem episódio, retorna o resumo; com EP e escopo, retorna arquivos e evidências, paginados. Presença de arquivos não comprova aprovação ou publicação.',
    annotations:{readOnlyHint:true},
    inputSchema:{type:'object',properties:{id:{type:'string'},episodio:{type:'string'},escopo:{type:'string',enum:['producao','publicados']},pagina:{type:'integer',minimum:0}},
      required:['id'],additionalProperties:false}}
];

const eventDemand = {name:'estudio.pendencia',description:'Nova demanda editorial ou checkpoint do Estúdio. Abra o identificador e confirme a recepção na caixa.',
  delivery:['webhook'],inputSchema:{type:'object',properties:{},additionalProperties:false},
  payloadSchema:{type:'object',required:['id','versao','episodio','responsavel'],properties:{
    id:{type:'string'},versao:{type:'string'},episodio:{type:'string'},responsavel:{type:'string'}},additionalProperties:false}};
const resumeEvent = {
  name:'estudio.retomado',
  description:'O operador liberou a fila de produção do Estúdio Exempla para continuar do último registro.',
  delivery:['webhook'],
  inputSchema:{type:'object',properties:{},additionalProperties:false},
  payloadSchema:{type:'object',properties:{revisao:{type:'integer'},origem:{type:'string'}},
    required:['revisao','origem'],additionalProperties:false}
};
const subscriptionLifetime = 24 * 60 * 60 * 1000;
const retryDelays = [5000, 10000, 20000, 40000, 80000];
function callbackUrl(raw) {
  if (typeof raw !== 'string' || raw.length > 2048) throw new Error('Endereço de retorno inválido.');
  const url = new URL(raw);
  if (url.protocol!=='https:' || url.port || url.username || url.password || url.hash ||
      !/^(chatgpt\.com|openai\.com|[a-z0-9-]+\.(chatgpt\.com|openai\.com))$/.test(url.hostname))
    throw new Error('Endereço de retorno do ChatGPT não reconhecido.');
  return url.href;
}
function signingKey(secret) {
  if (typeof secret!=='string' || !/^whsec_[a-zA-Z0-9+/=]+$/.test(secret) || secret.length>100)
    throw new Error('Segredo de assinatura inválido.');
  const bytes=Uint8Array.from(atob(secret.slice(6)),c=>c.charCodeAt(0));
  if (bytes.length<24 || bytes.length>64) throw new Error('Segredo de assinatura inválido.');
  return bytes;
}
async function sendEvent(sub, webhookId, payload, send=fetch) {
  const body=JSON.stringify(payload), timestamp=String(Math.floor(Date.now()/1000));
  const key=await crypto.subtle.importKey('raw',signingKey(sub.secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const signature=await crypto.subtle.sign('HMAC',key,encoder.encode(webhookId+'.'+timestamp+'.'+body));
  return send(callbackUrl(sub.callback),{method:'POST',redirect:'error',signal:AbortSignal.timeout(2800),
    headers:{'Content-Type':'application/json','webhook-id':webhookId,'webhook-timestamp':timestamp,
      'webhook-signature':'v1,'+btoa(String.fromCharCode(...new Uint8Array(signature))),
      'X-MCP-Subscription-Id':sub.id},body});
}
async function subscriptionIdentity(owner, params) {
  if (![resumeEvent.name,eventDemand.name].includes(params.name) || !params.arguments || Array.isArray(params.arguments) ||
      typeof params.arguments!=='object' || Object.keys(params.arguments).length ||
      params.delivery?.mode!=='webhook')
    throw new Error('Assinatura inválida.');
  const callback=callbackUrl(params.delivery.url);
  const id='sub_'+await sha(encoder.encode(JSON.stringify([owner,params.name,callback])));
  return {id,callback};
}
async function subscribe(env, owner, params) {
  const {id,callback}=await subscriptionIdentity(owner,params);
  if (params.delivery.cursor!=null || (params.ttlMs!=null &&
      (!Number.isSafeInteger(params.ttlMs) || params.ttlMs<1)))
    throw new Error('Validade da assinatura inválida.');
  const secret=params.delivery.secret;
  signingKey(secret);
  const now=Date.now();
  const current=await env.DB.prepare('SELECT * FROM operation_subscriptions WHERE id=?').bind(id).first();
  if (!current || current.expires<=now || current.secret!==secret) {
    try {
      const challenge=crypto.randomUUID();
      const response=await sendEvent({id,callback,secret},'msg_verification_'+crypto.randomUUID(),
        {type:'verification',challenge});
      const echo=await response.json();
      if (!response.ok || !await constantEqual(challenge,echo.challenge)) throw new Error('Desafio divergente.');
    } catch {
      return {error:{code:-32015,message:'Não foi possível verificar o retorno do ChatGPT.',data:{reason:'challenge_failed'}}};
    }
  }
  const expires=now+Math.min(params.ttlMs ?? subscriptionLifetime,subscriptionLifetime);
  await env.DB.prepare(`INSERT INTO operation_subscriptions(id,owner,callback,secret,subscribed,expires)
      VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET secret=excluded.secret,expires=excluded.expires,
      subscribed=CASE WHEN operation_subscriptions.expires<=? THEN excluded.subscribed ELSE operation_subscriptions.subscribed END`)
    .bind(id,owner,callback,secret,now,expires,now).run();
  await env.DB.prepare('INSERT INTO demanda_subscriptions(id,nome) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET nome=excluded.nome').bind(id,params.name).run();
  return {result:{id,refreshBefore:new Date(expires).toISOString(),cursor:null,truncated:false}};
}
async function deliverResume(env, sub, last, now, send) {
  if (last.revisao<=sub.last_revision) return true;
  const attempts=sub.attempt_revision===last.revisao ? sub.attempts : 0;
  if (attempts>=retryDelays.length) return false;
  const claim=await env.DB.prepare(`UPDATE operation_subscriptions
    SET attempt_revision=?,attempts=?,next_attempt=? WHERE id=? AND secret=? AND expires>?
    AND last_revision<? AND (attempt_revision<>? OR next_attempt<=? AND attempts<?)`)
    .bind(last.revisao,attempts+1,now+retryDelays[attempts],sub.id,sub.secret,now,last.revisao,
      last.revisao,now,retryDelays.length).run();
  if (!claim.meta?.changes) return false;
  const event={eventId:'evt_'+last.id,name:resumeEvent.name,timestamp:last.quando,cursor:null,
    data:{revisao:last.revisao,origem:last.origem}};
  const response=await sendEvent(sub,event.eventId,event,send);
  if (response.ok) {
    await env.DB.prepare('UPDATE operation_subscriptions SET last_revision=? WHERE id=? AND last_revision<?')
      .bind(last.revisao,sub.id,last.revisao).run();
    return true;
  }
  if (response.status===410) {
    await env.DB.prepare('DELETE FROM operation_subscriptions WHERE id=? AND secret=?').bind(sub.id,sub.secret).run();
  } else if (response.status<500 && ![408,425,429].includes(response.status)) {
    await env.DB.prepare('UPDATE operation_subscriptions SET attempts=? WHERE id=? AND attempt_revision=?')
      .bind(retryDelays.length,sub.id,last.revisao).run();
  }
  return false;
}
async function publishResume(env, production, send = fetch) {
  const now=Date.now();
  await env.DB.prepare('DELETE FROM operation_subscriptions WHERE expires<=?').bind(now).run();
  const {results:subs}=await env.DB.prepare("SELECT s.* FROM operation_subscriptions s LEFT JOIN demanda_subscriptions d ON s.id=d.id WHERE s.expires>? AND (d.nome IS NULL OR d.nome=?)").bind(now,resumeEvent.name).all();
  const control=production.controle;
  const last=control.eventos.find(event=>event?.pausado===false && event.revisao===control.revisao &&
    idPattern.test(event.id) && ['painel','desktop','chatgpt'].includes(event.origem) &&
    Number.isFinite(Date.parse(event.quando)));
  if (!last || control.pausado) return {assinaturas:subs.length,aviso_entregue:null,destinatarios:0,entregues:0};
  const targets=subs.filter(sub=>Date.parse(last.quando)>=sub.subscribed);
  const delivery=await Promise.allSettled(targets.map(sub=>deliverResume(env,sub,last,now,send)));
  const delivered=delivery.filter(result=>result.status==='fulfilled' && result.value).length;
  const stillActive=await env.DB.prepare('SELECT COUNT(*) AS total FROM operation_subscriptions WHERE expires>?').bind(now).first();
  return {assinaturas:stillActive.total,aviso_entregue:delivered ? last.revisao : null,
    destinatarios:targets.length,entregues:delivered};
}

async function mcp(req, env) {
  const input = await body(req), id = input.id ?? null, method = input.method;
  const result = value => json({jsonrpc:'2.0',id,result:value});
  const capabilities={tools:{},events:{}};
  if (method === 'server/discover') return result({resultType:'complete',supportedVersions:['2026-07-28'],capabilities});
  if (method === 'initialize') {
    const requested = input.params?.protocolVersion;
    const protocolVersion = ['2025-03-26','2025-06-18','2025-11-25'].includes(requested) ? requested : '2025-11-25';
    return result({protocolVersion,capabilities,serverInfo:{name:'Exempla Controle',version:'1.0.0-estudio'},
      instructions:'Consulte o estado atual antes de operar. Se o Estúdio estiver pausado ou desconectado, aguarde. Um aviso de retomada libera a fila existente. Confira a revisão, a fila e a autorização da conversa antes de continuar qualquer trabalho.'});
  }
  if (method==='notifications/initialized') return new Response(null,{status:202});
  if (method === 'tools/list') return result({tools:toolDefs});
  if (typeof method==='string' && method.startsWith('events/')) {
    const owner=identity(req), params=input.params||{};
    if (!owner) return json({jsonrpc:'2.0',id,error:{code:-32000,message:'Usuário autenticado necessário.'}},401);
    try {
      if (method==='events/list') return result({events:[resumeEvent,eventDemand]});
      if (method==='events/subscribe') return json({jsonrpc:'2.0',id,...await subscribe(env,owner,params)});
      if (method==='events/unsubscribe') {
        const {id:subscriptionId}=await subscriptionIdentity(owner,params);
        await env.DB.prepare('DELETE FROM operation_subscriptions WHERE id=? AND owner=?').bind(subscriptionId,owner).run();
        return result({});
      }
    } catch(error) {
      return json({jsonrpc:'2.0',id,error:{code:-32602,message:error.message}});
    }
  }
  if (method !== 'tools/call') return json({jsonrpc:'2.0',id,error:{code:-32601,message:'Método indisponível.'}});
  if (!identity(req)) return result({content:[{type:'text',text:'Usuário autenticado necessário.'}],isError:true});
  try {
    if (['abrir_demanda','ler_material_demanda'].includes(input.params?.name)) {
      const a=input.params.arguments||{}, key=a.id+'/'+a.versao;
      if(input.params.name==='abrir_demanda'){
        const packet=await abrir(env.BUCKET,key,new URL(req.url).origin);
        return result({content:[{type:'text',text:JSON.stringify(packet)}]});
      }
      return result({content:[await bloco(env.BUCKET,key,a.sha256)]});
    }
    const output = await runTool(input.params?.name,input.params?.arguments ?? {},env);
    return result({content:[{type:'text',text:JSON.stringify(output)}]});
  } catch (error) {
    return result({content:[{type:'text',text:error instanceof Error ? error.message : 'Falha na operação.'}],isError:true});
  }
}

async function registrarResposta(env,a){
  if(!idPattern.test(a.id||'')||!hashPattern.test(a.versao||'')||!['RECEBIDO','APRESENTADO','RESPONDER'].includes(a.acao))
    throw new Error('Demanda ou revisão inválida.');
  const signature=await sha(encoder.encode(canonical(a)));
  const k=a.id+'/'+a.versao+'/'+a.acao;
  const old=await env.DB.prepare('SELECT * FROM demanda_respostas WHERE chave=?').bind(k).first();
  if(old){
    if(old.assinatura!==signature)throw new Error('Conflito com o recibo existente.');
    const estado = await getState(env);
    if (estado.conectado && estado.dados?.producao?.intercambio?.pendentes?.some(r=>r.id===a.id && r.versao===a.versao)) {
      const agora = Date.now();
      await env.DB.prepare("UPDATE commands SET expires=?,state='PENDENTE',claimed=NULL WHERE id=? AND kind='RESPOSTA_DEMANDA' AND state IN ('PENDENTE','ATRIBUIDO') AND expires<=?")
        .bind(agora+7*86400000,old.comando,agora).run();
    }
    return getCommand(env,old.comando);
  }
  const status=await getState(env);
  if(!status.dados?.producao?.intercambio?.pendentes?.some(r=>r.id===a.id&&r.versao===a.versao))throw new Error('Versão ainda não confirmada pela produção.');
  const id=crypto.randomUUID(), now=Date.now();
  await env.DB.batch([
    env.DB.prepare('INSERT OR IGNORE INTO demanda_respostas VALUES(?,?,?)').bind(k,signature,id),
    env.DB.prepare("INSERT INTO commands(id,kind,args_json,state,created,expires) SELECT ?,'RESPOSTA_DEMANDA',?,'PENDENTE',?,? WHERE EXISTS(SELECT 1 FROM demanda_respostas WHERE chave=? AND comando=?)")
      .bind(id,JSON.stringify(a),now,now+7*86400000,k,id)]);
  const saved=await env.DB.prepare('SELECT * FROM demanda_respostas WHERE chave=?').bind(k).first();
  if(saved.assinatura!==signature)throw new Error('Resposta concorrente com conteúdo divergente.');
  return getCommand(env,saved.comando);
}
async function avisarDemandas(env,prod,send=fetch){
  if(!prod?.intercambio || typeof prod.controle?.pausado!=='boolean') return {ativo:false};
  const now=Date.now();
  const rows=(await env.DB.prepare('SELECT s.* FROM operation_subscriptions s JOIN demanda_subscriptions d ON d.id=s.id WHERE d.nome=? AND s.expires>?').bind(eventDemand.name,now).all()).results??[];
  const abertas=prod.intercambio.pendentes.filter(x=>['PREPARADO','ENVIADO'].includes(x.marca)
    && (!prod.controle.pausado || (x.escopo==='SERVICO' && x.etapa==='DIAGNOSTICO_DA_PONTE'
      && x.episodio===null && x.responsavel==='CHATGPT')));
  const items=abertas.filter(x=>x.materiais_disponiveis===true);
  let count=0, firstHuman=false, aguardandoLeitura=0, esgotadas=0;
  for(const item of items){
    if(item.responsavel==='RENATO'){
      if(firstHuman)continue;
      firstHuman=true;
    }
    for(const sub of rows){
      const key=[sub.id,item.id,item.versao];
      await env.DB.prepare('INSERT OR IGNORE INTO demanda_envios(sub,item,versao) VALUES(?,?,?)').bind(...key).run();
      const d=await env.DB.prepare('SELECT * FROM demanda_envios WHERE sub=? AND item=? AND versao=?').bind(...key).first();
      if(d.aceite) aguardandoLeitura++;
      if(d.tentativas>=retryDelays.length) { esgotadas++;continue; }
      if(d.proxima>now)continue;
      const claim=await env.DB.prepare('UPDATE demanda_envios SET tentativas=tentativas+1,proxima=? WHERE sub=? AND item=? AND versao=? AND tentativas=? AND proxima<=?').bind(now+retryDelays[d.tentativas],...key,d.tentativas,now).run();
      if(!claim.meta.changes)continue;
      const evt='evt_'+item.id+'_'+item.versao.slice(0,16);
      try {
        const criado=Number.isFinite(item.criada) ? item.criada*1000 : sub.subscribed;
        const response=await sendEvent(sub,evt,{eventId:evt,name:eventDemand.name,timestamp:new Date(criado).toISOString(),cursor:null,
          data:{id:item.id,versao:item.versao,episodio:item.episodio||'Estúdio',responsavel:item.responsavel}},send);
        if(!response.ok)throw new Error('HTTP '+response.status);
        // Um aceite HTTP não confirma a leitura pelo ChatGPT. A mesma notificação tem ID e corpo estáveis.
        await env.DB.prepare('UPDATE demanda_envios SET aceite=COALESCE(aceite,?),proxima=?,erro=NULL WHERE sub=? AND item=? AND versao=?').bind(now,now+300000,...key).run();
        if(!d.aceite) aguardandoLeitura++;
        count++;
      }catch(e){await env.DB.prepare('UPDATE demanda_envios SET erro=? WHERE sub=? AND item=? AND versao=?').bind(String(e).slice(0,240),...key).run();}
    }
  }
  return {assinaturas:rows.length,pendentes:abertas.length,materiais_pendentes:abertas.length-items.length,
    aceites_callback:count,aguardam_recebimento:aguardandoLeitura,tentativas_esgotadas:esgotadas};
}

async function runTool(name, args, env) {
  let output;
  if (!args || typeof args !== 'object' || Array.isArray(args)) throw new Error('Argumentos inválidos.');
  if(name==='listar_demandas' && Object.keys(args).length===0){
    const status=await getState(env);
    return {conectado:status.conectado,intercambio:status.dados?.producao?.intercambio||null};
  }
  if(name==='tratar_demanda')return registrarResposta(env,args);
  if (name === 'consultar_estudio' && Object.keys(args).length === 0) {
    output = await getState(env);
    output.origem_producao = output.dados?.producao ? 'Estúdio de produção' : 'Aguardando sinal do Painel de operação';
    const latest=await env.DB.prepare("SELECT id,finished,result_json FROM commands WHERE kind='INVENTARIAR_ACERVO' AND state='CONCLUIDO' ORDER BY finished DESC LIMIT 1").first();
    if(latest?.result_json){
      const inv=JSON.parse(latest.result_json);
      const record=await env.DB.prepare('SELECT expires FROM inventories WHERE id=?').bind(latest.id).first();
      output.ultimo_inventario={id:latest.id,concluido_em:latest.finished,gerado_em:inv.gerado_em,
        resumo:inv.resumo,secoes:inv.secoes,limites:inv.limites,
        detalhes_disponiveis:!!record&&record.expires>Date.now(),
        consulta_detalhada:'Para consultar arquivos de um episódio nesta mesma conexão, chame consultar_comando com id no formato '+latest.id+'::producao::EP920::0, substituindo o escopo, episódio e página conforme necessário. Escopos: producao ou publicados; comece pela página 0.'};
    }
  } else if (name==='definir_pausa' && Object.keys(args).length===2 && typeof args.pausado==='boolean' &&
             Number.isSafeInteger(args.revisao) && args.revisao>=0) {
    output = await requestControl(env,args.pausado,args.revisao);
  } else if (name === 'consultar_comando' && Object.keys(args).length === 1 && typeof args.id==='string' &&
             /^([a-f0-9-]{36})::(producao|publicados)::(EP\d{1,4})::(0|[1-9]\d{0,4})$/i.test(args.id)) {
    const [,inventoryId,scope,episode,page]=args.id.match(/^([a-f0-9-]{36})::(producao|publicados)::(EP\d{1,4})::(0|[1-9]\d{0,4})$/i);
    if(Number(page)>10000)throw new Error('Página de arquivos inválida.');
    output=await readInventory(env,{id:inventoryId.toLowerCase(),escopo:scope.toLowerCase(),episodio:episode.toUpperCase(),pagina:Number(page)});
  } else if (name === 'consultar_comando' && Object.keys(args).length === 1 && idPattern.test(args.id || '')) {
    output = await getCommand(env,args.id);
    if (!output) throw new Error('Comando não encontrado.');
  } else if (name === 'pausar_fila' && Object.keys(args).length === 1 && queuePattern.test(args.fila || '')) {
    const state = await getState(env);
    if (!state.conectado || !Array.isArray(state.dados?.filas) ||
        !state.dados.filas.some(x => x.nome === args.fila)) throw new Error('Fila não confirmada no computador conectado.');
    output = {id:await enqueue(env,'PAUSAR_FILA',{fila:args.fila}),estado:'SOLICITADA',
      aviso:'A operação já iniciada pode continuar. Consulte o resultado.'};
  } else if (name === 'preparar_revisao' && Object.keys(args).length === 2 &&
             episodePattern.test(args.episodio || '') && gates.has(args.gate)) {
    const state = await getState(env);
    if (!state.conectado || !Array.isArray(state.dados?.episodios) ||
        !state.dados.episodios.some(x => x.episodio === args.episodio)) throw new Error('Episódio não confirmado no computador conectado.');
    output = {id:await enqueue(env,'PREPARAR_REVISAO',{episodio:args.episodio,gate:args.gate}),
      estado:'SOLICITADA',aprovacao_registrada:false};
  } else if (name === 'inventariar_acervo' && Object.keys(args).length === 0) {
    const state=await getState(env);
    if(!state.conectado)throw new Error('O computador está desconectado; não foi criada uma ordem.');
    output={id:await enqueue(env,'INVENTARIAR_ACERVO',{}),estado:'SOLICITADA',
      instrucao:'Consulte o resultado deste comando e apresente o resumo; nenhum trabalho de produção foi iniciado.'};
  } else if (name === 'consultar_inventario' && idPattern.test(args.id||'') &&
             Object.keys(args).every(k=>['id','episodio','escopo','pagina'].includes(k)) &&
             (args.escopo===undefined||['producao','publicados'].includes(args.escopo)) &&
             (args.episodio===undefined||(typeof args.episodio==='string'&&/^EP\d{1,4}$/i.test(args.episodio))) &&
             (args.pagina===undefined||(Number.isSafeInteger(args.pagina)&&args.pagina>=0&&args.pagina<=10000))) {
    output=await readInventory(env,args);
  } else throw new Error('Ferramenta ou argumentos não permitidos.');
  return output;
}
async function handleAgent(req, env, path) {
  if (!await agent(req, env)) return error('Não autorizado.', 401);
  const transfer=/^\/agent\/editorial\/([a-f0-9-]{36}\/[a-f0-9]{64})(?:\/([a-f0-9]{64}))?$/.exec(path);
  if(transfer){
    if(req.headers.get('x-exempla-agent-role')!=='painel_v055') return error('Executor indisponível.',403);
    const [id,versao]=transfer[1].split('/');
    const current=await getState(env);
    if(!current.conectado || current.dados.producao?.controle?.pausado ||
       !current.dados.producao?.intercambio?.pendentes?.some(x=>x.id===id && x.versao===versao))
      return error('Demanda ausente da fila atual.',409);
    if(req.method==='POST' && !transfer[2]) return json(await anunciar(env.BUCKET,transfer[1],await body(req,220000)));
    if(req.method==='PUT' && transfer[2]) return json(await guardar(env.BUCKET,transfer[1],transfer[2],req));
    return error('Método indisponível.',405);
  }
  if(req.method==='POST'&&path==='/agent/inventory-request'){
    if(req.headers.get('x-exempla-agent-role')!=='inventario_v1')return error('Executor não autorizado.',403);
    const x=await body(req);
    if(!idPattern.test(x.id||'')||Object.keys(x).length!==1)return error('Identificador inválido.');
    const now=Date.now();
    await env.DB.prepare("INSERT INTO commands(id,kind,args_json,state,created,expires) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING")
      .bind(x.id,'INVENTARIAR_ACERVO','{}','PENDENTE',now,now+10*60*1000).run();
    const record=await env.DB.prepare('SELECT id,kind,state FROM commands WHERE id=?').bind(x.id).first();
    if(!record||record.kind!=='INVENTARIAR_ACERVO')return error('Identificador já utilizado.',409);
    return json({id:record.id,estado:record.state});
  }
  if (req.method === 'POST' && path === '/agent/heartbeat') {
    const x = await body(req,req.headers.get('x-exempla-agent-role')==='painel_v055' ? 512*1024 : 65536);
    if (!x || x.schema !== 'EXEMPLA_PONTE_STATUS_V1' || !Array.isArray(x.filas) || !Array.isArray(x.episodios) ||
        x.filas.length > 75 || x.episodios.length > 300 ||
        x.filas.some(q => !queuePattern.test(q.nome || '') || typeof q.estado !== 'string' || q.estado.length > 80) ||
        x.episodios.some(e => !e || !episodePattern.test(e.episodio || '') || typeof e.estado !== 'string' ||
          e.estado.length > 80 || !Array.isArray(e.aprovacoes)) ||
        (x.producao && (req.headers.get('x-exempla-agent-role')!=='painel_v055' ||
          typeof x.producao.controle?.pausado!=='boolean' || !Number.isSafeInteger(x.producao.controle.revisao) ||
          !Array.isArray(x.producao.controle.eventos) || x.producao.controle.eventos.length>32)))
      return error('Estado inválido.');
    await env.DB.prepare('INSERT INTO bridge_state(id,updated,status_json) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated,status_json=excluded.status_json')
      .bind(Date.now(),JSON.stringify(x)).run();
    // Reconectar não autoriza apagar inventários ou registros de revisão anteriores.
    // Os prazos de acesso continuam sendo conferidos nas rotas de consulta.
    if (x.preservar_registros !== true)
      await removeExpired(env).catch(error=>console.error('Falha ao limpar cópias expiradas.',error.name));
    const notifications = x.producao ? await publishResume(env,x.producao).catch(() => ({aviso_indisponivel:true})) : {};
    const avisos=await avisarDemandas(env,x.producao).catch(()=>({falha:true}));
    return json({ok:true,operacao_protocolo:1,editorial_protocolo:1,...notifications,avisos_editoriais:avisos});
  }
  if (req.method === 'POST' && path === '/agent/next') {
    const now = Date.now();
    const role=req.headers.get('x-exempla-agent-role');
    const filter=role==='inventario_v1' ? "AND kind='INVENTARIAR_ACERVO'" :
      role==='painel_v055' ? '' : role==='tudo_v2' ? "AND kind NOT IN ('CONTROLE_PRODUCAO','RESPOSTA_DEMANDA')" :
      "AND kind NOT IN ('INVENTARIAR_ACERVO','CONTROLE_PRODUCAO','RESPOSTA_DEMANDA')";
    // Somente respostas com identidade persistida podem ser reatribuídas sem decisão adicional.
    await env.DB.prepare("UPDATE commands SET state='INCERTO',finished=?,result_json=? WHERE kind='RESPOSTA_DEMANDA' AND state='ATRIBUIDO' AND claimed<? AND (tentativas_atribuicao>=3 OR expires<=?)")
      .bind(now,JSON.stringify({estado:'AGUARDA_CONFERENCIA',motivo:'Recebimento pelo computador sem confirmação.'}),now-120000,now).run();
    const row = await env.DB.prepare("UPDATE commands SET state='ATRIBUIDO',claimed=?,tentativas_atribuicao=tentativas_atribuicao+1 WHERE id=(SELECT id FROM commands WHERE (state='PENDENTE' OR (kind='RESPOSTA_DEMANDA' AND state='ATRIBUIDO' AND claimed<? AND tentativas_atribuicao<3)) AND expires>? "+filter+" ORDER BY created,id LIMIT 1) RETURNING id,kind,args_json,expires")
      .bind(now,now-120000,now).first();
    return json({comando:row ? {id:row.id,tipo:row.kind,argumentos:JSON.parse(row.args_json),expira:row.expires} : null});
  }
  if (req.method === 'POST' && path === '/agent/done') {
    const x = await body(req);
    if (!idPattern.test(x.id || '') || !['CONCLUIDO','ERRO','INCERTO'].includes(x.estado) ||
        !x.resultado || typeof x.resultado !== 'object') return error('Resultado inválido.');
    const result = await env.DB.prepare("UPDATE commands SET state=?,finished=?,result_json=? WHERE id=? AND state='ATRIBUIDO'")
      .bind(x.estado,Date.now(),JSON.stringify(x.resultado),x.id).run();
    if (!result.meta?.changes) {
      const old = await env.DB.prepare('SELECT state,result_json FROM commands WHERE id=?').bind(x.id).first();
      if (!old || old.state !== x.estado || old.result_json !== JSON.stringify(x.resultado))
        return error('Comando não está atribuído.',409);
    }
    return json({ok:true});
  }
  let inventoryMatch=path.match(/^\/agent\/inventory\/([a-f0-9-]{36})$/);
  if(req.method==='PUT'&&inventoryMatch){
    const id=inventoryMatch[1];
    const cmd=await env.DB.prepare('SELECT * FROM commands WHERE id=?').bind(id).first();
    if(!cmd||cmd.kind!=='INVENTARIAR_ACERVO'||cmd.state!=='ATRIBUIDO')return error('Ordem de inventário não atribuída.',409);
    const length=Number(req.headers.get('content-length')||0),limit=4*1024*1024;
    if(length>limit)return error('Inventário excede o limite.',413);
    const bytes=await req.arrayBuffer();
    if(bytes.byteLength<1||bytes.byteLength>limit)return error('Inventário excede o limite.',413);
    let doc;
    try{doc=JSON.parse(utf8(bytes));}catch{return error('Inventário inválido.');}
    if(doc?.schema!=='EXEMPLA_INVENTARIO_V1'||!Array.isArray(doc.secoes)||doc.secoes.length!==2||
      doc.secoes[0]?.escopo!=='producao'||doc.secoes[1]?.escopo!=='publicados'||
      doc.secoes.some(s=>!Array.isArray(s.episodios)))return error('Escopo do inventário inválido.');
    const checksum=await sha(bytes),now=Date.now();
    await env.BUCKET.put('inventarios/'+id+'.json',bytes,{httpMetadata:{contentType:'application/json'}});
    await env.DB.prepare('INSERT INTO inventories(id,sha256,bytes,created,expires) VALUES(?,?,?,?,?)')
      .bind(id,checksum,bytes.byteLength,now,now+24*60*60*1000).run();
    return json({id,sha256:checksum,bytes:bytes.byteLength});
  }
  if (req.method === 'POST' && path === '/agent/review') {
    const x = await body(req, 300000), cmd = await env.DB.prepare('SELECT * FROM commands WHERE id=?').bind(x.comando).first();
    if (!cmd || cmd.kind !== 'PREPARAR_REVISAO' || cmd.state !== 'ATRIBUIDO') return error('Solicitação não atribuída.',409);
    const args = JSON.parse(cmd.args_json);
    if (args.episodio !== x.episodio || args.gate !== x.gate || !gates.has(x.gate) ||
        !['REAL','FIXTURE_SINTETICA'].includes(x.escopo) ||
        (x.escopo==='FIXTURE_SINTETICA') !== x.episodio.startsWith('EP_FIXTURE_') ||
        !hashPattern.test(x.snapshot_hash || '') ||
        await sha(encoder.encode(canonical(x.snapshot))) !== x.snapshot_hash) return error('Snapshot inválido.');
    const expected = [...new Set(manifestHashes(x.snapshot,x.gate))].sort();
    if (!Array.isArray(x.arquivos) || x.arquivos.length !== expected.length ||
        x.arquivos.some(f => !hashPattern.test(f.sha256 || '') || !allowedMime.has(f.mime) ||
          typeof f.nome !== 'string' || f.nome.length > 120 || !Number.isSafeInteger(f.bytes) || f.bytes < 1 || f.bytes > maxAsset) ||
        JSON.stringify(x.arquivos.map(f=>f.sha256).sort()) !== JSON.stringify(expected))
      return error('Arquivos não correspondem ao snapshot.');
    const rid = crypto.randomUUID(), now = Date.now();
    await env.DB.prepare('INSERT INTO reviews(id,command_id,episode,scope,gate,snapshot_hash,snapshot_json,files_json,state,created,expires) VALUES(?,?,?,?,?,?,?,?,?,?,?)')
      .bind(rid,x.comando,x.episodio,x.escopo,x.gate,x.snapshot_hash,JSON.stringify(x.snapshot),JSON.stringify(x.arquivos),'ENVIANDO',now,now+24*60*60*1000).run();
    return json({revisao:rid});
  }
  let match = path.match(/^\/agent\/review\/([a-f0-9-]{36})\/asset\/([a-f0-9]{64})$/);
  if (req.method === 'PUT' && match) {
    const review = await env.DB.prepare("SELECT * FROM reviews WHERE id=? AND state='ENVIANDO'").bind(match[1]).first();
    if (!review || review.expires < Date.now()) return error('Revisão inválida.',404);
    const file = JSON.parse(review.files_json).find(f=>f.sha256===match[2]);
    if (!file) return error('Arquivo não pertence à revisão.',403);
    const bytes = await req.arrayBuffer();
    if (bytes.byteLength !== file.bytes || bytes.byteLength > maxAsset || await sha(bytes) !== file.sha256)
      return error('Arquivo não confere com o hash.',409);
    await env.BUCKET.put(review.id+'/'+file.sha256,bytes,{httpMetadata:{contentType:file.mime}});
    return json({ok:true});
  }
  match = path.match(/^\/agent\/review\/([a-f0-9-]{36})\/ready$/);
  if (req.method === 'POST' && match) {
    const review = await env.DB.prepare("SELECT * FROM reviews WHERE id=? AND state='ENVIANDO'").bind(match[1]).first();
    if (!review || review.expires < Date.now()) return error('Revisão inválida.',404);
    for (const f of JSON.parse(review.files_json))
      if (!await env.BUCKET.head(review.id+'/'+f.sha256)) return error('Arquivo de revisão ausente.',409);
    await env.DB.prepare("UPDATE reviews SET state='PRONTA' WHERE id=? AND state='ENVIANDO'").bind(review.id).run();
    return json({url:'/review/'+review.id,aprovacao_registrada:false});
  }
  return error('Rota indisponível.',404);
}
async function handleReview(req, env, path, user) {
  if (!user) return error('Usuário autenticado necessário.',401);
  let match = path.match(/^\/review\/([a-f0-9-]{36})$/);
  if (req.method === 'GET' && match) {
    const row = await env.DB.prepare('SELECT * FROM reviews WHERE id=?').bind(match[1]).first();
    if (!row || row.state !== 'PRONTA' || row.expires < Date.now()) return error('Revisão indisponível ou expirada.',404);
    const files = JSON.parse(row.files_json);
    const assets = files.map(f => {
      const src = '/media/'+row.id+'/'+f.sha256, label = safeText(f.nome);
      if (f.mime.startsWith('image/')) return '<figure><figcaption>'+label+'</figcaption><img loading="lazy" src="'+src+'" alt="'+label+'"></figure>';
      if (f.mime.startsWith('audio/')) return '<p>'+label+'</p><audio controls preload="none" src="'+src+'"></audio>';
      return '<p><a target="_blank" rel="noopener" href="'+src+'">Abrir '+label+'</a></p>';
    }).join('');
    const token = await csrf(env.CSRF_SECRET,row.id,user);
    const title = row.scope === 'FIXTURE_SINTETICA' ? 'SIMULAÇÃO — NÃO É EPISÓDIO REAL' : 'Decisão humana';
    const page = '<!doctype html><html lang="pt-br"><meta name="viewport" content="width=device-width,initial-scale=1">'+
      '<meta charset="utf-8"><title>Revisão do Estúdio</title><style>body{font:16px system-ui;max-width:50rem;margin:auto;padding:1rem;line-height:1.5}'+
      'img{max-width:100%;height:auto}audio,textarea{width:100%}textarea{min-height:6rem}button{padding:.8rem;margin:.4rem}'+
      '.note{background:#fff2c3;padding:1rem}figcaption{font-weight:bold}small{overflow-wrap:anywhere}</style>'+
      '<h1>'+title+'</h1><p>Episódio: '+safeText(row.episode)+' • Portão: '+safeText(row.gate)+'</p>'+
      '<p class="note">Examine os arquivos antes de decidir. A decisão vincula apenas os arquivos listados neste retrato. '+
      'Legendas e mapa de montagem não estão incluídos automaticamente no portão audiovisual.</p>'+
      '<p><small>Identificador dos arquivos: '+row.snapshot_hash+'</small></p>'+assets+
      '<h2>Sua decisão</h2><p>Descreva expressamente o que você examinou e o alcance da sua decisão.</p>'+
      '<textarea id="decl" maxlength="2000"></textarea><p><button id="approve">Aprovar</button><button id="reject">Rejeitar</button><button id="adjust">Solicitar ajustes</button></p>'+
      '<p id="result" role="status"></p><script>const token='+JSON.stringify(token)+',rid='+JSON.stringify(row.id)+';'+
      'async function decide(r){const d=document.querySelector("#decl").value.trim();if(d.length<10){alert("Descreva sua decisão com pelo menos 10 caracteres.");return}'+
      'if(!confirm("Confirma sua decisão: "+r+"? Ela será enviada ao computador."))return;'+
      'const x=await fetch("/api/review/"+rid+"/decide",{method:"POST",headers:{"content-type":"application/json","x-review-token":token},body:JSON.stringify({resultado:r,declaracao:d})});'+
      'const j=await x.json();document.querySelector("#result").textContent=x.ok?"Decisão enviada. Consulte o resultado no ChatGPT.":(j.erro||"Falha ao enviar.");'+
      'if(x.ok){document.querySelector("#approve").disabled=true;document.querySelector("#reject").disabled=true}}'+
      'document.querySelector("#approve").onclick=()=>decide("APROVADO");document.querySelector("#reject").onclick=()=>decide("REJEITADO");document.querySelector("#adjust").onclick=()=>decide("AJUSTES_SOLICITADOS");</script></html>';
    return new Response(page,{headers:{'content-type':'text/html; charset=utf-8','cache-control':'no-store',
      'content-security-policy':"default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'self'",
      'x-content-type-options':'nosniff'}});
  }
  match = path.match(/^\/media\/([a-f0-9-]{36})\/([a-f0-9]{64})$/);
  if (req.method === 'GET' && match) {
    const row = await env.DB.prepare('SELECT * FROM reviews WHERE id=?').bind(match[1]).first();
    if (!row || row.state !== 'PRONTA' || row.expires < Date.now()) return error('Revisão indisponível.',404);
    const file = JSON.parse(row.files_json).find(f=>f.sha256===match[2]);
    if (!file) return error('Arquivo indisponível.',404);
    let range = null, status = 200;
    const requested = req.headers.get('range');
    if (requested) {
      const m = requested.match(/^bytes=(\d*)-(\d*)$/);
      if (!m || (!m[1] && !m[2])) return error('Intervalo inválido.',416);
      let start = m[1] ? Number(m[1]) : Math.max(0,file.bytes-Number(m[2]));
      let end = m[1] && m[2] ? Number(m[2]) : file.bytes-1;
      if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start<0 || start>=file.bytes || end<start)
        return error('Intervalo inválido.',416);
      end=Math.min(end,file.bytes-1);
      range={offset:start,length:end-start+1};status=206;
    }
    const obj = await env.BUCKET.get(row.id+'/'+file.sha256,range?{range}:undefined);
    if (!obj) return error('Arquivo indisponível.',404);
    return new Response(obj.body,{status,headers:{'content-type':file.mime,'cache-control':'private, no-store',
      'x-content-type-options':'nosniff','content-disposition':'inline','accept-ranges':'bytes',
      ...(range?{'content-range':'bytes '+range.offset+'-'+(range.offset+range.length-1)+'/'+file.bytes,
        'content-length':String(range.length)}:{'content-length':String(file.bytes)})}});
  }
  match = path.match(/^\/api\/review\/([a-f0-9-]{36})\/decide$/);
  if (req.method === 'POST' && match) {
    if (req.headers.get('origin') !== new URL(req.url).origin ||
        !await constantEqual(req.headers.get('x-review-token'),await csrf(env.CSRF_SECRET,match[1],user)))
      return error('Confirmação inválida.',403);
    const x = await body(req);
    if (!['APROVADO','REJEITADO','AJUSTES_SOLICITADOS'].includes(x.resultado) || typeof x.declaracao !== 'string' ||
        x.declaracao.trim().length < 10 || x.declaracao.length > 2000) return error('Decisão expressa necessária.');
    const row = await env.DB.prepare('SELECT * FROM reviews WHERE id=?').bind(match[1]).first();
    if (!row || row.state !== 'PRONTA' || row.expires < Date.now()) return error('Revisão indisponível.',409);
    const id = crypto.randomUUID(), now = Date.now();
    // D1 batch is atomic: a single-use review and its corresponding command commit together.
    const statements = [
      env.DB.prepare("UPDATE reviews SET state='DECIDIDA',decision_command=? WHERE id=? AND state='PRONTA'").bind(id,row.id),
      env.DB.prepare("INSERT INTO commands(id,kind,args_json,state,created,expires) SELECT ?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM reviews WHERE id=? AND decision_command=?)")
        .bind(id,'DECIDIR',JSON.stringify({episodio:row.episode,gate:row.gate,resultado:x.resultado,
          declaracao:x.declaracao.trim(),snapshot_sha256:row.snapshot_hash,escopo:row.scope}),'PENDENTE',now,now+10*60*1000,row.id,id)
    ];
    const done = await env.DB.batch(statements);
    if (!done[0].meta?.changes || !done[1].meta?.changes) return error('Revisão já decidida.',409);
    return json({id,estado:'SOLICITADA',aviso:'A decisão só estará registrada após confirmação do computador.'});
  }
  return error('Rota indisponível.',404);
}

export default {
  async fetch(req, env) {
    try {
      const url = new URL(req.url), path = url.pathname;
      if (!path.startsWith('/agent/') && env.OWNER_USER_ID && identity(req)!==env.OWNER_USER_ID)
        return error('Acesso restrito ao titular deste Estúdio.',identity(req)?403:401);
      if (path === '/mcp' && req.method === 'POST') return await mcp(req,env);
      if (path.startsWith('/editorial/')) {
        if(!identity(req)) return error('Autenticação necessária.',401);
        const parts=/^\/editorial\/([a-f0-9-]{36}\/[a-f0-9]{64})\/([a-f0-9]{64})$/.exec(path);
        if(req.method!=='GET' || !parts) return error('Arquivo indisponível.',404);
        const {m,file}=await material(env.BUCKET,parts[1],parts[2]);
        const mime=allowedMime.has(m.mime) ? m.mime : 'application/octet-stream';
        return new Response(file.body,{headers:{'content-type':mime,'cache-control':'private, no-store','x-content-type-options':'nosniff','content-security-policy':"sandbox; default-src 'none'"}});
      }
      if (path.startsWith('/agent/')) return await handleAgent(req,env,path);
      if (path.startsWith('/review/') || path.startsWith('/media/') || path.startsWith('/api/review/'))
        return await handleReview(req,env,path,identity(req));
      if (path === '/' || path === '/operacao') return await handleOperationPage(req,env,url);
      return error('Rota indisponível.',404);
    } catch (e) { return error(e instanceof Error ? e.message : 'Falha na operação.',400); }
  }
};
