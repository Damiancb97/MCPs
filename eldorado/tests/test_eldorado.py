import pytest
from pydantic import ValidationError

from eldorado_mcp import precios as eldorado_precios
from eldorado_mcp import server
from eldorado_mcp.precios import AnuncioCuenta, CuentaObjetivo, confianza, normalizar_rango
from eldorado_mcp.server import Borrador


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    monkeypatch.setenv("ELDORADO_MCP_DATOS", str(tmp_path))


@pytest.mark.parametrize("entrada,esperado", [
    ("Diamante IV", "Diamond IV"),
    ("diamond 4", "Diamond IV"),
    ("D4", "Diamond IV"),
    ("esmeralda 2", "Emerald II"),
    ("Plat 1", "Platinum I"),
    ("maestro", "Master"),
    ("sin rango", "Unranked"),
    ("Ascendant 2", "Ascendant 2"),
    ("   ", None),
    (None, None),
])
def test_normalizar_rango(entrada, esperado):
    assert normalizar_rango(entrada) == esperado


@pytest.mark.parametrize("datos,esperada", [
    ({}, "desconocida"),
    ({"valoraciones": 150, "nota_vendedor_pct": 99.5}, "alta"),
    ({"valoraciones": 10, "nota_vendedor_pct": 100}, "media"),
    ({"valoraciones": 50, "nota_vendedor_pct": 95}, "media"),
    ({"valoraciones": 50, "nota_vendedor_pct": 88}, "baja"),
    ({"valoraciones": 0, "nota_vendedor_pct": 0}, "baja"),
])
def test_confianza_eldorado(datos, esperada):
    assert confianza(AnuncioCuenta(precio=50, **datos)) == esperada


def test_analizar_cuentas_filtra_agrupa_correo_extras_y_guarda_historial():
    r = server.analizar_precios("LoL Diamond IV EUW", [
        AnuncioCuenta(
            precio=45, servidor="euw", rango="D4", skins=55, esencia_azul=60000,
            tipo_correo="og_email", entrega_instantanea=True, valoraciones=100, nota_vendedor_pct=99.9,
            titulo="D4 55 skins", url="https://www.eldorado.gg/oa/1",
        ),
        AnuncioCuenta(
            precio=45, servidor="EUW", rango="Diamond IV", valoraciones=100,
            url="https://www.eldorado.gg/oa/1?utm=1",
        ),
        AnuncioCuenta(
            precio=55, servidor="EUW", rango="Diamante 4", skins=70, con_extras=True,
            tipo_correo="acceso_completo", entrega_instantanea=False, valoraciones=30, nota_vendedor_pct=98,
        ),
        AnuncioCuenta(
            precio=65, servidor="EUW", rango="Diamond IV", skins=50,
            tipo_correo="correo_sin_verificar", valoraciones=25, nota_vendedor_pct=99,
        ),
        AnuncioCuenta(
            precio=25, servidor="EUW", rango="unranked", valoraciones=15, nota_vendedor_pct=99,
        ),
        AnuncioCuenta(
            precio=50, servidor="NA", rango="Diamond IV", valoraciones=50, nota_vendedor_pct=100,
        ),
        AnuncioCuenta(
            precio=48, servidor="EUW", rango="Diamond IV", valoraciones=50, vendido=True,
        ),
    ], servidor="euw")

    assert r["moneda"] == "EUR"
    assert r["descartados"] == {"duplicado": 1, "otro_servidor": 1}
    assert r["todos"]["anuncios"] == 4 and r["todos"]["minimo"] == 25
    assert r["sin_extras"]["anuncios"] == 3 and r["con_extras"]["media"] == 55
    assert r["unranked"]["anuncios"] == 1 and r["unranked"]["media"] == 25
    assert r["rankeadas"]["anuncios"] == 3 and r["por_rango"]["Diamond IV"]["anuncios"] == 3
    assert r["por_tipo_correo"]["og_email"]["minimo"] == 45
    assert r["por_tipo_correo"]["acceso_completo"]["minimo"] == 55
    assert r["por_tipo_correo"]["correo_sin_verificar"]["minimo"] == 65
    assert r["entrega_instantanea"]["minimo"] == 45
    assert r["vendedores_fiables"]["anuncios"] == 3
    assert r["vendidos"]["anuncios"] == 1 and r["vendidos"]["media"] == 48
    assert server.historial_precios("Diamond IV")[0]["moneda"] == "EUR"


def test_rechaza_mezcla_monedas_y_convierte_con_tipo_cambio():
    mixtos = [
        AnuncioCuenta(precio=40, moneda="EUR", servidor="EUW", rango="D4", valoraciones=50),
        AnuncioCuenta(precio=100, moneda="USD", servidor="EUW", rango="D4", valoraciones=50),
    ]
    with pytest.raises(server.ToolError, match="monedas"):
        server.analizar_precios("LoL D4", mixtos)
    assert server.historial_precios("LoL D4") == []

    convertido = server.analizar_precios(
        "LoL D4", mixtos, moneda_objetivo="EUR", tipo_cambio_usd_eur=0.92
    )
    assert convertido["moneda"] == "EUR"
    assert convertido["todos"]["media"] == 66.0  # (40 + 92) / 2
    assert convertido["tipo_cambio_usd_eur"] == 0.92


def test_rechaza_mezcla_juegos_sin_filtro():
    anuncios = [
        AnuncioCuenta(precio=45, juego="League of Legends", servidor="EUW", rango="Diamond IV", valoraciones=50),
        AnuncioCuenta(precio=60, juego="Valorant", servidor="EUW", rango="Diamond IV", valoraciones=50),
    ]
    with pytest.raises(server.ToolError, match="videojuegos"):
        server.analizar_precios("Diamond", anuncios)

    filtrado = server.analizar_precios("LoL Diamond", anuncios, juego="League of Legends")
    assert filtrado["juego"] == "League of Legends"
    assert filtrado["todos"]["anuncios"] == 1 and filtrado["descartados"] == {"otro_juego": 1}


def test_minimo_excluye_gancho():
    r = server.analizar_precios("LoL D4", [
        AnuncioCuenta(precio=5, moneda="EUR", servidor="EUW", rango="D4", valoraciones=50, titulo="Gancho"),
        AnuncioCuenta(precio=45, moneda="EUR", servidor="EUW", rango="D4", valoraciones=50),
        AnuncioCuenta(precio=50, moneda="EUR", servidor="EUW", rango="D4", valoraciones=50),
        AnuncioCuenta(precio=52, moneda="EUR", servidor="EUW", rango="D4", valoraciones=50),
        AnuncioCuenta(precio=55, moneda="EUR", servidor="EUW", rango="D4", valoraciones=50),
    ])
    assert r["todos"]["minimo"] == 45
    assert r["todos"]["atipicos_excluidos_minimo"] == 1
    assert any("60 %" in a for a in r["avisos"])


def test_valorar_cuenta_filtra_por_similitud_y_excluye_1200_skins():
    cuenta = CuentaObjetivo(
        juego="League of Legends", servidor="euw", rango="Diamante 4", cola="solo/duo",
        skins=60, campeones=85, esencia_azul=60000, rp=0, tipo_correo="acceso_completo", moneda="EUR",
    )
    anuncios = [
        AnuncioCuenta(
            precio=40, servidor="EUW", rango="Diamond IV", cola="Solo/Duo", skins=60, campeones=84,
            esencia_azul=58000, rp=0, tipo_correo="acceso_completo", valoraciones=80, nota_vendedor_pct=99.5,
            titulo="Muy parecida",
        ),
        AnuncioCuenta(
            precio=50, servidor="EUW", rango="Diamond IV", cola="Solo/Duo", skins=74, campeones=87,
            esencia_azul=55000, rp=0, tipo_correo="acceso_completo", valoraciones=200, nota_vendedor_pct=100,
            titulo="Cercana 74 skins",
        ),
        AnuncioCuenta(
            precio=400, servidor="EUW", rango="Diamond IV", cola="Solo/Duo", skins=1200,
            valoraciones=100, nota_vendedor_pct=100, titulo="Ballena 1200 skins",
        ),
        AnuncioCuenta(
            precio=35, servidor="EUW", rango="Diamond IV", cola="Flex", skins=60,
            valoraciones=100, nota_vendedor_pct=100, titulo="Cola Flex",
        ),
        AnuncioCuenta(
            precio=90, juego="Valorant", servidor="EUW", rango="Diamond IV", skins=60,
            valoraciones=100, nota_vendedor_pct=100, titulo="Otro juego",
        ),
    ]
    res = server.valorar_cuenta(cuenta, anuncios, coste=10, metodo_retirada="sepa")
    assert res["activos"]["anuncios"] == 2
    assert res["activos"]["media"] == 45.0
    assert res["precio_recomendado"] == 45.0
    assert res["rango_recomendado"] == {"minimo": 42.5, "maximo": 45.0}
    assert res["descartados"] == {"skins_muy_distintas": 1, "otra_cola": 1, "otro_juego": 1}
    assert res["comparables_mas_cercanos"][0]["titulo"] == "Muy parecida"
    assert res["beneficio_estimado"]["retirable"] is True
    assert len(server.historial_precios("Diamond IV")) == 1


def test_comisiones_ceiling_minimos_y_conversion_usd_eur():
    # Redondeo al céntimo superior: 10.01 * 0.15 = 1.5015 -> 1.51 (no 1.50).
    c = server.calcular_beneficio(10.01, coste=0, moneda="USD", metodo_retirada="ninguno")
    assert c["comision_eldorado"] == 1.51
    assert c["saldo_eldorado"] == 8.50

    # Venta de 5 USD por SEPA no alcanza el mínimo oficial de 10 USD -> nunca devuelve neto negativo.
    bajo = server.calcular_beneficio(5, coste=0, moneda="USD", metodo_retirada="sepa")
    assert bajo["saldo_eldorado"] == 4.25
    assert bajo["minimo_retirada"] == 10.0
    assert bajo["retirable"] is False
    assert bajo["neto_al_retirar"] is None
    assert bajo["falta_para_minimo_retirada"] == 5.75

    # En EUR convierte el cargo fijo (5 USD -> 4.60 EUR) y el mínimo (10 USD -> 9.20 EUR).
    eur = server.calcular_beneficio(
        50, coste=10, moneda="EUR", metodo_retirada="sepa", tipo_cambio_usd_eur=0.92
    )
    assert eur["comision_eldorado"] == 7.50
    assert eur["saldo_eldorado"] == 42.50
    assert eur["minimo_retirada"] == 9.20
    assert eur["comision_retirada_orientativa"] == 6.30  # ceil(42.50 * 0.04 + 4.60)
    assert eur["neto_al_retirar"] == 36.20
    assert eur["beneficio_al_retirar"] == 26.20

    # Comprueba matemáticamente que al precio_para_no_perder nunca se pierde ni 1 céntimo.
    p_min_saldo = eur["precio_para_no_perder_en_saldo"]
    assert server.calcular_beneficio(p_min_saldo, coste=10, moneda="EUR", metodo_retirada="ninguno")[
        "beneficio_en_saldo"
    ] >= 0
    p_min_ret = eur["precio_para_no_perder_al_retirar"]
    check_ret = server.calcular_beneficio(
        p_min_ret, coste=10, moneda="EUR", metodo_retirada="sepa", tipo_cambio_usd_eur=0.92
    )
    assert check_ret["retirable"] is True and check_ret["beneficio_al_retirar"] >= 0


@pytest.mark.parametrize("campo_extra", [
    {"detalles_extra": {"contraseña_cuenta": "abc"}},
    {"detalles_extra": {"correo": "datos"}},
    {"detalles_extra": {"email_recuperacion": "algo"}},
    {"detalles_extra": {"mi_pass": "1234"}},
    {"detalles_extra": {"nota": "escribir a test@ejemplo.com"}},
    {"descripcion": "Cuenta D4 EUW con 60 skins. correo: cuenta@gmail.com"},
    {"descripcion": "Cuenta D4 EUW con 60 skins. contraseña: MiPassword123"},
    {"titulo": "D4 EUW login: miusuario123"},
])
def test_borrador_bloquea_credenciales_y_correos(campo_extra):
    base = dict(
        titulo="EUW Diamond IV 60 skins",
        descripcion="Cuenta subida a mano con 60k BE y 60 skins.",
        precio=49,
    )
    base.update(campo_extra)
    with pytest.raises(ValidationError):
        Borrador(**base)


def test_borrador_permite_battle_pass_y_limita_detalles_extra():
    b = Borrador(
        titulo="EUW Diamond IV 60 skins",
        descripcion="Cuenta subida a mano, incluye correo original de creación.",
        precio=49,
        detalles_extra={"battle_pass": True, "temporada": "S16"},
    )
    assert b.detalles_extra["battle_pass"] is True

    with pytest.raises(ValidationError, match="15 campos"):
        Borrador(
            titulo="EUW Diamond IV 60 skins",
            descripcion="Cuenta subida a mano con 60 skins.",
            precio=49,
            detalles_extra={f"campo_{i}": i for i in range(16)},
        )


def test_ciclo_borradores_eldorado_y_urls_estrictas():
    b = Borrador(
        titulo="EUW Diamond IV | 60 Skins | 60K BE | 0 RP",
        descripcion="Cuenta League of Legends en EUW, rango Diamante IV, 60 skins y 60.000 BE.",
        precio=49,
        servidor="euw",
        rango="Diamante 4",
        cola="solo/duo",
        skins=60,
        esencia_azul=60000,
        rp=0,
    )
    guardado = server.guardar_borrador(b)
    assert guardado["servidor"] == "EUW" and guardado["rango"] == "Diamond IV"
    assert guardado["falta_por_decidir"] == ["tipo_correo", "tiempo_entrega"]
    assert server.revisar_borrador(guardado["id"]) == guardado

    actualizado = server.guardar_borrador(
        b.model_copy(update={"precio": 52, "tipo_correo": "og_email", "entrega_instantanea": True}),
        guardado["id"],
    )
    assert actualizado["falta_por_decidir"] == []

    for mala in ("https://", "https://ejemplo.com/oferta", "no-es-url"):
        with pytest.raises(server.ToolError):
            server.marcar_borrador(guardado["id"], "publicado", url=mala)

    pub = server.marcar_borrador(
        guardado["id"], "publicado",
        url="https://www.eldorado.gg/league-of-legends-accounts-for-sale/oa/ejemplo",
    )
    assert pub["estado_publicacion"] == "publicado"
    assert [x["id"] for x in server.listar_borradores("publicado")] == [guardado["id"]]

    server.eliminar_borrador(guardado["id"])
    # El siguiente borrador nunca reutiliza el ID eliminado.
    segundo = server.guardar_borrador(b)
    assert segundo["id"] == guardado["id"] + 1
    with pytest.raises(server.ToolError):
        server.eliminar_borrador(guardado["id"])


def test_no_usa_funciones_privadas_de_comun():
    import inspect
    fuente = inspect.getsource(eldorado_precios)
    assert "._grupo" not in fuente


@pytest.mark.parametrize("extra", [
    {"juego": "prueba@example.invalid"},
    {"rango": "prueba@example.invalid"},
    {"servidor": "prueba@example.invalid"},
    {"detalles_extra": {"prueba@example.invalid": True}},
    {"detalles_extra": {"Riot ID: ejemplo": True}},
    {"skins_destacadas": ["prueba@example.invalid"]},
    {"tiempo_entrega": "correo: ejemplo"},
    {"tiempo_entrega": "  "},
    {"rango": "contraseña: ejemplo"},
])
def test_rechaza_datos_sensibles_o_vacios_incluso_al_editar(extra):
    b = Borrador(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=40)
    with pytest.raises(ValidationError):
        Borrador.model_validate({**b.model_dump(), **extra})
    original = server.guardar_borrador(b)
    with pytest.raises(server.ToolError):
        server.guardar_borrador(b.model_copy(update=extra), original["id"])
    assert server.revisar_borrador(original["id"]) == original


def test_marcar_publicado_exige_borrador_completo_y_revierte_url():
    b = Borrador(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=40)
    original = server.guardar_borrador(b)
    with pytest.raises(server.ToolError, match="servidor.*rango.*tipo_correo.*tiempo_entrega"):
        server.marcar_borrador(original["id"], "publicado", url="https://eldorado.gg/oa/1")
    assert server.revisar_borrador(original["id"]) == original


@pytest.mark.parametrize("url", [
    "https://eldorado.gg:invalido/oa/1", "https://eldorado.gg:65536/oa/1",
    "https://nombre:ejemplo@eldorado.gg/oa/1", "https://eldorado.gg/oa/1?token=ejemplo",
    "https://eldorado.gg/oa/1?ref=prueba%40example.invalid",
])
def test_marcar_no_persiste_url_invalida_o_sensible(url):
    b = Borrador(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=40,
                 servidor="EUW", rango="D4", tipo_correo="og_email", tiempo_entrega="1 h")
    original = server.guardar_borrador(b)
    with pytest.raises(server.ToolError):
        server.marcar_borrador(original["id"], "publicado", url=url)
    assert server.revisar_borrador(original["id"]) == original


def oferta(precio=40, **datos):
    return AnuncioCuenta(**{"precio": precio, "servidor": "EUW", "rango": "D4",
                            "valoraciones": 2, **datos})


def test_valorar_cuenta_d4_excluye_extras_incompletos_y_similitud_baja():
    objetivo = CuentaObjetivo(servidor="EUW", rango="D4", cola="Solo/Duo",
                              skins=60, esencia_azul=60000, rp=0)
    exacta = oferta(cola="Solo/Duo", skins=60, esencia_azul=60000, rp=0)
    r = server.valorar_cuenta(objetivo, [
        exacta, oferta(400, con_extras=True), oferta(450, skins_raras=True),
        oferta(300, cola="Solo/Duo", rp=0), oferta(250, skins=60, rp=0, cola="Flex"),
        oferta(200, cola="Solo/Duo", skins=60, rp=3000),
        oferta(150, cola="Solo/Duo", skins=95, rp=1800, esencia_azul=0),
    ])
    assert r["precio_recomendado"] == r["precio_venta_rapida"] == 40
    assert r["comparables_mas_cercanos"][0]["similitud_pct"] == 100
    assert r["descartados"] == {
        "extras_distintos": 2, "datos_incompletos": 1, "similitud_baja": 1,
        "otra_cola": 1, "rp_muy_distinto": 1,
    }
    assert r["activos"]["anuncios"] == 1
    assert r["beneficio_estimado"]["precio_venta"] == 40
    con_extras = objetivo.model_copy(update={"con_extras": True})
    r = server.valorar_cuenta(con_extras, [exacta, exacta.model_copy(update={"con_extras": True, "precio": 65})])
    assert r["precio_recomendado"] == 65


def test_datos_secundarios_desconocidos_reducen_cobertura():
    objetivo = CuentaObjetivo(servidor="EUW", rango="D4", skins=60, rp=0, esencia_azul=60000)
    r = server.valorar_cuenta(objetivo, [oferta(skins=60, rp=0)])
    comparable = r["comparables_mas_cercanos"][0]
    assert comparable["similitud_pct"] == 100
    assert comparable["cobertura_datos_pct"] == 67
    assert server.valorar_cuenta(objetivo, [oferta(400)])["precio_recomendado"] is None


@pytest.mark.parametrize("solo_minimo", [False, True])
def test_duplicados_despues_de_filtrar_y_sin_depender_del_orden(solo_minimo):
    cuenta = CuentaObjetivo(servidor="EUW", rango="D4")
    url = "https://www.eldorado.gg/oa/1"
    anuncios = [
        oferta(100, url=url, servidor="NA"),
        oferta(90, url=url + "?ref=2", valoraciones=None),
        oferta(40, url="https://eldorado.gg/es/oa/1#oferta", skins=60),
        oferta(60, url=url, valoraciones=2),
    ]
    opciones = {"valoraciones_solo_para_minimo": solo_minimo}
    for anuncios_ordenados in (anuncios, anuncios[::-1]):
        general = server.analizar_precios("D4", anuncios_ordenados, servidor="EUW", **opciones)
        concreto = server.valorar_cuenta(cuenta, anuncios_ordenados, **opciones)
        for grupo in (general["todos"], concreto["activos"]):
            assert grupo["anuncios"] == 1
            assert grupo["minimo"] == grupo["media"] == 40


def test_sin_resenas_no_alteran_minimo_pero_si_media():
    anuncios = [oferta(), *(oferta(p, valoraciones=0) for p in (130, 140, 150, 160))]
    opciones = {"valoraciones_solo_para_minimo": True}
    general = server.analizar_precios("D4", anuncios, **opciones)
    concreto = server.valorar_cuenta(CuentaObjetivo(servidor="EUW", rango="D4"), anuncios, **opciones)
    for r, grupo in [(general, "todos"), (concreto, "activos")]:
        assert r[grupo]["minimo"] == 40 and r[grupo]["media"] == 124
        assert all(a["precio"] != 40 for a in r["alertas"])


def test_conversion_despues_de_seleccionar_comparables():
    objetivo = CuentaObjetivo(servidor="EUW", rango="D4")
    descartados = [oferta(moneda="USD", servidor="NA"), oferta(moneda="USD", valoraciones=0),
                   oferta(moneda="USD", con_extras=True), oferta(moneda="USD", juego="Fortnite")]
    assert server.valorar_cuenta(objetivo, [oferta(), *descartados])["precio_recomendado"] == 40
    assert server.valorar_cuenta(objetivo, descartados)["activos"] is None
    mixtos = [oferta(), oferta(100, moneda="USD")]
    with pytest.raises(server.ToolError, match="monedas"):
        server.valorar_cuenta(objetivo, mixtos)
    assert server.valorar_cuenta(objetivo, mixtos, tipo_cambio_usd_eur=0.9)["precio_recomendado"] == 65


def test_vendido_no_es_precio_de_cierre():
    objetivo = CuentaObjetivo(servidor="EUW", rango="D4")
    vendidos = [oferta(p, vendido=True) for p in (180, 200, 220)]
    r = server.valorar_cuenta(objetivo, [oferta(), *vendidos])
    assert r["fuente_recomendacion"] == "activos" and r["precio_recomendado"] == 40
    assert r["vendidos"]["mediana"] == 200
    solo = server.valorar_cuenta(objetivo, vendidos)
    assert solo["fuente_recomendacion"] == "vendidos"
    assert any("no confirman el precio final" in aviso for aviso in solo["avisos"])


@pytest.mark.parametrize("juego,tarifa", [
    ("League of Legends", 15), ("Fortnite", 20), ("Grand Theft Auto 5", 30),
    ("GTA V", 30), ("Valorant", 10), ("Roblox Adopt Me", 15),
])
def test_comision_por_juego_y_preferencia_manual(juego, tarifa):
    objetivo = CuentaObjetivo(juego=juego, servidor="EUW", rango="D4")
    anuncios = [oferta(100, juego=juego)]
    r = server.valorar_cuenta(objetivo, anuncios)
    assert r["beneficio_estimado"]["comision_eldorado"] == tarifa
    assert server.calcular_beneficio(100, juego=juego)["comision_eldorado"] == tarifa
    assert server.calcular_beneficio(100, juego=juego, comision_venta_pct=0)["comision_eldorado"] == 0
    manual = server.valorar_cuenta(objetivo, anuncios, comision_venta_pct=7)
    assert manual["beneficio_estimado"]["comision_eldorado"] == 7


@pytest.mark.parametrize("campo", ["retirada_fija", "retirada_pct", "minimo_retirada"])
def test_sin_retirada_rechaza_cargos(campo):
    with pytest.raises(server.ToolError, match="ninguno"):
        server.calcular_beneficio(50, metodo_retirada="ninguno", **{campo: 5})


def test_retirada_btc_usdc_y_conversion():
    btc = server.calcular_beneficio(150, moneda="USD", metodo_retirada="btc")
    usdc = server.calcular_beneficio(150, moneda="USD", metodo_retirada="usdc")
    assert btc["retirable"] and btc["minimo_retirada"] == 100
    assert not usdc["retirable"] and usdc["minimo_retirada"] == 200
    assert usdc["falta_para_minimo_retirada"] == 72.50
    assert usdc["neto_al_retirar"] is None
    eur = server.calcular_beneficio(250, moneda="EUR", tipo_cambio_usd_eur=0.9, metodo_retirada="usdc")
    assert eur["retirable"] and eur["minimo_retirada"] == 180
    assert eur["comision_retirada_orientativa"] == 30.75
    with pytest.raises(server.ToolError, match="btc.*usdc"):
        server.calcular_beneficio(150, moneda="USD", metodo_retirada="crypto")


def test_sin_atributos_adicionales_no_se_inventa_similitud():
    r = server.valorar_cuenta(CuentaObjetivo(servidor="EUW", rango="D4"), [oferta()])
    assert r["comparables_mas_cercanos"][0]["similitud_pct"] is None
    assert r["precio_recomendado"] == 40


@pytest.mark.parametrize("criterios,cobertura", [
    ({}, 50), ({"rp": 0}, 33), ({"rp": 0, "cola": "Solo/Duo"}, 25),
])
def test_valoracion_admite_ofertas_con_skins_sin_rp_cola_ni_be(criterios, cobertura):
    cuenta = CuentaObjetivo(servidor="EUW", rango="D4", skins=60, esencia_azul=60000, **criterios)
    anuncios = [oferta(40 + i, skins=55 + i) for i in range(11)]
    r = server.valorar_cuenta(cuenta, anuncios)
    assert r["activos"]["anuncios"] == 11 and r["precio_recomendado"] == 45
    assert not r["descartados"]
    primero = r["comparables_mas_cercanos"][0]
    assert primero["cobertura_datos_pct"] == cobertura and primero["similitud_pct"] == 100
    assert primero["rp"] is None and primero["cola"] is None
    assert any("cobertura_datos_pct" in aviso for aviso in r["avisos"])


@pytest.mark.parametrize("vendido", [False, True])
def test_top_cinco_pondera_cobertura_sin_cambiar_la_muestra(vendido):
    cuenta = CuentaObjetivo(servidor="EUW", rango="D4", skins=60, esencia_azul=60000, rp=0)
    anuncios = [
        oferta(40, titulo="56 skins", skins=56, vendido=vendido),
        oferta(50, titulo="48 skins", skins=48, esencia_azul=60000, rp=0, vendido=vendido),
        oferta(60, titulo="30 skins", skins=30, esencia_azul=60000, rp=0, vendido=vendido),
        *(oferta(p, skins=55, vendido=vendido) for p in (90, 80, 70)),
    ]
    r = server.valorar_cuenta(cuenta, anuncios)
    top = r["comparables_mas_cercanos"]
    assert [a["precio"] for a in top] == [50, 40, 70, 80, 90]
    assert [(a["similitud_pct"], a["cobertura_datos_pct"]) for a in top[:2]] == [(89, 100), (93, 33)]
    assert r[r["fuente_recomendacion"]]["anuncios"] == 6
    assert r["precio_recomendado"] == 65
    assert r["descartados"] == {}


def test_empate_similitud_prioriza_cobertura_y_solo_duo_rechaza_flex():
    cuenta = CuentaObjetivo(servidor="EUW", rango="D4", skins=60, rp=0, cola="Solo/Duo")
    r = server.valorar_cuenta(cuenta, [
        oferta(40, skins=60), oferta(60, skins=60, rp=0, cola="Solo/Duo"),
        oferta(80, skins=60, cola="Flex"), oferta(50, skins=60, rp=0),
    ])
    assert r["descartados"] == {"otra_cola": 1}
    assert [a["precio"] for a in r["comparables_mas_cercanos"]] == [60, 50, 40]
    assert [a["cobertura_datos_pct"] for a in r["comparables_mas_cercanos"]] == [100, 67, 33]


@pytest.mark.parametrize("criterios", [{"rp": 1}, {"cola": "Flex"}])
def test_flex_y_rp_positivos_exigen_dato_en_anuncio(criterios):
    cuenta = CuentaObjetivo(servidor="EUW", rango="D4", skins=60, **criterios)
    r = server.valorar_cuenta(cuenta, [oferta(40, skins=60), oferta(60, skins=60, **criterios)])
    assert r["descartados"] == {"datos_incompletos": 1}
    assert r["precio_recomendado"] == 60


def test_comparables_y_alertas_siguen_la_fuente_de_recomendacion():
    objetivo = CuentaObjetivo(servidor="EUW", rango="D4", skins=60)
    vendidos = [oferta(60, vendido=True, titulo="Vendido", skins=60, nota_vendedor_pct=80)]
    r = server.valorar_cuenta(objetivo, vendidos)
    assert r["fuente_recomendacion"] == "vendidos"
    assert r["comparables_mas_cercanos"][0]["vendido"] is True
    assert r["alertas"][0]["titulo"] == "Vendido"
    mixto = server.valorar_cuenta(objetivo, [oferta(45, skins=60), *vendidos])
    assert not mixto["alertas"]
    assert [a["vendido"] for a in mixto["comparables_mas_cercanos"]] == [False]


@pytest.mark.parametrize("numero", [float("inf"), float("-inf"), float("nan")])
def test_modelos_y_herramientas_rechazan_no_finitos_sin_persistir(numero):
    with pytest.raises(ValidationError):
        AnuncioCuenta(precio=numero)
    with pytest.raises(ValidationError):
        Borrador(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=40,
                 detalles_extra={"dato": numero})
    cuenta = CuentaObjetivo(servidor="EUW", rango="D4")
    for campo in ("precio_venta", "coste", "tipo_cambio_usd_eur", "otros", "retirada_fija",
                  "retirada_pct", "minimo_retirada", "comision_venta_pct"):
        with pytest.raises(server.ToolError, match="finite"):
            server.calcular_beneficio(**{"precio_venta": 40, campo: numero})
    for campo in ("coste", "tipo_cambio_usd_eur", "comision_venta_pct"):
        with pytest.raises(server.ToolError, match="finite"):
            server.valorar_cuenta(cuenta, [oferta()], **{campo: numero})
    with pytest.raises(server.ToolError, match="finite"):
        server.analizar_precios("D4", [oferta()], tipo_cambio_usd_eur=numero)
    assert not server.historial_precios("")


@pytest.mark.parametrize("clave", ["riot_id", "RiotID", "riot id", "account_id", "Account-Id", "accountId"])
def test_identificadores_de_cuenta_sensibles(clave):
    with pytest.raises(ValidationError):
        Borrador(titulo="Ejemplo EUW", descripcion="Cuenta de prueba", precio=40,
                 detalles_extra={clave: "Ejemplo#EUW"})


@pytest.mark.parametrize("porcentaje,minimo", [(0, 20.01), (10, 22.24)])
def test_comision_personalizada_no_puede_consumir_el_saldo(porcentaje, minimo):
    opciones = dict(metodo_retirada="personalizado", retirada_fija=20, retirada_pct=porcentaje,
                    moneda="USD", comision_venta_pct=0)
    for saldo in (8.50, minimo - 0.01):
        r = server.calcular_beneficio(round(saldo, 2), **opciones)
        assert not r["retirable"]
        assert r["comision_retirada_orientativa"] is r["neto_al_retirar"] is r["beneficio_al_retirar"] is None
        assert r["minimo_efectivo_retirada"] == minimo
        assert r["falta_para_minimo_retirada"] == round(minimo - saldo, 2)
        assert r["precio_para_no_perder_al_retirar"] == minimo
    r = server.calcular_beneficio(minimo, **opciones)
    assert r["retirable"] and r["neto_al_retirar"] == 0.01


@pytest.mark.parametrize("desc", [
    "Cuenta D4 EUW pass\u200bword: secreto123",
    "Cuenta D4 EUW pass/user: abc/123",
    "Cuenta D4 EUW contraseña - MiClave123",
])
def test_borrador_bloquea_evasiones_con_caracteres_invisibles_y_guion(desc):
    with pytest.raises(ValidationError):
        Borrador(titulo="EUW Diamond IV 60 skins", descripcion=desc, precio=49)


@pytest.mark.parametrize("titulo", [
    "EUW D4 Battle Pass - Included",
    "EUW D4 Game Pass - Active",
    "EUW D4 Season Pass - Unlocked",
])
def test_borrador_permite_titulos_con_battle_pass_y_game_pass(titulo):
    b = Borrador(titulo=titulo, descripcion="Cuenta subida a mano con 60 skins.", precio=49)
    assert b.titulo == titulo
