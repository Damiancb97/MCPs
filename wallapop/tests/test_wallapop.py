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


def test_publica_una_sola_vez_y_envia_hashtags(monkeypatch):
    _, llamadas = falso(monkeypatch, lambda r: httpx.Response(201, json={"id": "abc"}))
    datos = {**COMPLETO, "hashtags": [" #impresion3d ", "decoracion", "impresion3d", " "]}
    b = server.guardar_borrador(server.Borrador(**datos))
    assert b["hashtags"] == ["impresion3d", "decoracion"]
    assert server.publicar_borrador(b["id"], True) == {
        "publicado": True, "item_id": "abc", "fotos_con_error": []}
    with pytest.raises(server.ToolError):
        server.publicar_borrador(b["id"], True)
    posts = [r for r in llamadas if r.url.host == "connect.wallapop.com"]
    assert [r.url.path for r in posts] == ["/items", "/items/abc/images"]
    enviado = json.loads(posts[0].content)["item"]
    assert enviado["price"] == {"cash_amount": 20, "currency": "EUR"}
    assert enviado["hashtags"] == ["impresion3d", "decoracion"]


def test_corte_deja_estado_incierto_y_se_resuelve(monkeypatch):
    def corta(r):
        raise httpx.ReadTimeout("x")
    falso(monkeypatch, corta)
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    with pytest.raises(server.ToolError, match="mis_anuncios"):
        server.publicar_borrador(b["id"], True)
    assert server._almacen().ver(b["id"])["estado_publicacion"] == "incierto"
    assert [x["id"] for x in server.listar_borradores("incierto")] == [b["id"]]

    # Si publicado=True falta el item_id, rechaza.
    with pytest.raises(server.ToolError, match="item_id"):
        server.resolver_borrador_incierto(b["id"], publicado=True)

    # Si no se publicó, vuelve a borrador y se puede volver a editar.
    devuelto = server.resolver_borrador_incierto(b["id"], publicado=False)
    assert devuelto["estado_publicacion"] == "borrador" and devuelto["item_id"] is None
    server.guardar_borrador(server.Borrador(**{**COMPLETO, "precio": 18}), b["id"])

    # No permite resolver un borrador que no está en incierto.
    with pytest.raises(server.ToolError, match="incierto"):
        server.resolver_borrador_incierto(b["id"], publicado=False)

    # Nuevo corte -> se resuelve como publicado con item_id.
    with pytest.raises(server.ToolError, match="mis_anuncios"):
        server.publicar_borrador(b["id"], True)
    resuelto = server.resolver_borrador_incierto(b["id"], publicado=True, item_id="wp-99")
    assert resuelto["estado_publicacion"] == "publicado" and resuelto["item_id"] == "wp-99"


def test_rechazo_vuelve_a_borrador(monkeypatch):
    falso(monkeypatch, lambda r: httpx.Response(400, json={"code": "INVALID_IMAGE", "message": "m"}))
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    with pytest.raises(server.ToolError, match="INVALID_IMAGE"):
        server.publicar_borrador(b["id"], True)
    assert server._almacen().ver(b["id"])["estado_publicacion"] == "borrador"


def test_anadir_fotos_reintenta_y_respeta_orden(monkeypatch):
    def responder(r):
        if r.method == "GET":
            return httpx.Response(200, json={"id": "abc", "images": [{"id": "1"}, {"id": "2"}]})
        cuerpo = json.loads(r.content)
        if cuerpo["url"].endswith("mala.jpg"):
            return httpx.Response(400, json={"code": "BAD_IMAGE", "message": "grande"})
        return httpx.Response(201, json={})

    _, llamadas = falso(monkeypatch, responder)
    res = server.anadir_fotos("abc", ["https://x.es/3.jpg", "https://x.es/mala.jpg"])
    assert res["anadidas"] == [{"foto": "https://x.es/3.jpg", "orden": 2}]
    assert len(res["fotos_con_error"]) == 1 and res["fotos_con_error"][0]["orden"] == 3

    posts = [json.loads(r.content) for r in llamadas if r.method == "POST" and "/images" in r.url.path]
    assert posts == [
        {"url": "https://x.es/3.jpg", "order": 2},
        {"url": "https://x.es/mala.jpg", "order": 3},
    ]

    with pytest.raises(server.ToolError, match="http"):
        server.anadir_fotos("abc", ["ruta/local.jpg"])
    with pytest.raises(server.ToolError, match="10 fotos"):
        server.anadir_fotos("abc", ["https://x.es/a.jpg"] * 9)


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


def test_revisar_y_eliminar_borrador_local():
    b = server.Borrador(titulo="G733", descripcion="Lila sin abrir", precio=80)
    guardado = server.guardar_borrador(b)
    assert server.revisar_borrador(guardado["id"]) == {
        **guardado, "cuenta_pro_configurada": False,
    }
    assert server.listar_borradores("borrador")[0]["estado_publicacion"] == "borrador"
    assert server.listar_borradores("publicado") == []

    borrado = server.eliminar_borrador(guardado["id"])
    assert borrado == {"eliminado": True, "id": guardado["id"], "titulo": "G733"}
    assert server.listar_borradores() == []

    with pytest.raises(server.ToolError):
        server.revisar_borrador(99)
    with pytest.raises(server.ToolError):
        server.eliminar_borrador(99)


def test_minimo_filtrado_respeta_envio():
    r = server.analizar_precios("G733", [
        server.Anuncio(precio=50, valoraciones=7, admite_envio=False),
        server.Anuncio(precio=60, admite_envio=True),
        server.Anuncio(precio=80, valoraciones=1, admite_envio=True),
    ], solo_con_envio=True, valoraciones_solo_para_minimo=True)
    assert r["todos"]["media"] == 70 and r["todos"]["minimo"] == 80


def test_solo_vendidos_guarda_estudio():
    r = server.analizar_precios("G733", [
        server.Anuncio(precio=65, valoraciones=5, vendido=True),
        server.Anuncio(precio=75, valoraciones=5, vendido=True),
    ])
    assert r["todos"] is None and r["vendidos"]["media"] == 70
    assert server.historial_precios("G733")[0]["vendidos"]["minimo"] == 65


@pytest.mark.parametrize("url", ["https://", "https://user:pass@x.es/1.jpg", "https://x.es:65536/1.jpg"])
def test_fotos_invalidas_bloquean_publicacion_y_subida_antes_de_llamar_api(monkeypatch, url):
    _, llamadas = falso(monkeypatch, lambda req: pytest.fail("No debe llamar a la API"))
    fotos = ["https://x.es/1.jpg", url]
    b = server.Borrador(**{**COMPLETO, "fotos": fotos})
    guardado = server.guardar_borrador(b)
    assert any("fotos" in campo for campo in guardado["falta_para_publicar_por_api"])
    with pytest.raises(server.ToolError, match="fotos"):
        server.publicar_borrador(guardado["id"], confirmado=True)
    with pytest.raises(server.ToolError):
        server.anadir_fotos("abc", fotos)
    assert llamadas == []


@pytest.mark.parametrize("malo", ["../../users/me#", "a/b", "..", ".", "id?x=1", "id con espacio", ""])
def test_ids_con_rutas_o_caracteres_invalidos_se_rechazan(monkeypatch, malo):
    w, llamadas = falso(monkeypatch, lambda req: pytest.fail("No debe llamar a Wallapop"))
    with pytest.raises(ErrorWallapop, match="no es válido"):
        w.atributos(malo)
    with pytest.raises(ErrorWallapop, match="no es válido"):
        w.ver(malo)
    with pytest.raises(ErrorWallapop, match="no es válido"):
        w.anadir_foto(malo, "https://x.es/1.jpg", 1)
    with pytest.raises(ErrorWallapop, match="no es válido"):
        w.cambiar_precio(malo, 25)
    with pytest.raises(ErrorWallapop, match="no es válido"):
        w.accion(malo, "sold")
    assert llamadas == []
