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


def test_borradores():
    b = Borrador(titulo="Sudadera Nike " + "x" * 60, descripcion="Con una mancha", precio=15, talla="M")
    r = server.guardar_borrador(b)
    assert r["falta_por_decidir"] == ["estado", "categoria", "tamano_paquete"]
    assert server.revisar_borrador(r["id"]) == r
    server.guardar_borrador(b.model_copy(update={"precio": 12}), r["id"])
    assert [x["precio"] for x in server.listar_borradores()] == [12]
    with pytest.raises(server.ToolError):
        server.guardar_borrador(b, 99)
