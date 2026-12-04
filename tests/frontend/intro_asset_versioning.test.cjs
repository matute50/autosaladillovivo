const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Spec 2026-12-04 §10: Vercel sirve public/videos_intro con max-age=31536000, immutable.
// Sin query nueva en las 6 URLs, el reemplazo de binarios no le llega a nadie.
const read = (p) => fs.readFileSync(path.join(__dirname, '../../', p), 'utf8');

test('introAssets expone version, paths e introUrl', () => {
  const m = require('../../scratch/tsc-out/introAssets.js');
  assert.equal(typeof m.INTRO_ASSET_VERSION, 'string');
  assert.equal(m.INTRO_ASSET_PATHS.length, 5);
  assert.equal(m.INTRO_ASSET_PATHS[0], '/videos_intro/intro1.mp4');
  assert.equal(m.introUrl('/videos_intro/intro1.mp4'),
    `/videos_intro/intro1.mp4?v=${m.INTRO_ASSET_VERSION}`);
});

test('usePlayerStore construye las intros con introUrl', () => {
  const src = read('src/store/usePlayerStore.ts');
  assert.match(src, /from '\.\.\/lib\/introAssets'/, 'el store no importa introAssets');
  // Slice anclado en la IMPLEMENTACION: 'getRandomIntro: ()' a secas también lo
  // encuentra la declaración de la interfaz PlayerState (linea ~66) y el slice
  // quedaba vacio. El offset busca el fetchRandomDbVideo posterior a la implementacion.
  const start = src.indexOf('getRandomIntro: () => {');
  const body = src.slice(start, src.indexOf('fetchRandomDbVideo:', start));
  assert.match(body, /introUrl\(/, 'getRandomIntro usa rutas sin version: caché immutable');
});

test('PreloadIntros y VideoSection usan la misma version', () => {
  const preload = read('src/components/PreloadIntros.tsx');
  const vs = read('src/components/layout/VideoSection.tsx');
  assert.match(preload, /introUrl\(/, 'PreloadIntros precarga una URL sin version');
  assert.match(vs, /introUrl\(/, 'VideoSection no usa la version centralizada');
  assert.ok(!/\?v=20b/.test(vs), 'quedo un cache-buster hardcodeado ?v=20b');
});

// Review Focus #5: isLocalIntro (VideoSection.tsx:71-75) debe seguir casando con la
// URL versionada (?v=p2a) — depende del includes('videos_intro'), no del path exacto.
test('VideoSection conserva el matcher de intro local ante la URL versionada', () => {
  const vs = read('src/components/layout/VideoSection.tsx');
  assert.match(vs, /url\.includes\('videos_intro'\)/, 'se perdu el matcher de intro local');
});
