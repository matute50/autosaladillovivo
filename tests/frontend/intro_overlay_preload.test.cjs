const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// El overlay esta montado con opacity-0 antes de que suene la intro: sin preload
// definido el navegador puede traer el archivo entero mientras se reproduce otro video.
const SRC = fs.readFileSync(path.join(__dirname, '../../src/components/layout/VideoSection.tsx'), 'utf8');
const start = SRC.indexOf('PERSISTENT INTRO OVERLAY');
const overlay = SRC.slice(start, SRC.indexOf('onError', start));

test('el video del preroll declara preload="metadata"', () => {
  assert.ok(start >= 0, 'no se encontro el bloque PERSISTENT INTRO OVERLAY');
  assert.ok(overlay.length > 100, 'no se encontro el <video> del bloque del preroll');
  assert.match(overlay, /preload="metadata"/, 'el <video> del preroll no declara preload');
  assert.doesNotMatch(overlay, /preload="auto"/, 'preload="auto" anula el ahorro del gate');
});
