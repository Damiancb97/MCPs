import test from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
import { resolve } from 'node:path';
import { servir } from '../src/puente.mjs';
import { readFile } from 'node:fs/promises';

test('Chromium carga la extensión y rellena solo datos de la oferta',async t=>{
  const ext=resolve('chrome');
  const datos={id:9,campos:{titulo:'EUW | Diamond IV',descripcion:'League of Legends account',servidor:'EUW',
    rango:'Diamond IV',juego:'League of Legends',precio_usd:'49.00',skins:60,rp:0}};
  const puente=await servir(datos);
  t.after(puente.cerrar);
  const ctx=await chromium.launchPersistentContext('',{
    executablePath:process.env.CHROME_BIN,headless:true,channel:'chromium',
    args:['--disable-extensions-except='+ext,'--load-extension='+ext],
  });
  t.after(()=>ctx.close());
  const popup=await ctx.newPage();
  await popup.goto('chrome-extension://fmbbjnpjclmgijjbhdbjgcjaeliiimog/popup.html');
  assert.deepEqual(await popup.evaluate(async()=> (await cargar()).campos),datos.campos);
  const page=await ctx.newPage();
  await page.route('**/*',route=>route.fulfill({contentType:'text/html',body:`<!doctype html><meta charset="utf-8">
    <form onsubmit="window.enviado=true;return false">
    <label>Offer title<input id="a"></label>
    <label>Descripción<textarea id="b"></textarea></label>
    <select aria-label="Region"><option value="">Select</option><option value="EUW">Europe West</option></select>
    <input placeholder="Price per account (USD)" type="number" step=".01">
    <input name="skins" value="65"><input id="rp" type="number">
    <input type="email" placeholder="Offer title"><input type="password" name="description">
    <input type="file"><input name="originalEmail"><input name="login" placeholder="Rank">
    <fieldset><legend>Account information shared with buyer</legend><textarea name="description"></textarea></fieldset>
    <button>Place offer</button></form>`}));
  await page.goto('https://www.eldorado.gg/dashboard/sell');
  const js=await readFile('chrome/rellenar.js','utf8');
  await page.addScriptTag({content:js});
  const resultado=await page.evaluate(d=>rellenar(d),datos.campos);
  assert.deepEqual(resultado.hechos.sort(),['descripcion','precio_usd','rp','servidor','titulo']);
  assert.equal(await page.inputValue('#a'),datos.campos.titulo);
  assert.equal(await page.inputValue('#b'),datos.campos.descripcion);
  assert.equal(await page.inputValue('[name=skins]'),'65');
  assert.equal(await page.inputValue('#rp'),'0');
  assert.equal(await page.inputValue('select'),'EUW');
  assert.equal(await page.evaluate(()=>window.enviado),undefined);
  for (const selector of ['[type=email]','[type=password]','[type=file]','[name=originalEmail]','[name=login]','fieldset textarea']) {
    assert.equal(await page.inputValue(selector),'');
  }
  await page.goto('https://www.eldorado.gg.ejemplo.org/');
  await page.addScriptTag({content:js});
  await assert.rejects(page.evaluate(d=>rellenar(d),datos.campos),/Dominio incorrecto/);
});

test('rellenar no confunde 49.00 USD con 4900 USD ni rellena otro juego en combobox personalizado', async t => {
  const ctx = await chromium.launchPersistentContext('', {
    executablePath: process.env.CHROME_BIN, headless: true, channel: 'chromium',
  });
  t.after(() => ctx.close());
  const js = await readFile('chrome/rellenar.js', 'utf8');
  const datos = {
    juego: 'League of Legends', titulo: 'EUW | Diamond IV', descripcion: 'League of Legends account',
    servidor: 'EUW', rango: 'Diamond IV', precio_usd: '49.00',
  };

  // Caso 1: 4900 USD no debe seleccionarse ni darse por válido para 49.00 USD.
  const page1 = await ctx.newPage();
  await page1.route('**/*', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <label>Offer title<input id="t"></label>
      <select aria-label="Price per account (USD)">
        <option value="">Select</option>
        <option value="4900">4900 USD</option>
      </select>
    </form>` }));
  await page1.goto('https://www.eldorado.gg/dashboard/sell');
  await page1.addScriptTag({ content: js });
  const r1 = await page1.evaluate(d => rellenar(d), datos);
  assert.ok(!r1.hechos.includes('precio_usd'));
  assert.ok(r1.pendientes.includes('precio_usd'));
  assert.equal(await page1.inputValue('select'), '');

  // Caso 1b: 4900 USD ya preseleccionado tampoco debe darse por correcto.
  await page1.selectOption('select', '4900');
  const r1b = await page1.evaluate(d => rellenar(d), datos);
  assert.ok(!r1b.hechos.includes('precio_usd'));
  assert.ok(r1b.pendientes.includes('precio_usd'));

  // Caso 2: Fortnite en combobox personalizado debe abortar sin rellenar título ni precio.
  const page2 = await ctx.newPage();
  await page2.route('**/*', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <div role="combobox" aria-label="Game">Fortnite</div>
      <label>Offer title<input id="t"></label>
      <input placeholder="Price per account (USD)" type="number" step=".01">
    </form>` }));
  await page2.goto('https://www.eldorado.gg/dashboard/sell');
  await page2.addScriptTag({ content: js });
  await assert.rejects(page2.evaluate(d => rellenar(d), datos), /League of Legends/);
  assert.equal(await page2.inputValue('#t'), '');
  assert.equal(await page2.inputValue('input[type=number]'), '');
});

test('rellenar bloquea identificadores internos, campos en euros, formularios incorrectos y checkValidity', async t => {
  const ctx = await chromium.launchPersistentContext('', {
    executablePath: process.env.CHROME_BIN, headless: true, channel: 'chromium',
  });
  t.after(() => ctx.close());
  const js = await readFile('chrome/rellenar.js', 'utf8');
  const datos = {
    juego: 'League of Legends', titulo: 'EUW | Diamond IV', descripcion: 'League of Legends account',
    servidor: 'EUW', rango: 'Diamond IV', skins: 60, precio_usd: '49.00',
  };

  // 1. Identificadores internos (value="49" con texto "89.00 USD" y value="60" con texto "120") no deben seleccionarse.
  const p1 = await ctx.newPage();
  await p1.route('**/*', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <label>Offer title<input id="t"></label>
      <select aria-label="Price per account (USD)"><option value="">Select</option><option value="49">89.00 USD</option></select>
      <select aria-label="Skins"><option value="">Select</option><option value="60">120</option></select>
    </form>` }));
  await p1.goto('https://www.eldorado.gg/dashboard/sell');
  await p1.addScriptTag({ content: js });
  const res1 = await p1.evaluate(d => rellenar(d), datos);
  assert.ok(!res1.hechos.includes('precio_usd') && res1.pendientes.includes('precio_usd'));
  assert.ok(!res1.hechos.includes('skins') && res1.pendientes.includes('skins'));
  assert.equal(await p1.inputValue('select[aria-label="Price per account (USD)"]'), '');
  assert.equal(await p1.inputValue('select[aria-label="Skins"]'), '');

  // 2. Campo de precio en euros con símbolo € no debe recibir USD.
  const p2 = await ctx.newPage();
  await p2.route('**/*', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <label>Offer title<input id="t"></label>
      <label>Region<input id="s"></label>
      <input placeholder="Price per account (€)" type="number" step=".01">
    </form>` }));
  await p2.goto('https://www.eldorado.gg/dashboard/sell');
  await p2.addScriptTag({ content: js });
  const res2 = await p2.evaluate(d => rellenar(d), datos);
  assert.ok(!res2.hechos.includes('precio_usd') && res2.pendientes.includes('precio_usd'));
  assert.equal(await p2.inputValue('input[type=number]'), '');

  // 3a. Fortnite en desplegable deshabilitado debe abortar.
  const p3a = await ctx.newPage();
  await p3a.route('**/*', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <select aria-label="Game" disabled><option value="fn" selected>Fortnite</option></select>
      <label>Offer title<input id="t"></label>
      <input placeholder="Price per account (USD)" type="number" step=".01">
    </form>` }));
  await p3a.goto('https://www.eldorado.gg/dashboard/sell');
  await p3a.addScriptTag({ content: js });
  await assert.rejects(p3a.evaluate(d => rellenar(d), datos), /League of Legends/);
  assert.equal(await p3a.inputValue('#t'), '');

  // 3b. Fortnite en campo readonly debe abortar.
  const p3b = await ctx.newPage();
  await p3b.route('**/*', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <input aria-label="Game" readonly value="Fortnite">
      <label>Offer title<input id="t"></label>
      <input placeholder="Price per account (USD)" type="number" step=".01">
    </form>` }));
  await p3b.goto('https://www.eldorado.gg/dashboard/sell');
  await p3b.addScriptTag({ content: js });
  await assert.rejects(p3b.evaluate(d => rellenar(d), datos), /League of Legends/);
  assert.equal(await p3b.inputValue('#t'), '');

  // 3c. Formulario de soporte (título + descripción, sin campos de oferta) debe rechazarse.
  const p3c = await ctx.newPage();
  await p3c.route('**/*', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <label>Title<input id="t"></label>
      <label>Description<textarea id="d"></textarea></label>
    </form>` }));
  await p3c.goto('https://www.eldorado.gg/contact');
  await p3c.addScriptTag({ content: js });
  await assert.rejects(p3c.evaluate(d => rellenar(d), datos), /formulario de venta/);
  assert.equal(await p3c.inputValue('#t'), '');
  // Incluso en una URL de venta, un formulario con solo título y descripción (sin campos de oferta) se rechaza.
  await p3c.goto('https://www.eldorado.gg/dashboard/sell');
  await p3c.addScriptTag({ content: js });
  await assert.rejects(p3c.evaluate(d => rellenar(d), datos), /formulario de venta/);
  assert.equal(await p3c.inputValue('#t'), '');

  // 4. Campo con min="50" recibe 49.00 -> inválido según checkValidity(), debe quedar en pendientes.
  const p4 = await ctx.newPage();
  await p4.route('**/*', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8">
    <form>
      <label>Offer title<input id="t"></label>
      <input placeholder="Price per account (USD)" type="number" min="50" step=".01">
    </form>` }));
  await p4.goto('https://www.eldorado.gg/dashboard/sell');
  await p4.addScriptTag({ content: js });
  const res4 = await p4.evaluate(d => rellenar(d), datos);
  assert.ok(!res4.hechos.includes('precio_usd') && res4.pendientes.includes('precio_usd'));
  assert.ok(res4.hechos.includes('titulo'));
});
