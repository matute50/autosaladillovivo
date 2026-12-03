const test = require('node:test');
const assert = require('node:assert/strict');

const {
  CACHE_KEY,
  CACHE_FLOOR_MS,
  RETRY_TTL_MS,
  CACHE_MAX_TTL_MS,
  ttlFor,
  makeEntry,
  parseEntry,
  cacheAction,
} = require('../../scratch/tsc-out/farmaciaCache.js');

// La clave debe ser la v2 completa: una clave cortada o un marcador en el
// source deja la cache escribiendose en un rincon que nadie vuelve a leer.
test('la clave de cache es la v2 del spec, entera', () => {
  assert.equal(CACHE_KEY, 'saladillovivo_farmacia_turno_cache_v2');
});

// Todo en hora local del dia 2026-12-02.
const at = (h, m = 0, s = 0) => new Date(2026, 11, 2, h, m, s);
const HOY = '2026-12-02';

test('ttl de la fila del dia a las 07:30 dura hasta el corte de las 08:00', () => {
  assert.equal(ttlFor(HOY, at(7, 30)), 30 * 60 * 1000);
});

test('ttl de la fila del dia a las 21:00 dura hasta las 08:00 de manana', () => {
  assert.equal(ttlFor(HOY, at(21, 0)), 11 * 60 * 60 * 1000);
});

test('ttl de una fila de otro dia se recorta a la cadencia del cron', () => {
  assert.equal(ttlFor('2026-12-01', at(9, 0)), 30 * 60 * 1000);
});

test('ttl sin dato cacheado se recorta a la cadencia del cron', () => {
  assert.equal(ttlFor('', at(9, 0)), RETRY_TTL_MS);
});

test('ttl jamas es 0 ni negativo a un paso del corte de las 08:00', () => {
  const ttl = ttlFor(HOY, at(7, 59, 57));
  assert.ok(ttl >= CACHE_FLOOR_MS, `ttl ${ttl} por debajo del piso`);
  assert.ok(ttl <= CACHE_MAX_TTL_MS, `ttl ${ttl} por encima del techo`);
});

test('entrada del dia vigente se aprovecha sin volver a consultar', () => {
  const entry = makeEntry({ fecha: HOY, nombre: 'Farmacia X' }, at(9, 0));
  assert.equal(cacheAction(entry, at(9, 5)), 'use');
});

test('entrada de otro dia guardada hace 5 minutos vuelve a consultar', () => {
  const entry = makeEntry({ fecha: '2026-12-01', nombre: 'Farmacia Y' }, at(9, 0));
  assert.equal(cacheAction(entry, at(9, 5)), 'fetch');
});

test('entrada de otro dia consultada hace 20 segundos no repite la consulta', () => {
  const entry = makeEntry({ fecha: '2026-12-01', nombre: 'Farmacia Y' }, at(9, 0));
  assert.equal(cacheAction(entry, at(9, 0, 20)), 'use');
});

test('sin entrada cacheada se consulta', () => {
  assert.equal(cacheAction(null, at(10, 0)), 'fetch');
});

test('reloj del dispositivo movido para atras: la entrada cacheada se descarta', () => {
  // Guardada a las 10:00 pero el reloj del aparato marca 09:30.
  const entry = makeEntry({ fecha: HOY, nombre: 'Farmacia X' }, at(10, 0));
  assert.equal(cacheAction(entry, at(9, 30)), 'fetch');
});

test('entrada ilegible o con la forma vieja se descarta', () => {
  assert.equal(parseEntry(null), null);
  assert.equal(parseEntry('{'), null);
  assert.equal(parseEntry('{"data":null}'), null);
});

test('la entrada sobrevive al ida y vuelta por localStorage', () => {
  const now = at(9, 0);
  const entry = parseEntry(JSON.stringify(makeEntry({ fecha: HOY, nombre: 'Farmacia X' }, now)));
  assert.equal(entry.dateKey, HOY);
  assert.equal(entry.expiresAt, entry.savedAt + ttlFor(HOY, now));
});
