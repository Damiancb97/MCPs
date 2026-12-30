"""Servidor MCP para vender en Vinted: precios, beneficio y borradores."""

from functools import wraps
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from ventas_comun import precios
from ventas_comun.almacen import Almacen

mcp = MCPServer(
    "vinted",
    instructions=(
        "Ayuda a vender en Vinted: valorar un producto y preparar el anuncio.\n"
        "- Este servidor NO busca ni publica: las condiciones de Vinted prohíben bots y extraer"
        " datos, y su API oficial solo admite empresas aprobadas. analizar_precios trabaja con los"
        " anuncios que se le pasen, y el borrador lo sube la persona a mano.\n"
        "- No inventes el estado, la talla, la marca ni los defectos del producto: pregúntalo.\n"
        "- Las fotos y la descripción tienen que ser propias y mostrar los defectos.\n"
        "- Para comparar con Wallapop, haz el mismo estudio con el servidor de Wallapop."
    ),
)

LEE = ToolAnnotations(read_only_hint=True)
LOCAL = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
LOCAL_DESTRUCTIVO = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, open_world_hint=False
)

Estado = Literal[
    "nuevo_con_etiquetas", "nuevo_sin_etiquetas", "muy_bueno", "bueno", "satisfactorio",
    "no_funciona_del_todo",
]
EstadoPublicacion = Literal["borrador", "publicado", "vendido"]
NUEVOS = {"nuevo_con_etiquetas", "nuevo_sin_etiquetas"}
AVERIADOS = {"no_funciona_del_todo"}


class Anuncio(precios.Anuncio):
    estado: Estado | None = Field(None, description="Estado que declara el vendedor, si se sabe")


class Borrador(BaseModel):
    titulo: str = Field(min_length=5, max_length=100)
    descripcion: str = Field(min_length=5, max_length=2000)
    precio: float = Field(gt=0, le=20000)
    estado: Estado | None = None
    categoria: str | None = None
    marca: str | None = None
    talla: str | None = None
    colores: list[str] = Field(default_factory=list, max_length=2)
    material: str | None = None
    tamano_paquete: Literal["pequeno", "mediano", "grande"] | None = None


def _almacen() -> Almacen:
    return Almacen("vinted-mcp")


def _errores(f):
    @wraps(f)
    def envoltorio(*a, **kw):
        try:
            return f(*a, **kw)
        except ValueError as e:
            raise ToolError(str(e)) from None
    return envoltorio


def _precio_comprador(precio: float) -> dict:
    """Protección al comprador orientativa en Vinted (~5 % + 0,70 €, sin envío)."""
    proteccion = round(0.70 + precio * 0.05, 2)
    return {
        "proteccion_comprador_orientativa": proteccion,
        "precio_comprador_orientativo": round(precio + proteccion, 2),
    }


@mcp.tool(annotations=LOCAL)
@_errores
def analizar_precios(
    producto: Annotated[str, Field(min_length=2, description="Qué se quiere vender")],
    anuncios: Annotated[list[Anuncio], Field(min_length=1)],
    min_valoraciones: Annotated[int, Field(ge=0)] = 1,
    valoraciones_solo_para_minimo: bool = False,
) -> dict:
    """Calcula media, mediana y mínimo de los anuncios, separando usados, nuevos, lotes y vendidos.

    Los anuncios salen de lo que comparta la persona: texto copiado de la página, capturas o datos
    escritos. Usa el precio del artículo, no el que incluye la protección al comprador. Marca
    vendido=True cuando el anuncio ya aparezca vendido para separarlo de los activos. Deja vacío lo
    que no se vea; no lo supongas. Descarta duplicados, reservados, los que no funcionan y,
    por defecto, vendedores sin reseñas. En grupos de 5 o más anuncios, los precios sospechosamente
    bajos (< 60 % de la mediana) no entran en el mínimo. Si piden la media general y el mínimo de
    perfiles con reseñas, usa valoraciones_solo_para_minimo=True. El mínimo será nulo si nadie
    alcanza min_valoraciones. Avisa de los sospechosos y guarda el estudio.
    """
    resumen = precios.analizar(
        anuncios, NUEVOS, AVERIADOS, min_valoraciones,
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
    otros: Annotated[float, Field(ge=0, description="Embalaje, luz, promoción...")] = 0,
) -> dict:
    """Beneficio, margen, precio mínimo para no perder y precio orientativo para el comprador.

    No incluye impuestos. En Vinted el envío y la tasa los paga el comprador; se añade el coste
    orientativo de protección al comprador (~5 % + 0,70 €, sin envío) para ajustar precios.
    """
    return {**precios.beneficio(precio_venta, coste, otros=otros), **_precio_comprador(precio_venta)}


def _con_pendientes(guardado: dict) -> dict:
    campos = ("estado", "categoria", "tamano_paquete")
    return {
        **guardado,
        **_precio_comprador(guardado["precio"]),
        "falta_por_decidir": [k for k in campos if not guardado.get(k)],
    }


@mcp.tool(annotations=LOCAL)
@_errores
def guardar_borrador(borrador: Borrador, borrador_id: int | None = None) -> dict:
    """Guarda un anuncio para subirlo a mano. Con borrador_id, sustituye por completo ese borrador."""
    datos = borrador.model_dump()
    a = _almacen()
    r = a.editar(borrador_id, datos) if borrador_id is not None else a.crear(datos)
    return _con_pendientes(r)


@mcp.tool(annotations=LEE)
@_errores
def revisar_borrador(borrador_id: int) -> dict:
    """Recupera un anuncio con los datos pendientes para subirlo a mano a Vinted."""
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

    Opcionalmente guarda la URL del anuncio en Vinted (en item_id) para tenerlo localizado.
    """
    enlace = url.strip() if url is not None else None
    if enlace is not None and not enlace.startswith(("http://", "https://")):
        raise ValueError("La URL debe empezar por http:// o https://.")
    actualizado = _almacen().actualizar_estado(
        borrador_id,
        estado,
        item_id=enlace,
        limpiar_item_id=(estado == "borrador" and enlace is None),
    )
    return _con_pendientes(actualizado)


@mcp.tool(annotations=LOCAL_DESTRUCTIVO)
@_errores
def eliminar_borrador(borrador_id: int) -> dict:
    """Elimina un borrador de la base de datos local."""
    b = _almacen().eliminar(borrador_id)
    return {"eliminado": True, "id": borrador_id, "titulo": b["titulo"]}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
