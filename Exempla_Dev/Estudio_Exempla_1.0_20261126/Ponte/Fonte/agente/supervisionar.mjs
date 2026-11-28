import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {reservarProcesso} from './local-agent.mjs';

const here=path.dirname(fileURLToPath(import.meta.url));
export async function supervisionar(directory, executar, options={}) {
  fs.mkdirSync(directory,{recursive:true});
  const liberar=await reservarProcesso(path.join(directory,'supervisor.lock'));
  if(!liberar) return;
  const journal=path.join(directory,'supervisao.ndjson');
  const boot=Math.round((Date.now()/1000-os.uptime())/10)*10;
  const registrar=(evento,extra={})=>fs.appendFileSync(journal,JSON.stringify({
    evento,boot,supervisor:process.pid,quando:new Date().toISOString(),...extra})+'\n');
  let child, timer, cancelarEspera, stop=false, attempts=0;
  const verificar=options.encerrado ? setInterval(()=>{if(options.encerrado()) parar();},1000) : null;
  function parar() {stop=true;clearTimeout(timer);cancelarEspera?.();child?.kill();}
  process.once('SIGINT',parar);process.once('SIGTERM',parar);
  try {
    registrar('SUPERVISOR_INICIADO');
    while(!stop) {
      const started=Date.now();
      let code;
      try {
        child=executar();
        registrar('AGENTE_INICIADO',{pid:child.pid});
        code=await new Promise((resolve,reject)=>{child.once('error',reject);child.once('exit',resolve);});
      } catch(e) {registrar('FALHA_AO_INICIAR',{erro:e.code||e.name});}
      child=null;
      registrar('AGENTE_ENCERRADO',{codigo:code??null});
      if(stop || (options.limite && ++attempts>=options.limite)) break;
      const falhas=Date.now()-started>60000 ? 0 : (options.falhas||0)+1;
      options.falhas=falhas;
      await new Promise(resolve=>{cancelarEspera=resolve;timer=setTimeout(resolve,options.intervalo??Math.min(60000,1000*2**Math.min(falhas,5)));});
    }
  } finally {
    clearInterval(verificar);
    process.removeListener('SIGINT',parar);process.removeListener('SIGTERM',parar);
    registrar('SUPERVISOR_ENCERRADO');await liberar();
  }
}
if(process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  const dir=path.resolve(here,'../.private');
  const root=process.env.ESTUDIO_EXEMPLA_RAIZ;
  const perfil=root && path.join(root, "perfil_estudio.json");
  const data=perfil && fs.existsSync(perfil) && path.resolve(root,JSON.parse(fs.readFileSync(perfil,"utf8")).dados);
  const encerrado=()=>Boolean(data && fs.existsSync(path.join(data,"encerramento_sessao.json")));
  if(!encerrado()) await supervisionar(dir,()=>spawn(process.execPath,[path.join(here,'local-agent.mjs')],{
    cwd:path.dirname(dir),windowsHide:true,stdio:'inherit',env:process.env
  }),{encerrado});
}
