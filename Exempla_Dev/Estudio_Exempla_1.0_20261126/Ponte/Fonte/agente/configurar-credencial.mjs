import {spawnSync} from 'node:child_process';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const here=path.dirname(fileURLToPath(import.meta.url));
const input=await new Promise((resolve,reject)=>{
  let value='';
  const terminal=process.stdin.isTTY;
  const finish=err=>{
    process.stdin.removeListener('data',onData);
    if(terminal)process.stdin.setRawMode(false);
    process.stdin.pause();
    err?reject(err):resolve(value);
  };
  const onData=chunk=>{
    value+=chunk;
    if(value.length>30000)finish(new Error('Dados excessivos.'));
    else if(value.includes('\n')||value.includes('\r'))finish();
  };
  if(terminal){process.stdin.setRawMode(true);process.stderr.write('Aguardando credencial protegida.\n');}
  process.stdin.setEncoding('utf8');
  process.stdin.on('data',onData);process.stdin.once('end',()=>finish());process.stdin.resume();
});
const value=JSON.parse(input);
if(!value.site||!value.agent||!value.dispatch)throw new Error('Credencial incompleta.');
const result=spawnSync('powershell.exe',['-NoProfile','-NonInteractive','-File',path.join(here,'proteger-credencial.ps1')],
  {input:JSON.stringify(value)+'\n',encoding:'utf8',windowsHide:true,timeout:15000,maxBuffer:10000});
if(result.status!==0||result.error)throw new Error('Não foi possível proteger a credencial no Windows.');
console.log('Credencial protegida para o usuário do Windows.');
