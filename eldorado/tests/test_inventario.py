import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from eldorado_mcp import server
from eldorado_mcp.inventario import InventarioLoL


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    monkeypatch.setenv("ELDORADO_MCP_DATOS", str(tmp_path))


def inventario(**extra):
    return InventarioLoL(servidor="EUW", nivel=187, cola="Solo/Duo", rango="Diamond IV", **extra)


def test_importa_publicos_sin_inventar_datos_y_exporta_por_stdin():
    r = server.crear_borrador_lol(inventario(skins=60, rp=0, lp=12), 53.45, "USD")
    assert "0 RP" in r["titulo"] and "Blue Essence" not in r["descripcion"]
    assert r["estado_publicacion"] == "borrador"
    assert r["falta_por_decidir"] == ["tipo_correo", "tiempo_entrega"]
    cmd = [sys.executable, "-m", "eldorado_mcp.exportar"]
    resultado = subprocess.run(cmd, input=json.dumps({"borrador_id": r["id"]}), capture_output=True,
                               text=True, check=True)
    ficha = json.loads(resultado.stdout)
    assert ficha == server.preparar_publicacion(r["id"])
    assert set(ficha["campos"]) == {
        "titulo", "descripcion", "precio_usd", "juego", "servidor", "rango", "nivel", "lp", "cola", "rp", "skins"
    }
    assert ficha["campos"]["precio_usd"] == "53.45"
    server.marcar_borrador(r["id"], "vendido")
    with pytest.raises(server.ToolError):
        server.preparar_publicacion(r["id"])


@pytest.mark.parametrize("campo", ["email", "password", "puuid", "summonerId", "gameName", "token", "tipo_correo"])
def test_solo_campos_permitidos(campo):
    with pytest.raises(ValidationError):
        inventario(**{campo: "dato"})
    assert not server.listar_borradores()


def test_no_admite_euros_sin_cambio_ni_texto_privado_en_exportacion():
    with pytest.raises(server.ToolError, match="tipo_cambio"):
        server.crear_borrador_lol(inventario(), 50, "EUR")
    assert not server.listar_borradores()
    b = server.Borrador(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=46,
        servidor="EUW", rango="D4", tipo_correo="og_email", detalles_extra={"dato": "privado"})
    ident = server.guardar_borrador(b)["id"]
    with pytest.raises(server.ToolError):
        server.preparar_publicacion(ident)
    ficha = server.preparar_publicacion(ident, 0.92)
    assert "privado" not in str(ficha) and "og_email" not in str(ficha)
    assert ficha["campos"]["precio_usd"] == "50.00"


def test_borrador_ssh_sin_complementos_locales():
    datos = InventarioLoL(servidor="EUW", rango="D4", skins=60, esencia_azul=60000, rp=0)
    resultado = server.crear_borrador_lol(datos, 49, "USD")
    ficha = resultado["campos"]
    assert ficha["rango"] == "Diamond IV" and ficha["rp"] == 0
    assert ficha["precio_usd"] == "49.00"
    assert not {"nivel", "cola", "tipo_correo", "tiempo_entrega", "credenciales"} & ficha.keys()
    assert "None" not in ficha["titulo"] + ficha["descripcion"]
    assert resultado["estado_publicacion"] == "borrador"
    assert server.preparar_publicacion(resultado["id"])["campos"] == ficha
    assert len(server.listar_borradores()) == 1


def test_normaliza_servidor_cola_juego_y_controla_limites_usd():
    datos = InventarioLoL(servidor=" euw ", rango="diamante 4", cola="solo/duo", skins=60, rp=0)
    assert datos.servidor == "EUW" and datos.cola == "Solo/Duo" and datos.rango == "Diamond IV"

    with pytest.raises(server.ToolError, match="supera el máximo permitido"):
        server.crear_borrador_lol(datos, 19000, "EUR", 0.92)

    b = server.Borrador(
        titulo="EUW Diamond IV account",
        descripcion="Cuenta de prueba en EUW.",
        precio=50,
        moneda="USD",
        juego="league of legends",
        servidor="EUW",
        rango="D4",
    )
    bid = server.guardar_borrador(b)["id"]
    vista = server.preparar_publicacion(bid)
    assert vista["campos"]["juego"] == "League of Legends"

    with pytest.raises(ValidationError):
        server.Borrador(
            titulo="EUW Diamond IV account",
            descripcion="Cuenta de prueba en EUW.",
            precio=50,
            servidor="X" * 41,
        )


def test_preparar_publicacion_respeta_limite_20000_usd():
    b = server.Borrador(
        titulo="EUW Diamond IV account",
        descripcion="Cuenta de prueba en EUW.",
        precio=19000,
        moneda="EUR",
        servidor="EUW",
        rango="D4",
    )
    bid = server.guardar_borrador(b)["id"]
    with pytest.raises(server.ToolError, match="supera el máximo permitido"):
        server.preparar_publicacion(bid, 0.92)
