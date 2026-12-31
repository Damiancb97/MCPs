"""Borradores e histórico de precios en SQLite."""

import json
import os
import sqlite3
from collections.abc import Callable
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


# Los nombres y las columnas usados en las sentencias DDL son constantes internas.
_TABLAS = {
    "borradores": (
        "id INTEGER PRIMARY KEY AUTOINCREMENT, datos TEXT NOT NULL,"
        " estado TEXT NOT NULL DEFAULT 'borrador', item_id TEXT, actualizado TEXT NOT NULL",
        "id, datos, estado, item_id, actualizado",
    ),
    "estudios": (
        "id INTEGER PRIMARY KEY AUTOINCREMENT, producto TEXT NOT NULL,"
        " resumen TEXT NOT NULL, fecha TEXT NOT NULL",
        "id, producto, resumen, fecha",
    ),
}


class Almacen:
    def __init__(self, nombre: str):
        self.ruta = ruta_db(nombre)
        with closing(self._conectar()) as c, c:
            for tabla, (esquema, _) in _TABLAS.items():
                c.execute(f"CREATE TABLE IF NOT EXISTS {tabla} ({esquema})")
            self._asegurar_autoincrement(c)

    @staticmethod
    def _asegurar_autoincrement(c: sqlite3.Connection) -> None:
        """Migra las dos tablas antiguas en una única transacción recuperable."""
        def pendientes() -> list[str]:
            tablas = c.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table'"
                " AND name IN ('borradores', 'estudios')"
            )
            return [nombre for nombre, sql in tablas if "AUTOINCREMENT" not in sql.upper()]

        if not pendientes():
            return
        # sqlite3 no abre por sí solo una transacción para CREATE TABLE.
        with c:
            c.execute("BEGIN IMMEDIATE")
            for tabla in pendientes():  # Otro proceso pudo migrar mientras esperábamos.
                if tabla == "borradores":
                    # La migración anterior podía dejar esta tabla vacía al fallar la copia.
                    resto = c.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='borradores_nueva'"
                    ).fetchone()
                    if resto and not c.execute("SELECT 1 FROM borradores_nueva LIMIT 1").fetchone():
                        c.execute("DROP TABLE borradores_nueva")
                esquema, columnas = _TABLAS[tabla]
                temporal = f"{tabla}_migracion"
                c.execute(f"CREATE TABLE {temporal} ({esquema})")
                c.execute(f"INSERT INTO {temporal} ({columnas}) SELECT {columnas} FROM {tabla}")
                c.execute(f"DROP TABLE {tabla}")
                c.execute(f"ALTER TABLE {temporal} RENAME TO {tabla}")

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
        """Elimina un borrador de forma atómica; nunca permite borrar uno en estado 'publicando'."""
        with closing(self._conectar()) as c, c:
            fila = c.execute(
                "DELETE FROM borradores WHERE id=? AND estado!='publicando' RETURNING *",
                (id_,),
            ).fetchone()
            if fila:
                return self._borrador(fila)
            existe = c.execute("SELECT estado FROM borradores WHERE id=?", (id_,)).fetchone()
        if existe:
            raise ValueError(f"El borrador {id_} está publicándose ahora mismo; espera a que acabe.")
        raise ValueError(f"No existe el borrador {id_}.")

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
        *, validar: Callable[[dict], None] | None = None,
    ) -> dict:
        """Cambia el estado de un borrador local (p. ej. seguimiento manual en Vinted o Eldorado)."""
        with closing(self._conectar()) as c, c:
            if limpiar_item_id:
                fila = c.execute(
                    "UPDATE borradores SET estado=?, item_id=NULL, actualizado=?"
                    " WHERE id=? RETURNING *",
                    (hasta, _ahora(), id_),
                ).fetchone()
            else:
                fila = c.execute(
                    "UPDATE borradores SET estado=?, item_id=COALESCE(?, item_id), actualizado=?"
                    " WHERE id=? RETURNING *",
                    (hasta, item_id, _ahora(), id_),
                ).fetchone()
            if not fila:
                raise ValueError(f"No existe el borrador {id_}.")
            actualizado = self._borrador(fila)
            if validar:
                validar(actualizado)  # La excepción revierte el UPDATE en esta transacción.
            return actualizado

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
