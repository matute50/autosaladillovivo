# P2 — Intros livianas + preroll diferido (diseño)

Fecha: 2026-12-04 · Estado: **pendiente de aprobación** · Predecesor: `docs/perf/2026-12-03-carga-y-ejecucion.md` (P1 ya en producción)

## 1. Intención y por qué

La home de Saladillo Vivo descarga **1.77 MB de un solo MP4 de intro** en la primera carga, que es el **75 % de todo el peso de la página** (medido en producción: `intro5.mp4` = 1765 KB de 2365 KB totales). En celular/4G eso es la diferencia entre entrar y no entrar, y demora el arranque del propio video. El branding (intro de 5-7 s antes de cada video) es parte de la identidad del medio, así que no se puede eliminar: se achica el archivo y se pospone su descarga.

## 2. Metas

- La primera visita de un usuario nuevo no descarga ninguna intro antes de la primera interacción.
- Cada intro queda por debajo de 500 KB (hoy: 0.68–1.81 MB; `noticias.mp4`: 4.54 MB).
- Después de la primera interacción, el comportamiento es **idéntico al actual**: intro antes de cada video, con su audio.
- Seguible: la mejora se mide con los mismos recursos de `performance` usados en la auditoría.

## 3. No-metas

- No mover los intros a un CDN externo.
- No cambiar de códec (ni WebM/VP9 ni HEVC): probado, VP9 quedó **más grande** que el H.264 actual (4.7 MB vs 1.8 MB) y HEVC no es confiable en los TVs.
- No tocar imágenes de noticias (eso es P5) ni el bundle JS (P3).
- No rediseñar el flow del player ni el "logo sonoro".

## 4. Anti-metas (qué sería un fracaso aunque funcione)

- Que la intro desaparezca para siempre (el branding es el punto).
- Que en modo TV se vea bloqueada o borrosa.
- Que se rompa el watchdog de intro (20 s) o el arranque automático de la locución de noticias.
- Que se rompa el deep link `?v=<id>` que acabamos de arreglar en P1.
- Que el cambio no le llegue a nadie por caché (ver §6).

## 5. Restricciones

- **Formato:** H.264 + AAC en MP4, con `+faststart` (moov al principio), `yuv420p`. Es lo que reproducen los TVs y todos los navegadores.
- **Caché:** Vercel sirve `public/videos_intro/*` con `cache-control: public, max-age=31536000, immutable`. Cualquier reemplazo **debe** cambiar la URL (query `?v=` nuevo) o nadie lo ve.
- **Rutas:** los nombres de archivo no cambian (`intro1..intro5.mp4`, `noticias.mp4`); se agrega versión en la query.
- **P1 intacto:** `/` sigue siendo estático con ISR (`revalidate = 60`); no se puede volver a leer `searchParams` en el server component.
- **Pruebas:** la suite es `npm run test:frontend` (`.cjs` en `tests/frontend/`), y `npm run lint`.
- **Rollback:** los MP4 originales están trackeados en git (11 MB en el repo), así que revertir es `git checkout` de los binarios.

## 6. Cómo funciona hoy (verificado en el código y en producción)

| Punto | Dónde | Qué hace hoy |
|---|---|---|
| Preroll | `src/store/usePlayerStore.ts:222-266` (`loadInitialPlaylist`) | Elegí una intro random (`getRandomIntro`) y la asigno con `overlayIntroVideo` + `isPreRollOverlayActive: true` **en la primera carga**, con o sin interacción |
| Montaje | `src/components/layout/VideoSection.tsx:796-830` | El overlay tiene el `<video src={overlayIntroVideo.url} autoPlay muted>` montado siempre que haya intro asignada → el navegador lo baja apenas se monta, aunque el div esté en `opacity-0` |
| Intro de noticias | `VideoSection.tsx:24, 840-880` | `noticias.mp4?v=20b` (4.54 MB) se monta cuando arranca la locución (`isNewsIntroActive`); **no** se baja en la primera carga |
| Precarga | `src/components/PreloadIntros.tsx` | A los 2.5 s monta un `<video preload="metadata">` de `intro1.mp4`. Medido: **0 KB transferidos** (solo metadata) |
| URLs | `usePlayerStore.ts:9-15`, `PreloadIntros.tsx:6,38` | Las 5 intros se referencian **sin** `?v=`; solo `noticias.mp4` lo tiene |

Medición base en producción (desktop, 2026-12-04): first paint 540 ms · `intro5.mp4` 1765 KB a los 1812 ms · total recursos 2365 KB.

## 7. Enfoques considerados

| Enfoque | Qué hace | Trade-off | Veredicto |
|---|---|---|---|
| **A. Recodificar nomás** | Reemplazo los 6 MP4 por versiones filtradas con tope de bitrate | Ahorro grande y cero riesgo funcional, pero la intro se sigue bajando antes de que el usuario haga nada | Insuficiente solo |
| **B. Diferir el preroll nomás** | No monto la intro hasta interacción/idle | Ahorro parecido, pero deja el archivo de 1.8 MB para todos los ciclos siguientes | Insuficiente solo |
| **C. A + B** | Recodificar + diferir el preroll en la primera carga | Máximo ahorro; hay que tocar el store y verificar el flow | **Elegido** |

Dentro de C, la variante de calidad elegida por Matías: **720p @ 600 kbps con denoise** (ver §8), y el modo de dife: **saltear la intro solo en la primera carga sin interacción**.

## 8. Receta de recodificación (decisión mía, con números medidos)

```
ffmpeg -i <orig> \
  -vf "hqdn3d=5:3:7:5,scale=1280:720" \
  -c:v libx264 -preset slow -crf 23 -maxrate 600k -bufsize 600k \
  -pix_fmt yuv420p -c:a aac -b:a 96k \
  -movflags +faststart <out>
```

Medido (scratch, `~/.hermes/cache/scratch/p2/variants/`):

| Archivo | Original | Nueva variante | Ahorro |
|---|---|---|---|
| `intro5.mp4` | 1768 KB | 465 KB | −74 % |
| `noticias.mp4` | 4540 KB | 432 KB | −90 % |
| `intro1.mp4` | 1548 KB | 460 KB | −70 % |
| `intro4.mp4` | 664 KB | 360 KB | −46 % |

SSIM medido contra el original (intro5): 0.85 a 600 kbps, 0.80 a 300 kbps. **Advertencia honesta:** con material granulado el SSIM subestima la calidad percibida, porque el filtro quita el grano a propósito; la comparación visual real está servida en `http://127.0.0.1:8099/`.

**Por qué 600 kbps y no 300:** con tope de bitrate el tamaño queda acotado igual; la pregunta no es cuánto gasta sino en qué. A 600 kbps el encoder tiene margen para no bloquear en los movimientos de la intro. Plan B documentado si en TV se ve mal: `540p @ 450k` (344-348 KB).

**Audio a 96 kbps** (decisión mía; el original es 192 kbps). Para un jingle de 5-7 s stereo alcanza. Si Matías lo quiere en 128 kbps, suma ~20 KB por archivo y se cambia en un solo lugar.

## 9. Puerta del preroll (decisión mía en el detalle)

- El store mantiene una bandera **`hasUserInteracted`** (nombre final lo define la implementación), alimentada por un único listener de `pointerdown` / `keydown` / `touchstart` con `{ once: true }` registrado en el layout cliente (`ClientLayoutWrapper.tsx`).
- En `loadInitialPlaylist`, si todavía no hubo interacción: **no** asigno `overlayIntroVideo`, dejo `isPreRollOverlayActive: false` y `isContentPlaying: true` → el contenido arranca directo, sin intro.
- Todos los demás caminos que hoy ponen intro (`handleOnEnded`, `playTemporaryVideo`, play desde lista, resume) **no se tocan**: después del primer click/tecla el flujo es exactamente el de hoy.
- En `VideoSection`, el `<video>` del overlay recibe `preload="metadata"` explícito para que, cuando sí se monta, no traiga el archivo entero antes de reproducirlo.
- El watchdog de 20 s y `isInitialLoadRef` se conservan; si no hay intro en la primera carga, el path "no intro" ya existe en el componente (`isPreRollOverlayActive: false`) y no depende del watchdog.
- El gate es **por carga de página**, no por sesión: una recarga vuelve a empezar sin intro. Eso es a propósito (cada visita nueva paga el ahorro).

## 10. Cache-busting (decisión mía)

Constante única `INTRO_ASSET_VERSION` (ej. `?v=p2a`) usada en las 5 intros de `usePlayerStore.ts`, en `PreloadIntros.tsx` y en `NEWS_INTRO_SRC` de `VideoSection.tsx`. Sin esto, el `immutable, max-age=31536000` de Vercel hace que el cambio sea invisible para los visitantes actuales.

## 11. Verificación (cómo se comprueba que funcionó)

1. Prueba nueva: las 6 intros quedan < 600 KB y con `+faststart` (moov antes de mdat).
2. Prueba nueva del gate: sin interacción, `loadInitialPlaylist` deja `overlayIntroVideo` en `null`; con interacción simulada, vuelve a asignar una intro.
3. Build + navegador local: primera carga **no** dispara request a `/videos_intro/*`; tras un click, el request aparece y la intro suena.
4. Medición en producción antes/después con `performance.getEntriesByType('resource')`: `vidsTotal_kb` de la primera carga (base: 1765 KB).
5. Regresión: suite `npm run test:frontend` (24/24 hoy) sigue en verde, incluido `deep_link_video_id.test.cjs`, y `npm run lint`.
6. Chequeo visual en modo TV (el mismo Matías, en su televisor) antes de dar por cerrada la variante de calidad.

## 12. Rollback

- Binarios: `git checkout HEAD~1 -- public/videos_intro/` y bajar la versión de la query.
- Lógica: el gate es un flag y un condicional en `loadInitialPlaylist`; revertirlo es un commit chico.
- Nada toca la base de datos ni Supabase.

## 13. Decisiones que tomé yo (para que las revises leyendo)

1. Audio en 96 kbps (no 128).
2. Tope de bitrate 600 kbps @ 720p con denoise `hqdn3d=5:3:7:5` (plan B: 540p @ 450k).
3. Gate por carga de página con listener `{ once: true }` en el layout cliente, no por sesión ni por localStorage.
4. `preload="metadata"` explícito en el `<video>` del overlay.
5. Constante única de versión de asset en vez de renombrar los archivos.
