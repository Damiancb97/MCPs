import test from 'node:test';
import assert from 'node:assert/strict';
import { leer } from '../src/inventario.mjs';
import { ficha, servir, urlFormulario } from '../src/puente.mjs';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const item = (id,owned=true,extra={}) => ({id,ownership:{owned,...extra}});
const simulado = {
  'current-summoner': {summonerId:345, puuid:'privado', gameName:'privado',summonerLevel:187},
  'region-locale': {region:'EUW1'},
  'current-ranked-stats':{queueMap:{
    RANKED_SOLO_5x5:{tier:'DIAMOND',division:'IV',wins:54,losses:46,leaguePoints:42},
    RANKED_FLEX_SR:{tier:'MASTER',division:'I',leaguePoints:89},
  }},
  wallet:{lol_blue_essence:60000,RP:0},
  'champions-minimal':[item(1),item(1),item(2,false),item(3,true,{rental:{rented:true}})],
  'skins-minimal':[item(1000),item(1001),item(1002,false),item(1003),{...item(1004),isChroma:true}],
};
const fake = async ruta => simulado[ruta.split('/').at(-1)];
test('Solo/Duo solo devuelve agregados propios, sin IDs ni nombres', async()=>{
  const r=await leer(fake);
  assert.deepEqual(r,{inventario:{servidor:'EUW',nivel:187,cola:'Solo/Duo',rango:'Diamond IV',
    lp:42,winrate_pct:54,esencia_azul:60000,rp:0,campeones:1,skins:2},sin_verificar:[]});
});
test('Flex, datos desconocidos y errores parciales',async()=>{
  const r=await leer(ruta=>ruta.endsWith('/wallet')?Promise.reject(new Error('privado')):fake(ruta),'Flex');
  assert.equal(r.inventario.rango,'Master');
  assert.equal(r.inventario.lp,89);
  assert.deepEqual(r.sin_verificar,['esencia_azul','rp']);
  assert.ok(!JSON.stringify(r).includes('privado'));
});
test('si cambia el perfil, se cancela la lectura',async()=>{
  let id=0;
  await assert.rejects(leer(ruta=>ruta.endsWith('current-summoner')?{summonerId:++id}:fake(ruta)),/Cambió/);
});
test('El puente deniega otras páginas, campos sensibles y rutas externas',async t=>{
  const datos={id:1,campos:{titulo:'Cuenta de ejemplo',descripcion:'League of Legends',servidor:'EUW',
    rango:'Diamond IV',juego:'League of Legends',precio_usd:'49.00'}};
  assert.throws(()=>ficha.parse({...datos,campos:{...datos.campos,login:'privado'}}));
  for (const url of ['http://eldorado.gg/sell','https://eldorado.gg.ejemplo.com/sell','https://eldorado.gg/login']) {
    assert.throws(()=>urlFormulario(url));
  }
  assert.equal(urlFormulario('https://www.eldorado.gg/dashboard/sell?datos=privado#paso'),'https://www.eldorado.gg/dashboard/sell');
  const servidor=await servir(datos,0);
  t.after(servidor.cerrar);
  const url='http://127.0.0.1:'+servidor.puerto+'/borrador';
  assert.equal((await fetch(url)).status,403);
  const enviar=origin=>fetch(url,{method:'POST',headers:{origin,'X-Eldorado':'1'}});
  assert.equal((await enviar('https://www.eldorado.gg')).status,403);
  const resp=await enviar('chrome-extension://fmbbjnpjclmgijjbhdbjgcjaeliiimog');
  assert.deepEqual((await resp.json()).campos,datos.campos);
});
test('MCP de Windows empaquetado publica dos herramientas',async t=>{
  const client=new Client({name:'prueba',version:'1'});
  t.after(()=>client.close());
  await client.connect(new StdioClientTransport({command:process.execPath,args:['dist/local/server/index.cjs']}));
  const tools=await client.listTools();
  assert.deepEqual(tools.tools.map(a=>a.name).sort(),['abrir_borrador_eldorado','leer_inventario_lol']);
});

test('Unranked reconoce NONE/UNRANKED pero deja sin verificar null, vacío o ausente', async () => {
  for (const tier of ['NONE', 'UNRANKED']) {
    const r = await leer(async ruta => ({
      'current-summoner': {summonerId:10, puuid:'p', summonerLevel:30},
      'region-locale': {region:'EUW1'},
      'current-ranked-stats': {queueMap:{RANKED_SOLO_5x5:{tier, division:'NA', wins:0, losses:0}}},
      wallet: {IP:12345, RP:0},
      'champions-minimal': [item(1)],
      'skins-minimal': [item(1001)],
    })[ruta.split('/').at(-1)]);
    assert.equal(r.inventario.rango, 'Unranked');
    assert.equal(r.inventario.esencia_azul, 12345);
  }
  for (const colaStats of [{tier:null}, {tier:''}, {}]) {
    const r = await leer(async ruta => ({
      'current-summoner': {summonerId:10, puuid:'p', summonerLevel:30},
      'region-locale': {region:'EUW1'},
      'current-ranked-stats': {queueMap:{RANKED_SOLO_5x5:colaStats}},
      wallet: {lol_blue_essence:100, RP:0},
      'champions-minimal': [item(1)],
      'skins-minimal': [item(1001)],
    })[ruta.split('/').at(-1)]);
    assert.equal(r.inventario.rango, undefined);
    assert.ok(r.sin_verificar.includes('rango'));
  }
});
test('cerrar devuelve promesa y permite reabrir inmediatamente el mismo puerto', async () => {
  const datos = {id:1,campos:{titulo:'Cuenta de ejemplo',descripcion:'League of Legends',servidor:'EUW',
    rango:'Diamond IV',juego:'League of Legends',precio_usd:'49.00'}};
  const s1 = await servir(datos, 0);
  const puerto = s1.puerto;
  await s1.cerrar();
  const s2 = await servir(datos, puerto);
  await s2.cerrar();
});

test('rellenar.js rechaza 4900 USD para 49.00 y aborta con Fortnite en combobox', async () => {
  const { readFileSync } = await import('node:fs');
  const vm = await import('node:vm');
  const codigo = readFileSync(new URL('../chrome/rellenar.js', import.meta.url), 'utf8');
  const crearElemento = (tag, attrs = {}, extra = {}) => {
    const el = {
      tagName: tag.toUpperCase(), type: attrs.type || '', name: attrs.name || '', id: attrs.id || '',
      value: attrs.value ?? '', textContent: extra.textContent ?? '', disabled: false, readOnly: false,
      isContentEditable: false, isConnected: true, maxLength: -1, labels: [], options: extra.options || [],
      get selectedOptions() { return this.options.filter(o => o.value === this.value); },
      getAttribute: k => attrs[k] ?? null,
      getClientRects: () => [{ width: 10, height: 10 }],
      closest: () => null, matches: () => false, dispatchEvent: () => true,
    };
    return el;
  };
  const ejecutar = async (elementos, datos) => {
    const sandbox = {
      location: { origin: 'https://www.eldorado.gg', pathname: '/dashboard/sell' },
      document: { querySelectorAll: () => elementos, getElementById: () => null },
      getComputedStyle: () => ({ visibility: 'visible' }),
      HTMLInputElement: { prototype: Object.defineProperty({}, 'value', { set(v) { this.value = v; } }) },
      HTMLTextAreaElement: { prototype: Object.defineProperty({}, 'value', { set(v) { this.value = v; } }) },
      Event: class { constructor(t) { this.type = t; } },
      setTimeout,
    };
    vm.runInNewContext(codigo, sandbox);
    return sandbox.rellenar(datos);
  };
  const datos = { juego: 'League of Legends', titulo: 'EUW | Diamond IV', precio_usd: '49.00' };

  // 4900 USD no coincide con 49.00 USD (ni vacío ni preseleccionado).
  const titulo1 = crearElemento('input', { type: 'text', 'aria-label': 'Offer title' });
  const select4900 = crearElemento('select', { 'aria-label': 'Price per account (USD)', value: '' }, {
    options: [{ value: '', textContent: 'Select', disabled: false }, { value: '4900', textContent: '4900 USD', disabled: false }],
  });
  const r1 = await ejecutar([titulo1, select4900], datos);
  assert.ok(!r1.hechos.includes('precio_usd') && r1.pendientes.includes('precio_usd'));
  assert.equal(select4900.value, '');

  select4900.value = '4900';
  const r1b = await ejecutar([titulo1, select4900], datos);
  assert.ok(!r1b.hechos.includes('precio_usd') && r1b.pendientes.includes('precio_usd'));

  // Combobox personalizado con Fortnite aborta antes de tocar el título.
  const comboFortnite = crearElemento('div', { role: 'combobox', 'aria-label': 'Game' }, { textContent: 'Fortnite' });
  const titulo2 = crearElemento('input', { type: 'text', 'aria-label': 'Offer title' });
  await assert.rejects(ejecutar([comboFortnite, titulo2], datos), /League of Legends/);
  assert.equal(titulo2.value, '');
});
