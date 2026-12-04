# Medición P2 — intros livianas + preroll diferido (2026-12-04)

Mediciones reales. Nada de acá es estimado: cada número sale de un comando o de una sesión de
navegador con CDP (`Network.*` + `performance.getEntriesByType('resource')`), con caché limpiada
y viewport forzado 1280×800.

- **Después (P2)**: build de producción local — `npm run build` (exit 0, `/` prerenderizada como
  ruta estática, Revalidate 1 m, First Load JS 173 kB) servido con `npx next start -p 3011`, rama
  `p2/intros-livianas` en `3c63eaa`.
- **Antes (baseline, P1 en producción)**: `https://www.saladillovivo.com.ar` (deploy
  `dpl_2tVsbuGnN4wGKr5eKKpXqaWRUSE9`, rama `main`), misma receta de medición.

## 1. Peso por archivo, antes / después

| Archivo | Antes (bytes) | Después (bytes) | Ahorro |
|---|---|---|---|
| `intro1.mp4` | 1 582 986 | 465 515 | 70,6 % |
| `intro2.mp4` | 1 393 922 | 406 064 | 70,9 % |
| `intro3.mp4` | 1 041 049 | 470 665 | 54,8 % |
| `intro4.mp4` | 678 405 | 370 455 | 45,4 % |
| `intro5.mp4` | 1 806 886 | 475 836 | 73,7 % |
| `noticias.mp4` | 4 648 171 | 438 195 | 90,6 % |
| **Total** | **11 151 419** | **2 626 730** | **76,5 %** |

Receta aplicada (`scripts/recode-intros.sh`): `-vf "hqdn3d=5:3:7:5,scale=1280:720" -c:v libx264
-preset slow -crf 23 -maxrate 600k -bufsize 600k -pix_fmt yuv420p -c:a aac -b:a 96k
-movflags +faststart`. Todos los archivos quedan bajo el techo de 600 KB del plan; el bitrate
promedio medido va de ~414 a ~649 kbps (el `maxrate` es techo VBV, no bitrate objetivo).

## 2. Transferencia de intros en la primera carga, sin interacción

| Escenario | Requests a `/videos_intro/` | Bytes transferidos |
|---|---|---|
| **Producción (P1)** | 2 (`intro2.mp4` completo con 206 + `intro1.mp4`) | **1 395 088 B** |
| **Rama P2** | 1 (`intro1.mp4?v=p2a`, solo metadata, 206 de 300 B) | **300 B** |

El preroll diferido cumple el objetivo del §2 del análisis del 2026-12-03: antes de que el usuario
haga algo, la home ya no baja video. El `PreloadIntros` (`preload="metadata"`) aporta
300 B de metadata como mucho; en algunas corridas ni eso se registra en Resource Timing.

**Attribución del ahorro** (aclaración que pidió la review de Task 5, verificada en vivo): el
1,39 MB que deja de bajar la home viene del **gate de Task 3/4**, que no monta el overlay de intro
hasta la primera interacción. En la primera carga medida, el único `<video>` de intro presente es
el oculto de `PreloadIntros`; el `<video>` del overlay del preroll ni siquiera existe. Por lo
tanto el atributo `preload="metadata"` de Task 5 es **inocuo en esa carga** y no es la fuente del
ahorro: con gate abierto el elemento entra con `autoPlay`, que manda sobre `preload`. Se queda por
higiene (evita una descarga espuria si el overlay se monta y no llega a reproducirse), no como
la mejora de performance de P2.

Confirmado además en la primera carga P2: **ningún overlay de intro montado ni visible** (el
`<video>` vive dentro de un contenedor `display: none`), y **ningún frame negro**: los cuatro
capturas de pantalla tomadas (`scratch/p2-live/`) tienen 4 % de píxeles negros totales y 7–9 %
en la región del video, o sea contenido visible todo el tiempo.

## 3. Comportamiento tras la interacción (variante B)

Secuencia real: cargar → click genuino en una tarjeta del carrusel (`POSTE CAÍDO…`, viewport
1280×800) → observación continua.

- Aparece el request **`/videos_intro/noticias.mp4?v=p2a`**, transferido completo: **438 495 B**.
- El elemento entra visible (`opacity: 1`, parent en `z-[998]`), `readyState: 4`, y
  `currentTime` avanza muestreado en 1.19 s → 3.54 s.
- **Suena**: `muted: false`, `volume: 0.7` (medido sobre el `<video>` que reproduce la intro).
- Al terminar (`onEnded`), el `<video>` se desmonta: `nvideo` vuelve a 1 (el precarga oculto) y
  los 3 iframes de contenido quedan montados → **no hay agujero negro**.
- CDP `Network` post-click: 5 requests nuevos, ninguno extra a `/videos_intro/`.

Consulta de red importante: el request del navegador lleva **`?v=p2a`**, no `?v=20b`. La
premisa del §10 de la spec es real y está verificada en el navegador, no solo en el código:
Vercel sirve `/videos_intro/*` con `cache-control: public, max-age=31536000, immutable` (medido
con `curl -sSI` el 2026-12-04; `intro5.mp4` estaba servido con `age: 1124241`, ~13 días en el
edge cache). Sin la query nueva el reemplazo de binarios no le llegaría a nadie con caché caliente.

## 4. Calidad visual de la recodificación (gate de la spec §6.8)

SSIM y PSNR del archivo nuevo contra el original (mismo ancho/alto, duraciones coincidentes al
milisegundo):

| Archivo | SSIM (All) | PSNR (average) | Lectura |
|---|---|---|---|
| `intro1.mp4` | 0.9827 | 43.5 dB | casi idéntico |
| `intro2.mp4` | 0.9811 | 43.4 dB | casi idéntico |
| `intro3.mp4` | 0.9908 | 45.7 dB | casi idéntico |
| `intro4.mp4` | 0.9963 | 47.4 dB | casi idéntico |
| `intro5.mp4` | 0.8476 | 26.8 dB | degradación perceptible |
| `noticias.mp4` | 0.7457 | 25.6 dB | degradación notoria |

**Limitación del método**: SSIM/PSNR son métricas de diferencia pixel a pixel. El material
granulado o con texto fino (grilla de Noticias, fondo ruido de TV) castiga ambas métricas aunque
el resultado visual sea aceptable, y a la inversa: un blur que uniforma el grano sube SSIM sin
mejorar la nitidez real. Por eso los dos valores bajos no prueban que se vea mal; la decisión
final la tiene la revisión visual lado a lado en `http://127.0.0.1:8099/` (página comparativa
antes/después servida desde `scratch/`). Si el veredicto visual rechaza la variante, se edita
`-maxrate`/`-bufsize` en `scripts/recode-intros.sh` y se repite Task 1 Step 5.

## 5. Los cuatro puntos que quedaron abiertos en la review de Task 3, observados en vivo

1. **Audio del contenido sin gesto** (`VideoSection.tsx:616/663` + `VideoPlayer.tsx:78`): con el
   gate cerrado no se introduce mute extra por el lado del slot. Lo observable desde afuera — los
   iframes de YouTube montados con `mute=1` en la URL del embed — es comportamiento preexistente
   de la integración con YouTube, no un efecto de P2. Tras el gesto, el audio entra: la intro que
   sonó lo hizo con `muted: false`, `volume: 0.7`.
2. **`isInitialLoadRef` queda `true` toda la sesión** (`VideoSection.tsx:816`): confirmado. Durante
   el pre-roll posterior a la interacción, los iframes de contenido siguen montados con
   `opacity: 1` y reproducen debajo del overlay. No es una regresión de P2 (en P1 también
   autoplayeaba), pero el ref ya no se limpia nunca porque el `<video>` de intro del `onEnded`
   original no llega a correr en la carga inicial. Fix aparte sugerido: limpiarlo desde
   `finishIntro`.
3. **Audio Sync central desde t=0 / `slideCloseTimer` espurio** (`VideoSection.tsx:278`,
   `:716-731`): **no se reprodujo**. Observación de 50 s en primera carga sin interactuar: mismo
   par de iframes (`pelbyk9DQMQ`, `0zRZYEHSYic`) en los cinco muestreos (t=10/20/30/40/50),
   ningún cambio de video espurio, 0 bytes de intros.
4. **Audio de la intro hard-muteado** (`VideoSection.tsx:803`): el `muted` del brief corresponde al
   overlay persistente (z-999). En el camino real medido, la intro se reprodujo por el `<video>`
   del slot local (z-998) con `muted: false` y volumen 0.7 → **el branding sonoro sí suena**.
   `handleIntroMetadata` (`:515`) sigue definido sin usar.

## 6. Gates de la suite

- `npm run test:frontend`: **41 pass / 0 fail** (27 baseline + 3 Task 1 + 4 Task 2 + 7 Task 3 +
  3 Task 4 + 1 Task 5).
- ESLint `VideoSection.tsx`: 14 errores, los 14 preexistentes (13 `no-unused-vars` + 1
  `no-empty`); 0 introducidos por P2.
- `npm run build`: exit 0, `/` prerenderizada estática con Revalidate 1 m.

## 7. Release

Merge local a `main` con `--no-ff` → **`a770e37`** ("Merge P2: intros livianas 720p/600kbps +
preroll diferido tras interaccion"), y `git push origin main` (`fde03a0..a770e37`). Gates
re-corridos **sobre el árbol mergeado**, no sobre la rama:

- `npm run build`: exit 0, `/` prerenderizada estática, First Load JS compartido 103 kB.
- `npm run test:frontend`: **41 pass / 0 fail**.
- ESLint de los archivos nuevos (`introAssets.ts`, `introGate.ts`, `PreloadIntros.tsx`,
  `ClientLayoutWrapper.tsx`): 0 problemas. `VideoSection.tsx`: 14, los preexistentes.
- Rango de push revisado antes de empujar: `git diff origin/main..main --name-only` → 22 archivos,
  **`env` no aparece**.
- Tags de respaldo antes de tocar nada: `backup-sync-2026-12-04`, `backup-p2-branch-2026-12-04`.

Vercel (git integration, Production Branch `main`): deployment
`autosaladillovivo-dujrc3y7k…` **● Ready** en 39 s, aliasado a
`https://www.saladillovivo.com.ar`, `https://saladillovivo.com.ar` y
`autosaladillovivo.vercel.app`.

## 8. Verificación en producción (medida en navegador real, no curl)

Carga limpia de `https://www.saladillovivo.com.ar/` con la pestaña en primer plano
(`document.visibilityState: "visible"`, viewport 1280×800, cache desactivado):

- **Antes de cualquier gesto**: 1 solo request a `/videos_intro/` → `intro1.mp4?v=p2a`,
  **300 B** (metadata, por el `preload="metadata"` de `PreloadIntros`) sobre 67 resources totales.
  Muestreos sin interactuar: 21 s y 60 s, y una corrida larga de **113 s** → **0 bytes de intros**,
  el único `<video>` presente es el oculto de precarga (`paused`, `currentTime 0`), los iframes de
  contenido no rotan.
- Tras un gesto genuino (`Input.dispatchMouseEvent` sobre una tarjeta de noticia): el preroll se
  monta y reproduce `noticias.mp4?v=p2a` — `readyState 4`, `currentTime 3.61 s` sobre una duración
  de 4.638 s, `buffered 4.6 s` (archivo completo), **`muted: false`, `volume: 0.7` (suena)**. Al
  terminar (`onEnded`) el overlay se desmonta y queda el contenido (3 iframes).
- Screenshot durante el preroll: **3.8 % de píxeles negros**, luma media 143 → no hay "black hole".
- Assets servidos por Vercel: `noticias.mp4?v=p2a` `content-length: 438195` (antes 4 648 171),
  `intro3.mp4?v=p2a` `470665` (antes 1 041 049), `cache-control: public, max-age=31536000,
  immutable`. La query `?v=p2a` es lo que invalida el cache viejo de los visitantes.

**Ahorro confirmado en producción**: 1 395 088 B (baseline P1, medido el mismo día) → **300 B**
antes de la interacción. ~**1.39 MB menos por visita**.

Artefacto a tener en cuenta al releer mediciones propias: una corrida inicial mostró el `<video>`
del preroll con `readyState 0` / `networkState 2` (media sin cargar). Reproducido: eso pasa cuando
la pestaña está **hidden** y Chrome difiere la carga de media; con `Page.bringToFront` el mismo
escenario da `readyState 4` y reproducción real. No es un bug del sitio.

## 9. Follow-ups que quedaron (no son regresiones de P2)

1. **Rotación sin interacción**: `handleOnEnded` fija `overlayIntroVideo` sin consultar el gate, así
   que una intro puede sonar tras el fin natural de un video aunque el visitante no haya tocado
   nada. No se observó en 113 s de primera carga (los videos duran minutos) y el costo hoy es
   ≤600 KB en vez de ~1.7 MB. Candidato a P2-b si se quiere gate estricto en la rotación.
2. **`isInitialLoadRef`** queda `true` toda la sesión: los iframes autoplayean bajo el overlay
   (igual que en P1). Fix sugerido: limpiarlo desde `finishIntro`.
3. **`preload="auto"` en el `<audio>` del slide** (`VideoSection.tsx:696`): sigue ahí, afuera del
   brief de Task 5; es el siguiente candidato de bytes.
4. **Próxima medición de carga**: re-correr el protocolo de `2026-12-03` sobre producción para
   ver cómo quedó el total de First Load con las intros nuevas.
