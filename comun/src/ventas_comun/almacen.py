"""Borradores e histórico de precios en SQLite."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def ruta_db(nombre: str) -> Path:
    """Cada MCP guarda lo suyo. WALLAPOP_MCP_DATOS o VINTED_MCP_DATOS cambian la carpeta."""
    base = os.environ.get(nombre.upper().replace("-", "_") + "_DATOS") or f"~/.local/share/{nombre}"
    carpeta = Path(base).expanduser()
    carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    return carpeta / "ventas.db"


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Almacen:
    def __init__(self, nombre: str):
        self.ruta = ruta_db(nombre)
        with closing(self._conectar()) as c, c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS borradores (id INTEGER PRIMARY KEY, datos TEXT NOT NULL,"
                " estado TEXT NOT NULL DEFAULT 'borrador', item_id TEXT, actualizado TEXT NOT NULL)"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS estudios (id INTEGER PRIMARY KEY, producto TEXT NOT NULL,"
                " resumen TEXT NOT NULL, fecha TEXT NOT NULL)"
            )

    def _conectar(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.ruta, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _borrador(f: sqlite3.Row) -> dict:
        return {
            "id": f["id"], "estado_publicacion": f["estado"], "item_id": f["item_id"],
            "actualizado": f["actualizado"], **json.loads(f["datos"]),
        }

    def crear(self, datos: dict) -> dict:
        with closing(self._conectar()) as c, c:
            cur = c.execute(
                "INSERT INTO borradores (datos, actualizado) VALUES (?, ?)",
                (json.dumps(datos, ensure_ascii=False), _ahora()),
            )
        return self.ver(cur.lastrowid)

    def editar(self, id_: int, datos: dict) -> dict:
        with closing(self._conectar()) as c, c:
            n = c.execute(
                "UPDATE borradores SET datos=?, actualizado=? WHERE id=? AND estado='borrador'",
                (json.dumps(datos, ensure_ascii=False), _ahora(), id_),
            ).rowcount
        if not n:
            raise ValueError(f"El borrador {id_} no existe o ya se envió a publicar.")
        return self.ver(id_)

    def ver(self, id_: int) -> dict:
        with closing(self._conectar()) as c:
            f = c.execute("SELECT * FROM borradores WHERE id=?", (id_,)).fetchone()
        if not f:
            raise ValueError(f"No existe el borrador {id_}.")
        return self._borrador(f)

    def listar(self, estado: str | None = None) -> list[dict]:
        with closing(self._conectar()) as c:
            if estado is None:
                filas = c.execute("SELECT * FROM borradores ORDER BY id DESC").fetchall()
            else:
                filas = c.execute(
                    "SELECT * FROM borradores WHERE estado=? ORDER BY id DESC", (estado,)
                ).fetchall()
        return [self._borrador(f) for f in filas]

    def eliminar(self, id_: int) -> dict:
        borrador = self.ver(id_)
        if borrador["estado_publicacion"] == "publicando":
            raise ValueError(f"El borrador {id_} está publicándose ahora mismo; espera a que acabe.")
        with closing(self._conectar()) as c, c:
            n = c.execute(
                "DELETE FROM borradores WHERE id=? AND estado!='publicando'", (id_,)
            ).rowcount
        if not n:
            raise ValueError(f"No se pudo eliminar el borrador {id_}.")
        return borrador

    def cambiar_estado(
        self, id_: int, desde: str, hasta: str, item_id: str | None = None,
        limpiar_item_id: bool = False,
    ) -> bool:
        """Cambio atómico: evita publicar dos veces el mismo borrador."""
        with closing(self._conectar()) as c, c:
            if limpiar_item_id:
                return c.execute(
                    "UPDATE borradores SET estado=?, item_id=NULL, actualizado=?"
                    " WHERE id=? AND estado=?",
                    (hasta, _ahora(), id_, desde),
                ).rowcount == 1
            return c.execute(
                "UPDATE borradores SET estado=?, item_id=COALESCE(?, item_id), actualizado=?"
                " WHERE id=? AND estado=?",
                (hasta, item_id, _ahora(), id_, desde),
            ).rowcount == 1

    def actualizar_estado(
        self, id_: int, hasta: str, item_id: str | None = None, limpiar_item_id: bool = False,
    ) -> dict:
        """Cambia el estado de un borrador local (p. ej. seguimiento manual en Vinted)."""
        self.ver(id_)
        with closing(self._conectar()) as c, c:
            if limpiar_item_id:
                c.execute(
                    "UPDATE borradores SET estado=?, item_id=NULL, actualizado=? WHERE id=?",
                    (hasta, _ahora(), id_),
                )
            else:
                c.execute(
                    "UPDATE borradores SET estado=?, item_id=COALESCE(?, item_id), actualizado=?"
                    " WHERE id=?",
                    (hasta, item_id, _ahora(), id_),
                )
        return self.ver(id_)

    def guardar_estudio(self, producto: str, resumen: dict) -> None:
        with closing(self._conectar()) as c, c:
            c.execute(
                "INSERT INTO estudios (producto, resumen, fecha) VALUES (?, ?, ?)",
                (producto, json.dumps(resumen, ensure_ascii=False), _ahora()),
            )

    def estudios(self, texto: str, limite: int = 20) -> list[dict]:
        with closing(self._conectar()) as c:
            filas = c.execute(
                "SELECT * FROM estudios WHERE instr(lower(producto), lower(?)) > 0"
                " ORDER BY id DESC LIMIT ?", (texto, limite),
            ).fetchall()
        historial = []
        for fila in filas:
            resumen = json.loads(fila["resumen"])
            # Los estudios antiguos podían incluir el precio máximo de cada grupo.
            for grupo in resumen.values():
                if isinstance(grupo, dict) and "media" in grupo:
                    grupo.pop("maximo", None)
            historial.append({"producto": fila["producto"], "fecha": fila["fecha"], **resumen})
        return historial
