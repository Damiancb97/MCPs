import http from 'node:http';
import { execFile, spawn } from 'node:child_process';
import { access, readFile, mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { z } from 'zod';
import extension from '../chrome/manifest.json' with { type: 'json' };
import { createHash } from 'node:crypto';

const idExtension = createHash('sha256').update(Buffer.from(extension.key, 'base64'))
  .digest('hex').slice(0,32).replace(/./g,c=>'abcdefghijklmnop'[parseInt(c,16)]);
const origen = 'chrome-extension://' + idExtension;
const puertoLocal = 39741;
const raiz = 'https://www.eldorado.gg/';
const carpeta = () => join(process.env.LOCALAPPDATA, 'EldoradoLocal');
const rutaGuardada = () => join(carpeta(), 'formulario.txt');

const numero = z.number().int().nonnegative().optional();
const campos = z.strictObject({
  juego:z.literal('League of Legends'), titulo:z.string().min(5).max(160),
  descripcion:z.string().min(10).max(2000), precio_usd:z.string().regex(/^\d+\.\d{2}$/),
  servidor:z.string().max(40), rango:z.string().max(80), cola:z.enum(['Solo/Duo','Flex']).optional(),
  lp:numero, nivel:numero, campeones:numero, skins:numero, esencia_azul:numero, rp:numero,
  winrate_pct:z.number().min(0).max(100).optional(), tiempo_entrega:z.string().max(60).optional(),
});
export const ficha = z.strictObject({id:z.number().int().positive(), campos});

export function urlFormulario(valor) {
  const url = new URL(valor);
  if (!['https://www.eldorado.gg','https://eldorado.gg'].includes(url.origin)
      || url.username || url.password || !/^[a-z0-9/_-]{1,180}$/i.test(url.pathname)
      || !/(sell|offer|listing)/i.test(url.pathname)) throw new Error('Ruta de venta no reconocida.');
  return url.origin + url.pathname;
}

export function descargar(consulta) {
  // El servidor, el ejecutable y los argumentos son fijos. Los datos se envían por stdin.
  return new Promise((resolve,reject) => {
    const ssh = join(process.env.SystemRoot, 'System32', 'OpenSSH', 'ssh.exe');
    const child = execFile(ssh, [
      '-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10',
      'serverubuntu@100.66.70.87','projects/MCPs/eldorado/.venv/bin/python -m eldorado_mcp.exportar',
    ], {windowsHide:true, timeout:20000, maxBuffer:65536}, (err,stdout) => {
      if (err) return reject(new Error('SSH'));
      try {
        const borrador = ficha.parse(JSON.parse(stdout));
        if (borrador.id !== consulta.borrador_id) throw new Error('ID');
        resolve(borrador);
      } catch { reject(new Error('Formato de borrador incorrecto.')); }
    });
    child.stdin.on('error', () => reject(new Error('SSH')));
    child.stdin.end(JSON.stringify(consulta));
  });
}

export async function abrirChrome() {
  let url = raiz;
  try { url = urlFormulario(await readFile(rutaGuardada(), 'utf8')); } catch { /* Primera visita. */ }
  for (const dir of [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]) {
    if (!dir) continue;
    const exe = join(dir,'Google','Chrome','Application','chrome.exe');
    try { await access(exe); } catch { continue; }
    await new Promise((resolve,reject) => {
      const navegador = spawn(exe, [url], {detached:true, stdio:'ignore'});
      navegador.once('error', reject);
      navegador.once('spawn', () => { navegador.unref(); resolve(); });
    });
    return url !== raiz;
  }
  throw new Error('Chrome no encontrado.');
}

// Se sirve una sola ficha en memoria durante 5 minutos. No hay rutas para consultar otros IDs.
export async function servir(datos, puerto = puertoLocal, duracion = 300000) {
  const borrador = ficha.parse(datos);
  const expira = Date.now() + duracion;
  const servidor = http.createServer({maxHeaderSize:8192, requestTimeout:5000}, async (req,res) => {
    res.setHeader('Cache-Control','no-store');
    res.setHeader('Connection','close');
    const host = '127.0.0.1:' + servidor.address()?.port;
    if (Date.now() >= expira || req.headers.host !== host || req.headers.origin !== origen
        || req.method !== 'POST' || req.headers['x-eldorado'] !== '1') {
      res.writeHead(403).end(); return;
    }
    if (req.url === '/borrador') {
      res.setHeader('Content-Type','application/json');
      return res.end(JSON.stringify({ ...borrador, expira }));
    }
    if (req.url === '/recordar') {
      try {
        const url = urlFormulario(req.headers['x-formulario']);
        await mkdir(carpeta(), {recursive:true});
        await writeFile(rutaGuardada(),url);
        return res.writeHead(204).end();
      } catch { return res.writeHead(400).end(); }
    }
    if (req.url === '/cerrar') {
      res.writeHead(204).end();
      cerrar();
      return;
    }
    res.writeHead(404).end();
  });
  let cierre;
  const cerrar = () => (cierre ??= new Promise(resolve => {
    if (!servidor.listening) return resolve();
    servidor.close(() => resolve());
    servidor.closeAllConnections();
  }));
  await new Promise((resolve,reject) => {
    servidor.once('error',reject);
    servidor.listen(puerto,'127.0.0.1',resolve);
  });
  const timer = setTimeout(cerrar, duracion);
  servidor.once('close', () => clearTimeout(timer));
  servidor.unref();
  timer.unref();
  return {cerrar, puerto:servidor.address().port};
}
