# MCPs

Un directorio por MCP, cada uno con su propio entorno y sus propios datos.

| Carpeta | Para qué |
|---|---|
| [wallapop](wallapop/) | Vender en Wallapop: precios, borradores y publicación (requiere Wallapop Pro) |
| [vinted](vinted/) | Vender en Vinted: precios y borradores, que se suben a mano |
| [eldorado](eldorado/) | Vender cuentas de juegos en Eldorado.gg: precios, beneficio con comisiones y borradores |
| `comun` | Cálculo de precios, beneficio y guardado que comparten los MCPs. No es un MCP |

Un cambio en `comun` afecta a todos: pasa las pruebas de las cuatro carpetas.

    for d in comun wallapop vinted eldorado; do (cd $d && uv sync -q && .venv/bin/pytest -q); done
