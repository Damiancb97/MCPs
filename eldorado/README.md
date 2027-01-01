# eldorado-mcp

Ayuda a valorar cuentas de juegos (como League of Legends) y preparar ofertas en Eldorado.gg.

| Herramienta | Qué hace |
|---|---|
| `analizar_precios` | Media, mediana y mínimo de ofertas de cuentas, sin mezclar juegos ni monedas y separando `sin_extras`, `con_extras`, `unranked`, `rankeadas`, `por_rango`, `por_tipo_correo`, `entrega_instantanea` y `vendidos` |
| `valorar_cuenta` | Valora una cuenta concreta filtrando solo comparables compatibles (juego, servidor, rango, cola, banda de skins y RP), con similitud, rango recomendado y beneficio estimado |
| `crear_borrador_lol` | Genera título y descripción en inglés, guarda el borrador en USD y devuelve los campos públicos |
| `preparar_publicacion` | Devuelve la vista previa de los campos públicos que Chrome puede rellenar |
| `historial_precios` | Estudios y valoraciones anteriores |
| `calcular_beneficio` | Aplica la comisión por juego, convierte los cargos y mínimos de retirada de USD a EUR y estima el precio del comprador |
| `guardar_borrador`, `listar_borradores` | Ofertas preparadas sin credenciales (con filtro opcional por estado) |
| `revisar_borrador` | Recupera un borrador por ID y señala si faltan servidor, rango, `tipo_correo` o `tiempo_entrega` |
| `marcar_borrador`, `eliminar_borrador` | Marca un borrador como `borrador`, `publicado` (URL validada de `eldorado.gg`) o `vendido`, o lo elimina atómicamente |

## Uso recomendado con el MCP existente por SSH

Conserva la conexión actual y vuelve a conectarte para que el asistente descubra las herramientas nuevas. No hace falta instalar el complemento de Windows para preparar y recuperar borradores.

- Con el servidor, rango y precio acordado, llama a `crear_borrador_lol`. Incluye solo los datos adicionales que hayas podido verificar. Un saldo de cero se conserva y un saldo desconocido se omite.
- La respuesta contiene el ID y `campos`, la lista de datos públicos para el formulario. Para retomar un borrador existente usa `preparar_publicacion` con su ID.
- La conexión SSH inicia el proceso en Ubuntu. Para consultar el cliente de LoL o rellenar Chrome en Windows, el asistente necesita herramientas locales autorizadas para cada aplicación. Cuando no están disponibles, se pueden aportar capturas recortadas sin datos sensibles y copiar los campos devueltos. El MCP no publica ni maneja credenciales.

## Integración opcional con el cliente de LoL y Chrome en Windows

[Instrucciones de instalación](windows/LEEME.txt). El complemento local funciona junto al MCP remoto de Ubuntu. Este chat y un proceso SSH remoto por sí solos no pueden leer el cliente de Windows.

1. `leer_inventario_lol(cola="Solo/Duo")` o `Flex` utiliza la sesión iniciada del cliente mediante [league-connect](https://github.com/junlarsen/league-connect). Hace consultas GET al perfil actual, región, clasificación, saldos, campeones y skins. Verifica al terminar que sigue abierta la misma cuenta. No devuelve identificadores de jugador, nombres, respuestas completas ni secretos. La colección se resume en cantidades. No infiere rareza, MMR ni propiedad de skins a partir de partidas.
2. Revisa `sin_verificar`. Para `valorar_cuenta` pasa los atributos compatibles del inventario y los anuncios aportados. El nivel y los LP son descriptivos. Si no hay comparables, acuerda un precio en vez de calcularlo sin muestra.
3. `crear_borrador_lol` recibe `inventario`, `precio`, `moneda` y opcionalmente `plazo`. Exige cambio explícito para EUR y guarda el precio convertido en USD. El título tiene un máximo de 160 caracteres y la descripción de 2.000. [Guía del formulario de Eldorado](https://support.eldorado.gg/en/articles/8409002-sell-an-account).
4. `abrir_borrador_eldorado(borrador_id=...)` en Windows obtiene exclusivamente `preparar_publicacion` por SSH, abre Chrome y ofrece una vista previa durante cinco minutos. La extensión comprueba la pestaña activa al pulsarla. Elige «Rellenar campos vacíos». Los valores ya presentes y los controles ambiguos se dejan para revisión. No pulsa botones de envío. Imágenes, tipo de correo, datos privados y publicación se completan fuera del MCP.
5. Tras la revisión usa «Cerrar conexión local». La extensión no registra un servicio en segundo plano. El puente usa HTTP en `127.0.0.1:39741` y comprueba el origen de la extensión. Esa comprobación limita páginas web, pero un programa local podría imitar las cabeceras. Por eso el puente admite exclusivamente campos públicos. Si optas por recordar la ruta se guarda sin parámetros en `%LOCALAPPDATA%\EldoradoLocal\formulario.txt`.

Riot [prohíbe ofrecer y transferir cuentas](https://www.riotgames.com/es/terms-of-service-ES) y no da soporte oficial a la [League Client API para terceros](https://developer.riotgames.com/docs/lol#league-client-api). Su documentación pide registrar las aplicaciones que emplean esta interfaz en el portal de desarrolladores. Esta integración es experimental. No presupone autorización de Riot.

### Construcción y pruebas locales

Usa Node 20 o posterior, npm, zip y el entorno de Python de Eldorado. En el directorio `eldorado/windows`:

    npm ci --ignore-scripts
    npx playwright-core install chromium
    npm test

Para reutilizar un Chromium instalado indica su ejecutable en `CHROME_BIN`. El comando `npm run build` genera `dist/Eldorado-Windows.zip` y ambos MCPB. El paquete local incluye las dependencias de ejecución. Las pruebas utilizan respuestas ficticias y un formulario simulado en Chromium. No acceden a una cuenta real ni prueban la conexión SSH desde Windows.

## Qué entra en una valoración

- Para Solo/Duo se aceptan ofertas sin cola explícita y se descartan las que indiquen Flex. Si buscas Flex, la oferta debe confirmarlo. Si buscas 0 RP se admite que el anuncio omita los RP. Para un saldo positivo se exige el dato. Las skins siguen siendo necesarias si se especifican. Los extras se comparan por separado.
- La similitud ponderada se calcula con los atributos conocidos por ambas partes. Se excluyen resultados inferiores al 70 %. El campo `cobertura_datos_pct` muestra qué proporción de atributos adicionales solicitados se pudo comparar. Si pides skins, esencia azul, cola y RP, y el anuncio solo indica las mismas skins, la similitud es del 100 % con una cobertura del 25 %.
- Para ordenar los cinco comparables se pondera la similitud al 80 % y la cobertura al 20 %. En caso de empate se prioriza la mayor cobertura y después el menor precio. Las estadísticas y la recomendación siguen usando toda la muestra elegible.
- Si no hay atributos adicionales en común, la similitud queda en `null`. La cobertura es cero si se solicitaron atributos que el anuncio omite y `null` si no se pidió ninguno.
- El MCP filtra antes de deduplicar y convertir monedas. Si hay duplicados, prioriza fichas con valoraciones suficientes. Con `valoraciones_solo_para_minimo=true` se conserva la media general. El umbral del 60 % de la mediana se aplica al mínimo solo a partir de cinco anuncios elegibles y se calcula con ellos.
- La recomendación usa la mediana de ofertas activas comparables. Si solo hay anuncios marcados como vendidos, usa sus precios publicados y avisa de que se desconoce el importe final. El campo `fuente_recomendacion` identifica el grupo utilizado para el precio, los comparables y las alertas.

## Comisiones y retiradas

`calcular_beneficio` admite `juego` (por defecto League of Legends). `valorar_cuenta` lo toma de la cuenta. Ambas herramientas permiten indicar `comision_venta_pct` para sustituir la [tarifa de cuentas](https://support.eldorado.gg/en/articles/8409025-seller-fees). Se aplica el 10 % estándar a los nombres no reconocidos. Para títulos de Roblox, incluye Roblox en el nombre.

Los [mínimos de retirada](https://support.eldorado.gg/en/articles/8409026-seller-withdrawal-methods-and-fees) se convierten desde USD. Para Europa se usan 10 USD en SEPA y Skrill, 50 en Payoneer, 100 en Bitcoin y 200 en USDC. Sustituye el antiguo método `crypto` por `btc` o `usdc`. Con `ninguno` no se admiten cargos o mínimos positivos. Para calcular importes en EUR, actualiza `tipo_cambio_usd_eur` con el cambio que quieras utilizar. El valor predeterminado de 0,92 es orientativo.

El campo `minimo_efectivo_retirada` exige tanto el mínimo del método como un saldo suficiente para recibir al menos un céntimo después de comisiones. Si falta saldo, `falta_para_minimo_retirada` indica cuánto falta para ese umbral y la comisión, el neto y el beneficio de retirada quedan en `null`.

## Tipo de correo

Se distinguen explícitamente cuatro estados en `tipo_correo`:
- `og_email`: correo original de creación.
- `correo_sin_verificar`: sin correo verificado (el comprador vincula el suyo).
- `acceso_completo`: acceso completo a la cuenta y al correo vinculado (Full Access).
- `sin_acceso`: sin acceso al correo.

## Seguridad y límites

- No introduzcas credenciales. Se revisan los textos, listas, claves y valores del borrador y la URL para detectar correos y credenciales reconocibles. El filtro no puede identificar cualquier contraseña sin contexto.
- Para marcar un borrador como publicado se requieren servidor, rango, tipo de correo y plazo de entrega o entrega instantánea. La operación cambia el estado local.
- **No mezcla monedas ni juegos** sin conversión/filtro explícito.
- **No hace scraping** de ofertas de otros vendedores ni toca el saldo o las retiradas.
- **Seller API oficial (fase opcional):** Eldorado ofrece una Seller API para vendedores verificados (`POST https://eldorado.gg/api/authentication/seller/token`, sin sandbox y sin imágenes ni saldo/retiradas/chat). Su documentación detallada de endpoints está dentro del panel privado (`Dashboard > Seller API`).

## Añadirlo a Claude / Antigravity

En otro ordenador con acceso SSH por clave:

    claude mcp add --scope user eldorado ssh USUARIO@SERVIDOR projects/MCPs/eldorado/.venv/bin/eldorado-mcp

App de Claude: crea el instalador y ábrelo.

    npx @anthropic-ai/mcpb pack extension eldorado.mcpb

## Desarrollo

    uv sync && .venv/bin/pytest

Los borradores y el histórico están en `~/.local/share/eldorado-mcp/ventas.db`, fuera de Git.
