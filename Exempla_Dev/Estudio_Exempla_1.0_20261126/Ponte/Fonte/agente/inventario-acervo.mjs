// Leitura limitada às duas árvores do acervo; não executa produção nem decide portões.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const moduleDir=path.dirname(fileURLToPath(import.meta.url));
const exemplaRoot=process.env.ESTUDIO_EXEMPLA_RAIZ ? path.resolve(process.env.ESTUDIO_EXEMPLA_RAIZ) : path.resolve(moduleDir,'..','..','..','..');
const ROOTS={producao:'01_Episódios em Produção',publicados:'02_Episódios Publicados'};
const episodePattern=/^(EP\d{1,4})(?=[_\- ]|$)/i;
const maxFiles=100000,maxBytes=4*1024*1024;
const normalize=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
const safeRel=(base,full)=>path.relative(base,full).split(path.sep).join('/');
function within(base,full){
  const relative=path.relative(base,full);
  return relative!=='' && relative!=='..' && !relative.startsWith('..'+path.sep) && !path.isAbsolute(relative);
}
function metadata(root,full){
  const fd=fs.openSync(full,'r');
  try{
    const info=fs.fstatSync(fd);
    return {caminho:safeRel(root,full),tamanho:info.size,modificado:info.mtime.toISOString()};
  }finally{fs.closeSync(fd);}
}
function scanEpisode(folder,scope) {
  const root=fs.realpathSync(folder), files=[], skipped=[], visited=new Set([normalize(root)]);
  const visit=dir=>{
    let entries;
    try{entries=fs.readdirSync(dir,{withFileTypes:true});}
    catch(e){skipped.push({caminho:safeRel(root,dir)||'.',motivo:'NAO_ACESSIVEL',codigo:e.code||'ERRO'});return}
    entries.sort((a,b)=>a.name.localeCompare(b.name,'pt-BR'));
    for(const entry of entries){
      const full=path.join(dir,entry.name),rel=safeRel(root,full);
      if(entry.isSymbolicLink()){
        skipped.push({caminho:rel,motivo:'LINK_NAO_PERCORRIDO'});continue;
      }
      if(entry.isDirectory()){
        try{
          const real=fs.realpathSync(full);
          if(!within(root,real)||visited.has(normalize(real))){skipped.push({caminho:rel,motivo:'DIRETORIO_REDIRECIONADO'});continue;}
          visited.add(normalize(real));visit(real);
        }catch(e){skipped.push({caminho:rel,motivo:'NAO_ACESSIVEL',codigo:e.code||'ERRO'});}
      }else if(entry.isFile()){
        if(files.length>=maxFiles){skipped.push({caminho:rel,motivo:'LIMITE_DE_ARQUIVOS'});return;}
        try{files.push(metadata(root,full));}
        catch(e){skipped.push({caminho:rel,motivo:'NAO_ACESSIVEL',codigo:e.code||'ERRO'});}
      }else skipped.push({caminho:rel,motivo:'TIPO_NAO_PERCORRIDO'});
    }
  };
  visit(root);
  const groups={mestres:[],imagens:[],pranchas:[],audios:[],legendas:[],mapas:[],documentos:[],videos:[],pacotes:[]};
  for(const f of files){
    const p=normalize(f.caminho),name=normalize(path.basename(f.caminho)),ext=path.extname(name),top=p.split('/')[0];
    if(/^02[_ -]?imagens/.test(top)&&/\.(png|jpe?g|webp)$/.test(ext)){
      groups.imagens.push(f.caminho);
      if(/master/.test(name)||/master/.test(p.split('/').slice(0,-1).join('/')))groups.mestres.push(f.caminho);
      if(/contact.?sheet|prancha/.test(name))groups.pranchas.push(f.caminho);
    }
    if(/^03[_ -]?audio/.test(top)&&/\.(wav|mp3|m4a|flac|ogg)$/.test(ext))groups.audios.push(f.caminho);
    if(/^04[_ -]?legendas/.test(top)&&/\.(srt|vtt|ass)$/.test(ext))groups.legendas.push(f.caminho);
    if(/^05[_ -]?edicao/.test(top)&&/(mapa|guia|montagem)/.test(name)&&/\.(csv|md|txt)$/.test(ext))groups.mapas.push(f.caminho);
    if(/^01[_ -]?dossie/.test(top)&&/\.(txt|md|pdf|docx)$/.test(ext))groups.documentos.push(f.caminho);
    if(!/^99[_ -]?work/.test(top)&&/\.(mp4|mov|mkv|webm|avi)$/.test(ext))groups.videos.push(f.caminho);
    if(/^07[_ -]?final/.test(top)&&/\.(zip|7z)$/.test(ext))groups.pacotes.push(f.caminho);
  }
  const evidence=[];
  const candidates=files.filter(f=>{
    const p=normalize(f.caminho),n=normalize(path.basename(p)),top=p.split('/')[0];
    return /\.md$|\.txt$/.test(n)&&
      ((/^07[_ -]?final/.test(top)&&/auditoria|manifesto|readme/.test(n))||
       (/^05[_ -]?edicao/.test(top)&&/guia|readme/.test(n)));
  }).slice(0,6);
  for(const f of candidates){
    try{
      if(f.tamanho>250000)continue;
      const full=fs.realpathSync(path.join(root,...f.caminho.split('/')));
      if(!within(root,full))continue;
      const buf=fs.readFileSync(full);
      if(buf.includes(0))continue;
      const lines=buf.toString('utf8').replace(/^\uFEFF/,'').split(/\r?\n/);
      for(const line of lines){
        if(/^\s*#{1,6}\s/.test(line)||/^\s*\|\s*`?[a-f0-9]{64}/i.test(line))continue;
        if(/port[aã]o|gate|aprov|pend[eê]nc|edi[cç][aã]o|montagem|mp4/i.test(line)&&line.trim().length>5){
          evidence.push({arquivo:f.caminho,trecho:line.trim().slice(0,260)});
          if(evidence.filter(x=>x.arquivo===f.caminho).length>=3)break;
        }
      }
    }catch{skipped.push({caminho:f.caminho,motivo:'DOCUMENTO_NAO_LIDO'});}
  }
  const missing=[];
  if(scope==='producao'){
    if(!groups.audios.length)missing.push('Áudio não localizado na pasta de áudio.');
    if(!groups.legendas.length)missing.push('Legenda não localizada na pasta de legendas.');
    if(!groups.mestres.length)missing.push('Masters não localizados na pasta de imagens.');
    if(!groups.mapas.length)missing.push('Mapa ou guia separado não localizado na pasta de edição; confira o dossiê.');
    if(!groups.videos.length)missing.push('Vídeo não localizado nas pastas examinadas do episódio.');
  }
  const fase=scope==='publicados'?'PASTA_DE_PUBLICADOS':
    groups.videos.length?'VIDEO_LOCALIZADO_REVISAR':
    (groups.audios.length&&groups.legendas.length&&groups.mestres.length)?'MATERIAIS_DE_MONTAGEM_LOCALIZADOS':'MATERIAIS_A_CONFERIR';
  const actions=['Conferir os registros e decisões humanas antes de considerar qualquer etapa aprovada.'];
  if(scope==='producao'&&!groups.videos.length)actions.push('Verificar a montagem e edição final do vídeo.');
  if(missing.length)actions.push('Localizar ou conferir os materiais não encontrados.');
  const counts=Object.fromEntries(Object.entries(groups).map(([k,v])=>[k,v.length]));
  return {id:(episodePattern.exec(path.basename(folder))||[])[1]?.toUpperCase()||null,
    pasta:path.basename(folder),escopo:scope,fase_observada:fase,
    contagem_arquivos:files.length,contagens:counts,nao_localizados:missing,
    operacoes_a_conferir:actions,evidencias_documentais:evidence.slice(0,12),
    verificacao_incompleta:skipped.length>0,nao_verificados:skipped,
    arquivos:files};
}
function inventoryFromRoots(roots) {
  const sections=[],overall=[];
  for(const scope of ['producao','publicados']){
    const folder=roots[scope],section={escopo:scope,pasta:path.basename(folder),episodios:[],outras_pastas:[],arquivos_avulsos:[],avisos:[]};
    sections.push(section);
    let root,entries;
    try{root=fs.realpathSync(folder);entries=fs.readdirSync(root,{withFileTypes:true});}
    catch(e){section.avisos.push({motivo:'PASTA_NAO_ACESSIVEL',codigo:e.code||'ERRO'});continue;}
    entries.sort((a,b)=>a.name.localeCompare(b.name,'pt-BR'));
    for(const ent of entries){
      if(ent.isSymbolicLink()){section.avisos.push({pasta:ent.name,motivo:'LINK_NAO_PERCORRIDO'});continue;}
      if(!ent.isDirectory()){
        if(ent.isFile()){
          try{section.arquivos_avulsos.push(metadata(root,path.join(root,ent.name)));}
          catch(e){section.avisos.push({caminho:ent.name,motivo:'NAO_ACESSIVEL',codigo:e.code||'ERRO'});}
        }
        continue;
      }
      if(!episodePattern.test(ent.name)){section.outras_pastas.push(ent.name);continue;}
      const full=path.join(root,ent.name);
      try{
        const real=fs.realpathSync(full);
        if(!within(root,real)){section.avisos.push({pasta:ent.name,motivo:'DIRETORIO_REDIRECIONADO'});continue;}
        const ep=scanEpisode(real,scope);section.episodios.push(ep);overall.push(ep);
      }catch(e){section.avisos.push({pasta:ent.name,motivo:'NAO_ACESSIVEL',codigo:e.code||'ERRO'});}
    }
  }
  const result={schema:'EXEMPLA_INVENTARIO_V1',gerado_em:new Date().toISOString(),
    resumo:{episodios:overall.length,arquivos:overall.reduce((n,x)=>n+x.contagem_arquivos,0),
      incompletos:overall.filter(x=>x.verificacao_incompleta).length},
    limites:['Presença de arquivo não comprova aprovação, qualidade ou publicação.',
      'Arquivos dentro de pacotes compactados e links não foram abertos.',
      'Trechos documentais são registros existentes e devem ser conferidos no contexto.'],
    secoes:sections};
  if(Buffer.byteLength(JSON.stringify(result),'utf8')>maxBytes)throw new Error('Inventário excede o limite seguro; nenhuma parte foi enviada.');
  return result;
}
function inventory() {
  return inventoryFromRoots(Object.fromEntries(Object.entries(ROOTS).map(([k,v])=>[k,path.join(exemplaRoot,v)])));
}
export {inventory,inventoryFromRoots,scanEpisode,ROOTS};
