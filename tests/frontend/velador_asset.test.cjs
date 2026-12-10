// Tests de la lib pura de asset del velador (fix perf H1: vela.gif -> vela.mp4).
// Auditoría: docs/perf/2026-12-09-carga-y-ejecucion.md §H1
const test = require('node:test');
const assert = require('node:assert/strict');

const {
  VELADOR_ASSET_VERSION,
  VELADOR_ASSET_PATH,
  veladorSrc,
} = require('../../scratch/tsc-out/veladorAsset.js');

test('constantes del asset velador', () => {
  assert.equal(VELADOR_ASSET_PATH, '/assets/necrologicas/vela.mp4');
  assert.equal(typeof VELADOR_ASSET_VERSION, 'string');
  assert.ok(VELADOR_ASSET_VERSION.length > 0, 'la versión no puede ser vacía');
});

test('veladorSrc agrega el query de versión (llave de invalidación, convención introAssets)', () => {
  assert.equal(
    veladorSrc(),
    `/assets/necrologicas/vela.mp4?v=${VELADOR_ASSET_VERSION}`,
  );
});

test('veladorSrc es idempotente y no duplica el query', () => {
  const a = veladorSrc();
  const b = veladorSrc();
  assert.equal(a, b);
  assert.equal(a.split('?v=').length, 2);
});
