import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';
import { leerCliente } from './inventario.mjs';
import { abrirChrome, descargar, servir } from './puente.mjs';

const mcp = new McpServer({ name:'eldorado-local', version:'0.1.0' });
const salida = datos => ({content:[{type:'text',text:JSON.stringify(datos)}]});
const fallo = text => ({isError:true,content:[{type:'text',text}]});
let pendiente;
let ocupado = false;
mcp.registerTool('leer_inventario_lol', {
  description:'Solo por petición del usuario. Lee el perfil de LoL abierto en este Windows. Devuelve únicamente estadísticas y cantidades. No supongas ceros en los datos sin verificar. Pasa inventario a crear_borrador_lol.',
  inputSchema:{cola:z.enum(['Solo/Duo','Flex']).default('Solo/Duo')},
  annotations:{readOnlyHint:true,openWorldHint:false},
}, async ({cola}) => {
  let timer;
  try {
    const limite = new Promise((_,reject) => {timer = setTimeout(reject,15000);});
    return salida(await Promise.race([leerCliente(cola), limite]));
  } catch {
    return fallo('No se pudo leer el perfil. Abre LoL en Windows, inicia sesión y espera a que el cliente termine de cargar. No envíes credenciales.');
  } finally { clearTimeout(timer); }
});
mcp.registerTool('abrir_borrador_eldorado', {
  description:'Recupera un borrador de LoL por ID y abre Chrome en Windows. El usuario pulsa la extensión para rellenar la ficha. No publica. Para un borrador en EUR indica el tipo de cambio.',
  inputSchema:{borrador_id:z.number().int().positive(), tipo_cambio_usd_eur:z.number().positive().optional()},
  annotations:{readOnlyHint:false,destructiveHint:false,openWorldHint:true},
}, async consulta => {
  if (process.platform !== 'win32') return fallo('Esta herramienta necesita ejecutarse en Windows.');
  if (ocupado) return fallo('Espera a que termine la apertura anterior.');
  ocupado = true;
  let nuevo;
  try {
    const datos = await descargar(consulta);
    await pendiente?.cerrar();
    pendiente = undefined;
    nuevo = await servir(datos);
    const directo = await abrirChrome();
    pendiente = nuevo;
    return salida({id:datos.id, precio_usd:datos.campos.precio_usd,
      siguiente:(directo ? '' : 'En Eldorado ve a Sell → Accounts → League of Legends. ') +
        'Abre la extensión de Chrome antes de 5 minutos y revisa el borrador. Imágenes, correo, credenciales y envío final son manuales.'});
  } catch {
    await nuevo?.cerrar();
    return fallo('No se pudo preparar Chrome. Revisa el borrador y la moneda con preparar_publicacion, la conexión SSH habitual, Chrome y el puerto local 39741.');
  } finally { ocupado = false; }
});
mcp.connect(new StdioServerTransport()).catch(() => { process.exitCode = 1; });
