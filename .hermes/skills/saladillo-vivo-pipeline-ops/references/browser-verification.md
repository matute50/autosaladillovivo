# Verificación en navegador del playback de slides

Sirve para responder "¿el slide se ve realmente al dar play?" con evidencia, en vez de leer el JSX. Aplica al home, a `/categoria/[categoria]` y al modo TV.

## Setup

```bash
cd ~/saladillo-vivo-pro
npm run lint && npm run build      # gate del repo (el repo NO tiene typescript para tsc; el type-check es por LSP)
npm run start -- -p 3111           # en background; esperar 200 en /
```

Para probar el deploy real, usar `https://www.saladillovivo.com.ar` cambiando solo la base URL del script.

Driver: `playwright-core` apuntando al Chrome del sistema (no descarga browsers):

```bash
mkdir -p ~/.hermes/cache/scratch/pw && cd "$_" && npm init -y && npm i playwright-core
```

```js
const { chromium } = require('playwright-core');
const browser = await chromium.launch({
  executablePath: '/usr/bin/google-chrome',
  headless: true,
  args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
});
```

`--autoplay-policy=no-user-gesture-required` es obligatorio: sin él el `<audio>` centralizado queda en pausa y el diagnóstico "no suena" es falso.

## Secuencia

1. `page.goto(base)` + `waitForTimeout(5000)` (hidratación y fetch de artículos).
2. Clic en la tarjeta: `page.locator('article').first().click({ force: true })`. Para cubrir más casos, una pestaña por índice (`[0,1,2,4,6]`) y recargar entre índices.
3. Esperar ~9 s (intro `noticias.mp4` ~4.6 s + arranque del audio) y sondear el DOM.
4. Screenshot del rectángulo del slide + medición de píxeles.

## Probe DOM (prueba de que el slide está vivo)

```js
const s = await page.evaluate(() => {
  const slide = [...document.querySelectorAll('iframe')].find(f => f.getAttribute('sandbox'));
  if (!slide) return { slide: false };
  const r = slide.getBoundingClientRect();
  const d = slide.contentDocument;   // srcdoc + allow-same-origin ⇒ accesible desde el padre
  return {
    slide: true,
    srcdoc: (slide.getAttribute('srcdoc') || '').length,   // 0 = el HTML nunca cargó
    rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) },
    top: document.elementsFromPoint(r.left + r.width / 2, r.top + r.height / 2)[0].tagName, // ¿alguien lo tapa?
    imgsOk: d ? [...d.images].filter(i => i.complete && i.naturalWidth > 0).length : -1,
    activeWord: d ? d.querySelectorAll('.word-token.active-speaking').length : -1,
    audio: (() => { const a = document.querySelector('audio[data-slide-audio="true"]');
                    return a ? { paused: a.paused, ct: +a.currentTime.toFixed(1) } : 'SIN AUDIO'; })(),
  };
});
```

Criterios de "visible y andando": `srcdoc > 10000`, `imgsOk >= 1`, `activeWord >= 1` (el karaoke corre), `audio.paused === false`, y `top === 'IFRAME'` (nada lo tapa).

## Medición de píxeles (visible vs. caja negra)

```python
from PIL import Image, ImageStat
im = Image.open('slide.png').convert('RGB')
m = sum(ImageStat.Stat(im).mean) / 3
cols = im.getcolors(maxcolors=1000000)
print('mean', round(m, 1), 'ncolors', len(cols) if cols else '>1M', 'BLACK' if m < 5 else 'ok')
```

Un slide sano da `mean` 45-130 con decenas de miles de colores; `mean < 5` con <200 colores = caja negra.

## Pitfalls del harness

- **Un screenshot negro NO prueba que el slide esté negro.** `locator.screenshot()` hace scroll del reproductor sticky, y las capturas con `clip` sobre un ancestro en `transform: scale()` salen negras de forma intermitente en headless (el iframe compuesto no se re-rasteriza). Regla: screenshot y probe DOM en la MISMA corrida y el mismo instante; si el DOM dice "foto cargada + nada tapando" y el píxel dice negro, es artefacto del rasterizador, no un bug del producto. Forzar un `page.evaluate` de layout justo antes de la captura elimina el falso negativo.
- `page.screenshot({ clip })` exige `{ x, y, width, height }` — pasar `w`/`h` da `expected float, got undefined`.
- `iframe.srcDoc` (propiedad) puede devolver vacío mientras `getAttribute('srcdoc')` tiene el HTML: medir por el atributo, y confirmar con los props de React (`Object.keys(iframe).find(k => k.startsWith('__reactProps$'))`).
- `document.querySelector('.video-universe iframe')` puede devolver el iframe de YouTube de los slots A/B: filtrar por `iframe[sandbox]`, que es el del slide.
- El modo TV se fuerza con `?resumen=<id>`; su carrusel puede quedarse en "Cargando..." (`isLoadingNews || availableCategoryMappings.length === 0`) y entonces no hay tarjetas que clicar — síntoma distinto de un fallo del slide.
- Las páginas `/categoria/*` son SSG con `revalidate = 60`: el HTML servido puede ser una instantánea vieja; revalidar (esperar o tocar la ruta de nuevo) antes de concluir que los datos cambiaron.

## Sondeo de assets de la BD

Antes de concluir "el slide está roto", sondear la URL real (GET con `Range: bytes=0-80` y leer el body del error):

- `200/206` → objeto OK; el problema es del frontend.
- `400` + `{"code":"NoSuchKey"}` → objeto borrado del bucket, fila huérfana en `articles`.
- `404` → bucket o ruta mal armada.

Leer el `select` de PostgREST solo con columnas que existen: una sola inexistente tira toda la query con `HTTP 400 {"code":"42703"}`.
