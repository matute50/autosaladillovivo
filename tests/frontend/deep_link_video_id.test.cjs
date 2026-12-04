const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const STORE = path.join(__dirname, '../../src/store/usePlayerStore.ts');
const codeOnly = (src) =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .split('\n')
    .filter((line) => !line.trim().startsWith('//'))
    .join('\n');

// Spec: docs/perf/2026-12-03-carga-y-ejecucion.md (hallazgo P1, verificacion del deep link)
//
// El deep link ?v=<id> nunca resolvio del lado del cliente: loadInitialPlaylist solo busca
// por URL. Medido en produccion (2026-12-03) con /?v=413:
//   request  -> .../videos?...&url=eq.413        (devuelve [])
//   iframe   -> otro video, NO ujsf6ESWOvY (PABLO CINTIOLI MANO A MANO, id 413)
// O sea: el param cae en "Random Start". Con la home cacheada por ISR (page.tsx ya no lee
// el query) el unico lugar donde eso puede arreglarse es el store.

test('loadInitialPlaylist resuelve el id numerico de ?v= con getVideoById', () => {
  const src = codeOnly(read());
  const start = src.indexOf('loadInitialPlaylist: async');
  assert.ok(start >= 0, 'no se encontro loadInitialPlaylist en usePlayerStore.ts');
  const body = src.slice(start, start + 2600);

  assert.match(body, /getVideoByUrl\(/, 'se perdio la resolucion por ?url=');
  assert.match(body, /parseInt\(|Number\.parseInt\(/, 'el id numerico de ?v= no se parsea');
  assert.match(body, /getVideoById\(/, '?v=<id> no llega a getVideoById: arranca un video al azar');
});

test('usePlayerStore importa getVideoById desde @/lib/data', () => {
  const src = read();
  const importLine = src.split('\n').find((l) => l.includes("from '@/lib/data'"));
  assert.ok(importLine && /getVideoById/.test(importLine), 'falta importar getVideoById');
});

function read() {
  return fs.readFileSync(STORE, 'utf8');
}
