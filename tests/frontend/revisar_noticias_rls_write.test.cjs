const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ROUTE = path.join(__dirname, '../../src/app/api/revisar-noticias/route.ts');
const ADMIN = path.join(__dirname, '../../src/lib/supabase/admin.ts');
const read = (p) => fs.readFileSync(p, 'utf8');

// Solo codigo: un comentario que mencione la API no puede hacer fallar el test.
const codeOnly = (src) =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .split('\n')
    .filter((line) => !line.trim().startsWith('//'))
    .join('\n');

// Spec: research/2026-12-25-hermes-github-supabase-vercel.md (Opcion A)
//
// articles pasa a RLS SELECT-only para anon. El unico write sobre articles era
// este cron marcando is_published=true, y lo hacia con la ANON key
// (src/lib/supabaseClient.ts). Con RLS activo eso queda bloqueado, asi que el
// write tiene que ir por el cliente admin (service_role / secret key), que tiene
// BYPASSRLS. La lectura del articulo puede seguir por anon (tiene policy SELECT).

test('revisar-noticias escribe articles por el cliente admin, no por anon', () => {
  const src = codeOnly(read(ROUTE));
  // Importa el cliente admin server-side.
  assert.match(src, /import\s*\{\s*createSupabaseAdminClient\s*\}\s*from\s*['"]@\/lib\/supabase\/admin['"]/,
    'la ruta no importa createSupabaseAdminClient: el write seguiria yendo por anon');
  // El update de is_published cuelga del client admin.
  assert.match(src, /admin[\s\S]{0,80}?\.from\(\s*['"]articles['"]\s*\)[\s\S]{0,80}?\.update\(/,
    'el update de is_published no usa el client admin');
  // Guard: anon no puede quedar escribiendo articles (bajo RLS SELECT-only).
  assert.ok(
    !/supabase[\s\S]{0,80}?\.from\(\s*['"]articles['"]\s*\)[\s\S]{0,120}?\.(update|insert|delete|upsert)\(/.test(src),
    'el client anon sigue escribiendo articles: se rompe cuando articles pasa a RLS SELECT-only'
  );
});

test('revisar-noticias sigue protegida por CRON_SECRET', () => {
  const src = codeOnly(read(ROUTE));
  assert.match(src, /CRON_SECRET/, 'se perdio el gate CRON_SECRET de la ruta');
});

test('admin.ts resuelve la service key y tolera el naming nuevo de Supabase', () => {
  const src = codeOnly(read(ADMIN));
  // En produccion de Vercel no existe SUPABASE_SERVICE_ROLE_KEY: existe SUPABASE_SECRET_KEY.
  assert.match(src, /SUPABASE_SECRET_KEY/,
    'admin.ts no contempla SUPABASE_SECRET_KEY: en Vercel la service key queda undefined y revienta el cron');
  // Debe fallar en voz alta si no hay ninguna key, no crear un client con undefined.
  assert.match(src, /if\s*\(!\s*\w*[Kk]ey\)/,
    'admin.ts no valida la key: crear un client con undefined enmascara el error');
});
