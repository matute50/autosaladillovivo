const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Spec 2026-12-04 §9: un unico listener { once: true } marca la interaccion.
const SRC = fs.readFileSync(path.join(__dirname, '../../src/app/ClientLayoutWrapper.tsx'), 'utf8');

test('ClientLayoutWrapper registra un listener de interaccion una sola vez', () => {
  assert.match(SRC, /addEventListener\(['"]pointerdown['"]/, 'no hay listener de interaccion');
  assert.match(SRC, /once:\s*true/, 'el listener no es { once: true }');
  assert.match(SRC, /markUserInteracted\(\)/, 'la interaccion no llega al store');
});

test('el listener se limpia al desmontar', () => {
  assert.match(SRC, /return\s*\(\)\s*=>/, 'el useEffect no devuelve cleanup');
  assert.match(SRC, /removeEventListener\(['"]pointerdown['"]/, 'no se remueve el listener');
});
