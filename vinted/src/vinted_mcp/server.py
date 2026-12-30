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

Estado = Literal[
    "nuevo_con_etiquetas", "nuevo_sin_etiquetas", "muy_bueno", "bueno", "satisfactorio",
    "no_funciona_del_todo",
]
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


@mcp.tool(annotations=LOCAL)
@_errores
def analizar_precios(
    producto: Annotated[str, Field(min_length=2, description="Qué se quiere vender")],
    anuncios: Annotated[list[Anuncio], Field(min_length=1)],
    min_valoraciones: Annotated[int, Field(ge=0)] = 1,
    valoraciones_solo_para_minimo: bool = False,
) -> dict:
    """Calcula media, mediana, mínimo y máximo de los anuncios, separando usados, nuevos y lotes.

    Los anuncios salen de lo que comparta la persona: texto copiado de la página, capturas o datos
    escritos. Usa el precio del artículo, no el que incluye la protección al comprador. Deja vacío lo
    que no se vea; no lo supongas. Descarta duplicados, reservados, los que no funcionan y,
    por defecto, vendedores sin reseñas. Si piden la media general y el mínimo de perfiles con
    reseñas, usa valoraciones_solo_para_minimo=True. El mínimo será nulo si nadie alcanza
    min_valoraciones. Avisa de los sospechosos y guarda el estudio.
    """
    resumen = precios.analizar(
        anuncios, NUEVOS, AVERIADOS, min_valoraciones,
        valoraciones_solo_para_minimo=valoraciones_solo_para_minimo,
    )
    if resumen["todos"]:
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
    """Beneficio, margen y precio mínimo para no perder dinero. No incluye impuestos.

    En Vinted el envío y la tasa los paga el comprador, por eso no se piden.
    """
    return precios.beneficio(precio_venta, coste, otros=otros)


def _con_pendientes(guardado: dict) -> dict:
    campos = ("estado", "categoria", "tamano_paquete")
    return {**guardado, "falta_por_decidir": [k for k in campos if not guardado.get(k)]}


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
def listar_borradores() -> list[dict]:
    """Los borradores guardados."""
    return _almacen().listar()


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
