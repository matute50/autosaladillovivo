# NewsCard: overlay suave (vineta + faja + blur en la zona del título)

Fecha: 2026-12-03 · Estado: implementado y verificado pixel a pixel
Reemplaza el perfil de `2026-12-03-newscard-radial-overlay-design.md` (vineta 0.95 en los bordes).

## Problema

La vineta radial anterior llevaba el negro al **95 %** en los cuatro bordes. Para leer el
título blanco sobre cualquier foto funcionaba, pero se comía la fotografía: la grilla se veía
como una persiana y los rostros/paisajes de las fotos quedaban oscurecidos justo en los bordes,
que es donde más se nota.

## Decisión de diseño

El texto solo vive en la franja inferior. Ese es el único lugar donde hace falta contraste
fuerte, y ahí se concentra el overlay:

1. **Vineta radial elíptica suave** (`closest-side`, center): rampa ease-in
   `A(t) = 0.55 · t²` — `0` al centro, `0.06` al 33% del radio, `0.25` al 67% y
   `0.55` en bordes y esquinas. Da marco sin tapa y sin rodillas visibles.
   (Calibración por pasos del usuario: `0.35` → `0.45` → `0.55`, siempre manteniendo
   la misma forma cuadrática para que el cambio de luminosidad siga siendo suave.)
2. **Faja inferior** (`linear-gradient(to top)`): `0.80` en el borde de abajo → `0.38` al 17 %
   de la altura → `transparent` al **33 %**. Los costados y la parte superior quedan livianos.
3. **Blur en la misma faja**: `backdrop-filter: blur(4px)` (destacada) / `blur(3px)` (estándar),
   recortado con `mask-image` (`to top`: 1 → 0.85 al 14 % → 0.45 al 24 % → transparent al 34 %)
   para que el detalle de la foto no compita con las letras **solo** donde va el título.

Capas: las tres son `absolute inset-0 pointer-events-none z-20`; chip de hora, botón play y
título siguen en `z-30`. El blur usa además `WebkitBackdropFilter` / `WebkitMaskImage`.

Se eligió `backdrop-filter` sobre duplicar la imagen (`filter: blur()` en un `<Image>` clonado)
porque no agrega una descarga ni un segundo nodo de imagen por card, y la máscara evita que el
desenfoque se vea en el resto de la foto.

## Código

- `src/lib/newscardOverlay.ts` — valores nombrados y las tres capas (`overlayLayers(isFeatured)`).
- `src/components/NewsCard.tsx` — renderiza `overlayLayers(isFeatured)`; ya no hay gradientes
  hardcodeados en el componente.
- `tests/frontend/newscard_overlay.test.cjs` — perfil del módulo, blur por tamaño, capas bajo el
  texto, y regresión: no vuelve la vineta `0.95`.
- `scripts/newscard_overlay_probe.py` — verificación pixel a pixel sobre capturas reales.

## Verificación (spike + producto)

Spike: 4 cards con fotos reales de saladillovivo.com.ar (567×319 y 276×155), vineta pura /
faja sin blur / faja con blur, medido píxel contra píxel contra la foto original.

Perfil medido con la variante elegida (alfa efectivo = 1 − luma_con/luma_sin):

| punto | alfa |
|---|---|
| center | 0.01–0.02 |
| top / left / right | 0.30–0.34 |
| corner_tl | 0.30–0.34 |
| band_edge (fy 0.66) | ≤ 0.12 |
| band_mid (fy 0.80) | 0.66–0.75 |
| band_low (fy 0.92) | 0.75–0.86 |
| corner_br | 0.77–0.86 |

Contraste del título blanco sobre el fondo ya oscurecido (sin contar la `drop-shadow` propia):
10.2:1 a 14.2:1 de promedio en 3 de las 4 fotos; el caso más flojo es una fachada clara con
título de 14 palabras (4.6:1 promedio, 2.7:1 en el percentilo 90 del fondo), que es justo el
caso en el que el blur ayuda menos porque la foto es plana.

Blur comprobado (nitidez real ÷ nitidez esperada si solo se oscureciera):
0.39 (foto de fuego, destacada) y 0.49 (escena nocturna, estándar); en fotos sin textura queda
≈ 1.00 porque no hay detalle que desenfocar.

## Criterios del probe (los que fallan si alguien vuelve a endurecer el overlay)

- `center ≤ 0.06`
- `top/left/right/corner_tl` entre **0.22 y 0.70** (techo: la vineta no puede volver a ser persiana)
- `band_edge ≤ 0.20`, `band_mid ≥ 0.55`, `band_low ≥ 0.70`, `corner_br ≥ 0.70`
- monotono hacia abajo: `center < band_edge < band_mid < band_low` (Δ ≥ 0.10)
- `--expect-blur`: nitidez real de la faja ≤ 0.85 × modelo "solo oscurecimiento"
  (se informa `blur_ratio` y se exime si la foto es plana)
