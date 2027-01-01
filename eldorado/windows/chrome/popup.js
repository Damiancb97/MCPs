const el = id => document.getElementById(id);
const nombres = {titulo:'Título',precio_usd:'Precio USD',descripcion:'Descripción',juego:'Juego',
  servidor:'Servidor',rango:'Rango',cola:'Cola',nivel:'Nivel',skins:'Skins',campeones:'Campeones',
  lp:'LP',rp:'RP',esencia_azul:'Esencia azul',winrate_pct:'Victorias (%)',tiempo_entrega:'Entrega'};
async function pedir(accion,headers={}) {
  const r = await fetch('http://127.0.0.1:39741/'+accion,{method:'POST',credentials:'omit',
    redirect:'error',headers:{'X-Eldorado':'1',...headers},signal:AbortSignal.timeout(3500)});
  if (!r.ok) throw new Error('Sin conexión');
  return r;
}
const cargar = async () => (await pedir('borrador')).json();
async function iniciar() {
  const [tab] = await chrome.tabs.query({active:true,currentWindow:true});
  if (!tab.url || !['https://www.eldorado.gg','https://eldorado.gg'].includes(new URL(tab.url).origin)) {
    el('estado').textContent='Abre la pestaña de Eldorado.gg en la que quieras preparar tu oferta.';
    return;
  }
  const ficha = await cargar();
  el('id').textContent='Borrador #'+ficha.id;
  el('estado').textContent='Comprueba que corresponde a la cuenta abierta. Puedes copiar cada dato por separado.';
  for (const [k,nombre] of Object.entries(nombres)) {
    if (ficha.campos[k] == null) continue;
    const valor = String(ficha.campos[k]);
    const fila = document.createElement('div'), texto = document.createElement('div');
    const etiqueta = document.createElement('b'), boton = document.createElement('button');
    fila.className='fila'; etiqueta.textContent=nombre; boton.textContent='Copiar';
    texto.append(etiqueta,valor);
    boton.onclick=async()=>{try{await navigator.clipboard.writeText(valor); boton.textContent='Copiado';}catch{boton.textContent='Error';}};
    fila.append(texto,boton); el('datos').append(fila);
  }
  document.querySelector('main').hidden=false;
  el('rellenar').onclick=async()=>{
    el('rellenar').disabled=true;
    try {
      const ahora = await cargar();
      if (JSON.stringify(ahora) !== JSON.stringify(ficha) || Date.now() >= ficha.expira) {
        el('resultado').textContent='El borrador ha cambiado o caducado. Abre otra vez la extensión.';return;
      }
      const [respuesta]=await chrome.scripting.executeScript({
        target:{tabId:tab.id},func:rellenar,args:[ficha.campos],
      });
      if (!respuesta?.result) throw new Error('Formulario no reconocido');
      const {hechos,pendientes}=respuesta.result;
      el('resultado').textContent='Rellenados: '+hechos.length+'. '+
        (pendientes.length?'Revisa o copia: '+pendientes.map(k=>nombres[k]).join(', ')+'.':'Revisa el anuncio.');
      if (el('recordar').checked && hechos.length) {
        const url = new URL(tab.url);
        try {
          await pedir('recordar',{'X-Formulario':url.origin+url.pathname});
          el('resultado').textContent+=' Ruta guardada.';
        } catch { el('resultado').textContent+=' No se pudo guardar la ruta.'; }
      }
    } catch {el('resultado').textContent='Comprueba que estás en el formulario de LoL y el borrador sigue activo. Puedes copiar los datos.';}
    finally {el('rellenar').disabled=false;}
  };
  el('fin').onclick=async()=>{try {await pedir('cerrar');} finally {window.close();}};
}
iniciar().catch(()=>{el('estado').textContent='No hay un borrador activo. Usa abrir_borrador_eldorado en Windows y abre esta extensión antes de 5 minutos.';});
