import pytest
from pydantic import ValidationError

from vinted_mcp import server
from vinted_mcp.server import Anuncio, Borrador


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    monkeypatch.setenv("VINTED_MCP_DATOS", str(tmp_path))


def test_estados_de_vinted():
    r = server.analizar_precios("Sudadera", [
        Anuncio(precio=30, valoraciones=5, estado="nuevo_con_etiquetas"),
        Anuncio(precio=10, valoraciones=5, estado="satisfactorio"),
        Anuncio(precio=20, valoraciones=5, estado="muy_bueno"),
        Anuncio(precio=1, valoraciones=5, estado="no_funciona_del_todo"),
    ])
    assert r["nuevos"]["media"] == 30 and r["usados"]["media"] == 15
    assert r["descartados"] == {"averiado": 1}
    assert server.historial_precios("sudadera")[0]["usados"]["media"] == 15


def test_estado_de_wallapop_no_vale():
    with pytest.raises(ValidationError):
        Anuncio(precio=1, estado="sin_abrir")


def test_media_general_con_minimo_filtrado():
    r = server.analizar_precios("G733", [
        Anuncio(precio=60, valoraciones=0), Anuncio(precio=80, valoraciones=2),
    ], valoraciones_solo_para_minimo=True)
    assert r["todos"]["media"] == 70 and r["todos"]["minimo"] == 80
    assert server.historial_precios("G733")[0]["valoraciones_solo_para_minimo"] is True


def test_solo_vendidos_guarda_estudio():
    r = server.analizar_precios("Chaqueta", [
        Anuncio(precio=25, valoraciones=4, vendido=True),
        Anuncio(precio=35, valoraciones=9, vendido=True),
    ])
    assert r["todos"] is None and r["vendidos"]["media"] == 30
    assert server.historial_precios("Chaqueta")[0]["vendidos"]["minimo"] == 25


def test_beneficio_incluye_precio_comprador():
    r = server.calcular_beneficio(20, coste=8)
    assert r["beneficio"] == 12
    assert r["proteccion_comprador_orientativa"] == 1.7
    assert r["precio_comprador_orientativo"] == 21.7


def test_borradores_ciclo_completo():
    b = Borrador(titulo="Sudadera Nike " + "x" * 60, descripcion="Con una mancha", precio=15, talla="M")
    r = server.guardar_borrador(b)
    assert r["falta_por_decidir"] == ["estado", "categoria", "tamano_paquete"]
    assert r["proteccion_comprador_orientativa"] == 1.45
    assert r["precio_comprador_orientativo"] == 16.45
    assert server.revisar_borrador(r["id"]) == r

    server.guardar_borrador(b.model_copy(update={"precio": 12}), r["id"])
    assert [x["precio"] for x in server.listar_borradores("borrador")] == [12]

    with pytest.raises(server.ToolError):
        server.marcar_borrador(r["id"], "publicado", url="no-es-url")

    pub = server.marcar_borrador(r["id"], "publicado", url="https://www.vinted.es/items/123")
    assert pub["estado_publicacion"] == "publicado"
    assert pub["item_id"] == "https://www.vinted.es/items/123"
    assert server.listar_borradores("borrador") == []
    assert [x["id"] for x in server.listar_borradores("publicado")] == [r["id"]]

    vend = server.marcar_borrador(r["id"], "vendido")
    assert vend["estado_publicacion"] == "vendido"
    assert vend["item_id"] == "https://www.vinted.es/items/123"

    vuelta = server.marcar_borrador(r["id"], "borrador")
    assert vuelta["estado_publicacion"] == "borrador" and vuelta["item_id"] is None

    borrado = server.eliminar_borrador(r["id"])
    assert borrado["eliminado"] is True and borrado["id"] == r["id"]
    assert server.listar_borradores() == []

    with pytest.raises(server.ToolError):
        server.guardar_borrador(b, 99)
    with pytest.raises(server.ToolError):
        server.eliminar_borrador(99)


@pytest.mark.parametrize("url", ["https://", "https://user:pass@vinted.es/1", "https://vinted.es:abc/1"])
def test_marcar_rechaza_url_invalida_sin_cambiar_estado(url):
    b = Borrador(titulo="Sudadera Nike", descripcion="Con una mancha", precio=15, talla="M")
    original = server.guardar_borrador(b)
    with pytest.raises(server.ToolError):
        server.marcar_borrador(original["id"], "publicado", url=url)
    assert server.revisar_borrador(original["id"]) == original
