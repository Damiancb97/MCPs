// Función autocontenida para chrome.scripting.executeScript en el mundo aislado de la pestaña.
async function rellenar(datos) {
  if (!['https://www.eldorado.gg','https://eldorado.gg'].includes(location.origin)) {
    throw new Error('Dominio incorrecto.');
  }
  const ruta = location.pathname || '';
  if (!/(sell|offer|listing)/i.test(ruta) || /(contact|support|ticket|dispute|help|login|settings|withdraw)/i.test(ruta)) {
    throw new Error('Abre el formulario de venta de una cuenta de League of Legends.');
  }
  const normal = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase()
    .replace(/\((optional|opcional)\)/g,'').replace(/[^a-z0-9]/g,'');
  const nombres = {
    juego:['select your game','game','juego','selecciona tu juego'],
    servidor:['server','servidor','region','game server','server region'],
    rango:['rank','rango','ranking','current rank','rango actual','solo duo rank'],
    cola:['queue','cola','ranked queue'], nivel:['level','account level','nivel','nivel de cuenta'],
    skins:['skins','skin count','number of skins','numero de skins','cantidad de aspectos'],
    campeones:['champions','champion count','number of champions','campeones','numero de campeones'],
    esencia_azul:['blue essence','esencia azul','BE'], rp:['RP','riot points'],
    lp:['LP','league points'], winrate_pct:['win rate','tasa de victorias'],
    titulo:['offer title','title','titulo de la oferta','titulo','offer name'],
    descripcion:['description','offer description','descripcion','descripcion de la oferta'],
    tiempo_entrega:['delivery time','tiempo de entrega','guaranteed delivery time'],
    precio_usd:['price per account','price per account usd','price usd','precio por cuenta','precio por cuenta usd','precio usd','unit price usd'],
  };
  const claves = new Map(Object.entries(nombres).flatMap(([k,arr]) => arr.map(n=>[normal(n),k])));
  const visibles = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  const prohibido = /mail|login|password|credential|secret|usuario|correo|contrasen|clave|recovery|sharedwithbuyer|additionalinfo|deliverydetails|accountinformation|2fa|token|otp/;
  const otraMoneda = /[€£¥₹₽₩]|(?:\b(?:eur|euro|euros|gbp|cad|aud|pln|brl|mxn|chf|jpy)\b)/i;
  const esNumerico = new Set(['precio_usd','nivel','skins','campeones','esencia_azul','rp','lp','winrate_pct']);
  const parsearNumero = (texto, monetario) => {
    let s = String(texto ?? '').trim();
    if (monetario) s = s.replace(/^\$\s*|\s*(?:usd|\$)$/gi, '').trim();
    if (!/^\d+(?:\.\d+)?$/.test(s)) return null;
    const n = Number(s);
    return Number.isFinite(n) ? n : null;
  };
  const equivalentes = {
    EUW:['europe west','europe west euw','euw europe west','europa oeste'],
    EUNE:['europe nordic and east','europe nordic and east eune'],
    Instant:['instant delivery','instantanea','entrega instantanea'],
    'Solo/Duo':['solo duo','ranked solo duo'],
  };
  const placeholdersJuego = new Set(['', 'select', 'selectgame', 'selectyourgame', 'choosegame', 'seleccionatujuego', 'seleccionar', 'juego', 'game']);
  const coincideCampo = (k, valor, texto) => {
    if (esNumerico.has(k)) {
      const a = parsearNumero(texto, k === 'precio_usd');
      const b = parsearNumero(valor, k === 'precio_usd');
      return a !== null && b !== null && a === b;
    }
    return [valor,...(equivalentes[valor] || [])].some(v=>normal(v) === normal(texto));
  };
  const marcasDe = el => {
    const referencias = (el.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => document.getElementById(id)?.textContent);
    const crudas = [
      ...Array.from(el.labels || [], l => {
        const copia = l.cloneNode(true);
        copia.querySelectorAll('input,textarea,select,[contenteditable]').forEach(n=>n.remove());
        return copia.textContent;
      }),
      ...referencias, el.getAttribute('aria-label'), el.getAttribute('placeholder'),
      el.name, el.id, el.getAttribute('formcontrolname'), el.getAttribute('data-testid'),
    ].filter(Boolean);
    return { crudas, norm: crudas.map(normal).filter(Boolean) };
  };
  const buscar = ({ incluirBloqueados = false } = {}) => {
    const grupos = new Map();
    for (const el of document.querySelectorAll('input,textarea,select,[role="combobox"],[contenteditable="true"]')) {
      const bloqueado = el.disabled || el.readOnly || el.getAttribute('aria-disabled') === 'true';
      if (!visibles(el) || (!incluirBloqueados && bloqueado)
          || (el.tagName === 'INPUT' && !['text','number','search'].includes(el.type))
          || (el.matches('button:not([type="button"])') && el.getAttribute('role') !== 'combobox')) continue;
      const { crudas, norm: marcas } = marcasDe(el);
      const zona = el.closest('fieldset,section,[role="group"]');
      const cabecera = zona?.querySelector(':scope > legend,:scope > h2,:scope > h3')?.textContent;
      const contextoCrudo = [...crudas, cabecera, zona?.getAttribute('aria-label')].filter(Boolean);
      if ([...marcas,normal(el.autocomplete),normal(cabecera),normal(zona?.getAttribute('aria-label'))]
          .some(v => prohibido.test(v))) continue;
      const opciones = new Set(marcas.map(m=>claves.get(m)).filter(Boolean));
      if (opciones.size !== 1) continue;
      const [k] = opciones;
      if (k === 'rango' && marcas.includes('soloduorank') && datos.cola !== 'Solo/Duo') continue;
      if (k === 'precio_usd' && (marcas.some(v=>/eur|gbp/.test(v)) || contextoCrudo.some(v=>otraMoneda.test(v)))) continue;
      const lista = grupos.get(k) || [];
      lista.push(el);
      grupos.set(k,lista);
    }
    return grupos;
  };
  const valorVisibleJuego = el => {
    if (el.tagName === 'SELECT') return (el.selectedOptions?.[0]?.textContent || el.value || '').trim();
    const esCombo = el.getAttribute('role') === 'combobox' && el.tagName !== 'SELECT';
    return ((el.isContentEditable || esCombo ? (el.value?.trim() ? el.value : el.textContent) : el.value) || '').trim();
  };
  // Comprueba cualquier selector/campo de juego visible (aunque esté deshabilitado o solo lectura).
  if (datos.juego) {
    const juegos = buscar({ incluirBloqueados: true }).get('juego') || [];
    for (const el of juegos) {
      const visible = valorVisibleJuego(el);
      const visibleNorm = normal(visible);
      if (visibleNorm && !placeholdersJuego.has(visibleNorm)
          && !coincideCampo('juego', String(datos.juego), visible)
          && !coincideCampo('juego', String(datos.juego), el.value || '')) {
        throw new Error('Selecciona League of Legends antes de continuar.');
      }
    }
  }
  const inicio = buscar();
  const camposOferta = ['juego','precio_usd','servidor','rango','cola','nivel','skins','campeones','esencia_azul','rp','lp','tiempo_entrega'];
  const tieneCampoOferta = camposOferta.some(c => inicio.has(c));
  if (!tieneCampoOferta) {
    throw new Error('Abre el formulario de venta de una cuenta de League of Legends.');
  }
  const esValido = el => (typeof el.checkValidity === 'function' ? el.checkValidity() : true)
    && el.getAttribute('aria-invalid') !== 'true';
  const verificarElemento = (k, valor, el) => {
    if (!el.isConnected || !esValido(el)) return false;
    if (el.tagName === 'SELECT') {
      const textoSel = el.selectedOptions?.[0]?.textContent;
      if (esNumerico.has(k)) return coincideCampo(k, valor, textoSel);
      return coincideCampo(k, valor, textoSel) || coincideCampo(k, valor, el.value);
    }
    const resultado = el.isContentEditable ? el.textContent : el.value;
    if (esNumerico.has(k)) return resultado !== '' && coincideCampo(k, valor, resultado);
    return resultado === valor;
  };
  const tocados = [];
  const pendientes = [];
  for (const k of Object.keys(nombres)) {
    if (datos[k] == null) continue;
    const valor = String(datos[k]);
    const opciones = buscar().get(k) || [];
    if (opciones.length !== 1) { pendientes.push(k); continue; }
    const [el] = opciones;
    const esComboCustom = el.getAttribute('role') === 'combobox' && el.tagName !== 'SELECT';
    const actual = el.isContentEditable || esComboCustom ? (el.value?.trim() ? el.value : el.textContent) : el.value;
    if (esComboCustom) {
      // Un desplegable personalizado puede requerir acciones propias de la web.
      pendientes.push(k); continue;
    }
    if (actual?.trim()) {
      const yaCoincide = verificarElemento(k, valor, el);
      if (!yaCoincide) pendientes.push(k);
      continue;
    }
    if (el.maxLength >= 0 && valor.length > el.maxLength) { pendientes.push(k); continue; }
    if (el.tagName === 'SELECT') {
      const match = [...el.options].filter(o => !o.disabled && (
        esNumerico.has(k)
          ? coincideCampo(k, valor, o.textContent)
          : (coincideCampo(k, valor, o.textContent) || coincideCampo(k, valor, o.value))
      ));
      if (match.length !== 1) { pendientes.push(k); continue; }
      el.value = match[0].value;
    } else if (el.isContentEditable && k === 'descripcion') {
      el.textContent = valor;
    } else if (['INPUT','TEXTAREA'].includes(el.tagName)) {
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto,'value').set.call(el,valor);
    } else { pendientes.push(k); continue; }
    el.dispatchEvent(new Event('input',{bubbles:true}));
    el.dispatchEvent(new Event('change',{bubbles:true}));
    await new Promise(resolve=>setTimeout(resolve,30));
    if (verificarElemento(k, valor, el)) tocados.push({k, valor, el});
    else pendientes.push(k);
  }
  await new Promise(resolve=>setTimeout(resolve,30));
  const hechos = [];
  for (const {k, valor, el} of tocados) {
    if (verificarElemento(k, valor, el)) hechos.push(k);
    else pendientes.push(k);
  }
  return {hechos,pendientes};
}
