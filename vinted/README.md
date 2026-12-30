# vinted-mcp

Ayuda a vender en Vinted desde Claude.

| Herramienta | Qué hace |
|---|---|
| `analizar_precios` | Media, mediana, máximo y mínimo de los anuncios, con los estados de Vinted |
| `historial_precios` | Estudios anteriores de un producto |
| `calcular_beneficio` | Beneficio, margen y precio mínimo para no perder |
| `guardar_borrador`, `listar_borradores` | Anuncios preparados para subirlos a mano |
| `revisar_borrador` | Recupera por ID el anuncio y señala si faltan estado, categoría o tamaño de paquete |

Por defecto se exige una reseña para todo el estudio. Con `valoraciones_solo_para_minimo=True`,
el umbral `min_valoraciones` solo se aplica al mínimo. Si nadie lo alcanza, se conserva la media
y el mínimo queda en `null`. [Wallapop](../wallapop/README.md) usa el mismo criterio de confianza.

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
