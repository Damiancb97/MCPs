import test from 'node:test';
import { strict as assert } from 'node:assert';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join,resolve } from 'node:path';
import { execFileSync } from 'node:child_process';
import { leer } from '../src/inventario.mjs';
import { ficha } from '../src/puente.mjs';

test('La salida del lector alimenta el MCP y el exportador devuelve la ficha aceptada por Windows', async t=>{
  const dir=await mkdtemp(join(tmpdir(),'eldorado-prueba-'));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  const perfil={
    'current-summoner':{summonerId:345,puuid:'dato-privado',summonerLevel:187},
    'region-locale':{region:'EUW'}, wallet:{RP:0,lol_blue_essence:60000},
    'current-ranked-stats':{queues:[{queueType:'RANKED_SOLO_5x5',tier:'DIAMOND',division:'IV',leaguePoints:42}]},
    'skins-minimal':Array.from({length:60},(_,i)=>({id:1001+i,ownership:{owned:true}})),
  };
  const lectura=await leer(async ruta=>perfil[ruta.split('/').at(-1)]);
  const python=resolve('../.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
  const ejecutar=(args,datos)=>JSON.parse(execFileSync(python,args,{encoding:'utf8',
    env:{...process.env,ELDORADO_MCP_DATOS:dir},input:JSON.stringify(datos)}));
  const guardado=ejecutar(['-c',`import sys,json
from eldorado_mcp.server import crear_borrador_lol,InventarioLoL
print(json.dumps(crear_borrador_lol(InventarioLoL.model_validate_json(sys.stdin.read()),46,"EUR",0.92)))`],
    lectura.inventario);
  const borrador=ficha.parse(ejecutar(['-m','eldorado_mcp.exportar'],{borrador_id:guardado.id}));
  assert.equal(borrador.campos.precio_usd,'50.00');
  assert.match(borrador.campos.titulo,/60 skins/);
  assert.equal(borrador.campos.rp,0);
  assert.equal(borrador.campos.campeones,undefined);
  assert.ok(!JSON.stringify(borrador).includes('dato-privado'));
});
