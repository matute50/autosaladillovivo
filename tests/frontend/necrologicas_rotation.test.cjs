// Tests de la lógica pura de rotación del velador (Task 5).
// Spec: docs/superpowers/specs/2026-12-09-necrologicas-velador-design.md §3
const test = require('node:test');
const assert = require('node:assert/strict');

const {
  VENTANA_DIAS,
  ROTACION_MS,
  enVentana,
  ordenarParaRotacion,
  siguienteIndice,
  formatearFechaArg,
} = require('../../scratch/tsc-out/necrologicasRotation.js');

test('constantes de la ventana y rotación', () => {
  assert.equal(VENTANA_DIAS, 2);
  assert.equal(ROTACION_MS, 15000);
});

test('enVentana: anteayer a la medianoche con hoy recién pasada la 00:01 sigue dentro', () => {
  assert.equal(enVentana('2026-12-06', new Date(2026, 11, 8, 0, 1)), true);
});

test('enVentana: 3 días exactos queda afuera (ventana de 2 días inclusiva del hoy)', () => {
  assert.equal(enVentana('2026-12-05', new Date(2026, 11, 8, 12, 0)), false);
  assert.equal(enVentana('2026-12-06', new Date(2026, 11, 8, 12, 0)), true);
  assert.equal(enVentana('2026-12-08', new Date(2026, 11, 8, 12, 0)), true);
});

test('enVentana: fecha futura o inválida es false, nunca un crash', () => {
  assert.equal(enVentana('2026-12-20', new Date(2026, 11, 8, 12, 0)), false);
  assert.equal(enVentana('no-date', new Date(2026, 11, 8, 12, 0)), false);
  assert.equal(enVentana('', new Date(2026, 11, 8, 12, 0)), false);
});

test('enVentana respeta el parámetro dias opcional', () => {
  assert.equal(enVentana('2026-12-04', new Date(2026, 11, 8, 12, 0), 4), true);
});

test('ordenarParaRotacion: fecha desc y nombre asc como desempate, sin mutar el input', () => {
  const rows = [
    { nombre: 'B, JUAN', edad: 70, fecha_fallecimiento: '2026-12-07' },
    { nombre: 'A, PEDRO', edad: 80, fecha_fallecimiento: '2026-12-07' },
    { nombre: 'C, ANA', edad: null, fecha_fallecimiento: '2026-12-08' },
  ];
  const copia = rows.map((r) => ({ ...r }));
  const out = ordenarParaRotacion(rows);
  assert.deepEqual(out.map((r) => r.nombre), ['C, ANA', 'A, PEDRO', 'B, JUAN']);
  assert.deepEqual(rows, copia, 'ordenarParaRotacion mutó el input');
});

test('siguienteIndice: ciclo y borde total=0 sin NaN', () => {
  assert.equal(siguienteIndice(0, 3), 1);
  assert.equal(siguienteIndice(2, 3), 0);
  assert.equal(siguienteIndice(0, 0), 0);
});

test('formatearFechaArg: 2026-12-09 -> "9 de diciembre" (sin año, es-AR)', () => {
  assert.equal(formatearFechaArg('2026-12-09'), '9 de diciembre');
  assert.equal(formatearFechaArg('2026-01-05'), '5 de enero');
});
