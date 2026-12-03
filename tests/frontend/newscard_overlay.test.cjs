const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const {
  VIGNETTE_ALPHA,
  BAND_PEAK,
  BAND_MID_ALPHA,
  BAND_MID_STOP,
  BAND_STOP,
  BLUR_FEATURED_PX,
  BLUR_STANDARD_PX,
  vignetteStyle,
  bandStyle,
  blurStyle,
  overlayLayers,
} = require('../../scratch/tsc-out/newscardOverlay.js');

// Spec: docs/superpowers/specs/2026-12-03-newscard-vignette-band-blur-design.md
// Vineta radial elliptica MUY suave: 0 en el centro, 35% de negro en los bordes
// (antes era 0.95). El oscurecimiento fuerte queda solo en la faja de abajo.
test('la vineta global es suave: alpha 0.35 en el borde, cero al centro', () => {
  assert.equal(VIGNETTE_ALPHA, 0.35);
  assert.equal(
    vignetteStyle.background,
    'radial-gradient(ellipse closest-side at center, transparent 0%, rgba(0, 0, 0, 0.35) 100%)'
  );
});

// La faja dark es corta (el usuario pidio 30-35% de la altura) y llega a 0.80
// solo en el borde inferior, donde vive el titulo.
test('la faja inferior mide 33% de la altura y llega a 0.80 en el borde', () => {
  assert.equal(BAND_STOP, 33);
  assert.ok(BAND_STOP >= 30 && BAND_STOP <= 35, 'la faja debe estar entre 30% y 35%');
  assert.equal(BAND_PEAK, 0.80);
  assert.equal(BAND_MID_STOP, 17);
  assert.equal(BAND_MID_ALPHA, 0.38);
  assert.equal(
    bandStyle.background,
    'linear-gradient(to top, rgba(0, 0, 0, 0.80) 0%, rgba(0, 0, 0, 0.38) 17%, transparent 33%)'
  );
});

// El blur sostiene el titulo y nada mas: 4px en destacada, 3px en standar,
// recortado con mask-image para que solo afecte la faja de abajo.
test('el blur solo toca la faja: 4px destacada, 3px standar, mascarada de abajo hacia arriba', () => {
  assert.equal(BLUR_FEATURED_PX, 4);
  assert.equal(BLUR_STANDARD_PX, 3);
  const f = blurStyle(true);
  const s = blurStyle(false);
  assert.equal(f.backdropFilter, 'blur(4px)');
  assert.equal(f.WebkitBackdropFilter, 'blur(4px)');
  assert.equal(s.backdropFilter, 'blur(3px)');
  assert.equal(s.WebkitBackdropFilter, 'blur(3px)');
  for (const layer of [f, s]) {
    assert.match(layer.maskImage, /^linear-gradient\(to top, rgba\(0, 0, 0, 1\) 0%/);
    assert.match(layer.maskImage, /transparent 34%\)$/);
    assert.ok(layer.maskImage.includes('14%'), 'la rampa de la mascara debe bajar de a poco');
    assert.ok(layer.maskImage.includes('24%'), 'la rampa de la mascara debe bajar de a poco');
    assert.equal(layer.WebkitMaskImage, layer.maskImage);
  }
});

// Todo el overlay va por debajo del chip/play/titulo (z-30) y no intercepta clicks.
test('las 3 capas de overlay son pointer-events-none y quedan bajo el texto', () => {
  const layers = overlayLayers(true);
  assert.equal(layers.length, 3);
  for (const layer of layers) {
    assert.equal(layer.className, 'absolute inset-0 pointer-events-none z-20');
  }
});

// Regresion: la vineta vieja de 0.95 no puede quedar en el componente.
test('NewsCard.tsx consume el modulo y no conserva la vineta de 0.95', () => {
  const src = fs.readFileSync(
    path.join(__dirname, '../../src/components/NewsCard.tsx'),
    'utf8'
  );
  assert.ok(
    !/radial-gradient\([^)]*rgba\(0,\s*0,\s*0,\s*0\.95\)/.test(src),
    'sigue la vineta radial de 0.95 hardcodeada en el componente'
  );
  assert.match(src, /from ['"]@\/lib\/newscardOverlay['"]/);
  assert.match(src, /overlayLayers\(/);
});
