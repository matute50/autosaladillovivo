const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const PAGE = path.join(__dirname, '../../src/app/page.tsx');
const DESKTOP_LAYOUT = path.join(__dirname, '../../src/components/layout/DesktopLayout.tsx');
const read = (p) => fs.readFileSync(p, 'utf8');

// Solo codigo: un comentario que mencione la API no puede hacer fallar el test.
const codeOnly = (src) =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .split('\n')
    .filter((line) => !line.trim().startsWith('//'))
    .join('\n');

// Spec: docs/perf/2026-12-03-carga-y-ejecucion.md (hallazgo P1)
//
// Medido en produccion, 3 pedidos seguidos:
//   "/"                 -> x-vercel-cache: MISS siempre, cache-control: private, no-cache,
//                          no-store, max-age=0 / tiempo total 0.71-0.84 s
//   "/categoria/..."    -> x-vercel-cache: HIT / ttfb 0.09-0.14 s   (la ruta de control)
// La unica diferencia es que page.tsx lee searchParams: en Next 15 leer searchParams (o
// cookies()/headers()) vuelve la ruta dinamica y deja muerto el "export const revalidate = 60",
// asi que los 8 fetches a Supabase corren en cada visita y el CDN nunca cachea la home.

test('page.tsx no usa funciones dinamicas: la home tiene que ser cacheable por ISR', () => {
  const src = codeOnly(read(PAGE));
  for (const api of [
    'searchParams',
    'cookies()',
    'headers()',
    'connection()',
    "'force-dynamic'",
    '"force-dynamic"',
  ]) {
    assert.ok(
      !src.includes(api),
      `page.tsx usa ${api}: la ruta pasa a dinamica y Vercel nunca cachea la home`
    );
  }
  assert.match(src, /export const revalidate = 60/, 'sin revalidate el ISR no tiene TTL');
});

test('page.tsx no fetchea el video del query: sobra un roundtrip a Supabase por visita', () => {
  const src = codeOnly(read(PAGE));
  assert.ok(
    !/getVideoById|getVideoByUrl/.test(src),
    'la home sigue resolviendo ?v= / ?url= en el server; con HTML cacheado eso no puede pasar'
  );
  assert.ok(
    !/requestedVideo/i.test(src),
    'sigue habiendo inyeccion del video pedido en el server (featuredVideo) en page.tsx'
  );
});

// Guard: el deep link tiene que seguir funcionando sin ayuda del server.
test('el deep link ?v= / ?url= lo resuelve el cliente desde window.location.search', () => {
  const src = read(DESKTOP_LAYOUT);
  assert.match(src, /new URLSearchParams\(window\.location\.search\)/);
  assert.match(src, /urlParams\.get\('url'\)/);
  assert.match(src, /urlParams\.get\('v'\)/);
  assert.match(src, /loadInitialPlaylist\(videoUrl\)/);
});

// Guard: sacamos el query pero no los datos; la home sigue entregando las 7 colecciones.
test('page.tsx sigue entregando initialData con las 7 colecciones al wrapper', () => {
  const src = read(PAGE);
  for (const getter of [
    'getArticlesForHome(',
    'getVideosForHome(',
    'getTickerTexts(',
    'getInterviews(',
    'getActiveBanners(',
    'getActiveAds(',
    'getCalendarEvents(',
  ]) {
    assert.ok(src.includes(getter), `se perdió el fetch de ${getter}`);
  }
  assert.match(src, /<ClientPageWrapper initialData=\{pageData\} \/>/);
});
