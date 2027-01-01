"""Servidor MCP para vender cuentas de juegos en Eldorado.gg: precios, beneficio y borradores."""

import re
import unicodedata
from decimal import DecimalException
from functools import wraps
from typing import Annotated, Literal
from urllib.parse import unquote_plus

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from ventas_comun.almacen import Almacen
from ventas_comun.precios import validar_url_http

from .inventario import InventarioLoL, Plazo, a_usd, textos
from .precios import (
    TIPO_CAMBIO_USD_EUR_DEFECTO,
    AnuncioCuenta,
    ColaLoL,
    CuentaObjetivo,
    MetodoRetirada,
    Moneda,
    TipoCorreo,
    analizar,
    beneficio_eldorado,
    normalizar_cola,
    normalizar_rango,
    precio_comprador,
    valorar_cuenta_mercado,
)

mcp = MCPServer(
    "eldorado",
    instructions=(
        "Ayuda a vender cuentas de juegos (como League of Legends) en Eldorado.gg: valorar una "
        "cuenta, calcular beneficio real tras comisiones y preparar el borrador de la oferta.\n"
        "- Este servidor NO extrae ofertas de otros vendedores ni toca el saldo ni retiradas: "
        "analizar_precios y valorar_cuenta trabajan con los anuncios que se les pasen.\n"
        "- NUNCA pidas ni guardes contraseñas, correos electrónicos ni credenciales de acceso en "
        "ningún campo del borrador; las credenciales de entrega se meten solo en el panel de Eldorado.\n"
        "- Distingue siempre entre og_email (correo original de creación), correo_sin_verificar "
        "(unverified), acceso_completo (full access) y sin_acceso.\n"
        "- El MCP funciona por SSH sin instalación adicional en Windows. No controla el PC. "
        "Si el usuario solicita leer el inventario y tienes acceso local autorizado, toma solo "
        "las estadísticas visibles del cliente de LoL. También puedes usar capturas recortadas "
        "o datos del usuario. No inventes datos ausentes ni pidas acceso remoto.\n"
        "- Usa valorar_cuenta con los anuncios disponibles, sin nivel ni lp. Con el precio acordado, "
        "crear_borrador_lol guarda el borrador y devuelve campos en una sola llamada. "
        "Si el usuario pide rellenar la web y ya dispones de navegador autorizado, usa solo campos "
        "en el formulario de cuentas de League of Legends de https://www.eldorado.gg/. "
        "Respeta los valores existentes. Deja imágenes, tipo de correo, credenciales y envío final "
        "al usuario. Si no tienes navegador, muestra los campos para copiar. No marques el borrador "
        "como publicado por el hecho de prepararlo.\n"
        "- Las comisiones de Eldorado (venta y retirada) son orientativas y conviene confirmarlas "
        "en el panel antes de publicar."
    ),
)

LEE = ToolAnnotations(read_only_hint=True)
LOCAL = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
LOCAL_DESTRUCTIVO = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, open_world_hint=False
)

EstadoPublicacion = Literal["borrador", "publicado", "vendido"]

_EXCEPCIONES_CLAVE = {"battle_pass", "battlepass", "game_pass", "pase_batalla"}
_PATRON_CLAVE_SENSIBLE = re.compile(
    r"(?:^|[_\-\s.])(?:pass|pwd|user|mail|login|clave|token|otp|2fa)(?:$|[_\-\s.])"
    r"|password|passwd|contrasena|secret|credencial|credential|correo|email|username|usuario"
    r"|recuperacion|recovery|(?:riot|account)[_\s.-]*id",
    re.IGNORECASE,
)
_EMAIL_EN_TEXTO = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CREDENCIAL_EN_TEXTO = re.compile(
    r"\b(?:password|passwd|pass|pwd|contrasena|clave|usuario|username|user|login|email|correo|"
    r"(?:riot|account)[_\s.-]*id|token|2fa|otp|secret|credencial|recovery)"
    r"(?:\s*/\s*(?:password|passwd|pass|pwd|contrasena|clave|usuario|username|user|login|email|correo))?"
    r"(?:\s*[:=]\s*|\s+-\s+)\S+",
    re.IGNORECASE,
)


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto)
        if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    ).lower()


_PASES_JUEGO = re.compile(r"\b(?:battle|game|season|event)\s+pass\b", re.IGNORECASE)


def _validar_sin_credenciales_texto(texto: str, campo: str) -> None:
    normalizado = _sin_tildes(texto)
    sin_pases = _PASES_JUEGO.sub(" ", normalizado)
    if _EMAIL_EN_TEXTO.search(normalizado) or _CREDENCIAL_EN_TEXTO.search(sin_pases):
        raise ValueError(
            f"El campo '{campo}' parece incluir un correo o credenciales de acceso. "
            "Nunca guardes contraseñas ni correos en borradores; introdúcelos solo en el panel de Eldorado."
        )


class Borrador(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, hide_input_in_errors=True, allow_inf_nan=False)

    juego: str = Field("League of Legends", min_length=2, max_length=60)
    titulo: str = Field(min_length=5, max_length=160)
    descripcion: str = Field(min_length=10, max_length=2000)
    precio: float = Field(gt=0, le=20000)
    moneda: Moneda = "EUR"
    servidor: str | None = Field(None, max_length=40, description="Ej. EUW, EUNE, NA")
    rango: str | None = Field(None, max_length=80, description="Ej. Unranked, Diamond IV, Master")
    cola: ColaLoL | None = Field(None, description="'Solo/Duo' o 'Flex'")
    nivel: int | None = Field(None, ge=1)
    lp: int | None = Field(None, ge=0)
    campeones: int | None = Field(None, ge=0)
    skins: int | None = Field(None, ge=0)
    skins_raras: bool = False
    skins_destacadas: list[str] = Field(default_factory=list, max_length=20)
    esencia_azul: int | None = Field(None, ge=0)
    rp: int | None = Field(None, ge=0)
    winrate_pct: float | None = Field(None, ge=0, le=100)
    honor: int | None = Field(None, ge=0, le=5)
    handleveled: bool | None = None
    tipo_correo: TipoCorreo | None = Field(
        None,
        description=(
            "og_email (correo original de creación), correo_sin_verificar (unverified), "
            "acceso_completo (full access) o sin_acceso"
        ),
    )
    entrega_instantanea: bool = False
    tiempo_entrega: str | None = Field(
        None, min_length=1, max_length=60, description="Ej. 'Instantánea', '20 min', '1 hora', '1 día'"
    )
    garantia_dias: int | None = Field(5, ge=0, le=365, description="Días de garantía / TradeShield")
    detalles_extra: dict[str, str | int | float | bool] = Field(
        default_factory=dict,
        description="Máximo 15 campos técnicos para otros juegos (nunca credenciales ni correos)",
    )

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

    @field_validator("detalles_extra")
    @classmethod
    def _validar_detalles_extra(
        cls, d: dict[str, str | int | float | bool]
    ) -> dict[str, str | int | float | bool]:
        if len(d) > 15:
            raise ValueError("detalles_extra admite un máximo de 15 campos.")
        for k, v in d.items():
            clave = k.strip()
            if not clave or len(clave) > 40:
                raise ValueError("Cada clave de detalles_extra debe tener entre 1 y 40 caracteres.")
            _validar_sin_credenciales_texto(clave, "clave de detalles_extra")
            norm = _sin_tildes(clave)
            if norm not in _EXCEPCIONES_CLAVE and _PATRON_CLAVE_SENSIBLE.search(norm):
                raise ValueError(
                    "Una clave de detalles_extra parece de credenciales o correo. "
                    "No guardes contraseñas ni accesos en borradores; introdúcelos solo en Eldorado."
                )
            if isinstance(v, str):
                if len(v) > 120:
                    raise ValueError(f"El valor de detalles_extra['{k}'] supera los 120 caracteres.")
                _validar_sin_credenciales_texto(v, f"detalles_extra.{k}")
        return d

    @model_validator(mode="after")
    def _validar_campos_texto(self) -> "Borrador":
        for campo, valor in self:
            if isinstance(valor, str):
                _validar_sin_credenciales_texto(valor, campo)
        for s in self.skins_destacadas:
            _validar_sin_credenciales_texto(s, "skins_destacadas")
        return self


def _almacen() -> Almacen:
    return Almacen("eldorado-mcp")


def _errores(f):
    @wraps(f)
    def envoltorio(*a, **kw):
        try:
            return f(*a, **kw)
        except DecimalException:
            raise ToolError("El importe o el tipo de cambio está fuera del rango admitido.") from None
        except ValueError as e:
            raise ToolError(str(e)) from None
    return envoltorio


def _con_pendientes(guardado: dict) -> dict:
    faltan = []
    if not guardado.get("servidor"):
        faltan.append("servidor")
    if not guardado.get("rango"):
        faltan.append("rango")
    if not guardado.get("tipo_correo"):
        faltan.append("tipo_correo")
    if not guardado.get("entrega_instantanea") and not (guardado.get("tiempo_entrega") or "").strip():
        faltan.append("tiempo_entrega")
    return {
        **guardado,
        **precio_comprador(guardado["precio"], moneda=guardado.get("moneda", "EUR")),
        "falta_por_decidir": faltan,
    }


def _validar_publicacion(guardado: dict) -> None:
    # Revalidar también borradores de versiones anteriores.
    datos = Borrador.model_validate(guardado).model_dump()
    faltan = _con_pendientes(datos)["falta_por_decidir"]
    if faltan:
        raise ValueError("Faltan datos para marcar como publicado: " + ", ".join(faltan))


@mcp.tool(annotations=LOCAL)
@_errores
def analizar_precios(
    producto: Annotated[str, Field(min_length=2, description="Ej. 'LoL Diamond IV EUW 60 skins'")],
    anuncios: Annotated[list[AnuncioCuenta], Field(min_length=1)],
    min_valoraciones: Annotated[int, Field(ge=0)] = 1,
    juego: str | None = None,
    servidor: str | None = None,
    solo_entrega_instantanea: bool = False,
    tipo_correo: TipoCorreo | None = None,
    valoraciones_solo_para_minimo: bool = False,
    moneda_objetivo: Moneda | None = None,
    tipo_cambio_usd_eur: Annotated[float, Field(gt=0)] | None = None,
) -> dict:
    """Calcula media, mediana y mínimo de ofertas de cuentas, separando rangos, extras, correo y vendidos.

    No mezcla monedas ni videojuegos distintos: si pasas anuncios en EUR y USD, indica
    tipo_cambio_usd_eur (p. ej. 0.92) para convertirlos antes de calcular. Con 5 o más anuncios
    que cumplen las valoraciones, se excluyen del mínimo precios por debajo del 60 % de su mediana.
    """
    resumen = analizar(
        anuncios,
        min_valoraciones=min_valoraciones,
        juego=juego,
        servidor=servidor,
        solo_entrega_instantanea=solo_entrega_instantanea,
        tipo_correo=tipo_correo,
        valoraciones_solo_para_minimo=valoraciones_solo_para_minimo,
        moneda_objetivo=moneda_objetivo,
        tipo_cambio_usd_eur=tipo_cambio_usd_eur,
    )
    if resumen["todos"] or resumen["vendidos"]:
        _almacen().guardar_estudio(producto, resumen)
    return resumen


@mcp.tool(annotations=LOCAL)
@_errores
def valorar_cuenta(
    cuenta: CuentaObjetivo,
    anuncios: Annotated[list[AnuncioCuenta], Field(min_length=1)],
    coste: Annotated[float, Field(ge=0, description="Coste de la cuenta o preparación")] = 0,
    comision_venta_pct: Annotated[float, Field(ge=0, lt=100)] | None = None,
    metodo_retirada: MetodoRetirada = "sepa",
    min_valoraciones: Annotated[int, Field(ge=0)] = 1,
    valoraciones_solo_para_minimo: bool = False,
    tipo_cambio_usd_eur: Annotated[float, Field(gt=0)] | None = None,
) -> dict:
    """Valora una cuenta concreta seleccionando solo ofertas realmente comparables.

    Compara juego, servidor, rango y extras. Para Solo/Duo o 0 RP se admite que el anuncio
    omita esos datos. Exige skins si se indican, Flex si se solicita y RP si el objetivo tiene RP.
    Puntúa los datos conocidos y muestra su cobertura. Excluye similitudes inferiores al 70 %.
    Ordena los cinco comparables por similitud (80 %) y cobertura (20 %) sin alterar la mediana.
    Prioriza precios de activos y separa los anuncios vendidos, cuyo precio final se desconoce. Calcula el
    beneficio con la tarifa del juego o con la comisión indicada explícitamente.
    """
    resumen = valorar_cuenta_mercado(
        cuenta=cuenta,
        anuncios=anuncios,
        coste=coste,
        comision_venta_pct=comision_venta_pct,
        metodo_retirada=metodo_retirada,
        min_valoraciones=min_valoraciones,
        valoraciones_solo_para_minimo=valoraciones_solo_para_minimo,
        tipo_cambio_usd_eur=tipo_cambio_usd_eur,
    )
    if resumen["activos"] or resumen["vendidos"]:
        etiqueta = f"{cuenta.juego} {cuenta.rango} {cuenta.servidor}"
        if cuenta.skins is not None:
            etiqueta += f" {cuenta.skins} skins"
        _almacen().guardar_estudio(etiqueta, resumen)
    return resumen


@mcp.tool(annotations=LEE)
@_errores
def historial_precios(producto: str) -> list[dict]:
    """Estudios de precio y valoraciones anteriores cuyo nombre contiene ese texto."""
    return _almacen().estudios(producto)


@mcp.tool(annotations=LEE)
@_errores
def calcular_beneficio(
    precio_venta: Annotated[float, Field(gt=0)],
    coste: Annotated[float, Field(ge=0, description="Coste de la cuenta o preparación")] = 0,
    comision_venta_pct: Annotated[
        float, Field(ge=0, lt=100, description="Comisión de venta en Eldorado (15 % en cuentas LoL)")
    ] | None = None,
    metodo_retirada: MetodoRetirada = "sepa",
    moneda: Moneda = "EUR",
    tipo_cambio_usd_eur: Annotated[
        float, Field(gt=0, description="Tipo de cambio 1 USD -> EUR para convertir fijos/mínimos USD")
    ] = TIPO_CAMBIO_USD_EUR_DEFECTO,
    retirada_pct: Annotated[float, Field(ge=0, lt=100)] | None = None,
    retirada_fija: Annotated[float, Field(ge=0)] | None = None,
    minimo_retirada: Annotated[float, Field(ge=0)] | None = None,
    otros: Annotated[float, Field(ge=0, description="Otros gastos")] = 0,
    juego: Annotated[str, Field(min_length=2, description="Juego para la tarifa de cuentas por defecto")] = "League of Legends",
) -> dict:
    """Calcula comisiones redondeadas al céntimo superior, saldo Eldorado, retirada y precio comprador.

    Sin impuestos. Usa la tarifa del juego salvo que se indique comision_venta_pct.
    Mínimos en USD para Europa: SEPA y Skrill 10, Payoneer 50, BTC 100 y USDC 200.
    Con 'ninguno' no se admiten cargos ni mínimos de retirada.
    """
    return beneficio_eldorado(
        precio_venta=precio_venta,
        juego=juego,
        coste=coste,
        otros=otros,
        comision_venta_pct=comision_venta_pct,
        metodo_retirada=metodo_retirada,
        moneda=moneda,
        tipo_cambio_usd_eur=tipo_cambio_usd_eur,
        retirada_pct=retirada_pct,
        retirada_fija=retirada_fija,
        minimo_retirada=minimo_retirada,
    )


@mcp.tool(annotations=LOCAL)
@_errores
def guardar_borrador(borrador: Borrador, borrador_id: int | None = None) -> dict:
    """Guarda un borrador de oferta para Eldorado. Con borrador_id, sustituye ese borrador.

    Rechaza correos y credenciales reconocibles. Nunca incluyas datos de acceso.
    """
    datos = Borrador.model_validate(borrador.model_dump()).model_dump()
    a = _almacen()
    r = a.editar(borrador_id, datos) if borrador_id is not None else a.crear(datos)
    return _con_pendientes(r)


@mcp.tool(annotations=LOCAL)
@_errores
def crear_borrador_lol(
    inventario: InventarioLoL,
    precio: Annotated[float, Field(gt=0, le=20000, allow_inf_nan=False)],
    moneda: Moneda,
    tipo_cambio_usd_eur: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
    plazo: Plazo | None = None,
) -> dict:
    """Guarda el borrador en inglés y devuelve los campos públicos del formulario. Nunca publica.

    Usa las estadísticas verificadas de la cuenta, sin identificadores. Basta con servidor y rango.
    Omite los datos desconocidos. Para EUR indica un cambio actualizado (euros por USD).
    Usa solo la clave campos para rellenar la oferta. Correo, imágenes y publicación son manuales.
    """
    titulo, descripcion = textos(inventario)
    precio_usd = float(a_usd(precio, moneda, tipo_cambio_usd_eur))
    borrador = Borrador(
        **inventario.model_dump(), titulo=titulo, descripcion=descripcion,
        precio=precio_usd, moneda="USD",
        entrega_instantanea=plazo == "Instant", tiempo_entrega=plazo,
    )
    campos = _campos_publicos(borrador)
    guardado = _almacen().crear(borrador.model_dump())
    return {**_con_pendientes(guardado), "campos": campos}


@mcp.tool(annotations=LEE)
@_errores
def preparar_publicacion(
    borrador_id: int,
    tipo_cambio_usd_eur: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
) -> dict:
    """Recupera los campos públicos del formulario sin duplicar el borrador ni publicarlo."""
    guardado = _almacen().ver(borrador_id)
    if guardado["estado_publicacion"] != "borrador":
        raise ValueError("Solo se pueden preparar borradores sin publicar.")
    campos = _campos_publicos(Borrador.model_validate(guardado), tipo_cambio_usd_eur)
    return {"id": borrador_id, "campos": campos}


def _campos_publicos(b: Borrador, tipo_cambio_usd_eur: float | None = None) -> dict:
    if b.juego.casefold() != "league of legends" or not b.servidor or not b.rango:
        raise ValueError("Se necesita un borrador de League of Legends con servidor y rango.")
    campos = b.model_dump(include={
        "juego", "titulo", "descripcion", "servidor", "rango", "cola", "lp", "nivel",
        "campeones", "skins", "esencia_azul", "rp", "winrate_pct", "tiempo_entrega",
    }, exclude_none=True)
    campos["juego"] = "League of Legends"
    if b.entrega_instantanea:
        campos["tiempo_entrega"] = "Instant"
    campos["precio_usd"] = a_usd(b.precio, b.moneda, tipo_cambio_usd_eur)
    return campos


@mcp.tool(annotations=LEE)
@_errores
def revisar_borrador(borrador_id: int) -> dict:
    """Recupera un borrador con los datos pendientes y el precio orientativo para el comprador."""
    return _con_pendientes(_almacen().ver(borrador_id))


@mcp.tool(annotations=LEE)
@_errores
def listar_borradores(estado: EstadoPublicacion | None = None) -> list[dict]:
    """Los borradores guardados. Con estado, filtra por 'borrador', 'publicado' o 'vendido'."""
    return _almacen().listar(estado)


@mcp.tool(annotations=LOCAL)
@_errores
def marcar_borrador(
    borrador_id: int,
    estado: EstadoPublicacion,
    url: str | None = None,
) -> dict:
    """Cambia el estado local de un borrador ('borrador', 'publicado' o 'vendido').

    Para marcar como publicado completa primero los datos pendientes. La URL de Eldorado es opcional.
    """
    enlace = validar_url_http(url, ("eldorado.gg",)) if url is not None else None
    if enlace:
        _validar_sin_credenciales_texto(unquote_plus(enlace), "url")
    actualizado = _almacen().actualizar_estado(
        borrador_id,
        estado,
        item_id=enlace,
        limpiar_item_id=(estado == "borrador" and enlace is None),
        validar=_validar_publicacion if estado == "publicado" else None,
    )
    return _con_pendientes(actualizado)


@mcp.tool(annotations=LOCAL_DESTRUCTIVO)
@_errores
def eliminar_borrador(borrador_id: int) -> dict:
    """Elimina un borrador de la base de datos local de forma atómica."""
    b = _almacen().eliminar(borrador_id)
    return {"eliminado": True, "id": borrador_id, "titulo": b["titulo"]}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
