import { build } from 'esbuild';
import { rm, mkdir, copyFile, readFile, writeFile, readdir } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
const base='dist/local';
await mkdir(base+'/server',{recursive:true});
for (const archivo of ['eldorado-local.mcpb','eldorado-servidor.mcpb','Eldorado-Windows.zip']) {
  await rm('dist/'+archivo,{force:true});
}
await copyFile('manifest.json',base+'/manifest.json');
const {metafile} = await build({entryPoints:['src/server.mjs'],bundle:true,format:'cjs',
  platform:'node',target:'node20',metafile:true,outfile:base+'/server/index.cjs',legalComments:'eof'});
const modulos = new Set(Object.keys(metafile.inputs).map(r=>r.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean));
const licencias=[];
for (const ruta of modulos) {
  const archivos=await readdir(ruta);
  const nombre=archivos.find(n=>/^licen[cs]e(\.|$)/i.test(n));
  const pkg=JSON.parse(await readFile(ruta+'/package.json','utf8'));
  licencias.push(pkg.name+' '+pkg.version+'\n'+(nombre?await readFile(ruta+'/'+nombre,'utf8'):pkg.license));
}
await writeFile(base+'/LICENSES.txt',licencias.join('\n\n'));
execFileSync('zip',['-q','-r','../eldorado-local.mcpb','manifest.json','server','LICENSES.txt'],{cwd:base});
execFileSync('zip',['-q','-r','../windows/dist/eldorado-servidor.mcpb','manifest.json','server'],{cwd:'../extension'});
execFileSync('zip',['-q','-r','dist/Eldorado-Windows.zip','chrome','LEEME.txt']);
execFileSync('zip',['-q','-j','dist/Eldorado-Windows.zip','dist/eldorado-local.mcpb','dist/eldorado-servidor.mcpb']);
