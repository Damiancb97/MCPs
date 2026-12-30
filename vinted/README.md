# vinted-mcp

Ayuda a vender en Vinted desde Claude.

| Herramienta | Qué hace |
|---|---|
| `analizar_precios` | Media, mediana y mínimo de los anuncios, separando activos y vendidos |
| `historial_precios` | Estudios anteriores de un producto |
| `calcular_beneficio` | Beneficio, margen, precio mínimo para no perder y precio orientativo para el comprador |
| `guardar_borrador`, `listar_borradores` | Anuncios preparados para subirlos a mano (con filtro opcional por estado) |
| `revisar_borrador` | Recupera por ID el anuncio y señala si faltan estado, categoría o tamaño de paquete |
| `marcar_borrador`, `eliminar_borrador` | Marca un borrador como `borrador`, `publicado` o `vendido`, o lo elimina localmente |

Por defecto se exige una reseña para todo el estudio. Con `valoraciones_solo_para_minimo=True`,
el umbral `min_valoraciones` solo se aplica al mínimo. Si nadie lo alcanza, se conserva la media
y el mínimo queda en `null`. En grupos de 5 o más anuncios, los precios por debajo del 60 % de la
mediana se excluyen del mínimo para evitar anuncios gancho. Los anuncios con `vendido=True` se
muestran aparte en `vendidos`. [Wallapop](../wallapop/README.md) usa los mismos criterios.

## Lo que no hace, a propósito

Ni busca ni publica. Las condiciones de Vinted (cláusula 6) prohíben bots, scrapers y extraer datos
sin permiso, y su API oficial, [Vinted Pro Integrations](https://pro-docs.svc.vinted.com/), solo
admite empresas Pro aprobadas.

## Añadirlo a Claude

Claude Code, en este servidor:

    claude mcp add --scope user vinted -- ~/projects/MCPs/vinted/.venv/bin/vinted-mcp

Claude Code, en otro ordenador con acceso SSH por clave:

    claude mcp add --scope user vinted ssh USUARIO@SERVIDOR projects/MCPs/vinted/.venv/bin/vinted-mcp

App de Claude: crea el instalador y ábrelo.

    npx @anthropic-ai/mcpb pack extension vinted.mcpb

## Desarrollo

    uv sync && .venv/bin/pytest

Los borradores y el histórico están en `~/.local/share/vinted-mcp/ventas.db`, fuera de Git.
