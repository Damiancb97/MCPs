"""Estudio de precios y cálculo de beneficio, comunes a todos los mercados."""

from collections import Counter
from datetime import date
from statistics import mean, median, quantiles
from typing import Literal

from pydantic import BaseModel, Field

Mercado = Literal["wallapop", "vinted"]
Estado = Literal[
    "sin_abrir", "nuevo", "nuevo_con_etiquetas", "nuevo_sin_etiquetas", "en_su_caja",
    "como_nuevo", "buen_estado", "aceptable", "averiado",
]
AYUDA_ESTADO = (
    "En Vinted: 'Muy bueno' es como_nuevo, 'Bueno' es buen_estado, 'Satisfactorio' es aceptable"
    " y lo que no funciona del todo es averiado"
)
NUEVOS = {"sin_abrir", "nuevo", "nuevo_con_etiquetas", "nuevo_sin_etiquetas"}
CARO = 200  # euros a partir de los que una cuenta nueva merece cuidado


class Anuncio(BaseModel):
    """Un anuncio visto en el mercado."""

    precio: float = Field(gt=0, description="Precio del artículo en euros, sin envío ni comisión")
    mercado: Mercado = "wallapop"
    titulo: str = ""
    estado: Estado | None = Field(None, description=f"Estado que declara el vendedor, si se sabe. {AYUDA_ESTADO}")
    valoraciones: int | None = Field(
        None, ge=0, description="Número de reseñas del vendedor. Vacío si no se sabe"
    )
    con_extras: bool = Field(False, description="True si es un lote: juegos, segundo mando...")
    url: str | None = None
    reservado: bool = False
    admite_envio: bool | None = Field(None, description="Vacío si no se sabe")
    nota_vendedor: float | None = Field(None, ge=0, le=5, description="Nota media, de 0 a 5")
    vendedor_desde: int | None = Field(None, ge=2013, description="Año de alta del vendedor")
    ventas_vendedor: int | None = Field(None, ge=0, description="Ventas que muestra su perfil")


def _grupo(anuncios: list[Anuncio]) -> dict | None:
    if not anuncios:
        return None
    precios = sorted(a.precio for a in anuncios)
    p25 = quantiles(precios, n=4, method="inclusive")[0] if len(precios) > 1 else precios[0]
    barato = min(anuncios, key=lambda a: a.precio)
    return {
        "anuncios": len(precios),
        "media": round(mean(precios), 2),
        "mediana": round(median(precios), 2),
        "minimo": precios[0],
        "minimo_titulo": barato.titulo,
        "minimo_url": barato.url,
        "venta_rapida": round(p25, 2),
    }


def _cuenta_nueva(a: Anuncio) -> bool:
    """El perfil solo enseña el año, así que hasta junio cuenta también el año anterior."""
    if a.vendedor_desde is None:
        return False
    hoy = date.today()
    return a.vendedor_desde >= (hoy.year if hoy.month > 6 else hoy.year - 1)


def confianza(a: Anuncio) -> Literal["alta", "media", "baja", "desconocida"]:
    """Fiabilidad del vendedor según nota, reseñas, ventas y antigüedad."""
    if a.valoraciones is None and a.nota_vendedor is None and a.ventas_vendedor is None:
        return "desconocida"
    resenas = a.valoraciones or 0
    if (a.nota_vendedor is not None and a.nota_vendedor < 4) or a.valoraciones == 0:
        return "baja"
    if _cuenta_nueva(a) and resenas < 3:
        return "baja"
    if (
        (a.nota_vendedor or 0) >= 4.5
        and resenas >= 10
        and (a.ventas_vendedor is None or a.ventas_vendedor >= 5)
        and not _cuenta_nueva(a)
    ):
        return "alta"
    return "media"


def _alertas(anuncios: list[Anuncio]) -> list[dict]:
    """Señales para mirar un anuncio con cuidado. Siguen contando en las medias."""
    if not anuncios:
        return []
    centro = median(a.precio for a in anuncios)
    alertas = []
    for a in anuncios:
        motivos = []
        if len(anuncios) >= 5 and a.precio < centro * 0.6:
            motivos.append("precio muy por debajo del resto")
        if a.nota_vendedor is not None and a.nota_vendedor < 4:
            motivos.append("vendedor con nota baja")
        if _cuenta_nueva(a) and a.precio >= CARO and (a.valoraciones or 0) < 10:
            motivos.append("cuenta nueva con un producto caro")
        elif _cuenta_nueva(a) and (a.valoraciones or 0) < 3:
            motivos.append("cuenta nueva con pocas reseñas")
        if motivos:
            alertas.append(
                {"titulo": a.titulo, "precio": a.precio, "url": a.url, "motivos": motivos}
            )
    return alertas


def analizar(
    anuncios: list[Anuncio], min_valoraciones: int = 1, solo_con_envio: bool = False
) -> dict:
    validos: list[Anuncio] = []
    descartes = dict.fromkeys(
        ("duplicado", "reservado", "averiado", "sin_envio", "pocas_valoraciones",
         "valoraciones_desconocidas"), 0,
    )
    vistos: set[str] = set()
    for a in anuncios:
        enlace = a.url.split("?")[0].split("#")[0].rstrip("/") if a.url else None
        if enlace and enlace in vistos:
            descartes["duplicado"] += 1
            continue
        if enlace:
            vistos.add(enlace)
        if a.reservado:
            descartes["reservado"] += 1
        elif solo_con_envio and not a.admite_envio:
            descartes["sin_envio"] += 1
        elif a.estado == "averiado":
            descartes["averiado"] += 1
        elif min_valoraciones > 0 and a.valoraciones is None:
            descartes["valoraciones_desconocidas"] += 1
        elif min_valoraciones > 0 and a.valoraciones < min_valoraciones:
            descartes["pocas_valoraciones"] += 1
        else:
            validos.append(a)

    usados = [a for a in validos if a.estado and a.estado not in NUEVOS]
    nuevos = [a for a in validos if a.estado in NUEVOS]
    avisos = ["Son precios pedidos por los vendedores, no precios de venta final."]
    if len(validos) < 5:
        avisos.append(f"Muestra pequeña ({len(validos)} anuncios): tómalo como orientación.")
    sin_estado = sum(a.estado is None for a in validos)
    if sin_estado:
        avisos.append(f"{sin_estado} anuncios sin estado: solo cuentan en 'todos'.")
    mercados = sorted({a.mercado for a in validos})
    if len(mercados) > 1:
        avisos.append("Compara 'por_mercado' con cuidado si los estados o los lotes son distintos.")
    return {
        "mercados": mercados,
        "todos": _grupo(validos),
        "por_mercado": {
            m: {
                "usados": _grupo([a for a in usados if a.mercado == m and not a.con_extras]),
                "nuevos": _grupo([a for a in nuevos if a.mercado == m and not a.con_extras]),
            }
            for m in mercados
        } if len(mercados) > 1 else None,
        "usados": _grupo([a for a in usados if not a.con_extras]),
        "usados_con_extras": _grupo([a for a in usados if a.con_extras]),
        "nuevos": _grupo([a for a in nuevos if not a.con_extras]),
        "nuevos_con_extras": _grupo([a for a in nuevos if a.con_extras]),
        "vendedores_fiables": _grupo([a for a in validos if confianza(a) == "alta"]),
        "confianza_vendedores": dict(Counter(confianza(a) for a in validos)),
        "alertas": _alertas(validos),
        "descartados": {k: v for k, v in descartes.items() if v},
        "avisos": avisos,
    }


def beneficio(
    precio_venta: float, coste: float, envio: float = 0, otros: float = 0, comision_pct: float = 0
) -> dict:
    """Lo que queda tras vender. Los gastos son solo los que paga el vendedor."""
    comision = precio_venta * comision_pct / 100
    fijos = coste + envio + otros
    neto = precio_venta - comision - fijos
    return {
        "beneficio": round(neto, 2),
        "comision": round(comision, 2),
        "gastos_totales": round(fijos + comision, 2),
        "margen_pct": round(neto / precio_venta * 100, 1),
        "rentabilidad_pct": round(neto / fijos * 100, 1) if fijos else None,
        "precio_para_no_perder": round(fijos / (1 - comision_pct / 100), 2),
    }
