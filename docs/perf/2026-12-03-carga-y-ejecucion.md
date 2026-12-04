# Análisis de carga y ejecución — Saladillo Vivo (2026-12-03)

Mediciones reales sobre producción (`www.saladillovivo.com.ar`) con navegador headless + curl,
y lectura del código en `src/`. Todo lo que sigue está medido o referenciado a línea de código.

## 1. Medición base (desktop, producción)

| Métrica | Valor |
|---|---|
| TTFB HTML | 30–48 ms |
| Tiempo total de respuesta `/` | 0.71 – 0.84 s (3 pedidos seguidos) |
| `x-vercel-cache` en `/` | **MISS siempre** |
| `cache-control` en `/` | `private, no-cache, no-store, max-age=0, must-revalidate` |
| Recursos cargados | 48 |
| Bytes transferidos | ~2.36 MB |
| ·· videos intro precargados | **1.81 MB (77%)** |
| ·· JavaScript | 343 KB (29 scripts) |
| ·· fuente CenturyGothic | 55 KB (preloaded) |
| ·· imágenes | ~48 KB |
| FCP | 1.08 s |
| DOMContentLoaded | 1.20 s |
| `JSEventListeners` | ~720 |

Contraste (misma app, otra ruta): `/categoria/política` → `x-vercel-cache: HIT`, TTFB 0.09–0.14 s.
Es decir: el ISR de Vercel funciona en el proyecto; **la home es la que no entra en cache**.

## 2. Hallazgos, ordenados por impacto

### P1 — La home se renderiza dinámica aunque tiene `revalidate = 60`
`src/app/page.tsx` exporta `revalidate = 60` pero lee `await props.searchParams` (líneas ~23-24).
En Next 15 acceder a `searchParams` convierte la ruta en **dinámica**: el `revalidate` queda muerto,
Vercel sirve `no-store` (por eso MISS) y los 8 fetches a Supabase de `getAllPageData()` se ejecutan
en **cada visita**. Es el cuello de botella principal del servidor.

Fix (elegir uno):
- Sacar la lectura de `searchParams` del `page.tsx`: el deep link `?v=` ya se resuelve del lado
  cliente en `DesktopLayout.tsx:102-106` con `window.location.search`. Dejar `page.tsx` sin
  `searchParams` → ISR activo, HTML cacheable (~0.1 s TTFB como `/categoria`).
- O partir la página: shell estático + `<Suspense>` para la parte que depende del query.

### P2 — 1.8 MB de video intro en cada carga
`src/app/ClientLayoutWrapper.tsx:22-28` monta `PreloadIntros` (con `preload="auto"`), y
`src/store/usePlayerStore.ts:9-15` usa intros de preroll en cada reproducción.
Tamaño en disco: `intro1.mp4` 1.58 MB, `intro5.mp4` 1.81 MB, `noticias.mp4` 4.65 MB
(`public/videos_intro/` = 11 MB).

Fix:
- Precargar solo tras interacción del usuario o en `requestIdleCallback`, no en el primer paint.
- Recodificar intros a ~300–400 kbps (H.264 nivel 3.1 o VP9/WebM), objetivo <400 KB por intro.
- Servirlos desde el CDN de medios (`media.saladillovivo.com.ar`) con soporte de `Range`.
Ahorro estimado: ~1.4 MB por visita de escritorio.

### P3 — El navegador pide los 384 videos (85 KB JSON) en cada carga
`src/components/layout/DesktopLayout.tsx:74-98` hace un `fetch` a PostgREST con `limit=500` y
9 columnas. Medido: **84.9 KB, 384 filas, 176–210 ms** (3 intentos). El servidor ya trajo 20
videos priorizados con `getVideosForHome(20)` (`src/lib/data.ts`).

Fix: reutilizar los videos que ya vienen en `data` (cero fetch de más) o bajar a `limit=60` con
`select` mínimo (~10 KB). Menos bytes, menos roundtrip, menos parsing y menos re-render.

### P4 — Swiper renderiza todos los slides y `loop` duplica nodos
`src/components/layout/ExclusiveVideoCarousel.tsx:96-174`: `videos.map(...)` sin límite y
`loop={videos.length > 5}` (Swiper en modo loop clona slides). Con 384 videos en memoria el
carrusel monta cientos de nodos con imagen y texto cada uno.

Fix: `slice(0, 24)` por categoría, o `virtual` de Swiper (`virtual:{enabled:true}`).

### P5 — Imágenes sin optimizar y LCP remoto
`src/components/NewsCard.tsx:206-213` usa `priority` para las primeras 4 pero
`unoptimized={true}` para todas: baja la imagen original (WordPress/Supabase Storage) sin resize
ni WebP/AVIF. El LCP medido en desktop es una imagen remota de `ahorasaladillo-diariodigital.com.ar`.

Fix: quitar `unoptimized`, declarar `images.remotePatterns` (hoy hay `domains` en `next.config`),
fijar `sizes` acordes al grid y habilitar `formats: ['avif','webp']`. Verificar que
`getHighResolutionImageUrl()` (`src/lib/utils.ts`) no fuerce siempre la versión más grande.

### P6 — Feeds y rutas de API sin cache de CDN
`rss.xml` y `feed/miniaturas`: `x-vercel-cache: MISS` y TTFB 0.67–0.84 s en cada llamada.
Fix: en esas routes devolver `Cache-Control: public, max-age=0, s-maxage=300, stale-while-revalidate=600`
(o `revalidate` en la ruta). Los consumen bots y lectores externos: cache CDN de 5 min alcanza.

### P7 — Viaje doble de datos y SSR que no pinta
El HTML pesa 56 KB, de los cuales **42.5 KB son flight payload** con todas las noticias
(`titulo_gancho_imagen`, `audio_url`, `url_slide`, descripciones). Igualmente
`src/components/HomePageClient.tsx` renderiza un `<div>` vacío hasta montar y
`useNewsStore.fetchInitialData()` (`src/store/useNewsStore.ts:84-104`) vuelve a pedir las mismas
7 colecciones desde el navegador.

Fix: hidratar el store con `initialData` y no refetcheear; y pintar server-side al menos la
noticia destacada + las 4 primeras cards (evita FCP 1.08 s, CLS y el "pantallazo en blanco").

### P8 — Supabase-js y zustand entran en el bundle inicial del cliente
Chunk `9940` = 184 KB (`@supabase/supabase-js`) y `9605` = 120 KB (zustand) se cargan en primera
carga porque `Header.tsx:10-11` y `DesktopLayout.tsx:13-16` importan los stores, y los stores
importan `@/lib/data`, que instancia el cliente Supabase.

Fix:
- Separar `src/lib/data.ts` (server) de las helpers que usan los stores, o inyectar los datos ya
  traídos por el server (`hydrate`) sin importar la capa de acceso.
- Quitar `devtools` de `usePlayerStore.ts:79` (zustand/middleware) o activarlo solo en dev.
- `framer-motion` y `swiper` están en el bundle inicial: mover carruseles decorativos a import
  dinámico con `ssr:false` (ya se hace en `DesktopLayout` para `VideoSection`, `AdsSection` y
  `NewsTicker`, pero `CategoryCycler` y `NewsCard` no).

### P9 — Realtime + polling duplicado en todas las visitas
`src/components/StreamListener.tsx:57-71`: suscripción Realtime **más** `setInterval(fetchInitial, 30000)`
en cada página desktop. Fix: dejar solo Realtime (el backup corría por miedo a desconexiones;
revisar con `supabase.channel` status) o hacer el polling solo si la página lleva >60 s visible.

### P10 — Bugs muertos que suman trabajo
- `src/app/sitemap.xml.ts` **no es la convención de Next**: `GET /sitemap.xml` responde **404**
  (medido). Hay que renombrar a `src/app/sitemap.ts` exportando `sitemap()`.
- `public/fonts/CenturyGothic-Bold.otf` (46 KB) no se usa (`layout.tsx` carga el `.woff2`) y
  viaja al deployment.

## 3. Orden de ataque sugerido

1. P1 (home ISR) — cambio chico, impacto grande en TTFB y en carga de Supabase.
2. P2 (intros) — el mayor ahorro de bytes por visita.
3. P3 + P4 (carrusel) — menos JSON y menos DOM en el cliente.
4. P7 (hidratar sin refetch + SSR visible) — mejora FCP/LCP.
5. P5, P6, P8, P9, P10 — limpieza progresiva.

## 4. Cómo verificar cada cambio

```bash
# cache de CDN por ruta
curl -sS -D - -o /dev/null https://www.saladillovivo.com.ar/ | grep -iE "x-vercel-cache|cache-control|^age:"
# payload del fetch del cliente
curl -sS -o /dev/null -w "%{size_download} bytes\n" "<postgrest videos limit=60>"
```

Y en el navegador, con `PerformanceObserver` para LCP/CLS/long tasks (el script de medición quedó
en el historial de la sesión): objetivo FCP < 800 ms, LCP < 1.5 s en 4G, peso total < 900 KB.

---

## 5. FIX APLICADO — P1 (home cacheada) + deep link roto

Estado: implementado, tests verdes, build verde, verificado en navegador local. TDD respetado:
primero los tests (rojo por `ERR_MODULE_NOT_FOUND`), después el fix (verde).

### Cambios
- `src/app/page.tsx`: se saca la lectura de `searchParams` del server component (y con ella
  `getVideoById`/`getVideoByUrl` y la inyección server-side del video pedido). `export const
  revalidate = 60` queda efectivo: `/` pasa a `○ (Static)` con Revalidate 1m.
- `src/store/usePlayerStore.ts` (`loadInitialPlaylist`): el deep link ahora acepta
  `?v=<id numérico>` además de `?url=<url>` (fallback `getVideoById` solo si `parseInt` da entero > 0).
- Tests nuevos: `tests/frontend/home_route_static.test.cjs` (10 asserts) y
  `tests/frontend/deep_link_video_id.test.cjs` (6 asserts).

### Bug preexistente encontrado de paso
`/?v=<id>` nunca funcionó: `src/components/layout/DesktopLayout.tsx:103` manda el **id** como
primer argumento (`loadInitialPlaylist(requestedUrl || requestedId, requestedId)`) y el store lo
buscaba solo por `url` → Supabase `videos?url=eq.413` → 0 filas (en producción se reprodujo un
video random en lugar del 413 = `ujsf6ESWOvY`). El fix server-side lo inyectaba en la playlist, así
que el deep link funcionaba por esa vía; al volver la home estática había que arreglar el lado
cliente, y quedó arreglado (`videos?id=eq.413` → reproduce `ujsf6ESWOvY`).

### A/B medido en el mismo entorno (local, `next start`, mismo host)
| Métrica | antes | después |
|---|---|---|
| Route table `/` | `ƒ (Dynamic)`, sin columna Revalidate | `○ (Static)`, Revalidate 1m |
| `Cache-Control` | `private, no-cache, no-store, max-age=0, must-revalidate` | `public, max-age=0, s-maxage=60, stale-while-revalidate=31535940` |
| `x-nextjs-cache` | ausente | `HIT` / `STALE` |
| TTFB | 110–136 ms | 5.6–12.4 ms |
| Roundtrips Supabase por request de HTML | 8 | 0 (los hace el cliente en `window.load`) |
| `/` en Vercel | MISS, 712–843 ms, `no-store` | pendiente post-deploy |

### Ruling de diseño (alternativas del spec)
Se eligió "sacar la lectura de los query params" y no "Suspense + subroute": el deep link ya se
resolvía en cliente y la subroute habría partido el layout shared. Edge cases cubiertos:
(a) el HTML cacheado es idéntico para todos los visitantes (no se leen cookies ni datos personales);
(b) datos hasta 60 s viejos — aceptable en una home de noticias; (c) `?url=` sigue funcionando;
(d) `m.` y `tv.` no se tocan (resuelven por User-Agent en `src/middleware.ts:12-28`);
(e) `generateMetadata` no usa APIs dinámicas → Open Graph/SEO intactos.

### REVIEWER VERDICT (en frío, modelo tier `:free`, sin contexto de esta conversación)
```
REVIEWER VERDICT: home ISR (P1) + deep link ?v=<id>
--------------------------------
Verdict:   PASS
Critical:  (none)
Important: (none)
Minor:
  - src/store/usePlayerStore.ts  ?url= tiene prioridad sobre ?v= cuando vienen ambos
    (DesktopLayout pasa `requestedUrl || requestedId`): intencional, documentado acá.
  - src/store/usePlayerStore.ts  getVideosForHome(10) mira solo 10 videos antes de ir a la
    API; si el id pedido está fuera de esa ventana hay 2 roundtrips extra
    (getVideoByUrl 404 → getVideoById). Aceptable en cliente, observable.
Justif:    El cambio cumple el spec P1: / pasa a ISR estático (Revalidate 1m, HIT,
           s-maxage=60, TTFB ~6 ms vs ~120 ms). Deep link ?v= y ?url= resueltos en cliente
           con parseo defensivo. Tests/lint/build corrieron y pasan (24/24, eslint 0).
           Sin regresión en metadata/SEO ni en subdominios.
--------------------------------
```

### Medición post-deploy (producción, `main` → Vercel)
Deploy `dpl_2tVsbuGnN4wGKr5eKKpXqaWRUSE9` (Production, `● Ready`, alias `https://www.saladillovivo.com.ar`).
| | antes del fix | después del fix |
|---|---|---|
| `x-vercel-cache` en `/` | `MISS` (SI) en los 3 pedidos | `PRERENDER` (1°) → `HIT` con `age: 1`, `age: 2` |
| `cache-control` en `/` | `private, no-cache, no-store, max-age=0, must-revalidate` | `public, max-age=0, must-revalidate` |
| TTFB desde el host | 712–843 ms | 121–251 ms (edge, ida y vuelta real) |
| `/?v=413` en navegador | reproducía un video random | reproduce `ujsf6ESWOvY` (video 413) |

Detalle del deep link en producción: la cadena hace 3 requests (`get_videos_prioritized`,
`videos?url=eq.413` → 404, `videos?id=eq.413` → ok). El `url=eq.413` es un roundtrip desperdiciado
cuando lo que llegó es un id: optimización menor candidate (saltar la búsqueda por URL si el valor
es numérico). Queda anotado, no implementado.

### Pendientes
- P2 (imágenes) y P3 (bundle) siguen abiertos.
- `rendering: client` en el panel de Vercel (no bloquea: el cache HIT ya está medido).
