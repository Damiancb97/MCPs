# wallapop-mcp

Ayuda a vender en Wallapop desde Claude. Para Vinted está [vinted](../vinted/).

| Herramienta | Qué hace | ¿Necesita Pro? |
|---|---|---|
| `analizar_precios` | Media, mediana y mínimo de los anuncios, con filtro de reseñas, alertas y vendidos | No |
| `historial_precios` | Estudios anteriores de un producto | No |
| `calcular_beneficio` | Beneficio, margen y precio mínimo para no perder | No |
| `guardar_borrador`, `listar_borradores` | Anuncios preparados sin publicar (con filtro opcional por estado) | No |
| `revisar_borrador` | Recupera un anuncio por ID, indica los datos pendientes y comprueba si hay cuenta Pro configurada | No |
| `eliminar_borrador`, `resolver_borrador_incierto` | Elimina un borrador local o desbloquea uno que quedó en estado `incierto` | No |
| `estado_conexion` | Si hay cuenta conectada y cuántos anuncios admite | No |
| `buscar_categoria`, `atributos_categoria` | Datos que pide Wallapop para publicar | Sí |
| `publicar_borrador`, `anadir_fotos` | Vista previa, publicación y subida/reintento de fotos en anuncios publicados | Sí |
| `mis_anuncios`, `cambiar_precio`, `gestionar_anuncio` | Gestión de lo publicado | Sí |

## Lo que no hace, a propósito

No busca anuncios de otros vendedores. Las condiciones de uso de Wallapop (3.1.2, puntos 15 y 17)
prohíben extraer contenido con herramientas automáticas y usar bots sin autorización, y la API
oficial no ofrece esa búsqueda. Haz tú la búsqueda y pásale a Claude el texto copiado o capturas.

## Confianza del vendedor

Por defecto, `min_valoraciones=1` se aplica a todo el estudio. Con
`valoraciones_solo_para_minimo=True`, la media incluye también los perfiles sin reseñas o con
reseñas desconocidas. Cada grupo indica cuántos anuncios optan al mínimo en `anuncios_para_minimo`.
Si ninguno cumple el umbral, `minimo` vale `null`. En grupos de 5 o más anuncios, los precios por
debajo del 60 % de la mediana quedan fuera del mínimo para evitar anuncios gancho. Los anuncios con
`vendido=True` se agrupan aparte en `vendidos` sin mezclarse con los activos.

- **Alta:** nota de 4,5 o más, 10 reseñas o más, sin cuenta nueva y con 5 ventas o más si se conocen.
- **Baja:** nota menor de 4, ninguna reseña, o cuenta nueva con menos de 3.
- **Media:** el resto. **Desconocida:** sin datos.

`vendedores_fiables` da la media y el mínimo solo con los de confianza alta.

## Conectar la cuenta (Wallapop Pro)

    ~/projects/MCPs/wallapop/.venv/bin/wallapop-mcp login

El token se guarda en `~/.config/wallapop-mcp/token.json` y solo lo lee tu usuario. Es de un solo
uso y se renueva solo: no lo copies a otro sitio, porque reutilizarlo cierra la sesión.

Wallapop no tiene entorno de pruebas: lo que se publica es real.

## Añadirlo a Claude

Claude Code, en este servidor:

    claude mcp add --scope user wallapop -- ~/projects/MCPs/wallapop/.venv/bin/wallapop-mcp

Claude Code, en otro ordenador con acceso SSH por clave:

    claude mcp add --scope user wallapop ssh USUARIO@SERVIDOR projects/MCPs/wallapop/.venv/bin/wallapop-mcp

Claude Desktop, en otro ordenador con acceso SSH por clave (`claude_desktop_config.json`):

    {
      "mcpServers": {
        "wallapop": {
          "command": "ssh",
          "args": ["-T", "USUARIO@SERVIDOR", "projects/MCPs/wallapop/.venv/bin/wallapop-mcp"]
        }
      }
    }

## Desarrollo

    uv sync && .venv/bin/pytest

Las pruebas simulan Wallapop y no salen a internet. Los borradores y el histórico están en
`~/.local/share/wallapop-mcp/ventas.db`.

## Extensión para la app de Claude

`extension/` abre este MCP por SSH desde otro ordenador. Si cambia la IP, el usuario o la carpeta
del servidor, edita `extension/manifest.json`, sube la versión y crea el instalador:

    npx @anthropic-ai/mcpb pack extension wallapop.mcpb

## Recuperarlo en un servidor nuevo

Necesita `git` y [`uv`](https://docs.astral.sh/uv/).

    git clone git@github.com:Damiancb97/MCPs.git ~/projects/MCPs
    cd ~/projects/MCPs/wallapop && uv sync && .venv/bin/pytest

Después, dalo de alta en Claude como se explica arriba. Fuera de Git, a propósito, quedan:

- `~/.local/share/wallapop-mcp/ventas.db`: borradores e histórico. Haz copia aparte.
- `~/.config/wallapop-mcp/token.json`: sesión de Wallapop Pro. No se copia: repite `wallapop-mcp login`.
