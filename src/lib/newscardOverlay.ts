import type { CSSProperties } from 'react';

/**
 * Perfil de overlay de NewsCard (grilla de noticias).
 *
 * El titulo blanco vive en la franja inferior de la tarjeta, asi que el
 * oscurecimiento fuerte ocurre ONLY ahi: una faja corta (33% de la altura) que
 * llega a 0.80 de negro en el borde inferior, y encima un blur recortado con
 * mask-image para que el detalle de la foto no compita con las letras.
 * El resto de la imagen (costados y parte superior) lleva una vineta radial
 * eliptica con rampa ease-in (A = 0.55 * t^2): apenas 0.06 de negro al 33% del
 * radio y 0.55 en bordes/esquinas, así el marco cierra sin bandas visibles.
 *
 * Spec: docs/superpowers/specs/2026-12-03-newscard-vignette-band-blur-design.md
 * Verificacion pixel a pixel: scripts/newscard_overlay_probe.py
 */

/** Alfa de negro de la vineta radial en los puntos medios de los 4 bordes. */
export const VIGNETTE_ALPHA = 0.55;

/**
 * Rampa de la vineta, en % del radio (100% = lado mas corto de la elipse).
 * Los alfas siguen A(t) = VIGNETTE_ALPHA * t^2: arranque plano en el centro y
 * subida progresiva hacia los bordes, sin rodillas (eso es "cambio suave").
 */
export const VIGNETTE_STOPS: ReadonlyArray<{ at: number; alpha: number }> = [
  { at: 0, alpha: 0 },
  { at: 33, alpha: 0.06 },
  { at: 67, alpha: 0.25 },
  { at: 100, alpha: VIGNETTE_ALPHA },
];

/** Alfa de la faja inferior: pico en el borde de abajo, rampa hasta transparentar. */
export const BAND_PEAK = 0.80;
export const BAND_MID_ALPHA = 0.38;
export const BAND_MID_STOP = 17; // % de la altura del punto intermedio de la rampa
export const BAND_STOP = 33; // % de la altura total de la faja

/** Desenfoque de la faja: mas fuerte en la tarjeta destacada (foto mas grande). */
export const BLUR_FEATURED_PX = 4;
export const BLUR_STANDARD_PX = 3;

/** Rampas de la mascara del blur (de abajo hacia arriba), en % de la altura. */
export const BLUR_MASK_STOPS = { full: 0, strong: 14, soft: 24, none: 34 };

/** Las 3 capas van debajo del chip de hora, el play y el titulo (todos z-30). */
export const OVERLAY_LAYER_CLASS = 'absolute inset-0 pointer-events-none z-20';

const rgba = (alpha: number) =>
  alpha === 0 ? 'rgba(0, 0, 0, 0)' : `rgba(0, 0, 0, ${alpha.toFixed(2)})`;

export const vignetteStyle: CSSProperties = {
  background: `radial-gradient(ellipse closest-side at center, ${VIGNETTE_STOPS.map(
    (stop) => `${rgba(stop.alpha)} ${stop.at}%`
  ).join(', ')})`,
};

export const bandStyle: CSSProperties = {
  background: `linear-gradient(to top, ${rgba(BAND_PEAK)} 0%, ${rgba(BAND_MID_ALPHA)} ${BAND_MID_STOP}%, transparent ${BAND_STOP}%)`,
};

export function blurStyle(featured: boolean): CSSProperties {
  const px = featured ? BLUR_FEATURED_PX : BLUR_STANDARD_PX;
  const mask = `linear-gradient(to top, rgba(0, 0, 0, 1) ${BLUR_MASK_STOPS.full}%, rgba(0, 0, 0, 0.85) ${BLUR_MASK_STOPS.strong}%, rgba(0, 0, 0, 0.45) ${BLUR_MASK_STOPS.soft}%, transparent ${BLUR_MASK_STOPS.none}%)`;
  return {
    backdropFilter: `blur(${px}px)`,
    WebkitBackdropFilter: `blur(${px}px)`,
    maskImage: mask,
    WebkitMaskImage: mask,
  };
}

export interface OverlayLayer {
  className: string;
  style: CSSProperties;
}

/** Orden de pintado: vineta suave -> faja -> blur enmascarado. */
export function overlayLayers(featured: boolean): OverlayLayer[] {
  return [
    { className: OVERLAY_LAYER_CLASS, style: vignetteStyle },
    { className: OVERLAY_LAYER_CLASS, style: bandStyle },
    { className: OVERLAY_LAYER_CLASS, style: blurStyle(featured) },
  ];
}
