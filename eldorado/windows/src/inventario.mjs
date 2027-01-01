// Adaptador de solo lectura. Ninguna respuesta completa del cliente sale de este módulo.
const entero = n => Number.isSafeInteger(n) && n >= 0 ? n : undefined;
const regiones = new Map(Object.entries({
  EUW1:'EUW', EUN1:'EUNE', NA1:'NA', LA1:'LAN', LA2:'LAS', BR1:'BR',
  TR1:'TR', JP1:'JP', OC1:'OCE', ME1:'ME', VN2:'VN', TW2:'TW', SG2:'SEA',
}));
const regionesValidas = new Set([...regiones.values(), 'KR', 'RU', 'PBE', 'SEA', 'SG', 'PH', 'TH']);
const colas = { 'Solo/Duo': 'RANKED_SOLO_5x5', Flex: 'RANKED_FLEX_SR' };

function contar(lista, skins) {
  if (!Array.isArray(lista) || !lista.length) return undefined;
  const ids = new Set();
  for (const item of lista) {
    if (!item || !Number.isSafeInteger(item.id)) return undefined;
    if (item.id <= 0) continue;
    if (skins && (item.isBase || item.isBaseSkin || item.id % 1000 === 0 || item.isChroma)) continue;
    const o = item.ownership;
    if (typeof o?.owned !== 'boolean') return undefined;
    if (o.owned && !o.rental?.rented && !o.rented && !o.trial) ids.add(item.id);
  }
  // Una colección sin cargar tampoco debe generar un anuncio de "0 skins".
  return ids.size || undefined;
}

function clasificacion(datos, cola) {
  const tipo = colas[cola];
  const q = datos?.queueMap?.[tipo] ?? datos?.queues?.find?.(c => c?.queueType === tipo);
  if (!q) return {};
  if (typeof q.tier !== 'string') return {};
  const tier = q.tier.trim().toUpperCase();
  if (tier === 'UNRANKED' || tier === 'NONE') return { rango:'Unranked' };
  const superior = ['MASTER','GRANDMASTER','CHALLENGER'].includes(tier);
  if (!superior && (!['IRON','BRONZE','SILVER','GOLD','PLATINUM','EMERALD','DIAMOND'].includes(tier)
      || !['I','II','III','IV'].includes(q.division))) return {};
  const ganadas = entero(q.wins), perdidas = entero(q.losses);
  return {
    rango: tier[0] + tier.slice(1).toLowerCase() + (superior ? '' : ' ' + q.division),
    lp: entero(q.leaguePoints),
    winrate_pct: ganadas + perdidas > 0 ? Math.round(1000 * ganadas / (ganadas + perdidas)) / 10 : undefined,
  };
}

export async function leer(get, cola = 'Solo/Duo') {
  if (!Object.hasOwn(colas, cola)) throw new Error('Cola no válida.');
  const actual = '/lol-summoner/v1/current-summoner';
  const inicio = await get(actual);
  const id = inicio?.summonerId;
  if (!Number.isSafeInteger(id) || id <= 0) throw new Error('Inicia sesión en League of Legends y espera a que cargue el perfil.');
  const base = '/lol-champions/v1/inventories/' + id;
  const [region, ranked, wallet, campeones, skins] = await Promise.all([
    '/riotclient/region-locale', '/lol-ranked/v1/current-ranked-stats',
    '/lol-inventory/v1/wallet', base + '/champions-minimal', base + '/skins-minimal',
  ].map(async ruta => {
    try { return await get(ruta); } catch { return undefined; }
  }));
  const fin = await get(actual);
  if (fin?.summonerId !== id || fin?.puuid !== inicio.puuid) {
    throw new Error('Cambió la cuenta durante la lectura. Vuelve a intentarlo.');
  }
  const codigo = String(region?.region).toUpperCase();
  const servidor = regiones.get(codigo) ?? (regionesValidas.has(codigo) ? codigo : undefined);
  const campos = {
    servidor, nivel: entero(inicio.summonerLevel) || undefined, cola,
    ...clasificacion(ranked, cola),
    campeones: contar(campeones, false), skins: contar(skins, true),
    esencia_azul: entero(wallet?.lol_blue_essence ?? wallet?.BLUE_ESSENCE ?? wallet?.BE ?? wallet?.IP ?? wallet?.ip),
    rp: entero(wallet?.RP ?? wallet?.rp),
  };
  const inventario = Object.fromEntries(Object.entries(campos).filter(([,v]) => v !== undefined));
  const faltan = ['servidor','nivel','rango','campeones','skins','esencia_azul','rp']
    .filter(k => inventario[k] === undefined);
  return { inventario, sin_verificar: faltan };
}

export async function leerCliente(cola) {
  if (process.platform !== 'win32') throw new Error('Ejecuta el lector en el PC Windows con LoL abierto.');
  const { authenticate, createHttp1Request } = await import('league-connect');
  const conexion = await authenticate({ unsafe: false, awaitConnection: false });
  if (!conexion.certificate) throw new Error('No se pudo verificar el certificado local.');
  return leer(async url => {
    const respuesta = await createHttp1Request({ method:'GET', url }, conexion);
    if (!respuesta.ok) throw new Error('Dato no disponible.');
    return respuesta.json();
  }, cola);
}
