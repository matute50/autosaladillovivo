# Spike overlays — protocolo de captura y verificacion (Task 1)

`src/lib/newscardOverlay.ts` declara unos valores de vineta/faja. Este spike mide si
de verdad se dibujan asi en el build de produccion, comparando dos screenshots del mismo
`NewsCard`: **ref** (capas de overlay ocultas) vs **shot** (capas visibles).

## 1. Servidor de produccion

```bash
rm -rf .next && npm run build && npm run start   # http://localhost:3000
```

No hace falta ningun flag: la pagina ya renderiza las dos variantes a la vez (una
`destacada` de 567px y las `standar` de 276px en viewport de 1920px). `?d=1` / `?s=1`
son solo query strings para romper cache entre capturas.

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

## 4b. Iteración (mismo día, tarde): vineta 0.35 → 0.45 con rampa ease-in

Pedido: "un punto más de oscuridad llegando a los bordes y las esquinas, con cambio
de luminosidad suave". Se sube el alfa de borde a **0.45** y la rampa deja de ser
lineal: `A(t) = 0.45 · t²` materializado en stops `0% / 0.05 @33% / 0.20 @67% / 0.45 @100%`,
de modo que el centro de la foto casi no se toca y la oscuridad aprieta recién hacia
afuera. TDD: el test `la vineta llega a 0.45 en bordes y esquinas con rampa suave`
falló primero (`0.35 !== 0.45`) y después pasó.

Nuevo gate en el probe (`rampa`): perfil horizontal al 50% de la altura (14 muestras,
del centro al borde, la faja no llega ahí) → exige alfa monótono creciente, desvío
medida-vs-modelo `<= 0.12` y ningún salto real `> 1.8x` el salto del modelo.

| punto    | destacada medido | modelo | standar medido | modelo |
|----------|-----------------:|-------:|---------------:|-------:|
| center   | 0.008 | 0.001 | 0.014 | 0.001 |
| top      | 0.410 | 0.407 | 0.372 | 0.411 |
| left     | 0.422 | 0.405 | 0.405 | 0.406 |
| right    | 0.412 | 0.402 | 0.410 | 0.401 |
| corner_tl| 0.459 | 0.450 | 0.451 | 0.450 |
| band_edge| 0.051 | 0.048 | 0.051 | 0.048 |
| band_mid | 0.458 | 0.424 | 0.442 | 0.426 |
| band_low | 0.733 | 0.730 | 0.674 | 0.724 |
| corner_br| 0.784 | 0.792 | 0.784 | 0.794 |

ajuste global **0.010** (destacada) / **0.016** (standar); `blur_ratio` 0.489 / 0.611;
`rampa`: max_dev 0.012 / 0.014, jump_ratio 1.00 / 1.04, 0 inversiones → **pass: true** en
las dos cards. Perfil medido destacada (fx → alfa): 0.50→0.008, 0.71→0.095,
0.85→0.240, 0.96→0.398.

Controles de la iteración:

| caso | resultado |
|------|-----------|
| captura de la vineta vieja (0.35) contra el modelo nuevo | fail (ajuste 0.099, `band_edge`/`band_mid`) |
| overlay sintético con rampa cuadrática exacta | pass (ajuste 0.006, jump_ratio 1.04) |
| overlay sintético con rodilla (0 hasta r=0.85, 0.45 de golpe) | fail: `rampa` (max_dev 0.282, jump_ratio 5.67) + `band_mid`, `band_low`, `monotono` |

Ajuste del gate `monotono`: en la franja baja la foto llega a luma ~17, y ahí un nivel
de 8 bits vale ~0.02 de alfa; se sumó `MONOTONO_QUANT/luma_ref` al umbral de pendiente
(sin eso la card chica fallaba por 0.006, no por diseño).

## 5. Limitaciones conocidas

- Las capturas usan la imagen remota de la nota del dia; si la nota cambia, hay que
  recapturar ref/shot juntos (nunca mezclar pares de dias distintos).
- El rect de la card chica es 276px en viewport de 1920px; el diseno responsive real
  (mobile) todavia no esta medido.
- El gate de blur es debil cuando la foto de fondo tiene poco detalle en la faja oscura
  (`flat_photo: true` => chequeo vacuo); por eso se bajo `FLAT_TEXTURE_LUMA_GRAD` a 4.0.
