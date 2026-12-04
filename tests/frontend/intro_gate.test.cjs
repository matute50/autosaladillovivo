const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Spec 2026-12-04 §9: un visitante que todavia no interactuo no paga 1.7 MB de intro.
// El gate es por carga de pagina: no se persiste.
const gate = require('../../scratch/tsc-out/introGate.js');
const STORE = () => fs.readFileSync(path.join(__dirname, '../../src/store/usePlayerStore.ts'), 'utf8');

// Slice anclado en la IMPLEMENTACION con indexOf(marker, start) para el cierre:
// 'loadInitialPlaylist: async' y 'handleOnEnded: async' solo aparecen en la
// implementacion (la interfaz los declara sin 'async'), pero 'pauseForSlide:' y
// 'playSpecificVideo:' si aparecen antes, en la declaracion de PlayerState
// (lineas ~44-52), y sin offset el corte quedaba vacio. Misma convencion que
// intro_asset_versioning.test.cjs y que el plan fij6 en c9c2e7d.
const loadBody = () => { const s = STORE(); const a = s.indexOf('loadInitialPlaylist: async'); return s.slice(a, s.indexOf('handleOnEnded: async', a)); };

const INTRO = { id: 'intro-x', nombre: 'ESPACIO PUBLICITARIO', url: '/videos_intro/intro1.mp4?v=p2a' };

test('sin interaccion: sin intro, contenido playing', () => {
  assert.deepEqual(gate.initialOverlay(INTRO, false),
    { overlayIntroVideo: null, isPreRollOverlayActive: false, isContentPlaying: true });
});

test('con interaccion: la intro se asigna igual que hoy', () => {
  assert.deepEqual(gate.initialOverlay(INTRO, true),
    { overlayIntroVideo: INTRO, isPreRollOverlayActive: true, isContentPlaying: false });
});

test('loadInitialPlaylist aplica el gate en sus dos salidas (random y deep link)', () => {
  const body = loadBody();
  const uses = (body.match(/initialOverlay\(/g) || []).length;
  assert.ok(uses >= 2, `initialOverlay usado ${uses} veces: hacen falta 2 (deep link y random)`);
  // El gate real: la intro solo se arma con el flag del store, no con un literal.
  const gated = (body.match(/initialOverlay\(\s*intro,\s*get\(\)\.hasUserInteracted\s*\)/g) || []).length;
  assert.ok(gated >= 2, 'ninguna rama de loadInitialPlaylist usa hasUserInteracted');
});

test('el early return de live stream sigue primero que el gate', () => {
  const body = loadBody();
  const stream = body.indexOf("currentVideo?.id === 'live-stream'");
  const gated = body.indexOf('initialOverlay(');
  assert.ok(stream >= 0 && gated > stream, 'el gate puede reemplazar el salteo del live stream');
});

test('handleOnEnded conserva la intro de los ciclos siguientes', () => {
  const s = STORE();
  const a = s.indexOf('handleOnEnded: async');
  const body = s.slice(a, s.indexOf('pauseForSlide:', a));
  assert.match(body, /isPreRollOverlayActive: true/, 'se perdio la intro despues del primer video');
});

test('playSpecificVideo conserva la intro (un click es interaccion)', () => {
  const s = STORE();
  // Anclado en la implementacion: 'playSpecificVideo:' a secas también lo
  // encuentra la declaracion de la interfaz PlayerState (linea 44).
  const a = s.indexOf('playSpecificVideo: (media, currentVolume, setVolume) => {');
  const body = s.slice(a, s.indexOf('playTemporaryVideo: (media, currentVolume, setVolume) => {', a));
  assert.match(body, /isPreRollOverlayActive: true/, 'seleccion manual sin intro');
});

test('el estado hasUserInteracted no se persiste en localStorage', () => {
  assert.doesNotMatch(STORE(), /localStorage|persist\(/, 'el gate dejo de ser por carga de pagina');
});
