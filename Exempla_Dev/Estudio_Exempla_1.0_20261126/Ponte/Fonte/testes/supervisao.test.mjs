import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import test from 'node:test';
import {supervisionar} from '../agente/supervisionar.mjs';

test('queda real do processo filho permite uma nova posse e identifica os dois PIDs', async()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'exempla-supervisao-'));
  try {
    await supervisionar(dir,()=>spawn(process.execPath,['-e','process.exit(7)'],{windowsHide:true}),
                        {limite:2,intervalo:10});
    const eventos=fs.readFileSync(path.join(dir,'supervisao.ndjson'),'utf8').trim().split('\n').map(JSON.parse);
    const pids=eventos.filter(e=>e.evento==='AGENTE_INICIADO').map(e=>e.pid);
    assert.equal(new Set(pids).size,2);
    assert.deepEqual(eventos.filter(e=>e.evento==='AGENTE_ENCERRADO').map(e=>e.codigo),[7,7]);
    assert.equal(eventos.at(-1).evento,'SUPERVISOR_ENCERRADO');
    assert.ok(eventos.every(e=>e.boot>0));
  } finally {fs.rmSync(dir,{recursive:true,force:true});}
});
