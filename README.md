# MCPs

Un directorio por MCP, cada uno con su propio entorno y sus propios datos.

| Carpeta | Para qué |
|---|---|
| [wallapop](wallapop/) | Vender en Wallapop: precios, borradores y publicación (requiere Wallapop Pro) |
| [vinted](vinted/) | Vender en Vinted: precios y borradores, que se suben a mano |
| `comun` | Cálculo de precios, beneficio y guardado que usan los dos. No es un MCP |

Un cambio en `comun` afecta a los dos: pasa las pruebas de las tres carpetas.

    for d in comun wallapop vinted; do (cd $d && uv sync -q && .venv/bin/pytest -q); done
