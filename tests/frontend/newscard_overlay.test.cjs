const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const {
  VIGNETTE_ALPHA,
  VIGNETTE_STOPS,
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
// Vineta radial eliptica: cero al centro y 0.55 de negro en bordes/esquinas (antes
// 0.45, y antes 0.35). La rampa es un ease-in quadratic (A = 0.55 * t^2) para que el
// aumento de oscuridad no tenga rodillas ni bandas visibles.
test('la vineta llega a 0.55 en bordes y esquinas con rampa suave', () => {
  assert.equal(VIGNETTE_ALPHA, 0.55);
  const stops = VIGNETTE_STOPS;
  assert.equal(stops[0].at, 0);
  assert.equal(stops[0].alpha, 0);
  assert.equal(stops[stops.length - 1].alpha, VIGNETTE_ALPHA);
  assert.equal(stops[stops.length - 1].at, 100);
  for (let i = 1; i < stops.length; i++) {
    assert.ok(stops[i].at > stops[i - 1].at, 'los stops tienen que avanzar');
    assert.ok(stops[i].alpha > stops[i - 1].alpha, 'la oscuridad tiene que crecer sin saltos');
    const t = stops[i].at / 100;
    const ideal = VIGNETTE_ALPHA * t * t;
    assert.ok(
      Math.abs(stops[i].alpha - ideal) <= 0.02,
      `stop ${stops[i].at}% vale ${stops[i].alpha} y la rampa suave pide ~${ideal.toFixed(3)}`
    );
  }
  assert.equal(
    vignetteStyle.background,
    'radial-gradient(ellipse closest-side at center, rgba(0, 0, 0, 0) 0%, ' +
      'rgba(0, 0, 0, 0.06) 33%, rgba(0, 0, 0, 0.25) 67%, rgba(0, 0, 0, 0.55) 100%)'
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
