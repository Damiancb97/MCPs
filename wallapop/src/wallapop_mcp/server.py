"""Servidor MCP para vender en Wallapop: precios, borradores y publicación con la API oficial."""

import getpass
import sys
from functools import wraps
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, field_validator
from ventas_comun import precios
from ventas_comun.almacen import Almacen

from .api import PORTAL, ErrorWallapop, RespuestaIncierta, Tokens, Wallapop

mcp = MCPServer(
    "wallapop",
    instructions=(
        "Ayuda a vender en Wallapop: valorar un producto, preparar el anuncio y publicarlo.\n"
        "- Este servidor NO busca anuncios de otros: las condiciones de Wallapop prohíben extraerlos"
        " de forma automática. analizar_precios trabaja con los que se le pasen.\n"
        "- Para comparar con Vinted, haz el mismo estudio con el servidor de Vinted.\n"
        "- No inventes el estado, los accesorios ni el funcionamiento del producto: pregúntalo.\n"
        "- Antes de publicar, añadir fotos, cambiar un precio o marcar algo como vendido, enseña a"
        " la persona exactamente qué se va a hacer y espera su sí."
    ),
)

LEE = ToolAnnotations(read_only_hint=True)
LOCAL = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
LOCAL_DESTRUCTIVO = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, open_world_hint=False
)
PUBLICA = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)


Estado = Literal[
    "sin_abrir", "nuevo", "en_su_caja", "como_nuevo", "buen_estado", "aceptable", "averiado"
]
EstadoPublicacion = Literal["borrador", "publicando", "incierto", "publicado"]
NUEVOS = {"sin_abrir", "nuevo"}
AVERIADOS = {"averiado"}


def _almacen() -> Almacen:
    return Almacen("wallapop-mcp")


class Anuncio(precios.Anuncio):
    estado: Estado | None = Field(None, description="Estado que declara el vendedor, si se sabe")


class Borrador(BaseModel):
    titulo: str = Field(min_length=3, max_length=50)
    descripcion: str = Field(min_length=10, max_length=640)
    precio: float = Field(gt=0, le=20000)
    estado: Estado | None = None
    categoria_id: str | None = Field(None, description="Id asignable, de buscar_categoria")
    atributos: dict[str, str | int | float | list[str]] = Field(
        default_factory=dict,
        description="Atributos con los ids que devuelve atributos_categoria (brand, condition...)",
    )
    hashtags: list[str] = Field(
        default_factory=list, max_length=10,
        description="Etiquetas sin #, p. ej. ['gaming', 'auriculares']",
    )
    fotos: list[str] = Field(
        default_factory=list, max_length=10,
        description="URLs públicas y directas a JPG de hasta 10 MB. La primera es la portada",
    )
    envio: bool = True
    peso_max_kg: Literal[1, 2, 5, 10, 20, 30] | None = None

    @field_validator("fotos")
    @classmethod
    def _limpiar_fotos(cls, fotos: list[str]) -> list[str]:
        return [url.strip() for url in fotos]

    @field_validator("hashtags")
    @classmethod
    def _limpiar_hashtags(cls, etiquetas: list[str]) -> list[str]:
        limpias: list[str] = []
        for e in etiquetas:
            t = e.strip().lstrip("#").strip()
            if t and t not in limpias:
                limpias.append(t)
        return limpias


def _errores(f):
    @wraps(f)
    def envoltorio(*a, **kw):
        try:
            return f(*a, **kw)
        except (ErrorWallapop, ValueError) as e:
            raise ToolError(str(e)) from None
    return envoltorio


def _faltan(b: Borrador) -> list[str]:
    faltan = []
    if not b.categoria_id:
        faltan.append("categoria_id")
    if not b.fotos:
        faltan.append("fotos (al menos una URL pública a un JPG)")
    try:
        for foto in b.fotos:
            precios.validar_url_http(foto)
    except ValueError:
        faltan.append("fotos con URL http(s) válida")
    if b.envio and not b.peso_max_kg:
        faltan.append("peso_max_kg")
    return faltan


def _cuerpo(b: Borrador) -> dict:
    envio: dict = {"allowed_by_user": b.envio}
    if b.envio:
        envio["max_weight_kg"] = b.peso_max_kg
    item: dict = {
        "category_leaf_id": b.categoria_id,
        "title": b.titulo,
        "description": b.descripcion,
        "price": {"cash_amount": b.precio, "currency": "EUR"},
        "attributes": b.atributos,
        "delivery": envio,
    }
    if b.hashtags:
        item["hashtags"] = b.hashtags
    return {
        "item": item,
        "main_image": {"url": b.fotos[0]},
    }


# --- Precios ---------------------------------------------------------------

@mcp.tool(annotations=LOCAL)
@_errores
def analizar_precios(
    producto: Annotated[str, Field(min_length=2, description="Qué se quiere vender")],
    anuncios: Annotated[list[Anuncio], Field(min_length=1)],
    min_valoraciones: Annotated[int, Field(ge=0)] = 1,
    solo_con_envio: bool = False,
    valoraciones_solo_para_minimo: bool = False,
) -> dict:
    """Calcula media, mediana y mínimo de los anuncios, separando usados, nuevos, lotes y vendidos.

    Los anuncios salen de lo que comparta la persona: texto copiado de la página, capturas o datos
    escritos. Marca vendido=True cuando el anuncio ya aparezca vendido para separarlo de los
    activos. Deja vacío lo que no se vea; no lo supongas. Descarta duplicados, reservados,
    averiados y, por defecto, vendedores sin reseñas. En grupos de 5 o más anuncios, los precios
    sospechosamente bajos (< 60 % de la mediana) no entran en el mínimo. Si piden la media general
    y el mínimo de perfiles con reseñas, usa valoraciones_solo_para_minimo=True. El mínimo será
    nulo si nadie alcanza min_valoraciones. Avisa de los sospechosos y guarda el estudio.
    """
    resumen = precios.analizar(
        anuncios, NUEVOS, AVERIADOS, min_valoraciones, solo_con_envio,
        valoraciones_solo_para_minimo=valoraciones_solo_para_minimo,
    )
    if resumen["todos"] or resumen["vendidos"]:
        _almacen().guardar_estudio(producto, resumen)
    return resumen


@mcp.tool(annotations=LEE)
@_errores
def historial_precios(producto: str) -> list[dict]:
    """Estudios de precio anteriores cuyo producto contiene ese texto, del más nuevo al más viejo."""
    return _almacen().estudios(producto)


@mcp.tool(annotations=LEE)
@_errores
def calcular_beneficio(
    precio_venta: Annotated[float, Field(gt=0)],
    coste: Annotated[float, Field(ge=0, description="Lo que costó comprarlo o fabricarlo")],
    envio: Annotated[float, Field(ge=0, description="Solo si lo paga el vendedor")] = 0,
    otros: Annotated[float, Field(ge=0, description="Embalaje, luz, promoción...")] = 0,
    comision_pct: Annotated[float, Field(ge=0, lt=100, description="Si la paga el vendedor")] = 0,
) -> dict:
    """Beneficio, margen y precio mínimo para no perder dinero. No incluye impuestos."""
    return precios.beneficio(precio_venta, coste, envio, otros, comision_pct)


# --- Borradores ------------------------------------------------------------

@mcp.tool(annotations=LOCAL)
@_errores
def guardar_borrador(borrador: Borrador, borrador_id: int | None = None) -> dict:
    """Guarda un anuncio sin publicarlo. Con borrador_id, sustituye por completo ese borrador."""
    datos = borrador.model_dump()
    a = _almacen()
    r = a.editar(borrador_id, datos) if borrador_id is not None else a.crear(datos)
    return {**r, "falta_para_publicar_por_api": _faltan(borrador)}


@mcp.tool(annotations=LEE)
@_errores
def listar_borradores(estado: EstadoPublicacion | None = None) -> list[dict]:
    """Los borradores guardados, con su estado de publicación. Opcionalmente filtra por estado."""
    return _almacen().listar(estado)


@mcp.tool(annotations=LEE)
@_errores
def revisar_borrador(borrador_id: int) -> dict:
    """Recupera el anuncio y los datos pendientes para la API, sin publicar.

    Comprueba localmente si se configuró la cuenta Pro. Usa estado_conexion para verificarla.
    """
    guardado = _almacen().ver(borrador_id)
    return {
        **guardado,
        "falta_para_publicar_por_api": _faltan(Borrador.model_validate(guardado)),
        "cuenta_pro_configurada": Tokens().configurado(),
    }


@mcp.tool(annotations=LOCAL_DESTRUCTIVO)
@_errores
def eliminar_borrador(borrador_id: int) -> dict:
    """Elimina un borrador de la base de datos local. No borra anuncios ya publicados en Wallapop."""
    b = _almacen().eliminar(borrador_id)
    return {"eliminado": True, "id": borrador_id, "titulo": b["titulo"]}


@mcp.tool(annotations=LOCAL)
@_errores
def resolver_borrador_incierto(
    borrador_id: int,
    publicado: bool,
    item_id: str | None = None,
) -> dict:
    """Desbloquea un borrador que quedó en estado 'incierto' tras un corte al publicar.

    Comprueba primero mis_anuncios:
    - Si el anuncio sí se publicó en Wallapop, pasa publicado=True y su item_id.
    - Si no se publicó, pasa publicado=False para devolverlo a 'borrador' y poder editarlo o reintentar.
    """
    a = _almacen()
    guardado = a.ver(borrador_id)
    if guardado["estado_publicacion"] != "incierto":
        raise ValueError(
            f"El borrador {borrador_id} está en estado '{guardado['estado_publicacion']}', "
            "no en 'incierto'."
        )
    if publicado:
        id_limpio = (item_id or "").strip()
        if not id_limpio:
            raise ValueError("Si publicado=True, debes indicar el item_id del anuncio en Wallapop.")
        ok = a.cambiar_estado(borrador_id, "incierto", "publicado", id_limpio)
    else:
        ok = a.cambiar_estado(borrador_id, "incierto", "borrador", limpiar_item_id=True)
    if not ok:
        raise ValueError(f"El borrador {borrador_id} cambió de estado mientras se resolvía.")
    return a.ver(borrador_id)


# --- API oficial (requiere Wallapop Pro) -----------------------------------

@mcp.tool(annotations=LEE)
@_errores
def estado_conexion() -> dict:
    """Dice si hay una cuenta Pro conectada y, si la hay, cuántos anuncios admite."""
    if not Tokens().configurado():
        return {
            "conectado": False,
            "funciona_sin_conectar": [
                "analizar_precios", "historial_precios", "calcular_beneficio", "guardar_borrador",
                "listar_borradores", "revisar_borrador", "eliminar_borrador",
            ],
            "para_conectar": "Suscripción Pro y ejecutar 'wallapop-mcp login' en el servidor.",
        }
    return {"conectado": True, "limites": Wallapop().limites()}


@mcp.tool(annotations=LEE)
@_errores
def buscar_categoria(texto: str) -> list[dict]:
    """Busca categorías en las que se puede publicar y devuelve su id y su ruta."""
    encontradas: list[dict] = []

    def recorrer(cats: list[dict], ruta: str) -> None:
        for c in cats:
            aqui = f"{ruta} > {c['name']}" if ruta else c["name"]
            if c.get("assignable_to_item") and texto.lower() in aqui.lower():
                encontradas.append({"id": str(c["id"]), "ruta": aqui})
            recorrer(c.get("subcategories") or [], aqui)

    recorrer(Wallapop().categorias(), "")
    return encontradas[:40]


@mcp.tool(annotations=LEE)
@_errores
def atributos_categoria(categoria_id: str) -> list[dict]:
    """Atributos de una categoría: cuáles son obligatorios y qué valores aceptan."""
    return Wallapop().atributos(categoria_id)


@mcp.tool(annotations=LEE)
@_errores
def mis_anuncios(siguiente: str | None = None) -> dict:
    """Tus anuncios en Wallapop. Para la página siguiente, pasa el 'next' de meta."""
    return Wallapop().mis_anuncios(siguiente)


@mcp.tool(annotations=PUBLICA)
@_errores
def publicar_borrador(borrador_id: int, confirmado: bool = False) -> dict:
    """Publica un borrador en Wallapop.

    Sin confirmado=True solo devuelve la vista previa. Usa True únicamente si la persona ha visto
    esa vista previa y ha dicho que sí.
    """
    a = _almacen()
    guardado = a.ver(borrador_id)
    b = Borrador.model_validate({k: v for k, v in guardado.items() if k in Borrador.model_fields})
    if faltan := _faltan(b):
        raise ValueError("Al borrador le falta: " + ", ".join(faltan) + ".")
    if not confirmado:
        return {"publicado": False, "vista_previa": b.model_dump()}
    w = Wallapop()
    w.tokens.acceso()  # si no hay sesión, falla antes de tocar el borrador
    if not a.cambiar_estado(borrador_id, "borrador", "publicando"):
        raise ValueError(
            f"El borrador {borrador_id} está en estado '{guardado['estado_publicacion']}': "
            "comprueba mis_anuncios antes de volver a publicarlo."
        )
    try:
        item = w.crear(_cuerpo(b))
    except RespuestaIncierta as e:
        a.cambiar_estado(borrador_id, "publicando", "incierto")
        raise ErrorWallapop(f"{e} Puede que se haya publicado: míralo en mis_anuncios.") from None
    except ErrorWallapop:
        a.cambiar_estado(borrador_id, "publicando", "borrador")
        raise
    a.cambiar_estado(borrador_id, "publicando", "publicado", item)
    fallos = []
    for orden, url in enumerate(b.fotos[1:], start=1):
        try:
            w.anadir_foto(item, url, orden)
        except ErrorWallapop as e:
            fallos.append({"foto": url, "error": str(e)})
    return {"publicado": True, "item_id": item, "fotos_con_error": fallos}


@mcp.tool(annotations=PUBLICA)
@_errores
def anadir_fotos(
    item_id: str,
    fotos: Annotated[list[str], Field(min_length=1, max_length=10)],
    orden_inicial: Annotated[int, Field(ge=0)] | None = None,
) -> dict:
    """Añade fotos (URLs públicas http/https a JPG) a un anuncio ya publicado en Wallapop.

    Útil para reintentar fotos que fallaron al publicar o sumar fotos adicionales. Si no se indica
    orden_inicial, se añaden a continuación de las existentes. Pide antes el sí de la persona.
    """
    fotos = [precios.validar_url_http(foto) for foto in fotos]
    w = Wallapop()
    inicio = len(w.ver(item_id).get("images") or []) if orden_inicial is None else orden_inicial
    if inicio + len(fotos) > 10:
        raise ValueError("Wallapop admite un máximo de 10 fotos por anuncio.")
    anadidas = []
    fallos = []
    for orden, url in enumerate(fotos, start=inicio):
        try:
            w.anadir_foto(item_id, url, orden)
            anadidas.append({"foto": url, "orden": orden})
        except ErrorWallapop as e:
            fallos.append({"foto": url, "orden": orden, "error": str(e)})
    return {"item_id": item_id, "anadidas": anadidas, "fotos_con_error": fallos}


@mcp.tool(annotations=PUBLICA)
@_errores
def cambiar_precio(item_id: str, precio: Annotated[float, Field(gt=0, le=20000)]) -> dict:
    """Cambia el precio de uno de tus anuncios publicados. Pide antes el sí de la persona."""
    return {"antes": Wallapop().cambiar_precio(item_id, precio), "ahora": precio}


@mcp.tool(annotations=PUBLICA)
@_errores
def gestionar_anuncio(item_id: str, accion: Literal["reservar", "quitar_reserva", "vendido"]) -> dict:
    """Reserva un anuncio, quita la reserva o lo marca como vendido fuera de Wallapop.

    Pide antes el sí de la persona.
    """
    rutas = {"reservar": "reserve", "quitar_reserva": "unreserve", "vendido": "sold"}
    Wallapop().accion(item_id, rutas[accion])
    return {"item_id": item_id, "hecho": accion}


def _login() -> None:
    print(f"1. Abre {PORTAL}\n2. Entra con tu cuenta de Wallapop Pro.\n3. Copia el refresh token.\n")
    refresh = getpass.getpass("Pégalo aquí (no se verá): ").strip()
    if not refresh:
        sys.exit("No has pegado nada; no se ha cambiado nada.")
    t = Tokens()
    t.guardar_refresh(refresh)
    try:
        t.acceso(forzar=True)
    except ErrorWallapop as e:
        sys.exit(str(e))
    print("Conectado. El token queda guardado solo para tu usuario.")


def main() -> None:
    if sys.argv[1:] == ["login"]:
        _login()
    elif sys.argv[1:]:
        sys.exit("Uso: wallapop-mcp [login]")
    else:
        mcp.run()


if __name__ == "__main__":
    main()
