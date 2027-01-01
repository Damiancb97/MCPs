from datetime import date
import sqlite3

import pytest
from pydantic import ValidationError

from ventas_comun import precios
from ventas_comun.almacen import Almacen
from ventas_comun.precios import Anuncio, analizar, beneficio, confianza, validar_url_http


def estudio(anuncios, **kw):
    return analizar(anuncios, {"sin_abrir"}, {"averiado"}, **kw)


@pytest.mark.parametrize("precio", [float("inf"), float("-inf"), float("nan"), "Infinity"])
def test_anuncio_rechaza_precios_no_finitos(precio):
    with pytest.raises(ValidationError, match="finite"):
        Anuncio(precio=precio)


def test_precios_filtra_y_separa():
    r = estudio([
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
    assert r["vendidos"] is None
    assert r["descartados"] == {
        "averiado": 1, "pocas_valoraciones": 1, "valoraciones_desconocidas": 1}


def test_descarta_duplicados_reservados_y_sin_envio():
    u = "https://es.wallapop.com/item/x-1"
    r = estudio([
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
    r = estudio([*normales, raro])
    alertas = r["alertas"]
    assert [a["titulo"] for a in alertas] == ["raro"] and len(alertas[0]["motivos"]) == 3
    assert r["todos"]["minimo"] == 600
    assert r["todos"]["atipicos_excluidos_minimo"] == 1


def test_minimo_excluye_anuncios_gancho():
    r = estudio([
        Anuncio(precio=1, valoraciones=50, titulo="Escucho ofertas"),
        Anuncio(precio=100, valoraciones=10, titulo="Normal 1"),
        Anuncio(precio=105, valoraciones=10, titulo="Normal 2"),
        Anuncio(precio=110, valoraciones=10, titulo="Normal 3"),
        Anuncio(precio=120, valoraciones=10, titulo="Normal 4"),
    ])
    assert r["todos"]["minimo"] == 100
    assert r["todos"]["minimo_titulo"] == "Normal 1"
    assert r["todos"]["anuncios_para_minimo"] == 4
    assert r["todos"]["atipicos_excluidos_minimo"] == 1
    assert any("60 %" in a for a in r["avisos"])

    pequeno = estudio([
        Anuncio(precio=1, valoraciones=50),
        Anuncio(precio=100, valoraciones=10),
        Anuncio(precio=110, valoraciones=10),
        Anuncio(precio=120, valoraciones=10),
    ])
    assert pequeno["todos"]["minimo"] == 1
    assert "atipicos_excluidos_minimo" not in pequeno["todos"]


def test_vendidos_se_separan_de_activos():
    r = estudio([
        Anuncio(precio=100, estado="buen_estado", valoraciones=5),
        Anuncio(precio=120, estado="buen_estado", valoraciones=5),
        Anuncio(precio=75, estado="buen_estado", valoraciones=12, vendido=True, titulo="Cerrado 1"),
        Anuncio(precio=85, estado="buen_estado", valoraciones=8, vendido=True, reservado=True),
        Anuncio(precio=20, estado="averiado", valoraciones=8, vendido=True),
    ])
    assert r["todos"]["anuncios"] == 2 and r["todos"]["minimo"] == 100
    assert r["vendidos"]["anuncios"] == 2 and r["vendidos"]["media"] == 80
    assert r["vendidos"]["minimo"] == 75 and r["vendidos"]["minimo_titulo"] == "Cerrado 1"
    assert r["descartados"] == {"averiado": 1}
    assert any("vendidos" in a for a in r["avisos"])


def test_solo_anuncios_vendidos():
    r = estudio([
        Anuncio(precio=50, valoraciones=5, vendido=True),
        Anuncio(precio=70, valoraciones=5, vendido=True),
    ])
    assert r["todos"] is None
    assert r["vendidos"]["media"] == 60 and r["vendidos"]["minimo"] == 50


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
    r = estudio([
        Anuncio(precio=100, valoraciones=1),
        Anuncio(precio=150, valoraciones=50, nota_vendedor=5, ventas_vendedor=60),
    ])
    assert r["todos"]["minimo"] == 100 and r["vendedores_fiables"]["minimo"] == 150
    assert r["confianza_vendedores"] == {"media": 1, "alta": 1}


def test_beneficio():
    r = beneficio(20, coste=4, envio=3, otros=1, comision_pct=10)
    assert r["beneficio"] == 10 and r["margen_pct"] == 50 and r["precio_para_no_perder"] == 8.89
    assert beneficio(10, 0)["rentabilidad_pct"] is None
    assert beneficio(5, 8)["beneficio"] == -3


def test_precios_sin_validos():
    assert estudio([Anuncio(precio=5, valoraciones=0)])["todos"] is None


def test_filtrar_solo_el_minimo_por_grupo():
    r = estudio([
        Anuncio(precio=40, estado="sin_abrir", valoraciones=0),
        Anuncio(precio=60, estado="sin_abrir", valoraciones=1),
        Anuncio(precio=80, estado="sin_abrir", valoraciones=2, titulo="Lila", url="https://x.es/a"),
        Anuncio(precio=100, estado="como_nuevo"),
        Anuncio(precio=10, valoraciones=20, reservado=True),
    ], min_valoraciones=2, valoraciones_solo_para_minimo=True)
    assert r["todos"]["media"] == 70
    assert "maximo" not in r["todos"]
    assert r["descartados"] == {"reservado": 1}
    nuevos = r["nuevos"]
    assert nuevos["anuncios"] == 3 and nuevos["anuncios_para_minimo"] == 1
    assert nuevos["media"] == 60 and nuevos["minimo"] == 80
    assert nuevos["minimo_titulo"] == "Lila" and nuevos["minimo_url"] == "https://x.es/a"
    assert nuevos["minimo_valoraciones"] == 2
    assert r["usados"]["media"] == 100 and r["usados"]["anuncios_para_minimo"] == 0
    assert r["usados"]["minimo"] is None and r["usados"]["minimo_url"] is None


def test_umbral_cero_admite_valoraciones_desconocidas():
    r = estudio([Anuncio(precio=15)], min_valoraciones=0)
    assert r["todos"]["minimo"] == 15


def test_historial_omite_maximo_de_estudios_anteriores(tmp_path, monkeypatch):
    monkeypatch.setenv("PRUEBA_DATOS", str(tmp_path))
    almacen = Almacen("prueba")
    grupo = {"media": 70, "minimo": 60, "maximo": 80}
    almacen.guardar_estudio("G733", {"todos": grupo, "nuevos": grupo, "usados": None})
    guardado = almacen.estudios("G733")[0]
    assert guardado["todos"] == guardado["nuevos"] == {"media": 70, "minimo": 60}
    assert guardado["usados"] is None


def test_almacen_no_reutiliza_ids_al_eliminar_y_migra_tablas_antiguas(tmp_path, monkeypatch):
    monkeypatch.setenv("PRUEBA_DATOS", str(tmp_path))
    # Simula una BD antigua sin AUTOINCREMENT con un borrador existente.
    db = tmp_path / "ventas.db"
    with sqlite3.connect(db) as c:
        c.execute(
            "CREATE TABLE borradores (id INTEGER PRIMARY KEY, datos TEXT NOT NULL,"
            " estado TEXT NOT NULL DEFAULT 'borrador', item_id TEXT, actualizado TEXT NOT NULL)"
        )
        c.execute(
            "INSERT INTO borradores (id, datos, actualizado) VALUES (1, '{\"titulo\":\"Antiguo\"}', '2026-01-01')"
        )

    almacen = Almacen("prueba")
    eliminado = almacen.eliminar(1)
    assert eliminado["id"] == 1

    # Tras borrar el 1, el siguiente borrador debe recibir el ID 2 y nunca reutilizar el 1.
    nuevo = almacen.crear({"titulo": "Nuevo", "precio": 20})
    assert nuevo["id"] == 2

    # Repetir la eliminación del 1 falla sin tocar el nuevo borrador.
    with pytest.raises(ValueError, match="No existe el borrador 1"):
        almacen.eliminar(1)
    assert [x["id"] for x in almacen.listar()] == [2]


def test_almacen_listar_actualizar_y_eliminar(tmp_path, monkeypatch):
    monkeypatch.setenv("PRUEBA_DATOS", str(tmp_path))
    almacen = Almacen("prueba")
    a = almacen.crear({"titulo": "Uno", "precio": 10})
    b = almacen.crear({"titulo": "Dos", "precio": 20})
    almacen.actualizar_estado(b["id"], "publicado", item_id="item-2")

    assert [x["id"] for x in almacen.listar("borrador")] == [a["id"]]
    assert [x["id"] for x in almacen.listar("publicado")] == [b["id"]]

    almacen.cambiar_estado(a["id"], "borrador", "publicando")
    with pytest.raises(ValueError, match="publicándose"):
        almacen.eliminar(a["id"])

    almacen.cambiar_estado(a["id"], "publicando", "borrador", limpiar_item_id=True)
    eliminado = almacen.eliminar(a["id"])
    assert eliminado["id"] == a["id"]
    assert [x["id"] for x in almacen.listar()] == [b["id"]]


def test_validar_url_http():
    assert validar_url_http("https://www.eldorado.gg/oa/1", ("eldorado.gg",)) == "https://www.eldorado.gg/oa/1"
    for mala in ("https://", "http://localhost/test", "ftp://eldorado.gg/a", "https://eldorado.gg con espacio"):
        with pytest.raises(ValueError):
            validar_url_http(mala)
    with pytest.raises(ValueError, match="eldorado.gg"):
        validar_url_http("https://ejemplo.com/oa/1", ("eldorado.gg",))


def test_minimo_y_alertas_solo_usan_perfiles_elegibles():
    r = estudio([
        Anuncio(precio=40, valoraciones=2),
        *(Anuncio(precio=p, valoraciones=0) for p in (130, 140, 150, 160)),
    ], valoraciones_solo_para_minimo=True)
    assert r["todos"]["media"] == 124
    assert r["todos"]["minimo"] == 40
    assert not r["alertas"]


@pytest.mark.parametrize("puerto", ["abc", "-1", "65536", "0", ""])
def test_url_rechaza_puertos_invalidos(puerto):
    with pytest.raises(ValueError, match="puerto"):
        validar_url_http(f"https://eldorado.gg:{puerto}/oa/1")


@pytest.mark.parametrize("restos", ["sin_tabla", "vacia", "con_datos"])
def test_migracion_revierte_fallo_y_permite_reintentar(tmp_path, monkeypatch, restos):
    monkeypatch.setenv("PRUEBA_DATOS", str(tmp_path))
    with sqlite3.connect(tmp_path / "ventas.db") as c:
        c.execute("CREATE TABLE borradores (id INTEGER PRIMARY KEY, datos TEXT, estado TEXT,"
                  " item_id TEXT, actualizado TEXT)")
        c.execute("""INSERT INTO borradores VALUES (11, '{"titulo":"Original"}', 'publicado', 'abc', 'ayer')""")
        if restos != "sin_tabla":
            c.execute("CREATE TABLE borradores_nueva AS SELECT * FROM borradores WHERE 0")
            if restos == "con_datos":
                c.execute("INSERT INTO borradores_nueva SELECT * FROM borradores")
        c.commit()

        # Interrumpir después del DROP de la original, justo antes del cambio de nombre.
        def interrumpir(accion, *_):
            return sqlite3.SQLITE_DENY if accion == sqlite3.SQLITE_ALTER_TABLE else sqlite3.SQLITE_OK

        c.set_authorizer(interrumpir)
        with pytest.raises(sqlite3.DatabaseError):
            Almacen._asegurar_autoincrement(c)
        c.set_authorizer(None)
        assert c.execute("SELECT id, item_id FROM borradores").fetchall() == [(11, "abc")]
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='borradores_migracion'").fetchone()

    almacen = Almacen("prueba")
    assert almacen.ver(11) == {
        "id": 11, "titulo": "Original", "estado_publicacion": "publicado",
        "item_id": "abc", "actualizado": "ayer",
    }
    almacen.eliminar(11)
    assert almacen.crear({"titulo": "Nuevo"})["id"] == 12
    with sqlite3.connect(tmp_path / "ventas.db") as c:
        if restos == "con_datos":
            assert c.execute("SELECT id FROM borradores_nueva").fetchall() == [(11,)]
        else:
            assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='borradores_nueva'").fetchone()


def test_migracion_estudios_y_borradores_es_atomica(tmp_path, monkeypatch):
    monkeypatch.setenv("PRUEBA_DATOS", str(tmp_path))
    db = tmp_path / "ventas.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE borradores (id INTEGER PRIMARY KEY, datos TEXT, estado TEXT,"
                  " item_id TEXT, actualizado TEXT)")
        c.execute("CREATE TABLE estudios (id INTEGER PRIMARY KEY, producto TEXT, resumen TEXT, fecha TEXT)")
        c.execute("""INSERT INTO estudios VALUES (15, 'LoL', '{"media":52}', 'ayer')""")
        c.execute("""INSERT INTO borradores VALUES (11, '{"titulo":"Original"}', 'vendido', 'abc', 'ayer')""")
        c.commit()

        def interrumpir(accion, tabla, *_):
            if accion == sqlite3.SQLITE_INSERT and tabla == "estudios_migracion":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        c.set_authorizer(interrumpir)
        with pytest.raises(sqlite3.DatabaseError):
            Almacen._asegurar_autoincrement(c)
        c.set_authorizer(None)
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE sql LIKE '%AUTOINCREMENT%'").fetchall()
        assert c.execute("SELECT id FROM estudios").fetchall() == [(15,)]
        assert c.execute("SELECT id FROM borradores").fetchall() == [(11,)]

    almacen = Almacen("prueba")
    assert almacen.estudios("LoL") == [{"producto": "LoL", "fecha": "ayer", "media": 52}]
    assert almacen.ver(11)["estado_publicacion"] == "vendido"
    with sqlite3.connect(db) as c:
        c.execute("DELETE FROM estudios")
    Almacen("prueba").guardar_estudio("LoL", {"media": 55})
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT id FROM estudios").fetchall() == [(16,)]


@pytest.mark.parametrize("valor", [float("inf"), float("-inf"), float("nan")])
def test_anuncio_rechaza_infinito_y_nan(valor):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Anuncio(precio=valor)
