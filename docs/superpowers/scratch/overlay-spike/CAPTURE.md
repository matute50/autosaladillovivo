# Spike overlays — protocolo de captura y verificacion (Task 1)

`src/lib/newscardOverlay.ts` declara unos valores de vineta/faja. Este spike mide si
de verdad se dibujan asi en el build de produccion, comparando dos screenshots del mismo
`NewsCard`: **ref** (capas de overlay ocultas) vs **shot** (capas visibles).

## 1. Servidor de produccion

```bash
rm -rf .next && npm run build && npm run start   # http://localhost:3000
```

URLs de forzados (ver `src/app/page.tsx`):

- `/?ov=off` / `/?ov=on` — overlay global apagado/encendido.
- `/?s=1` — fuerzan la variante chica (**standar**, 276px de ancho en viewport de 1920px);
  sin parametro queda la **destacada** (567px).
- Agregue un param nuevo (`?ov=`, `?s=`) solo para poder capturar las dos variantes.

## 2. Captura: scopeada al `<article>` de la card

Intentar ocultar los overlays con selectores globales (`[data-overlay="1"]`) mueve el
layout y la card cambia de posicion entre ref y shot → el diff queda corrido. La version
que funciona es **tocar solo los nodos dentro del `article` objetivo** y medir el rect
inmediatamente antes de cada screenshot:

```js
// articulo objetivo: box aspect-video de ancho >= MINW (400 destacada / 150-400 standar)
window.__art = a;
// shot  = ocultar solo las placas de texto  ([class*="z-30"])  -> overlay sobre la foto intacto
// ref   = ocultar placas + capas de overlay: divs cuyo style tenga
//         radial-gradient | linear-gradient(to top | blur(
// restore antes de seguir para no contaminar la siguiente captura
```

Reglas que hicieron deterministica la medicion:

- viewport fijo con `Emulation.setDeviceMetricsOverride` (1920x1080, dpr 1).
- el rect se mide **antes de cada screenshot** y se exige `rect_shot == rect_ref`;
  si difieren, la muestra se descarta (fue lo que invalido las primeras corridas).
- scroll con `window.scrollTo` (no `scrollIntoView`) para no depender de CSSOM View.
- se espera a que el layout sea estable antes de medir (cards >= 2 cargadas).

## 3. Medicion

```bash
python3 scripts/newscard_overlay_probe.py \
  --ref p4_destacada_ref.png --shot p4_destacada_shot.png \
  --card 261,114,567,319 --dpr 1 --label destacada --expect-blur
```

El probe reconstruye el modelo de `newscardOverlay.ts` (vineta radial `closest-side` +
faja lineal `to top`, combinadas en modo multiply) y en 9 puntos compara el alfa deducido
de la luminancia (`alpha = 1 - luma_shot / luma_ref`) contra el modelo. Chequeos:

- rango por punto (centro casi sin overlay, bordes ≈ vineta, faja monotona hacia abajo);
- desviacion medida-vs-modelo por punto (`TOL_BY_KIND`) y ajuste global ≤ 0.09;
- monotonicidad midiendo la **pendiente del modelo**, no un delta absoluto;
- desenfoque: gradiente local real vs el mismo punto procesado con PIL sin blur
  (`blur_ratio <= 0.85`), con guardia para fotos sin detalle.

## 4. Resultado (build de produccion, 2026-12-03)

| punto    | destacada medido | modelo | standar medido | modelo |
|----------|-----------------:|-------:|---------------:|-------:|
| center   | 0.012 | 0.001 | 0.020 | 0.002 |
| top      | 0.328 | 0.330 | 0.314 | 0.332 |
| left     | 0.329 | 0.329 | 0.338 | 0.330 |
| right    | 0.329 | 0.328 | 0.333 | 0.327 |
| corner_tl| 0.350 | 0.350 | 0.354 | 0.350 |
| band_edge| 0.114 | 0.111 | 0.110 | 0.111 |
| band_mid | 0.461 | 0.452 | 0.453 | 0.454 |
| band_low | 0.719 | 0.716 | 0.712 | 0.711 |
| corner_br| 0.748 | 0.754 | 0.758 | 0.756 |

ajuste global: **0.004** (destacada) / **0.007** (standar) → el overlay dibuja los valores
declarados, punto por punto. `blur_ratio` 0.638 / 0.804 → el `backdrop-filter: blur` esta
activo y enfria la textura de la foto. Ambas cards dan **pass: true**.

Imagenes de referencia (izquierda = ref sin overlay, derecha = shot con overlay):

- `overlay_destacada_ref_vs_shot.png`
- `overlay_standar_ref_vs_shot.png`

### Controles negativos (prueban que el probe no es decorativo)

| caso                          | resultado |
|-------------------------------|-----------|
| `shot == ref` (overlay ausente) | fail (exit 1): bordes, faja, monotono, blur |
| overlay sintético 0.6x (mas debil) | fail (exit 1): mismos chequeos |
| overlay sintético exacto sin desenfoque | fail (exit 1): solo `blur` (ratio 1.00) |

## 5. Limitaciones conocidas

- Las capturas usan la imagen remota de la nota del dia; si la nota cambia, hay que
  recapturar ref/shot juntos (nunca mezclar pares de dias distintos).
- El rect de la card chica es 276px en viewport de 1920px; el diseno responsive real
  (mobile) todavia no esta medido.
- El gate de blur es debil cuando la foto de fondo tiene poco detalle en la faja oscura
  (`flat_photo: true` => chequeo vacuo); por eso se bajo `FLAT_TEXTURE_LUMA_GRAD` a 4.0.
