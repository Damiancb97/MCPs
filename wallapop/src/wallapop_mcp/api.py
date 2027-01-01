"""Cliente de la API oficial Wallapop Connect (https://developers.wallapop.com)."""

import fcntl
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

API = "https://connect.wallapop.com"
PORTAL = "https://iam.wallapop.com/realms/wallapop-connect/auth"
TOKEN_URL = "https://iam.wallapop.com/realms/wallapop-connect/protocol/openid-connect/token"
AGENTE = "wallapop-mcp/0.1"
_ID_VALIDO = re.compile(r"^[A-Za-z0-9._-]+$")
_ACCIONES = {"reserve", "unreserve", "sold"}


def _segmento(valor: str, nombre: str) -> str:
    limpio = valor.strip()
    if not limpio or limpio in {".", ".."} or not _ID_VALIDO.fullmatch(limpio):
        raise ErrorWallapop(f"El identificador de {nombre} no es válido.")
    return limpio


class ErrorWallapop(Exception):
    """Error con un mensaje pensado para la persona."""


class RespuestaIncierta(ErrorWallapop):
    """La petición salió, pero no sabemos si Wallapop llegó a aplicarla."""


class Tokens:
    """Los refresh token son de un solo uso: reutilizar uno revoca toda la sesión.

    Por eso se renueva con un bloqueo entre procesos y se guarda el nuevo antes de usarlo.
    """

    def __init__(self, ruta: Path | None = None, http: httpx.Client | None = None):
        base = os.environ.get("WALLAPOP_MCP_CONFIG") or "~/.config/wallapop-mcp"
        self.ruta = ruta or Path(base).expanduser() / "token.json"
        self.http = http or httpx.Client(timeout=20)

    def configurado(self) -> bool:
        return self.ruta.exists()

    @contextmanager
    def _bloqueo(self):
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.ruta.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def _escribir(self, datos: dict) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.ruta.parent)  # se crea con permisos 0600
        with os.fdopen(fd, "w") as f:
            json.dump(datos, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.ruta)

    def guardar_refresh(self, refresh: str) -> None:
        with self._bloqueo():
            self._escribir({"refresh_token": refresh.strip()})

    def acceso(self, forzar: bool = False) -> str:
        if not self.configurado():
            raise ErrorWallapop(
                "Wallapop no está conectado. Hace falta una suscripción Pro y ejecutar "
                "'wallapop-mcp login' en el servidor."
            )
        with self._bloqueo():
            datos = json.loads(self.ruta.read_text())
            if not forzar and datos.get("caduca", 0) > time.time() + 30:
                return datos["access_token"]
            try:
                r = self.http.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "client_id": "DirectIntegration",
                        "refresh_token": datos["refresh_token"],
                    },
                    headers={"User-Agent": AGENTE},
                )
            except httpx.HTTPError as e:
                raise ErrorWallapop(f"No se pudo renovar la sesión: {type(e).__name__}.") from None
            if r.status_code == 400:
                raise ErrorWallapop(
                    "La sesión de Wallapop ha caducado o no es válida. "
                    "Ejecuta otra vez 'wallapop-mcp login' en el servidor."
                )
            if r.status_code != 200:
                raise ErrorWallapop(f"Wallapop rechazó renovar la sesión (HTTP {r.status_code}).")
            nuevo = r.json()
            self._escribir({
                "refresh_token": nuevo["refresh_token"],
                "access_token": nuevo["access_token"],
                "caduca": time.time() + nuevo.get("expires_in", 300),
            })
            return nuevo["access_token"]


class Wallapop:
    def __init__(self, tokens: Tokens | None = None, http: httpx.Client | None = None):
        self.tokens = tokens or Tokens()
        self.http = http or httpx.Client(timeout=30)

    def _pedir(self, metodo: str, ruta: str, **kw):
        for intento in (0, 1):
            cab = {
                "Authorization": f"Bearer {self.tokens.acceso(forzar=intento == 1)}",
                "Accept-Language": "es",
                "User-Agent": AGENTE,
            }
            try:
                r = self.http.request(metodo, API + ruta, headers=cab, **kw)
            except httpx.ConnectError:
                raise ErrorWallapop("No se pudo conectar con Wallapop.") from None
            except httpx.HTTPError as e:
                clase = ErrorWallapop if metodo == "GET" else RespuestaIncierta
                raise clase(f"Wallapop no respondió ({type(e).__name__}).") from None
            if r.status_code != 401:
                break
        if r.status_code >= 500 and metodo != "GET":
            raise RespuestaIncierta(f"Wallapop falló al procesarlo (HTTP {r.status_code}).")
        if r.status_code >= 400:
            try:
                e = r.json()
                detalle = f"{e.get('code', '')}: {e.get('message', '')}"
            except (ValueError, AttributeError):
                detalle = "sin más detalle"
            raise ErrorWallapop(f"Wallapop devolvió HTTP {r.status_code} ({detalle}).")
        return r.json() if r.content else None

    def categorias(self) -> list[dict]:
        return self._pedir("GET", "/items/categories")["categories"]

    def atributos(self, categoria: str) -> list[dict]:
        cat = _segmento(categoria, "categoría")
        return self._pedir("GET", f"/items/categories/{cat}/attributes")["attributes"]

    def limites(self) -> list[dict]:
        return self._pedir("GET", "/items/limits")["limits"]

    def mis_anuncios(self, desde: str | None = None) -> dict:
        return self._pedir("GET", "/items", params={"since": desde} if desde else None)

    def ver(self, item: str) -> dict:
        ident = _segmento(item, "anuncio")
        return self._pedir("GET", f"/items/{ident}")

    def crear(self, cuerpo: dict) -> str:
        return self._pedir("POST", "/items", json=cuerpo)["id"]

    def anadir_foto(self, item: str, url: str, orden: int) -> None:
        ident = _segmento(item, "anuncio")
        self._pedir("POST", f"/items/{ident}/images", json={"url": url, "order": orden})

    def cambiar_precio(self, item: str, precio: float) -> float:
        """El PUT pide el anuncio completo, así que se reenvía todo lo que ya tenía."""
        ident = _segmento(item, "anuncio")
        actual = self.ver(ident)
        campos = ("category_leaf_id", "title", "description", "attributes", "hashtags", "delivery")
        cuerpo = {"item": {k: actual[k] for k in campos if actual.get(k) is not None}}
        cuerpo["item"]["price"] = {"cash_amount": precio, "currency": "EUR"}
        if actual.get("stock"):
            cuerpo["stock"] = actual["stock"]
        self._pedir("PUT", f"/items/{ident}", json=cuerpo)
        return actual["price"]["cash_amount"]

    def accion(self, item: str, accion: str) -> None:
        ident = _segmento(item, "anuncio")
        if accion not in _ACCIONES:
            raise ErrorWallapop("Acción no válida sobre el anuncio.")
        self._pedir("PUT", f"/items/{ident}/{accion}")
