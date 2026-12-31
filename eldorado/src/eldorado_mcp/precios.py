"""Estudio de precios, valoración por similitud y cálculo de beneficio para Eldorado.gg."""

import re
from collections import Counter, defaultdict
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, validate_call
from ventas_comun import precios as comun_precios

Moneda = Literal["EUR", "USD"]
MetodoRetirada = Literal["ninguno", "sepa", "payoneer", "skrill", "btc", "usdc", "personalizado"]
TipoCorreo = Literal["og_email", "correo_sin_verificar", "acceso_completo", "sin_acceso"]
ColaLoL = Literal["Solo/Duo", "Flex"]

CENT = Decimal("0.01")
TIPO_CAMBIO_USD_EUR_DEFECTO = 0.92
SIMILITUD_MINIMA = 70  # Criterio orientativo sobre los atributos indicados por el usuario.
CARO_CUENTA = 100  # a partir de aquí un vendedor sin reseñas merece aviso

# Tarifas oficiales orientativas en Eldorado: (porcentaje %, fijo en USD, mínimo de retirada en USD).
TARIFAS_RETIRADA_USD: dict[str, tuple[Decimal, Decimal, Decimal]] = {
    "ninguno": (Decimal("0"), Decimal("0"), Decimal("0")),
    "sepa": (Decimal("4"), Decimal("5"), Decimal("10")),
    "payoneer": (Decimal("4"), Decimal("2"), Decimal("50")),  # 50 USD Europa (25 USD EE.UU.)
    "skrill": (Decimal("5"), Decimal("1"), Decimal("10")),
    "btc": (Decimal("6"), Decimal("20"), Decimal("100")),
    "usdc": (Decimal("6"), Decimal("20"), Decimal("200")),
}


def comision_cuenta(juego: str) -> float:
    """Tarifas de cuentas de https://support.eldorado.gg/en/articles/8409025-seller-fees."""
    nombre = " ".join(juego.casefold().split())
    if nombre in {"grand theft auto 5", "grand theft auto v", "gta v", "gta 5", "gtav", "gta5"}:
        return 30.0
    if nombre in {"call of duty", "cod", "fortnite", "rainbow six siege", "r6", "r6s"}:
        return 20.0
    if nombre in {
        "brawl stars", "clash of clans", "league of legends", "lol", "overwatch", "overwatch 2",
    } or re.search(r"\broblox\b", nombre):
        return 15.0
    return 10.0

_TIERS_LOL = {
    "iron": "Iron", "hierro": "Iron", "i": "Iron",
    "bronze": "Bronze", "bronce": "Bronze", "b": "Bronze",
    "silver": "Silver", "plata": "Silver", "s": "Silver",
    "gold": "Gold", "oro": "Gold", "g": "Gold",
    "platinum": "Platinum", "platino": "Platinum", "plat": "Platinum", "p": "Platinum",
    "emerald": "Emerald", "esmeralda": "Emerald", "em": "Emerald", "e": "Emerald",
    "diamond": "Diamond", "diamante": "Diamond", "dia": "Diamond", "d": "Diamond",
    "master": "Master", "maestro": "Master",
    "grandmaster": "Grandmaster", "gran maestro": "Grandmaster", "gm": "Grandmaster",
    "challenger": "Challenger", "aspirante": "Challenger", "chall": "Challenger",
}
_DIVISIONES = {"1": "I", "2": "II", "3": "III", "4": "IV", "i": "I", "ii": "II", "iii": "III", "iv": "IV"}
_SIN_DIVISION = {"Master", "Grandmaster", "Challenger"}
_PATRON_RANGO = re.compile(
    r"^(iron|hierro|bronze|bronce|silver|plata|gold|oro|platinum|platino|plat|"
    r"emerald|esmeralda|em|diamond|diamante|dia|master|maestro|grandmaster|gran maestro|gm|"
    r"challenger|aspirante|chall|[ibsgped])"
    r"(?:\s*[-/]?\s*([1-4]|iv|iii|ii|i))?$",
    re.IGNORECASE,
)


def _dec(valor: float | int | str | Decimal) -> Decimal:
    return Decimal(str(valor))


def _ceil_cent(valor: Decimal) -> Decimal:
    return valor.quantize(CENT, rounding=ROUND_CEILING)


def _round_cent(valor: Decimal) -> Decimal:
    return valor.quantize(CENT, rounding=ROUND_HALF_UP)


def normalizar_rango(rango: str | None) -> str | None:
    """Unifica variantes comunes de rangos de LoL (p. ej. 'Diamante 4', 'D4' -> 'Diamond IV')."""
    if rango is None:
        return None
    limpio = " ".join(rango.strip().split())
    if not limpio:
        return None
    if limpio.lower() in {"unranked", "sin rango", "unrank", "fresh"}:
        return "Unranked"
    m = _PATRON_RANGO.match(limpio)
    if not m:
        return limpio
    tier_raw, div_raw = m.group(1).lower(), m.group(2)
    if len(tier_raw) == 1 and not div_raw:
        return limpio
    tier = _TIERS_LOL[tier_raw]
    if tier in _SIN_DIVISION or not div_raw:
        return tier
    return f"{tier} {_DIVISIONES[div_raw.lower()]}"


def normalizar_cola(cola: str | None) -> ColaLoL | None:
    if cola is None:
        return None
    limpio = cola.strip().lower().replace("ú", "u")
    if not limpio:
        return None
    if limpio in {"solo/duo", "soloduo", "soloq", "solo", "duo", "solo duo"}:
        return "Solo/Duo"
    if limpio in {"flex", "flexible", "ranked flex"}:
        return "Flex"
    raise ValueError("La cola debe ser 'Solo/Duo' o 'Flex'.")


def _es_unranked(rango: str | None) -> bool:
    return rango == "Unranked"


class AnuncioCuenta(BaseModel):
    """Una oferta de cuenta vista en Eldorado.gg."""

    model_config = ConfigDict(allow_inf_nan=False)

    precio: float = Field(
        gt=0, description="Precio listado del anuncio (sin tasa de checkout del comprador)"
    )
    moneda: Moneda = Field("EUR", description="Moneda del anuncio (EUR o USD)")
    titulo: str = ""
    juego: str = Field("League of Legends", min_length=2)
    servidor: str | None = Field(None, description="Región/servidor, p. ej. EUW, EUNE, NA")
    rango: str | None = Field(None, description="Rango actual, p. ej. Unranked, Diamond IV, Master")
    cola: ColaLoL | None = Field(None, description="Cola en LoL: 'Solo/Duo' o 'Flex'")
    nivel: int | None = Field(None, ge=1)
    campeones: int | None = Field(None, ge=0)
    skins: int | None = Field(None, ge=0)
    skins_raras: bool = Field(
        False, description="True si incluye skins raras, prestigio o limitadas destacadas"
    )
    esencia_azul: int | None = Field(None, ge=0, description="Esencia azul (BE), ej. 60000")
    rp: int | None = Field(None, ge=0, description="Riot Points (RP)")
    winrate_pct: float | None = Field(None, ge=0, le=100, description="Winrate (%) si se muestra")
    honor: int | None = Field(None, ge=0, le=5, description="Nivel de honor (0 a 5)")
    mmr: str | None = Field(None, description="Nota de MMR si el anuncio la destaca")
    handleveled: bool | None = Field(None, description="True si la cuenta se subió a mano")
    tipo_correo: TipoCorreo | None = Field(
        None,
        description=(
            "Tipo de acceso al correo: og_email (correo original de creación), "
            "correo_sin_verificar (unverified), acceso_completo (full access) o sin_acceso"
        ),
    )
    entrega_instantanea: bool | None = Field(None, description="True si tiene entrega instantánea")
    con_extras: bool = Field(
        False, description="True si destaca por extras especiales (lote, skins raras, alto MMR...)"
    )
    valoraciones: int | None = Field(
        None, ge=0, description="Número de reseñas del vendedor en Eldorado. Vacío si no se sabe"
    )
    nota_vendedor_pct: float | None = Field(
        None, ge=0, le=100, description="Porcentaje de valoraciones positivas del vendedor (0 a 100)"
    )
    url: str | None = None
    vendido: bool = Field(False, description="True si el anuncio ya aparece como vendido")

    @field_validator("servidor")
    @classmethod
    def _limpiar_servidor(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip().upper()
        return s or None

    @field_validator("rango")
    @classmethod
    def _limpiar_rango(cls, v: str | None) -> str | None:
        return normalizar_rango(v)

    @field_validator("cola", mode="before")
    @classmethod
    def _limpiar_cola(cls, v: str | None) -> ColaLoL | None:
        return normalizar_cola(v)

    @field_validator("url")
    @classmethod
    def _validar_url(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        return comun_precios.validar_url_http(v)


class CuentaObjetivo(BaseModel):
    """Especificaciones de la cuenta que quieres valorar."""

    model_config = ConfigDict(allow_inf_nan=False)

    juego: str = Field("League of Legends", min_length=2, max_length=60)
    servidor: str = Field(..., min_length=2, description="Región/servidor, p. ej. EUW, EUNE, NA")
    rango: str = Field(..., min_length=2, description="Rango actual, p. ej. Diamond IV, Unranked")
    cola: ColaLoL | None = Field(None, description="'Solo/Duo' o 'Flex'")
    skins: int | None = Field(None, ge=0)
    skins_raras: bool = False
    con_extras: bool = False
    campeones: int | None = Field(None, ge=0)
    esencia_azul: int | None = Field(None, ge=0)
    rp: int | None = Field(None, ge=0)
    winrate_pct: float | None = Field(None, ge=0, le=100)
    honor: int | None = Field(None, ge=0, le=5)
    handleveled: bool | None = None
    tipo_correo: TipoCorreo | None = None
    entrega_instantanea: bool | None = None
    moneda: Moneda = "EUR"

    @field_validator("servidor")
    @classmethod
    def _limpiar_servidor(cls, v: str) -> str:
        s = v.strip().upper()
        if len(s) < 2:
            raise ValueError("Indica un servidor válido (p. ej. EUW, NA).")
        return s

    @field_validator("rango")
    @classmethod
    def _limpiar_rango(cls, v: str) -> str:
        r = normalizar_rango(v)
        if not r:
            raise ValueError("Indica un rango válido (p. ej. Diamond IV, Unranked).")
        return r

    @field_validator("cola", mode="before")
    @classmethod
    def _limpiar_cola(cls, v: str | None) -> ColaLoL | None:
        return normalizar_cola(v)


def confianza(a: AnuncioCuenta) -> Literal["alta", "media", "baja", "desconocida"]:
    """Fiabilidad del vendedor en Eldorado según porcentaje positivo y volumen de reseñas."""
    if a.valoraciones is None and a.nota_vendedor_pct is None:
        return "desconocida"
    resenas = a.valoraciones or 0
    if a.valoraciones == 0 or (a.nota_vendedor_pct is not None and a.nota_vendedor_pct < 90):
        return "baja"
    if (a.nota_vendedor_pct or 0) >= 98 and resenas >= 20:
        return "alta"
    return "media"


def _alertas(anuncios: list[AnuncioCuenta], min_valoraciones: int) -> list[dict]:
    if not anuncios:
        return []
    umbral = comun_precios.umbral_precio_bajo(anuncios, min_valoraciones)
    alertas = []
    for a in anuncios:
        motivos = []
        if a.precio < umbral:
            motivos.append("precio muy por debajo del resto")
        if a.nota_vendedor_pct is not None and a.nota_vendedor_pct < 95:
            motivos.append("vendedor con porcentaje bajo (< 95 %)")
        if a.valoraciones == 0 and a.precio >= CARO_CUENTA:
            motivos.append("vendedor sin reseñas en una cuenta cara")
        elif a.valoraciones == 0:
            motivos.append("vendedor sin reseñas")
        if motivos:
            alertas.append(
                {"titulo": a.titulo, "precio": a.precio, "url": a.url, "motivos": motivos}
            )
    return alertas


def _clave_oferta(url: str) -> tuple[str, str]:
    partes = urlsplit(url)
    host = partes.hostname or ""
    ruta = partes.path.rstrip("/")
    # Las traducciones y los enlaces de campaña conservan el identificador de la oferta.
    if host in {"www.eldorado.gg", "eldorado.gg"}:
        oferta = re.search(r"/oa/([^/]+)$", ruta)
        if oferta:
            return ("eldorado.gg", "/oa/" + oferta[1])
    return (partes.netloc.lower(), ruta)


def _deduplicar(
    candidatos: list[AnuncioCuenta], min_valoraciones: int, descartes: dict[str, int],
) -> list[AnuncioCuenta]:
    """Elegir una ficha entre las que ya cumplen los filtros, sin depender del orden."""
    def calidad(a: AnuncioCuenta) -> tuple:
        return (
            (a.valoraciones or 0) >= min_valoraciones,
            a.valoraciones is not None,
            a.vendido,
            len(a.model_dump(exclude_none=True, exclude_defaults=True)),
            a.valoraciones or 0,
            a.model_dump_json(),  # Desempate estable incluso con datos contradictorios.
        )

    unicos: dict[tuple[str, str], AnuncioCuenta] = {}
    sin_url = []
    for a in candidatos:
        if not a.url:
            sin_url.append(a)
            continue
        clave = _clave_oferta(a.url)
        if clave in unicos:
            descartes["duplicado"] += 1
            if calidad(a) <= calidad(unicos[clave]):
                continue
        unicos[clave] = a
    return [*sin_url, *unicos.values()]


def _normalizar_moneda(
    anuncios: list[AnuncioCuenta],
    moneda_objetivo: Moneda | None,
    tipo_cambio_usd_eur: float | None,
) -> tuple[list[AnuncioCuenta], Moneda | None, bool]:
    """Garantiza una única moneda antes de calcular nada; convierte solo con tipo de cambio explícito."""
    if not anuncios:
        return [], moneda_objetivo, False
    monedas = sorted({a.moneda for a in anuncios})
    destino: Moneda = moneda_objetivo or (monedas[0] if len(monedas) == 1 else "EUR")
    requiere_conversion = any(a.moneda != destino for a in anuncios)
    if not requiere_conversion:
        return anuncios, destino, False
    if tipo_cambio_usd_eur is None or tipo_cambio_usd_eur <= 0:
        lista = ", ".join(monedas)
        raise ValueError(
            f"No se pueden mezclar monedas ({lista}) sin conversión. "
            "Pasa todos los anuncios en la misma moneda o indica tipo_cambio_usd_eur "
            "(p. ej. 0.92 para 1 USD = 0,92 EUR)."
        )
    tasa = _dec(tipo_cambio_usd_eur)
    convertidos: list[AnuncioCuenta] = []
    for a in anuncios:
        if a.moneda == destino:
            convertidos.append(a)
        elif a.moneda == "USD" and destino == "EUR":
            precio_conv = float(_round_cent(_dec(a.precio) * tasa))
            convertidos.append(a.model_copy(update={"precio": precio_conv, "moneda": "EUR"}))
        else:  # EUR -> USD
            precio_conv = float(_round_cent(_dec(a.precio) / tasa))
            convertidos.append(a.model_copy(update={"precio": precio_conv, "moneda": "USD"}))
    return convertidos, destino, True


@validate_call(config=ConfigDict(allow_inf_nan=False, hide_input_in_errors=True))
def analizar(
    anuncios: list[AnuncioCuenta],
    min_valoraciones: int = 1,
    juego: str | None = None,
    servidor: str | None = None,
    solo_entrega_instantanea: bool = False,
    tipo_correo: TipoCorreo | None = None,
    valoraciones_solo_para_minimo: bool = False,
    moneda_objetivo: Moneda | None = None,
    tipo_cambio_usd_eur: float | None = None,
) -> dict:
    juego_filtro = juego.strip().lower() if juego and juego.strip() else None
    servidor_filtro = servidor.strip().upper() if servidor and servidor.strip() else None
    candidatos: list[AnuncioCuenta] = []
    descartes = dict.fromkeys(
        ("duplicado", "otro_juego", "otro_servidor", "sin_entrega_instantanea",
         "otro_tipo_correo", "pocas_valoraciones", "valoraciones_desconocidas"),
        0,
    )
    for a in anuncios:
        if juego_filtro and a.juego.strip().lower() != juego_filtro:
            descartes["otro_juego"] += 1
        elif servidor_filtro and a.servidor != servidor_filtro:
            descartes["otro_servidor"] += 1
        elif solo_entrega_instantanea and a.entrega_instantanea is not True:
            descartes["sin_entrega_instantanea"] += 1
        elif tipo_correo is not None and a.tipo_correo != tipo_correo:
            descartes["otro_tipo_correo"] += 1
        elif not valoraciones_solo_para_minimo and (a.valoraciones or 0) < min_valoraciones:
            motivo = "valoraciones_desconocidas" if a.valoraciones is None else "pocas_valoraciones"
            descartes[motivo] += 1
        else:
            candidatos.append(a)

    todos_filtrados = _deduplicar(candidatos, min_valoraciones, descartes)
    juegos_presentes = sorted({a.juego.strip() for a in todos_filtrados}, key=str.lower)
    if len({j.lower() for j in juegos_presentes}) > 1:
        raise ValueError(
            f"Hay anuncios de varios videojuegos mezclados ({', '.join(juegos_presentes)}). "
            "Analiza un solo juego cada vez o usa el filtro juego=."
        )

    convertidos, moneda_final, hubo_conversion = _normalizar_moneda(
        todos_filtrados, moneda_objetivo, tipo_cambio_usd_eur
    )
    validos = [a for a in convertidos if not a.vendido]
    vendidos = [a for a in convertidos if a.vendido]

    por_rango_raw: dict[str, list[AnuncioCuenta]] = defaultdict(list)
    por_correo_raw: dict[str, list[AnuncioCuenta]] = defaultdict(list)
    for a in validos:
        if a.rango:
            por_rango_raw[a.rango].append(a)
        if a.tipo_correo:
            por_correo_raw[a.tipo_correo].append(a)

    por_rango = {
        rango: comun_precios.resumir_grupo(lista, min_valoraciones)
        for rango, lista in sorted(por_rango_raw.items())
    }
    por_tipo_correo = {
        tc: comun_precios.resumir_grupo(lista, min_valoraciones)
        for tc, lista in sorted(por_correo_raw.items())
    }

    def tiene_extras(a: AnuncioCuenta) -> bool:
        return a.con_extras or a.skins_raras

    grupos = {
        "todos": comun_precios.resumir_grupo(validos, min_valoraciones),
        "sin_extras": comun_precios.resumir_grupo(
            [a for a in validos if not tiene_extras(a)], min_valoraciones
        ),
        "con_extras": comun_precios.resumir_grupo(
            [a for a in validos if tiene_extras(a)], min_valoraciones
        ),
        "unranked": comun_precios.resumir_grupo(
            [a for a in validos if _es_unranked(a.rango)], min_valoraciones
        ),
        "rankeadas": comun_precios.resumir_grupo(
            [a for a in validos if a.rango and not _es_unranked(a.rango)], min_valoraciones
        ),
        "entrega_instantanea": comun_precios.resumir_grupo(
            [a for a in validos if a.entrega_instantanea is True], min_valoraciones
        ),
        "vendedores_fiables": comun_precios.resumir_grupo(
            [a for a in validos if confianza(a) == "alta"], min_valoraciones
        ),
        "vendidos": comun_precios.resumir_grupo(vendidos, min_valoraciones),
    }

    servidores = sorted({a.servidor for a in [*validos, *vendidos] if a.servidor})
    avisos: list[str] = []
    if validos:
        avisos.append("Son precios listados en Eldorado, no necesariamente precios de venta final.")
    if vendidos:
        avisos.append(
            "Los anuncios marcados como vendidos se muestran aparte. Su precio listado no confirma el precio final."
        )
    if hubo_conversion:
        avisos.append(
            f"Se convirtieron anuncios a {moneda_final} con tipo_cambio_usd_eur={tipo_cambio_usd_eur}."
        )
    if len(servidores) > 1:
        avisos.append(
            f"Hay varios servidores mezclados ({', '.join(servidores)}): filtra por servidor para afinar."
        )
    if validos and len(validos) < 5:
        avisos.append(f"Muestra pequeña ({len(validos)} anuncios): tómalo como orientación.")
    elif not validos and vendidos and len(vendidos) < 5:
        avisos.append(f"Muestra pequeña ({len(vendidos)} anuncios vendidos): tómalo como orientación.")
    elif not validos and not vendidos:
        avisos.append("Muestra pequeña (0 anuncios): tómalo como orientación.")
    sin_rango = sum(a.rango is None for a in validos)
    if sin_rango:
        avisos.append(f"{sin_rango} anuncios sin rango: quedan fuera de los grupos por rango.")
    if valoraciones_solo_para_minimo and min_valoraciones:
        resenas = "una reseña" if min_valoraciones == 1 else f"{min_valoraciones} reseñas"
        avisos.append(f"Solo para el mínimo se exigen vendedores con al menos {resenas}.")
    todos_grupos = [*grupos.values(), *por_rango.values(), *por_tipo_correo.values()]
    if any(g and g.get("atipicos_excluidos_minimo") for g in todos_grupos):
        avisos.append(
            "Se excluyeron del mínimo los anuncios con precio muy por debajo de la mediana (< 60 %)."
        )

    return {
        "juego": juegos_presentes[0] if juegos_presentes else juego,
        "moneda": moneda_final,
        "tipo_cambio_usd_eur": tipo_cambio_usd_eur if hubo_conversion else None,
        "servidores": servidores,
        "min_valoraciones": min_valoraciones,
        "valoraciones_solo_para_minimo": valoraciones_solo_para_minimo,
        **grupos,
        "por_rango": por_rango,
        "por_tipo_correo": por_tipo_correo,
        "confianza_vendedores": dict(Counter(confianza(a) for a in validos)),
        "alertas": _alertas(validos, min_valoraciones),
        "descartados": {k: v for k, v in descartes.items() if v},
        "avisos": avisos,
    }


def _banda_skins(skins: int) -> tuple[int, int]:
    """Banda razonable de skins comparables (evita mezclar 60 skins con 6 o con 1.200)."""
    abajo = max(0, skins - max(15, round(skins * 0.5)))
    arriba = skins + max(15, round(skins * 0.6))
    return abajo, arriba


def _similitud_cuenta(cuenta: CuentaObjetivo, a: AnuncioCuenta) -> tuple[int | None, int | None]:
    """Similitud ponderada de lo observado y porcentaje de campos solicitados disponibles."""
    puntos = peso_total = 0.0
    solicitados = disponibles = 0

    def sumar(peso: float, fraccion: float | None) -> None:
        nonlocal puntos, peso_total, solicitados, disponibles
        solicitados += 1
        if fraccion is None:
            return
        disponibles += 1
        peso_total += peso
        puntos += peso * max(0.0, min(1.0, fraccion))

    for campo, peso, escala in (
        ("skins", 30, max(20, cuenta.skins or 0)),
        ("campeones", 15, max(25, cuenta.campeones or 0)),
        ("esencia_azul", 15, max(20000, cuenta.esencia_azul or 0)),
        ("rp", 10, max(2000, cuenta.rp or 0)),
        ("honor", 6, 5),
        ("winrate_pct", 5, 30),
    ):
        objetivo, dato = getattr(cuenta, campo), getattr(a, campo)
        if objetivo is not None:
            sumar(peso, None if dato is None else 1 - abs(dato - objetivo) / escala)
    for campo, peso in (
        ("cola", 10), ("tipo_correo", 15), ("handleveled", 6), ("entrega_instantanea", 5),
    ):
        objetivo, dato = getattr(cuenta, campo), getattr(a, campo)
        if objetivo is not None:
            sumar(peso, None if dato is None else float(dato == objetivo))

    similitud = round(puntos / peso_total * 100) if peso_total else None
    cobertura = round(disponibles / solicitados * 100) if solicitados else None
    return similitud, cobertura


def _orden_comparable(fila: tuple[int | None, int | None, AnuncioCuenta]) -> tuple[int, int, float]:
    """Solo ordena el top 5. La cobertura no condiciona la admisión ni los precios."""
    similitud, cobertura, anuncio = fila
    # 80 % similitud y 20 % cobertura, sin redondear la puntuación para el orden.
    puntos = 4 * (similitud or 0) + (cobertura or 0)
    return -puntos, -(cobertura or 0), anuncio.precio


def precio_comprador(
    precio: float,
    moneda: Moneda = "EUR",
    tipo_cambio_usd_eur: float = TIPO_CAMBIO_USD_EUR_DEFECTO,
) -> dict:
    """Tasa orientativa del comprador en checkout de Eldorado (~8 % + 0,30 USD, redondeo al alza)."""
    factor = _dec(tipo_cambio_usd_eur) if moneda == "EUR" else Decimal("1")
    p = _dec(precio)
    tasa = _ceil_cent(p * Decimal("0.08") + Decimal("0.30") * factor)
    return {
        "tasa_comprador_orientativa": float(tasa),
        "precio_comprador_orientativo": float((p + tasa).quantize(CENT)),
    }


def _precio_minimo_saldo(fijos: Decimal, comision_pct: Decimal) -> Decimal:
    if fijos <= 0:
        return Decimal("0.00")
    factor = Decimal("1") - comision_pct / Decimal("100")
    p = _ceil_cent(fijos / factor)
    while p - _ceil_cent(p * comision_pct / Decimal("100")) < fijos:
        p += CENT
    return p


def _precio_minimo_retirar(
    fijos: Decimal,
    comision_pct: Decimal,
    retirada_pct: Decimal,
    retirada_fija: Decimal,
    minimo_retirada: Decimal,
) -> Decimal:
    factor_venta = Decimal("1") - comision_pct / Decimal("100")
    factor_ret = Decimal("1") - retirada_pct / Decimal("100")
    saldo_necesario = max(minimo_retirada, _ceil_cent((fijos + retirada_fija) / factor_ret))
    p = _ceil_cent(saldo_necesario / factor_venta)
    while True:
        saldo = p - _ceil_cent(p * comision_pct / Decimal("100"))
        com_ret = _ceil_cent(saldo * retirada_pct / Decimal("100") + retirada_fija)
        if saldo >= minimo_retirada and (saldo - com_ret) >= fijos:
            return p
        p += CENT


@validate_call(config=ConfigDict(allow_inf_nan=False, hide_input_in_errors=True))
def beneficio_eldorado(
    precio_venta: float,
    coste: float = 0,
    otros: float = 0,
    comision_venta_pct: float | None = None,
    metodo_retirada: MetodoRetirada = "sepa",
    moneda: Moneda = "EUR",
    tipo_cambio_usd_eur: float = TIPO_CAMBIO_USD_EUR_DEFECTO,
    retirada_pct: float | None = None,
    retirada_fija: float | None = None,
    minimo_retirada: float | None = None,
    juego: str = "League of Legends",
) -> dict:
    """Calcula comisiones redondeadas al céntimo superior, saldo Eldorado y neto real al retirar."""
    if tipo_cambio_usd_eur <= 0:
        raise ValueError("tipo_cambio_usd_eur debe ser mayor que 0.")
    if comision_venta_pct is None:
        comision_venta_pct = comision_cuenta(juego)
    if not 0 <= comision_venta_pct < 100:
        raise ValueError("La comisión de venta debe estar entre 0 y 100 (exclusivo).")
    if metodo_retirada == "ninguno" and any((retirada_pct, retirada_fija, minimo_retirada)):
        raise ValueError("El método 'ninguno' no admite comisiones ni mínimos de retirada.")
    if metodo_retirada != "personalizado" and metodo_retirada not in TARIFAS_RETIRADA_USD:
        raise ValueError("Método de retirada inválido. Para criptomonedas indica 'btc' o 'usdc'.")
    p = _dec(precio_venta)
    c_pct = _dec(comision_venta_pct)
    fijos = _dec(coste) + _dec(otros)
    factor_moneda = _dec(tipo_cambio_usd_eur) if moneda == "EUR" else Decimal("1")

    comision_venta = _ceil_cent(p * c_pct / Decimal("100"))
    saldo = (p - comision_venta).quantize(CENT)
    beneficio_saldo = (saldo - fijos).quantize(CENT)
    margen_saldo = float((beneficio_saldo / p * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    rentabilidad_saldo = (
        float((beneficio_saldo / fijos * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        if fijos > 0 else None
    )
    no_perder_saldo = _precio_minimo_saldo(fijos, c_pct)

    if metodo_retirada == "personalizado":
        pct_ret = Decimal("0") if retirada_pct is None else _dec(retirada_pct)
        fijo_ret = Decimal("0") if retirada_fija is None else _dec(retirada_fija)
        min_ret = Decimal("0") if minimo_retirada is None else _dec(minimo_retirada)
    else:
        pct_def, fijo_usd, min_usd = TARIFAS_RETIRADA_USD[metodo_retirada]
        pct_ret = pct_def if retirada_pct is None else _dec(retirada_pct)
        fijo_ret = _ceil_cent(fijo_usd * factor_moneda) if retirada_fija is None else _dec(retirada_fija)
        min_ret = _ceil_cent(min_usd * factor_moneda) if minimo_retirada is None else _dec(minimo_retirada)

    if not (Decimal("0") <= pct_ret < Decimal("100")):
        raise ValueError("retirada_pct debe estar entre 0 y 100 (exclusivo).")
    if fijo_ret < 0 or min_ret < 0:
        raise ValueError("retirada_fija y minimo_retirada no pueden ser negativos.")

    if metodo_retirada == "ninguno":
        minimo_efectivo = Decimal("0.00")
        no_perder_ret = no_perder_saldo
    else:
        # Tras redondear la comisión al alza debe quedar al menos un céntimo.
        factor_neto = Decimal("1") - pct_ret / Decimal("100")
        minimo_efectivo = max(_ceil_cent(min_ret), _ceil_cent((fijo_ret + CENT) / factor_neto))
        no_perder_ret = _precio_minimo_retirar(fijos, c_pct, pct_ret, fijo_ret, minimo_efectivo)

    falta_minimo = max(Decimal("0.00"), minimo_efectivo - saldo)
    retirable = falta_minimo == 0
    comision_ret = neto_ret = beneficio_ret = None
    if retirable:
        comision_ret = _ceil_cent(saldo * pct_ret / Decimal("100") + fijo_ret)
        neto_ret = saldo - comision_ret
        beneficio_ret = (neto_ret - fijos).quantize(CENT)

    return {
        "moneda": moneda,
        "tipo_cambio_usd_eur_usado": tipo_cambio_usd_eur if moneda == "EUR" else None,
        "precio_venta": float(p.quantize(CENT)),
        "comision_venta_pct": comision_venta_pct,
        "comision_eldorado": float(comision_venta),
        "saldo_eldorado": float(saldo),
        "beneficio_en_saldo": float(beneficio_saldo),
        "margen_en_saldo_pct": margen_saldo,
        "rentabilidad_en_saldo_pct": rentabilidad_saldo,
        "precio_para_no_perder_en_saldo": float(no_perder_saldo),
        "metodo_retirada": metodo_retirada,
        "minimo_retirada": float(min_ret),
        "minimo_efectivo_retirada": float(minimo_efectivo),
        "retirable": retirable,
        "falta_para_minimo_retirada": float(falta_minimo),
        "comision_retirada_orientativa": float(comision_ret) if comision_ret is not None else None,
        "neto_al_retirar": float(neto_ret) if neto_ret is not None else None,
        "beneficio_al_retirar": float(beneficio_ret) if beneficio_ret is not None else None,
        "precio_para_no_perder_al_retirar": float(no_perder_ret),
        **precio_comprador(precio_venta, moneda=moneda, tipo_cambio_usd_eur=tipo_cambio_usd_eur),
        "nota_retirada": (
            "Comisiones redondeadas al céntimo superior. Los cargos fijos y mínimos de Eldorado "
            "están en USD y se convierten con tipo_cambio_usd_eur cuando moneda='EUR'. "
            "Juntar varias ventas reduce el impacto de la comisión fija."
        ),
    }


@validate_call(config=ConfigDict(allow_inf_nan=False, hide_input_in_errors=True))
def valorar_cuenta_mercado(
    cuenta: CuentaObjetivo,
    anuncios: list[AnuncioCuenta],
    coste: float = 0,
    comision_venta_pct: float | None = None,
    metodo_retirada: MetodoRetirada = "sepa",
    min_valoraciones: int = 1,
    valoraciones_solo_para_minimo: bool = False,
    tipo_cambio_usd_eur: float | None = None,
) -> dict:
    """Valora una cuenta concreta seleccionando solo ofertas realmente comparables."""
    tasa_efectiva = tipo_cambio_usd_eur if tipo_cambio_usd_eur is not None else TIPO_CAMBIO_USD_EUR_DEFECTO
    banda_skins = _banda_skins(cuenta.skins) if cuenta.skins is not None else None
    descartes = dict.fromkeys(
        ("duplicado", "otro_juego", "otro_servidor", "servidor_desconocido", "otro_rango",
         "otra_cola", "skins_muy_distintas", "rp_muy_distinto", "pocas_valoraciones",
         "valoraciones_desconocidas", "extras_distintos", "datos_incompletos", "similitud_baja"),
        0,
    )
    candidatos: list[AnuncioCuenta] = []
    for a in anuncios:
        if a.juego.strip().lower() != cuenta.juego.strip().lower():
            descartes["otro_juego"] += 1
        elif a.servidor is None:
            descartes["servidor_desconocido"] += 1
        elif a.servidor != cuenta.servidor:
            descartes["otro_servidor"] += 1
        elif a.rango != cuenta.rango:
            descartes["otro_rango"] += 1
        elif cuenta.cola is not None and a.cola is not None and a.cola != cuenta.cola:
            descartes["otra_cola"] += 1
        elif banda_skins is not None and a.skins is not None and not (banda_skins[0] <= a.skins <= banda_skins[1]):
            descartes["skins_muy_distintas"] += 1
        elif cuenta.rp is not None and a.rp is not None and abs(a.rp - cuenta.rp) > max(2000, cuenta.rp * 0.5):
            descartes["rp_muy_distinto"] += 1
        elif not valoraciones_solo_para_minimo and (a.valoraciones or 0) < min_valoraciones:
            motivo = "valoraciones_desconocidas" if a.valoraciones is None else "pocas_valoraciones"
            descartes[motivo] += 1
        elif (a.con_extras or a.skins_raras) != (cuenta.con_extras or cuenta.skins_raras) or (
            cuenta.skins_raras and not a.skins_raras
        ):
            descartes["extras_distintos"] += 1
        elif (
            (cuenta.skins is not None and a.skins is None)
            or (cuenta.rp is not None and cuenta.rp > 0 and a.rp is None)
            or (cuenta.cola == "Flex" and a.cola is None)
        ):
            descartes["datos_incompletos"] += 1
        else:
            similitud, _ = _similitud_cuenta(cuenta, a)
            if similitud is not None and similitud < SIMILITUD_MINIMA:
                descartes["similitud_baja"] += 1
            else:
                candidatos.append(a)

    convertidos, moneda_final, hubo_conversion = _normalizar_moneda(
        _deduplicar(candidatos, min_valoraciones, descartes), cuenta.moneda, tipo_cambio_usd_eur
    )
    activos = [a for a in convertidos if not a.vendido]
    vendidos = [a for a in convertidos if a.vendido]
    est_activos = comun_precios.resumir_grupo(activos, min_valoraciones)
    est_vendidos = comun_precios.resumir_grupo(vendidos, min_valoraciones)
    est_fiables = comun_precios.resumir_grupo(
        [a for a in activos if confianza(a) == "alta"], min_valoraciones
    )

    muestra = activos or vendidos
    comparables_ordenados = sorted(
        ((*_similitud_cuenta(cuenta, a), a) for a in muestra),
        key=_orden_comparable,
    )
    mas_cercanos = [
        {
            "titulo": a.titulo,
            "precio": a.precio,
            "skins": a.skins,
            "campeones": a.campeones,
            "esencia_azul": a.esencia_azul,
            "tipo_correo": a.tipo_correo,
            "valoraciones": a.valoraciones,
            "nota_vendedor_pct": a.nota_vendedor_pct,
            "similitud_pct": similitud,
            "cobertura_datos_pct": cobertura,
            "cola": a.cola,
            "rp": a.rp,
            "vendido": a.vendido,
            "url": a.url,
        }
        for similitud, cobertura, a in comparables_ordenados[:5]
    ]

    # "Vendido" acredita el estado, no el importe de cierre.
    referencia = est_activos or est_vendidos
    fuente = "activos" if est_activos else ("vendidos" if est_vendidos else None)
    precio_recomendado = referencia["mediana"] if referencia else None
    precio_venta_rapida = referencia["venta_rapida"] if referencia else None
    rango_recomendado = (
        {"minimo": precio_venta_rapida, "maximo": precio_recomendado}
        if precio_recomendado is not None and precio_venta_rapida is not None
        else None
    )
    beneficio_est = (
        beneficio_eldorado(
            precio_venta=precio_recomendado,
            juego=cuenta.juego,
            coste=coste,
            comision_venta_pct=comision_venta_pct,
            metodo_retirada=metodo_retirada,
            moneda=moneda_final or cuenta.moneda,
            tipo_cambio_usd_eur=tasa_efectiva,
        )
        if precio_recomendado is not None
        else None
    )

    avisos: list[str] = []
    if est_activos:
        avisos.append("La recomendación usa los precios listados de los anuncios activos comparables.")
    if est_vendidos:
        avisos.append("Los precios listados de anuncios marcados como vendidos no confirman el precio final.")
        if not est_activos:
            avisos.append("Sin activos, se usan como referencia los precios anunciados de los vendidos.")
    if any(cobertura is not None and cobertura < 100 for _, cobertura, _ in comparables_ordenados):
        avisos.append(
            "Hay datos incompletos. La similitud solo compara atributos conocidos. "
            "Consulta cobertura_datos_pct antes de interpretar el porcentaje."
        )
    if comparables_ordenados and comparables_ordenados[0][0] is None:
        avisos.append("No hay atributos adicionales en común para puntuar la similitud.")
    if descartes["similitud_baja"]:
        avisos.append(f"Se excluyeron anuncios con menos del {SIMILITUD_MINIMA} % de similitud.")
    if banda_skins is not None:
        avisos.append(
            f"Se filtraron ofertas con skins dentro de la banda comparable ({banda_skins[0]}–{banda_skins[1]})."
        )
    if hubo_conversion:
        avisos.append(
            f"Se convirtieron precios a {moneda_final} con tipo_cambio_usd_eur={tipo_cambio_usd_eur}."
        )
    if referencia and referencia["anuncios"] < 5:
        avisos.append(f"Muestra comparable pequeña ({referencia['anuncios']} {fuente}): tómalo como orientación.")
    if not est_activos and not est_vendidos:
        avisos.append("No se encontraron ofertas comparables con los criterios de tu cuenta.")

    return {
        "cuenta": cuenta.model_dump(),
        "moneda": moneda_final or cuenta.moneda,
        "banda_skins_aplicada": list(banda_skins) if banda_skins else None,
        "activos": est_activos,
        "vendedores_fiables": est_fiables,
        "vendidos": est_vendidos,
        "precio_venta_rapida": precio_venta_rapida,
        "precio_recomendado": precio_recomendado,
        "fuente_recomendacion": fuente,
        "rango_recomendado": rango_recomendado,
        "beneficio_estimado": beneficio_est,
        "comparables_mas_cercanos": mas_cercanos,
        "alertas": _alertas(muestra, min_valoraciones),
        "descartados": {k: v for k, v in descartes.items() if v},
        "avisos": avisos,
    }
