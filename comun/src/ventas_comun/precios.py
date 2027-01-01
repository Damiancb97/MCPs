"""Estudio de precios y cálculo de beneficio, comunes a todos los mercados.

Cada MCP define sus estados y dice cuáles son nuevos y cuáles averiados."""

from collections import Counter
from datetime import date
from statistics import mean, median, quantiles
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

CARO = 200  # euros a partir de los que una cuenta nueva merece cuidado
FACTOR_ATIPICO_BAJO = 0.6  # por debajo del 60 % de la mediana (con >= 5 anuncios) es sospechoso


def validar_url_http(url: str, dominios: tuple[str, ...] = ()) -> str:
    """Comprueba que la URL use http(s) con un dominio real y, opcionalmente, permitido."""
    limpia = url.strip()
    if not limpia or any(c.isspace() for c in limpia):
        raise ValueError("La URL no es válida.")
    p = urlparse(limpia)
    host = (p.hostname or "").lower()
    if p.scheme not in {"http", "https"} or not host or "." not in host:
        raise ValueError("La URL debe ser una dirección http:// o https:// válida con dominio.")
    if p.username is not None or "\\" in p.netloc:
        raise ValueError("La URL no puede incluir credenciales ni un dominio ambiguo.")
    try:
        puerto = p.port
    except ValueError:
        raise ValueError("El puerto de la URL no es válido.") from None
    if puerto == 0 or p.netloc.endswith(":"):
        raise ValueError("El puerto de la URL no es válido.")
    if dominios and not any(host == d or host.endswith("." + d) for d in dominios):
        permitidos = ", ".join(dominios)
        raise ValueError(f"La URL debe pertenecer a: {permitidos}.")
    return limpia


class Anuncio(BaseModel):
    """Un anuncio visto en el mercado."""

    model_config = ConfigDict(allow_inf_nan=False)

    precio: float = Field(
        gt=0, allow_inf_nan=False, description="Precio del artículo en euros, sin envío ni comisión"
    )
    titulo: str = ""
    estado: str | None = None
    valoraciones: int | None = Field(
        None, ge=0, description="Número de reseñas del vendedor. Vacío si no se sabe"
    )
    con_extras: bool = Field(False, description="True si es un lote: juegos, segundo mando...")
    url: str | None = None
    reservado: bool = False
    vendido: bool = Field(False, description="True si el anuncio ya aparece como vendido")
    admite_envio: bool | None = Field(None, description="Vacío si no se sabe")
    nota_vendedor: float | None = Field(None, ge=0, le=5, description="Nota media, de 0 a 5")
    vendedor_desde: int | None = Field(None, ge=2008, description="Año de alta del vendedor")
    ventas_vendedor: int | None = Field(None, ge=0, description="Ventas que muestra su perfil")


def umbral_precio_bajo(anuncios: list, min_valoraciones: int) -> float:
    precios = [a.precio for a in anuncios if (a.valoraciones or 0) >= min_valoraciones]
    return median(precios) * FACTOR_ATIPICO_BAJO if len(precios) >= 5 else 0


def resumir_grupo(anuncios: list, min_valoraciones: int) -> dict | None:
    """Resumen estadístico de un grupo de anuncios con protección de mínimo ante gancho."""
    if not anuncios:
        return None
    precios = sorted(a.precio for a in anuncios)
    mediana = median(precios)
    p25 = quantiles(precios, n=4, method="inclusive")[0] if len(precios) > 1 else precios[0]
    umbral_atipico = umbral_precio_bajo(anuncios, min_valoraciones)
    con_resenas = [a for a in anuncios if (a.valoraciones or 0) >= min_valoraciones]
    candidatos = [a for a in con_resenas if a.precio >= umbral_atipico]
    atipicos_minimo = len(con_resenas) - len(candidatos)
    barato = min(candidatos, key=lambda a: a.precio, default=None)
    resultado = {
        "anuncios": len(precios),
        "media": round(mean(precios), 2),
        "mediana": round(mediana, 2),
        "anuncios_para_minimo": len(candidatos),
        "minimo": barato.precio if barato else None,
        "minimo_titulo": barato.titulo if barato else None,
        "minimo_url": barato.url if barato else None,
        "minimo_valoraciones": barato.valoraciones if barato else None,
        "venta_rapida": round(p25, 2),
    }
    if atipicos_minimo:
        resultado["atipicos_excluidos_minimo"] = atipicos_minimo
    return resultado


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


def _alertas(anuncios: list[Anuncio], min_valoraciones: int) -> list[dict]:
    """Señales para mirar un anuncio con cuidado. Siguen contando en las medias."""
    if not anuncios:
        return []
    umbral = umbral_precio_bajo(anuncios, min_valoraciones)
    alertas = []
    for a in anuncios:
        motivos = []
        if a.precio < umbral:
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
    anuncios: list[Anuncio],
    nuevos: set[str],
    averiados: set[str],
    min_valoraciones: int = 1,
    solo_con_envio: bool = False,
    valoraciones_solo_para_minimo: bool = False,
) -> dict:
    validos: list[Anuncio] = []
    vendidos: list[Anuncio] = []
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
        if not a.vendido and a.reservado:
            descartes["reservado"] += 1
        elif solo_con_envio and not a.admite_envio:
            descartes["sin_envio"] += 1
        elif a.estado in averiados:
            descartes["averiado"] += 1
        elif not valoraciones_solo_para_minimo and (a.valoraciones or 0) < min_valoraciones:
            motivo = "valoraciones_desconocidas" if a.valoraciones is None else "pocas_valoraciones"
            descartes[motivo] += 1
        elif a.vendido:
            vendidos.append(a)
        else:
            validos.append(a)

    usados = [a for a in validos if a.estado and a.estado not in nuevos]
    sin_usar = [a for a in validos if a.estado in nuevos]
    grupos = {
        "todos": resumir_grupo(validos, min_valoraciones),
        "usados": resumir_grupo([a for a in usados if not a.con_extras], min_valoraciones),
        "usados_con_extras": resumir_grupo([a for a in usados if a.con_extras], min_valoraciones),
        "nuevos": resumir_grupo([a for a in sin_usar if not a.con_extras], min_valoraciones),
        "nuevos_con_extras": resumir_grupo([a for a in sin_usar if a.con_extras], min_valoraciones),
        "vendedores_fiables": resumir_grupo([a for a in validos if confianza(a) == "alta"], min_valoraciones),
        "vendidos": resumir_grupo(vendidos, min_valoraciones),
    }

    avisos: list[str] = []
    if validos:
        avisos.append("Son precios pedidos por los vendedores, no precios de venta final.")
    if vendidos:
        avisos.append(
            "Los anuncios vendidos se muestran aparte en 'vendidos' y no entran en los grupos activos."
        )
    if validos and len(validos) < 5:
        avisos.append(f"Muestra pequeña ({len(validos)} anuncios): tómalo como orientación.")
    elif not validos and vendidos and len(vendidos) < 5:
        avisos.append(f"Muestra pequeña ({len(vendidos)} anuncios vendidos): tómalo como orientación.")
    elif not validos and not vendidos:
        avisos.append("Son precios pedidos por los vendedores, no precios de venta final.")
        avisos.append("Muestra pequeña (0 anuncios): tómalo como orientación.")
    sin_estado = sum(a.estado is None for a in validos)
    if sin_estado:
        avisos.append(f"{sin_estado} anuncios sin estado: solo cuentan en 'todos'.")
    if valoraciones_solo_para_minimo and min_valoraciones:
        resenas = "una reseña" if min_valoraciones == 1 else f"{min_valoraciones} reseñas"
        avisos.append(f"Solo para el mínimo se exigen perfiles con al menos {resenas}.")
    if any(g and g.get("atipicos_excluidos_minimo") for g in grupos.values()):
        avisos.append(
            "Se excluyeron del mínimo los anuncios con precio muy por debajo de la mediana (< 60 %)."
        )
    return {
        "min_valoraciones": min_valoraciones,
        "valoraciones_solo_para_minimo": valoraciones_solo_para_minimo,
        **grupos,
        "confianza_vendedores": dict(Counter(confianza(a) for a in validos)),
        "alertas": _alertas(validos, min_valoraciones),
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
