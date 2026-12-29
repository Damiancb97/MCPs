import json
import stat
from datetime import date

import httpx
import pytest

from wallapop_mcp import server
from wallapop_mcp.almacen import Almacen
from wallapop_mcp.api import ErrorWallapop, Tokens, Wallapop
from wallapop_mcp import precios
from wallapop_mcp.precios import Anuncio, analizar, beneficio, confianza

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


def test_precios_filtra_y_separa():
    r = analizar([
        Anuncio(precio=200, estado="averiado", valoraciones=4),
        Anuncio(precio=300, estado="como_nuevo", valoraciones=0),
        Anuncio(precio=350, estado="como_nuevo"),
        Anuncio(precio=450, estado="buen_estado", valoraciones=9, titulo="barata"),
        Anuncio(precio=550, estado="como_nuevo", valoraciones=8),
        Anuncio(precio=650, estado="buen_estado", valoraciones=30, con_extras=True),
        Anuncio(precio=700, estado="sin_abrir", valoraciones=58),
    ])
    assert r["usados"]["media"] == 500 and r["usados"]["minimo_titulo"] == "barata"
    assert r["usados_con_extras"]["anuncios"] == 1 and r["nuevos"]["media"] == 700
    assert r["todos"]["minimo"] == 450
    assert r["descartados"] == {
        "averiado": 1, "pocas_valoraciones": 1, "valoraciones_desconocidas": 1}


def test_descarta_duplicados_reservados_y_sin_envio():
    u = "https://es.wallapop.com/item/x-1"
    r = analizar([
        Anuncio(precio=10, valoraciones=5, admite_envio=True, url=u),
        Anuncio(precio=10, valoraciones=5, admite_envio=True, url=u + "?ref=a"),
        Anuncio(precio=20, valoraciones=5, admite_envio=True, reservado=True),
        Anuncio(precio=30, valoraciones=5, admite_envio=False),
        Anuncio(precio=30, valoraciones=5),
    ], solo_con_envio=True)
    assert r["todos"]["anuncios"] == 1
    assert r["descartados"] == {"duplicado": 1, "reservado": 1, "sin_envio": 2}


def test_alertas():
    normales = [Anuncio(precio=600, valoraciones=20, nota_vendedor=4.9) for _ in range(5)]
    raro = Anuncio(precio=250, valoraciones=1, nota_vendedor=3, titulo="raro",
                   vendedor_desde=date.today().year)
    alertas = analizar([*normales, raro])["alertas"]
    assert [a["titulo"] for a in alertas] == ["raro"] and len(alertas[0]["motivos"]) == 3


@pytest.mark.parametrize("datos,esperada", [
    ({}, "desconocida"),
    ({"valoraciones": 30, "nota_vendedor": 4.9, "ventas_vendedor": 40, "vendedor_desde": 2018}, "alta"),
    ({"valoraciones": 30, "nota_vendedor": 4.9, "ventas_vendedor": 1}, "media"),
    ({"valoraciones": 4, "nota_vendedor": 5}, "media"),
    ({"valoraciones": 30, "nota_vendedor": 3.5}, "baja"),
    ({"valoraciones": 0}, "baja"),
    ({"valoraciones": 1, "nota_vendedor": 5, "vendedor_desde": date.today().year}, "baja"),
])
def test_confianza(datos, esperada):
    assert confianza(Anuncio(precio=10, **datos)) == esperada


@pytest.mark.parametrize("hoy,nueva", [(date(2027, 1, 5), True), (date(2027, 9, 1), False)])
def test_cuenta_nueva_al_cambiar_de_ano(monkeypatch, hoy, nueva):
    class Reloj(date):
        @classmethod
        def today(cls):
            return hoy
    monkeypatch.setattr(precios, "date", Reloj)
    assert precios._cuenta_nueva(Anuncio(precio=10, vendedor_desde=2026)) is nueva


def test_minimo_de_vendedores_fiables():
    r = analizar([
        Anuncio(precio=100, valoraciones=1),
        Anuncio(precio=150, valoraciones=50, nota_vendedor=5, ventas_vendedor=60),
    ])
    assert r["todos"]["minimo"] == 100 and r["vendedores_fiables"]["minimo"] == 150
    assert r["confianza_vendedores"] == {"media": 1, "alta": 1}


def test_compara_mercados():
    r = analizar([
        Anuncio(precio=50, valoraciones=5, estado="buen_estado"),
        Anuncio(precio=70, valoraciones=5, estado="como_nuevo"),
        Anuncio(precio=40, valoraciones=5, estado="buen_estado", mercado="vinted"),
        Anuncio(precio=90, valoraciones=5, estado="nuevo_con_etiquetas", mercado="vinted"),
    ])
    assert r["por_mercado"]["wallapop"]["usados"]["media"] == 60
    assert r["por_mercado"]["vinted"]["usados"]["media"] == 40
    assert r["por_mercado"]["vinted"]["nuevos"]["media"] == 90
    assert analizar([Anuncio(precio=5, valoraciones=5)])["por_mercado"] is None


def test_beneficio():
    r = beneficio(20, coste=4, envio=3, otros=1, comision_pct=10)
    assert r["beneficio"] == 10 and r["margen_pct"] == 50 and r["precio_para_no_perder"] == 8.89
    assert beneficio(10, 0)["rentabilidad_pct"] is None
    assert beneficio(5, 8)["beneficio"] == -3


def test_borrador_de_vinted_no_se_publica(monkeypatch):
    _, llamadas = falso(monkeypatch, lambda r: httpx.Response(500))
    largo = {**COMPLETO, "titulo": "x" * 80}
    with pytest.raises(ValueError, match="admite 50"):
        server.Borrador(**largo)
    b = server.guardar_borrador(server.Borrador(**largo, mercado="vinted", talla="M"))
    assert "como_publicarlo" in b
    with pytest.raises(server.ToolError, match="a mano"):
        server.publicar_borrador(b["id"], True)
    server.guardar_borrador(server.Borrador(**COMPLETO))
    assert [x["talla"] for x in server.listar_borradores("vinted")] == ["M"]
    assert llamadas == []


def test_borrador_antiguo_sin_mercado_sigue_valiendo():
    b = Almacen().crear(COMPLETO)
    assert server.publicar_borrador(b["id"])["vista_previa"]["mercado"] == "wallapop"
    assert len(server.listar_borradores("wallapop")) == 1


def test_precios_sin_validos():
    assert analizar([Anuncio(precio=5, valoraciones=0)])["todos"] is None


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
    assert Almacen().ver(b["id"])["estado_publicacion"] == "incierto"


def test_rechazo_vuelve_a_borrador(monkeypatch):
    falso(monkeypatch, lambda r: httpx.Response(400, json={"code": "INVALID_IMAGE", "message": "m"}))
    b = server.guardar_borrador(server.Borrador(**COMPLETO))
    with pytest.raises(server.ToolError, match="INVALID_IMAGE"):
        server.publicar_borrador(b["id"], True)
    assert Almacen().ver(b["id"])["estado_publicacion"] == "borrador"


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
