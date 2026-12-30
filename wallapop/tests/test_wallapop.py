import json
import stat

import httpx
import pytest

from wallapop_mcp import server
from wallapop_mcp.api import ErrorWallapop, Tokens, Wallapop

COMPLETO = dict(
    titulo="Lámpara impresa en 3D", descripcion="Lámpara hecha en PLA, nueva.", precio=20,
    categoria_id="123", fotos=["https://x.es/1.jpg", "https://x.es/2.jpg"], peso_max_kg=2,
)


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    monkeypatch.setenv("WALLAPOP_MCP_DATOS", str(tmp_path / "datos"))
    monkeypatch.setenv("WALLAPOP_MCP_CONFIG", str(tmp_path / "config"))


def falso(monkeypatch, responder):
    """Cliente con Wallapop simulado: ninguna prueba sale a internet."""
    llamadas = []

    def manejar(req):
        llamadas.append(req)
        if req.url.path.endswith("/token"):
            n = sum(r.url.path.endswith("/token") for r in llamadas)
            return httpx.Response(200, json={
                "access_token": f"A{n}", "refresh_token": f"R{n}", "expires_in": 300})
        return responder(req)

    http = httpx.Client(transport=httpx.MockTransport(manejar))
    t = Tokens(http=http)
    t.guardar_refresh("R0")
    w = Wallapop(t, http)
    monkeypatch.setattr(server, "Wallapop", lambda: w)
    return w, llamadas


def test_token_rota_se_guarda_y_es_privado(monkeypatch):
    w, llamadas = falso(monkeypatch, lambda r: httpx.Response(200, json={"limits": []}))
    w.limites()
    w.limites()
    assert sum(r.url.path.endswith("/token") for r in llamadas) == 1
    assert json.loads(w.tokens.ruta.read_text())["refresh_token"] == "R1"
    assert stat.S_IMODE(w.tokens.ruta.stat().st_mode) == 0o600


def test_401_renueva_una_vez(monkeypatch):
    w, llamadas = falso(monkeypatch, lambda r: httpx.Response(
        200 if r.headers["Authorization"] == "Bearer A2" else 401, json={"limits": []}))
    assert w.limites() == []
    assert json.loads(w.tokens.ruta.read_text())["refresh_token"] == "R2"


def test_sin_confirmar_no_publica(monkeypatch):
    _, llamadas = falso(monkeypatch, lambda r: httpx.Response(500))
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    assert server.publicar_borrador(b["id"])["publicado"] is False
    assert llamadas == []


def test_publica_una_sola_vez(monkeypatch):
    _, llamadas = falso(monkeypatch, lambda r: httpx.Response(201, json={"id": "abc"}))
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    assert server.publicar_borrador(b["id"], True) == {
        "publicado": True, "item_id": "abc", "fotos_con_error": []}
    with pytest.raises(server.ToolError):
        server.publicar_borrador(b["id"], True)
    posts = [r for r in llamadas if r.url.host == "connect.wallapop.com"]
    assert [r.url.path for r in posts] == ["/items", "/items/abc/images"]
    assert json.loads(posts[0].content)["item"]["price"] == {"cash_amount": 20, "currency": "EUR"}


def test_corte_deja_estado_incierto(monkeypatch):
    def corta(r):
        raise httpx.ReadTimeout("x")
    falso(monkeypatch, corta)
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    with pytest.raises(server.ToolError, match="mis_anuncios"):
        server.publicar_borrador(b["id"], True)
    assert server._almacen().ver(b["id"])["estado_publicacion"] == "incierto"


def test_rechazo_vuelve_a_borrador(monkeypatch):
    falso(monkeypatch, lambda r: httpx.Response(400, json={"code": "INVALID_IMAGE", "message": "m"}))
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    with pytest.raises(server.ToolError, match="INVALID_IMAGE"):
        server.publicar_borrador(b["id"], True)
    assert server._almacen().ver(b["id"])["estado_publicacion"] == "borrador"


def test_cambiar_precio_conserva_el_resto(monkeypatch):
    item = {"id": "a", "category_leaf_id": "1", "title": "t", "description": "d", "images": [],
            "price": {"cash_amount": 30, "currency": "EUR"}, "attributes": {"brand": "Sony"},
            "delivery": {"allowed_by_user": True, "max_weight_kg": 5}}
    _, llamadas = falso(monkeypatch, lambda r: httpx.Response(200, json=item)
                        if r.method == "GET" else httpx.Response(204))
    assert server.cambiar_precio("a", 25) == {"antes": 30, "ahora": 25}
    enviado = json.loads(llamadas[-1].content)["item"]
    assert enviado["price"]["cash_amount"] == 25 and enviado["attributes"] == {"brand": "Sony"}
    assert enviado["delivery"]["max_weight_kg"] == 5


def test_sin_conectar():
    assert server.estado_conexion()["conectado"] is False
    with pytest.raises(ErrorWallapop, match="login"):
        Tokens().acceso()


def test_revisar_borrador_local():
    b = server.Borrador(titulo="G733", descripcion="Lila sin abrir", precio=80)
    guardado = server.guardar_borrador(b)
    assert server.revisar_borrador(guardado["id"]) == {
        **guardado, "cuenta_pro_configurada": False,
    }
    assert server.listar_borradores()[0]["estado_publicacion"] == "borrador"
    with pytest.raises(server.ToolError):
        server.revisar_borrador(99)


def test_minimo_filtrado_respeta_envio():
    r = server.analizar_precios("G733", [
        server.Anuncio(precio=50, valoraciones=7, admite_envio=False),
        server.Anuncio(precio=60, admite_envio=True),
        server.Anuncio(precio=80, valoraciones=1, admite_envio=True),
    ], solo_con_envio=True, valoraciones_solo_para_minimo=True)
    assert r["todos"]["media"] == 70 and r["todos"]["minimo"] == 80
