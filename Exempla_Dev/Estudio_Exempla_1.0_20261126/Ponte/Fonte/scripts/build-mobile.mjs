import {cp,mkdir,readFile,writeFile} from 'node:fs/promises';
import path from 'node:path';
const root=process.cwd();
const manifest=JSON.parse(await readFile(path.join(root,'.openai','hosting.json'),'utf8'));
if (!manifest.project_id || manifest.d1!=='DB' || manifest.r2!=='BUCKET' ||
    !Array.isArray(manifest.capabilities) || !manifest.capabilities.includes('mcp'))
  throw new Error('Identidade ou recursos da ponte não configurados.');
const source=await readFile(path.join(root,'worker','mobile-bridge.mjs'),'utf8');
await mkdir(path.join(root,'dist','server'),{recursive:true});
await mkdir(path.join(root,'dist','.openai'),{recursive:true});
await writeFile(path.join(root,'dist','server','index.js'),source);
await cp(path.join(root,'worker','operation-page.mjs'),path.join(root,'dist','server','operation-page.mjs'));
await cp(path.join(root,'worker','materiais-demanda.mjs'),path.join(root,'dist','server','materiais-demanda.mjs'));
await writeFile(path.join(root,'dist','.openai','hosting.json'),JSON.stringify(manifest,null,2)+'\n');
await cp(path.join(root,'drizzle'),path.join(root,'dist','.openai','drizzle'),{recursive:true});
console.log('Ponte privada preparada; nenhuma produção iniciada.');
