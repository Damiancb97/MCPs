"""Verifica el contrato real de las herramientas sin tocar datos del usuario."""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_servidor_por_stdio(tmp_path):
    asyncio.run(_comprobar_servidor(tmp_path))


async def _comprobar_servidor(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    manifest = json.loads((raiz / "extension/manifest.json").read_text(encoding="utf-8"))
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "eldorado_mcp.server"],
        env={"ELDORADO_MCP_DATOS": str(tmp_path)},
    )
    async with stdio_client(params) as (lectura, escritura), ClientSession(lectura, escritura) as cliente:
        await cliente.initialize()
        herramientas = {t.name for t in (await cliente.list_tools()).tools}
        assert herramientas == {t["name"] for t in manifest["tools"]}
        probadas = set()

        async def llamar(nombre, **datos):
            resultado = await cliente.call_tool(nombre, datos)
            assert not resultado.is_error, resultado.content
            probadas.add(nombre)
            valor = resultado.structured_content or json.loads(resultado.content[0].text)
            return valor.get("result", valor) if isinstance(valor, dict) else valor

        b = dict(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=40)
        for campo in ("juego", "rango", "servidor", "detalles_extra"):
            correo = "prueba@example.invalid"
            valor = {correo: 1} if campo == "detalles_extra" else correo
            rechazo = await cliente.call_tool("guardar_borrador", {"borrador": {**b, campo: valor}})
            assert rechazo.is_error
        assert await llamar("listar_borradores") == []
        cuenta = dict(servidor="EUW", rango="D4", skins=60, rp=0, esencia_azul=60000, cola="Solo/Duo")
        inventario = dict(cuenta, nivel=187, lp=42, campeones=126)
        nuevo = await llamar("crear_borrador_lol", inventario=inventario, precio=46, moneda="EUR",
                             tipo_cambio_usd_eur=0.92, plazo="1 hour")
        assert nuevo["falta_por_decidir"] == ["tipo_correo"]
        vista = await llamar("preparar_publicacion", borrador_id=nuevo["id"])
        assert nuevo["campos"] == vista["campos"]
        assert vista["campos"]["precio_usd"] == "50.00"
        assert vista["campos"]["lp"] == 42
        assert "tipo_correo" not in vista["campos"]
        await llamar("eliminar_borrador", borrador_id=nuevo["id"])
        anuncio = dict(cuenta, precio=40, valoraciones=2)
        otros = [dict(servidor="EUW", rango="D4", precio=400, con_extras=True, valoraciones=2),
                 dict(anuncio, servidor="NA", moneda="USD")]
        r = await llamar("valorar_cuenta", cuenta=cuenta, anuncios=[anuncio, *otros])
        assert r["precio_recomendado"] == 40
        vendido = dict(servidor="EUW", rango="D4", precio=50, skins=60, valoraciones=2,
                       nota_vendedor_pct=80, vendido=True)
        parcial = await llamar("valorar_cuenta", cuenta=cuenta, anuncios=[vendido])
        assert parcial["fuente_recomendacion"] == "vendidos"
        assert parcial["comparables_mas_cercanos"][0]["cobertura_datos_pct"] == 25
        assert parcial["alertas"][0]["precio"] == 50
        for dato in ("Infinity", "NaN"):
            rechazo = await cliente.call_tool("calcular_beneficio", {"precio_venta": 40, "coste": dato})
            assert rechazo.is_error
            assert "InvalidOperation" not in rechazo.content[0].text
        estudio = await llamar("analizar_precios", producto="Ejemplo", anuncios=[anuncio])
        assert estudio["todos"]["minimo"] == 40
        assert len(await llamar("historial_precios", producto="Ejemplo")) == 1
        beneficio = await llamar("calcular_beneficio", precio_venta=150, moneda="USD",
                                 juego="Fortnite", metodo_retirada="usdc")
        assert beneficio["comision_eldorado"] == 30 and not beneficio["retirable"]
        datos = dict(b, **cuenta, tipo_correo="og_email", entrega_instantanea=True)
        guardado = await llamar("guardar_borrador", borrador=datos)
        identificador = guardado["id"]
        assert await llamar("revisar_borrador", borrador_id=identificador) == guardado
        publicado = await llamar("marcar_borrador", borrador_id=identificador, estado="publicado",
                                 url="https://www.eldorado.gg/oa/ejemplo")
        assert publicado["estado_publicacion"] == "publicado"
        assert (await llamar("eliminar_borrador", borrador_id=identificador))["eliminado"]
        assert await llamar("listar_borradores") == []
        assert herramientas == probadas
    assert (tmp_path / "ventas.db").is_file()
