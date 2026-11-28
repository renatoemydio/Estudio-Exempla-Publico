// Cada documento identifica os bytes que o agente local conferiu para esta revisão.
const keyPattern = /^([a-f0-9-]{36})\/([a-f0-9]{64})$/;
const hashPattern = /^[a-f0-9]{64}$/;
const limit = 30 * 1024 * 1024;
const digest = async data => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
const keyOf = (key,file) => 'editorial/'+key+'/'+file;

async function manifest(bucket,key) {
  if (!keyPattern.test(key)) throw new Error('Identificação inválida.');
  const file=await bucket.get(keyOf(key,'manifesto'));
  return file ? JSON.parse(await file.text()) : null;
}

export async function anunciar(bucket,key,doc) {
  if (!keyPattern.test(key) || typeof doc.assinavel!=='string' || doc.assinavel.length>120000 ||
      await digest(new TextEncoder().encode(doc.assinavel))!==key.split('/')[1]) throw new Error('Assinatura da demanda divergente.');
  const req=JSON.parse(doc.assinavel), files=doc.materiais;
  if (!Array.isArray(req.arquivos) || !Array.isArray(files) || files.length>100 || files.length!==req.arquivos.length)
    throw new Error('Conjunto de materiais divergente.');
  for (const [i,m] of files.entries()) {
    const original=req.arquivos[i];
    if (m.sha256!==original.sha256 || m.papel!==original.papel || !hashPattern.test(m.sha256) ||
        !Number.isSafeInteger(m.bytes) || m.bytes<1 || m.bytes>limit || typeof m.nome!=='string' ||
        !m.nome || /[\\/]/.test(m.nome) || typeof m.mime!=='string' || !/^[\w.+-]+\/[\w.+-]+$/.test(m.mime))
      throw new Error('Material sem correspondência na demanda.');
  }
  const saved={assinavel:doc.assinavel,materiais:files.map(({papel,sha256,nome,mime,bytes})=>({papel,sha256,nome,mime,bytes}))};
  const old=await manifest(bucket,key);
  if (old && JSON.stringify(old)!==JSON.stringify(saved)) throw new Error('Manifesto anterior divergente.');
  if (!old) await bucket.put(keyOf(key,'manifesto'),JSON.stringify(saved));
  const faltam=[];
  for (const f of saved.materiais) if (!(await bucket.head(keyOf(key,f.sha256)))) faltam.push(f.sha256);
  return {faltam:[...new Set(faltam)],preparado:faltam.length===0};
}

export async function guardar(bucket,key,sha,req) {
  const doc=await manifest(bucket,key), m=doc?.materiais.find(x=>x.sha256===sha);
  if (!m || Number(req.headers.get('content-length')||0)>limit) throw new Error('Material indisponível.');
  const bytes=await req.arrayBuffer();
  if (bytes.byteLength!==m.bytes || await digest(bytes)!==sha) throw new Error('Conteúdo recebido diverge da assinatura.');
  if (!(await bucket.head(keyOf(key,sha)))) await bucket.put(keyOf(key,sha),bytes);
  return {sha256:sha};
}

export async function abrir(bucket,key,origin) {
  const doc=await manifest(bucket,key);
  if (!doc) throw new Error('Aguardando transferência do computador.');
  const materiais=[];
  for (const f of doc.materiais){
    if (!(await bucket.head(keyOf(key,f.sha256)))) throw new Error('Transferência de materiais em andamento.');
    materiais.push({...f,url:origin+'/editorial/'+key+'/'+f.sha256});
  }
  return {id:key.split('/')[0],versao:key.split('/')[1],demanda:JSON.parse(doc.assinavel),materiais};
}

export async function material(bucket,key,sha) {
  const doc=await manifest(bucket,key), m=doc?.materiais.find(x=>x.sha256===sha);
  if (!m) throw new Error('Material desconhecido.');
  const file=await bucket.get(keyOf(key,sha));
  if (!file) throw new Error('Transferência pendente.');
  return {m,file};
}

export async function bloco(bucket,key,sha) {
  const {m,file}=await material(bucket,key,sha);
  if (m.bytes>12*1024*1024) throw new Error('Use o endereço privado deste arquivo indicado em abrir_demanda.');
  if (m.mime.startsWith('image/') || m.mime.startsWith('audio/')){
    const bytes=new Uint8Array(await file.arrayBuffer());
    let binary='';
    for(let i=0;i<bytes.length;i+=16384) binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
    return {type:m.mime.split('/')[0],mimeType:m.mime,data:btoa(binary)};
  }
  if (m.mime.startsWith('text/') || m.mime==='application/json') return {type:'text',text:await file.text()};
  throw new Error('O arquivo pode ser aberto pelo endereço privado.');
}
