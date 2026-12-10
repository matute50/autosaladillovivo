# Auditoría de carga y ejecución — www.saladillovivo.com.ar (2026-12-09)

Medido con: `cache_probe.sh` (3× por ruta, curl), browser instrumentado CDP (cache deshabilitada, desktop), ffmpeg/ffprobe sobre assets reales, probes `_next/image` en prod, y lectura del código + build local `.next`.

## 1. Baseline

| Ruta | Caché edge | TTFB | Notas |
|---|---|---|---|
| `/` (home) | STALE→HIT, `age 213`, ISR ok (`revalidate=60`) | 0.65 s frío / 0.19–0.21 s | HTML 59.6 KB (47.0 KB de flight RSC) |
| `/rss.xml` | **MISS las 3×**, `age 0` | 0.65–0.90 s | Sin `Cache-Control` en el route |
| `/sitemap.xml` | **404** | 0.12–0.17 s | Archivo mal nombrado (ver Hallazgo 6) |
| `/robots.txt` (control sano) | HIT, `max-age=14400` | 0.09–0.15 s | — |

**Home en browser real (cold):** total **4 856 KB en 64 recursos**.
Desglose: img **4 466 KB (92 %)** · scripts 346 KB (30 req) · CSS+fonts 117 KB.
FCP **908 ms** · DCL 1 040 ms · LCP **0.7–1 s+**, elemento = `<img>` hotlink sin optimizar de `abcsaladillo.com.ar/wp-content/uploads/2026/12/src-4eb7a86d18.webp` · CLS 0.035 · 7 long tasks (615 ms) · ScriptDuration 1.43 s · TaskDuration 4.02 s · **910 JSEventListeners**.
Intro de videos ya está bien gateada (`PreloadIntros` solo `preload="metadata"` = 300 B; `introGate.ts` sin intro hasta interacción). No hay video pesado en first paint. ✔

## 2. Hallazgos (ordenados por impacto medido)

### H1. `vela.gif` del velador: 3.83 MB = 81 % de toda la página
- Qué pasa: `src/components/layout/NecrologicasVelador.tsx:44` usa `<img src="/assets/necrologicas/vela.gif">` crudo. El archivo pesa 4 017 730 B en disco (`public/assets/necrologicas/vela.gif`, 480×270, 7.94 s, 127 frames).
- Evidencia: en la travesía browser es un solo recurso de **3 924 KB** sobre 4 856 KB totales.
- Fix ya medido: ffmpeg en scratch convierte el mismo GIF a **MP4 H.264: 93 KB (41× menos)**; WebP animado q70: 1 311 KB (14× más que el MP4). Reemplazar por `<video autoplay muted loop playsinline>` con `src="/assets/necrologicas/vela.mp4?v=1"`. Ojo: los estáticos de Vercel se sirven `immutable`; si se reemplaza el binario hay que bumpar el query de versión (misma convención de `src/lib/introAssets.ts:13`).
- Win estimado: **−3.8 MB** del total transferido (4.86 MB → ~1 MB).

### H2. Fotos de noticias servidas originales, sin pasar por `next/image`
- Qué pasa: `NewsCard.tsx:212` fija `unoptimized={true}`; `ui/SmartImage.tsx:40` fuerza unoptimized a toda externa que no sea `supabase.co`; y `next.config.js:16-62` (remotePatterns) **no incluye** `infosaladillo.com.ar` ni `abcsaladillo.com.ar`.
- Evidencia: probe prod `/_next/image?url=…infosaladillo…q-scaled.jpg&w=640&q=75` → **HTTP 400** (hostname no permitido); el original hotlinkeado pesa **859 KB**. El LCP de la home es un webp hotlink de `abcsaladillo.com.ar`; otra foto de `infosaladillo.com.ar` transfirió 409 KB.
- Fix: agregar ambos hostnames a `images.remotePatterns`, sacar `unoptimized={true}` de `NewsCard.tsx:212`, y en `SmartImage.tsx:40` basarse en la whitelist de remotePatterns en vez de "solo supabase.co". Agregar `sizes` al `<Image fill>` de NewsCard (hoy solo tiene `sizes` `ExclusiveVideoCarousel.tsx:150`).
- Win estimado: las fotos del carrusel/noticias bajan de cientos de KB a 20–60 KB cada una (w=640/q=75), y el LCP pasa a imagen optimizada y precacheada por el edge.

### H3. La home entera es `ssr: false`: el servidor renderiza un div negro
- Qué pasa: `ClientPageWrapper.tsx:9-12` monta `HomePageClient` con `dynamic(..., { ssr: false })`. El servidor fetcheó todo (7 queries en `page.tsx:56-64`) y lo manda como flight (47 KB), pero el HTML visible es solo `<div className="min-h-screen bg-black" />` (confirmado: 1 placeholder en el HTML servido, `vela.gif` y titulares no están en el HTML).
- Evidencia: FCP 908 ms con TTFB 190 ms (el contenido recién aparece tras bajar 346 KB de JS + hidratar); CLS 0.035; TaskDuration 4.02 s.
- Fix: dividir la página — shell de layout + NewsCards renderizados en el servidor (los datos ya están en `initialData`), y mantener `ssr:false` solo para el reproductor/video. Es exactamente el patrón que ya se usa en `categoria/[categoria]/CategoryPageClient.tsx:15` (solo VideoSection diferida).

### H4. `supabase-js` en el bundle inicial + polling redundante en todas las páginas
- Qué pasa: chunks first-load (confirmados en el HTML servido y en el build local): `9940-*.js` (184 KB en disco, contiene `@supabase`) y `44530001-*.js` (68 KB, `@supabase`); `9605-*.js` (120 KB, zustand). `StreamListener` se monta en **todas las páginas** (`ClientLayoutWrapper.tsx:32`) y hace `setInterval(fetchInitial, 30000)` además de la suscripción Realtime (`StreamListener.tsx:71`); `useNecrologicas` refresca cada 15 min desde el cliente (`hooks/useNecrologicas.ts:47`).
- Fix: sacar el polling de 30 s (Realtime ya cubre; o dejarlo como fallback solo si `channel` falla al suscribirse). Necrológicas: servirlas desde el server component (la home ya cachea ISR) y pasarlas como props, así el velador no necesita traer supabase-js al cliente.
- Win estimado: −50–70 KB de scripts transferidos + menos requests por visita.

### H5. `/rss.xml` nunca se cachea
- Qué pasa: `src/app/rss.xml/route.ts:79-82` devuelve la respuesta sin `Cache-Control`; cada visita regenera el feed (fetch Supabase + armado RSS).
- Evidencia: 3× `x-vercel-cache: MISS`, `age: 0`, TTFB 0.65–0.90 s. Control (`robots.txt` con cache): 0.09–0.15 s.
- Fix: en el route, `headers: { 'Cache-Control': 'public, max-age=0, s-maxage=300, stale-while-revalidate=600' }` (el propio feed ya declara `ttl: 60`).

### H6. `/sitemap.xml` responde 404
- Qué pasa: el archivo es `src/app/sitemap.xml.ts`; la convención App Router exige `src/app/sitemap.ts` (exportando `sitemap()`). Confirmado prod: 404 las 3× (2 HIT sobre el propio 404).
- Fix: renombrar a `src/app/sitemap.ts`. Bonus: usar `https://www.saladillovivo.com.ar` en vez de `BASE_URL = 'https://saladillovivo.vercel.app'` (`sitemap.xml.ts:5`) para que los bots indexen el dominio correcto.

### H7. `cast_sender.js` (Google Cast) se carga en todas las páginas
- Qué pasa: `layout.tsx:68-71` con `afterInteractive` en el RootLayout.
- Fix: cargarlo solo donde hay Chromecast real (p. ej. gatearlo desde el reproductor con `useClientTVGate`/interacción), o `strategy="lazy"`.

### H8. Menores
- `favicon.ico` 42 KB (podría ser un ICO más chico o PNG).
- ~20 componentes cliente importan framer-motion y hay 910 JSEventListeners (churn de componentes; TaskDuration 4.02 s). No es el cuello de botella hoy (los scripts son solo 346 KB de 4 856 KB), pero es el siguiente escalón después de H1–H3.
- El redirect de mobile por UA en `ClientPageWrapper.tsx:28-31` es código muerto: `src/middleware.ts` ya redirige móvil/TV en el edge antes de servir la página.

## 3. Orden de ataque
1. **H1** vela.gif → vela.mp4 (`<video>` + query de versión): −3.8 MB, el 81 % de la página.
2. **H2** remotePatterns + sacar `unoptimized` de NewsCard + `sizes`: el LCP deja de ser un hotlink de 400–860 KB.
3. **H3** shell SSR de la home: FCP de ~900 ms a <400 ms y CLS a ~0.
4. **H5/H6** dos fixes de 5 minutos (header del RSS, renombrar sitemap).
5. **H4** sacar polling 30 s y necrológicas al server.
6. **H7/H8** limpieza de scripts/asset menores.

## 4. Comandos de verificación
```bash
# Caché por ruta (esperar MISS→HIT en /rss.xml tras el fix; 200 en /sitemap.xml)
bash ~/.hermes/skills/web/web-perf-audit/scripts/cache_probe.sh https://www.saladillovivo.com.ar / /rss.xml /sitemap.xml /robots.txt

# Tamaños de assets en disco (vela.mp4 < 150 KB reemplazando al GIF)
ls -la public/assets/necrologicas/

# Probe de imagen hotlinkada optimizada (debe dar 200 y < 60 KB, hoy da 400)
curl -s -o /dev/null -w '%{http_code} %{size_download}B\n' \
  "https://www.saladillovivo.com.ar/_next/image?url=https%3A%2F%2Finfosaladillo.com.ar%2Fwp-content%2Fuploads%2F2026%2F12%2Fq-scaled.jpg%3Fssl%3D1&w=640&q=75"

# El HTML servido debe traer titulares visibles (no solo el placeholder)
curl -s https://www.saladillovivo.com.ar/ | grep -c 'class="min-h-screen bg-black"'   # esperado tras H3: 0

# Conversión de referencia ya hecha (no desplegada): ~/.hermes/cache/scratch/vela.mp4 (93 KB)
```
