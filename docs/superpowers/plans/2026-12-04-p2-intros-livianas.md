# P2 — Intros livianas + preroll diferido: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Baja los 6 intros de `public/videos_intro/` de 10.6 MB a < 3 MB y evita que un visitante nuevo descargue una intro antes de la primera interacción, sin tocar el branding de los ciclos siguientes.

**Architecture:** Dos cambios independientes: (1) los binarios se re-generan con una receta ffmpeg de tope de bitrate, y (2) `loadInitialPlaylist` deja de asignar `overlayIntroVideo` cuando todavía no hubo interacción del usuario. La regla vive en un helper puro (`src/lib/introGate.ts`) que el store usa en las dos salidas de `loadInitialPlaylist`; la URL versionada vive en `src/lib/introAssets.ts`, importado por store, `PreloadIntros` y `VideoSection`.

**Tech Stack:** ffmpeg/libx264, Next.js 15 App Router, Zustand, node:test + assert/strict (tests `.cjs` de escaneo de fuente, como los 4 existentes), Vercel (deploy automático al pushear `main`).

**Spec:** `docs/superpowers/specs/2026-12-04-p2-intros-design.md`

## Global Constraints

- Formato de los archivos: MP4, `-c:v libx264 -preset slow -crf 23 -maxrate 600k -bufsize 600k -pix_fmt yuv420p -c:a aac -b:a 96k -movflags +faststart`, filtro de video `-vf "hqdn3d=5:3:7:5,scale=1280:720"` (spec §8).
- Resolución fija **1280x720 para todos los dispositivos**, incluido modo TV (decisión del autor, 2026-12-04).
- Nombres de archivo sin cambios: `intro1.mp4`…`intro5.mp4`, `noticias.mp4`. La versión va en la query: `?v=p2a`.
- Cada archivo final debe pesar **menos de 600 KB** (umbral del test; la receta da 360-465 KB).
- No se toca `handleOnEnded`, `playSpecificVideo`, `playTemporaryVideo`, `playLiveStream` ni el watchdog de 20 s de `VideoSection`.
- El gate es **por carga de página**, no por sesión ni localStorage.
- `env` sigue untracked: antes de pushear, `git diff origin/main..main --name-only | grep -x env` no debe devolver nada.
- Gates obligatorios al final de cada tarea: `npm run test:frontend` (4 archivos de test hoy) y, en la última, `npm run build`.
- Lint por archivo tocado (el lint repo-wide tiene errores preexistentes): `npx eslint --ext .ts,.tsx <archivo>`.

## Preparación (antes de Task 1)

- [ ] **Gate de calidad visual (spec §6.8): antes de tocar `public/videos_intro/`, Matías vio las variantes servidas en `http://127.0.0.1:8099/` (originales vs 300k vs 600k, `scratch/serve.py` corriendo) y aprobó la receta de 600 kbps.** Sin esa aprobación, Task 1 no se implementa: el spec dice que primero se ve, después se reemplaza.

```bash
cd /home/matias/saladillo-vivo-pro
git tag backup-p2-2026-12-04 HEAD
git status --short   # debe mostrar solo env y data/news_local.db sin trackear
```

## Review Focus

1. **Recarga después de haber hecho click:** el gate es por carga; la nueva carga vuelve a arrancar sin intro. Esperado, no bug — pero el flag no puede persistirse en localStorage.
2. **Deep link `?v=<id>` sin interacción previa (P1):** el video pedido arranca igual, con `playbackState: 'USER_SELECTED'`, solo sin intro. La resolución por id no puede verse afectada.
3. **Live stream activo:** `loadInitialPlaylist` debe seguir salteando todo cuando `currentVideo?.id === 'live-stream'`; el gate no puede adelantar ni reemplazar ese early return.
4. **Clientes con caché vieja:** Vercel sirve `max-age=31536000, immutable`; si la query nueva no llega a las 5 intros del store y a `noticias.mp4`, el cambio es invisible. Y el archivo nuevo debe reproducir en TV → H.264 + yuv420p + moov antes de mdat.
5. **`isLocalIntro` y el logo sonoro:** `VideoSection.tsx:71-75` decide con `currentVideo.url.includes('videos_intro')`; una URL con `?v=p2a` debe seguir casando y el jingle de `noticias.mp4` debe seguir oyéndose (no mutearse).

---

### Task 1: Los 6 intros recodificados, con presupuesto verificable

**Files:**
- Create: `tests/frontend/intro_assets_budget.test.cjs`
- Create: `scripts/recode-intros.sh`
- Modify: `public/videos_intro/intro1.mp4`, `intro2.mp4`, `intro3.mp4`, `intro4.mp4`, `intro5.mp4`, `noticias.mp4`

**Interfaces:**
- Consumes: nada.
- Produces: `public/videos_intro/*.mp4` H.264/AAC 1280x720 < 600 KB c/u; `scripts/recode-intros.sh` (invocable otra vez si se cambia la receta).

- [ ] **Step 1: Escribir el test que falla** — `tests/frontend/intro_assets_budget.test.cjs`

```js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

// Spec: docs/superpowers/specs/2026-12-04-p2-intros-design.md
// intro5.mp4 pesaba 1765 KB y era el 75% del peso total de la home en produccion.
const DIR = path.join(__dirname, '../../public/videos_intro');
const FILES = ['intro1.mp4','intro2.mp4','intro3.mp4','intro4.mp4','intro5.mp4','noticias.mp4'];
const MAX_BYTES = 600 * 1024;

// Atomos de nivel superior: size(32) + type(4). faststart => moov antes que mdat.
function topLevelAtoms(buf) {
  const out = []; let off = 0;
  while (off + 8 <= buf.length) {
    const size = buf.readUInt32BE(off); const type = buf.toString('ascii', off + 4, off + 8);
    if (size < 8 || off + size > buf.length) break;
    out.push({ type, offset: off }); off += size;
  }
  return out;
}

test('cada intro pesa menos de 600 KB', () => {
  for (const f of FILES) {
    const bytes = fs.statSync(path.join(DIR, f)).size;
    assert.ok(bytes < MAX_BYTES, `${f} pesa ${(bytes / 1024).toFixed(0)} KB (limite 600 KB)`);
  }
});

test('cada intro tiene moov antes que mdat (faststart)', () => {
  for (const f of FILES) {
    const buf = fs.readFileSync(path.join(DIR, f));
    const atoms = topLevelAtoms(buf);
    const moov = atoms.findIndex(a => a.type === 'moov');
    const mdat = atoms.findIndex(a => a.type === 'mdat');
    assert.ok(moov >= 0 && mdat >= 0, `${f}: faltan atomos moov/mdat`);
    assert.ok(moov < mdat, `${f}: moov despues de mdat => el reproductor espera el archivo entero`);
  }
});

test('cada intro es H.264 yuv420p 1280x720 con pista AAC', () => {
  for (const f of FILES) {
    const file = path.join(DIR, f);
    const v = JSON.parse(execFileSync('ffprobe', ['-v','error','-select_streams','v:0',
      '-show_entries','stream=codec_name,pix_fmt,width,height','-of','json', file]).toString());
    const a = JSON.parse(execFileSync('ffprobe', ['-v','error','-select_streams','a:0',
      '-show_entries','stream=codec_name','-of','json', file]).toString());
    assert.equal(v.streams[0].codec_name, 'h264', `${f}: no es H.264`);
    assert.equal(v.streams[0].pix_fmt, 'yuv420p', `${f}: pix_fmt incompatible con TVs`);
    assert.equal(v.streams[0].width, 1280, `${f}: ancho != 1280`);
    assert.equal(v.streams[0].height, 720, `${f}: alto != 720`);
    assert.equal(a.streams[0].codec_name, 'aac', `${f}: sin pista AAC`);
  }
});
```

- [ ] **Step 2: Correr el test y confirmar que falla**

Run: `node --test tests/frontend/intro_assets_budget.test.cjs`
Expected: FAIL solo el test de presupuesto (`intro1.mp4` 1546 KiB, `noticias.mp4` 4539 KiB). Los otros dos tests pasan contra los originales: ya tenían faststart (moov antes que mdat) y ya eran H.264/yuv420p/1280x720 + AAC. El defecto real de los intros era peso/bitrate, no contenedor ni pix_fmt. (Corregido tras la review de Task 1: la predicción original de "FAIL en los tres" era falsa y hubiera hecho declarar un fallo en Task 6.)

- [ ] **Step 3: Escribir `scripts/recode-intros.sh`** (la receta es valor de la spec §8, no elección del builder)

```bash
#!/usr/bin/env bash
# Recodifica los intros de Saladillo Vivo al presupuesto P2 (spec 2026-12-04).
# Uso: bash scripts/recode-intros.sh [originales_out [nuevos_out]]
set -euo pipefail
SRC_DIR="${1:-public/videos_intro}"
OUT_DIR="${2:-scratch/intros-out}"
FILES=(intro1.mp4 intro2.mp4 intro3.mp4 intro4.mp4 intro5.mp4 noticias.mp4)
mkdir -p "$OUT_DIR"
for f in "${FILES[@]}"; do
  ffmpeg -hide_banner -loglevel error -y -i "$SRC_DIR/$f" \
    -vf "hqdn3d=5:3:7:5,scale=1280:720" \
    -c:v libx264 -preset slow -crf 23 -maxrate 600k -bufsize 600k \
    -pix_fmt yuv420p -c:a aac -b:a 96k \
    -movflags +faststart "$OUT_DIR/$f"
  printf "%-14s %s -> %s KB\n" "$f" "" "$(( $(stat -c %s "$OUT_DIR/$f") / 1024 ))"
done
```

- [ ] **Step 4: Generar los 6 archivos y reemplazarlos**

```bash
cp -a public/videos_intro scratch/videos_intro-originales   # copia de seguridad local
bash scripts/recode-intros.sh
cp scratch/intros-out/*.mp4 public/videos_intro/
```

Run: `du -sh public/videos_intro` → Expected: entre 2.0 MB y 3.0 MB (antes: 11 MB).

- [ ] **Step 5: Correr el test y confirmar que pasa**

Run: `node --test tests/frontend/intro_assets_budget.test.cjs`
Expected: `pass 3`, `fail 0`.

- [ ] **Step 6: Commit**

```bash
git add public/videos_intro scripts/recode-intros.sh tests/frontend/intro_assets_budget.test.cjs
git commit -m "perf(intros): 6 intros recodificados a 720p/600kbps maxrate + AAC 96k con faststart"
```

---

### Task 2: URL de intro versionada en un solo lugar

**Files:**
- Create: `src/lib/introAssets.ts`
- Create: `tests/frontend/intro_asset_versioning.test.cjs`
- Modify: `package.json:10` (script `test:frontend`)
- Modify: `src/store/usePlayerStore.ts:9-15,109-122`
- Modify: `src/components/PreloadIntros.tsx:5-8,38`
- Modify: `src/components/layout/VideoSection.tsx:24`

**Interfaces:**
- Consumes: nada.
- Produces: `INTRO_ASSET_VERSION: string` (`'p2a'`), `INTRO_ASSET_PATHS: readonly string[]` (los 5 `/videos_intro/introN.mp4` sin query), `NEWS_INTRO_PATH: string` (`'/videos_intro/noticias.mp4'`), `introUrl(path: string): string`.

- [ ] **Step 1: Escribir el test que falla** — `tests/frontend/intro_asset_versioning.test.cjs`

```js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Spec 2026-12-04 §10: Vercel sirve public/videos_intro con max-age=31536000, immutable.
// Sin query nueva en las 6 URLs, el reemplazo de binarios no le llega a nadie.
const read = (p) => fs.readFileSync(path.join(__dirname, '../../', p), 'utf8');

test('introAssets expone version, paths e introUrl', () => {
  const m = require('../../scratch/tsc-out/introAssets.js');
  assert.equal(typeof m.INTRO_ASSET_VERSION, 'string');
  assert.equal(m.INTRO_ASSET_PATHS.length, 5);
  assert.equal(m.INTRO_ASSET_PATHS[0], '/videos_intro/intro1.mp4');
  assert.equal(m.introUrl('/videos_intro/intro1.mp4'),
    `/videos_intro/intro1.mp4?v=${m.INTRO_ASSET_VERSION}`);
});

test('usePlayerStore construye las intros con introUrl', () => {
  const src = read('src/store/usePlayerStore.ts');
  assert.match(src, /from '\.\.\/lib\/introAssets'/, 'el store no importa introAssets');
  const body = src.slice(src.indexOf('getRandomIntro: ()'), src.indexOf('fetchRandomDbVideo:'));
  assert.match(body, /introUrl\(/, 'getRandomIntro usa rutas sin version: caché immutable');
});

test('PreloadIntros y VideoSection usan la misma version', () => {
  const preload = read('src/components/PreloadIntros.tsx');
  const vs = read('src/components/layout/VideoSection.tsx');
  assert.match(preload, /introUrl\(/, 'PreloadIntros precarga una URL sin version');
  assert.match(vs, /introUrl\(/, 'VideoSection no usa la version centralizada');
  assert.ok(!/\?v=20b/.test(vs), 'quedo un cache-buster hardcodeado ?v=20b');
});
```

- [ ] **Step 2: Correrlo y confirmar que falla**

Run: `npm run test:frontend`
Expected: FAIL (no existe `scratch/tsc-out/introAssets.js` ni `introUrl`).

- [ ] **Step 3: Crear `src/lib/introAssets.ts`** — sin imports (lo compila `tsc` suelto en el script de test)

```ts
export const INTRO_ASSET_VERSION = 'p2a';
export const INTRO_ASSET_PATHS: readonly string[] = [ /* los 5 '/videos_intro/introN.mp4' */ ];
export const NEWS_INTRO_PATH = '/videos_intro/noticias.mp4';
export function introUrl(path: string): string { /* path + '?v=' + INTRO_ASSET_VERSION */ }
```

- [ ] **Step 4: Conectar los tres consumidores**

`usePlayerStore.ts`: borrar el array local `INTRO_VIDEOS` y usar `INTRO_ASSET_PATHS` + `introUrl(path)` en `getRandomIntro` (`usePlayerStore.ts:109-122`); el `id` sigue siendo `intro-${url}-${Date.now()}`.
`PreloadIntros.tsx:38`: `src={introUrl(INTRO_ASSET_PATHS[0])}` y borrar su array local.
`VideoSection.tsx:24`: `const NEWS_INTRO_SRC = introUrl(NEWS_INTRO_PATH);`.

- [ ] **Step 5: Sumar `introAssets.ts` al script de test y correr**

> Pitfall: `tsc <archivos> --outDir scratch/tsc-out` infiere `rootDir` de la **raíz común** de los archivos listados. Hoy esa raíz es `src/lib`, y los tests existentes requieren `scratch/tsc-out/newscardOverlay.js` (plano). Si un módulo nuevo se pone en `src/store/`, la raíz pasa a `src/`, la salida queda en `scratch/tsc-out/lib/…` y `scratch/tsc-out/store/…`, y los 2 tests existentes rompen con `Cannot find module`. Por eso `introAssets.ts` e `introGate.ts` viven en `src/lib/`, igual que `farmaciaCache.ts` y `newscardOverlay.ts`.

`package.json:10` queda: `tsc src/lib/farmaciaCache.ts src/lib/newscardOverlay.ts src/lib/introAssets.ts --outDir scratch/tsc-out --module commonjs --target es2020 --strict && node --test tests/frontend/*.test.cjs`
Run: `npm run test:frontend` → Expected: `fail 0` (baseline real tras Task 1: 27 tests en 5 archivos; +4 de este task = 31). Medido en la review de Task 2: el baseline del plan decía 24/4 y era 27/5.

- [ ] **Step 6: Lint de los archivos tocados y commit**

```bash
npx eslint --ext .ts,.tsx src/lib/introAssets.ts src/store/usePlayerStore.ts src/components/PreloadIntros.tsx src/components/layout/VideoSection.tsx
git add src/lib/introAssets.ts src/store/usePlayerStore.ts src/components/PreloadIntros.tsx src/components/layout/VideoSection.tsx tests/frontend/intro_asset_versioning.test.cjs package.json
git commit -m "perf(intros): version de asset centralizada (cache immutable de Vercel)"
```

**Test del Review Focus #5** (dentro de este task): en el test de `VideoSection`, agregar `assert.match(vs, /url\.includes\('videos_intro'\)/, 'se perdu el matcher de intro local')` para fijar que `isLocalIntro` (`VideoSection.tsx:71-75`) sigue casando con la URL versionada.

---

### Task 3: Gate de intro en la carga inicial

**Files:**
- Create: `src/lib/introGate.ts`
- Create: `tests/frontend/intro_gate.test.cjs`
- Modify: `src/store/usePlayerStore.ts` (interfaz `PlayerState`, estado inicial, `loadInitialPlaylist:213-263`)
- Modify: `package.json:10` (agregar `src/lib/introGate.ts` al `tsc`)

**Interfaces:**
- Consumes: `getRandomIntro()` existente (`usePlayerStore.ts:109`).
- Produces: estado `hasUserInteracted: boolean` y acción `markUserInteracted: () => void` en `PlayerState`; `initialOverlay<T>(intro: T | null, hasUserInteracted: boolean): { overlayIntroVideo: T | null; isPreRollOverlayActive: boolean; isContentPlaying: boolean }` en `src/lib/introGate.ts`.

- [ ] **Step 1: Escribir el test que falla** — `tests/frontend/intro_gate.test.cjs`

```js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Spec 2026-12-04 §9: un visitante que todavia no interactuo no paga 1.7 MB de intro.
// El gate es por carga de pagina: no se persiste.
const gate = require('../../scratch/tsc-out/introGate.js');
const STORE = () => fs.readFileSync(path.join(__dirname, '../../src/store/usePlayerStore.ts'), 'utf8');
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
  const a = s.indexOf('playSpecificVideo:');
  const body = s.slice(a, s.indexOf('playTemporaryVideo:', a));
  assert.match(body, /isPreRollOverlayActive: true/, 'seleccion manual sin intro');
});

test('el estado hasUserInteracted no se persiste en localStorage', () => {
  assert.doesNotMatch(STORE(), /localStorage|persist\(/, 'el gate dejo de ser por carga de pagina');
});
```

- [ ] **Step 2: Correrlo y confirmar que falla**

Run: `npm run test:frontend`
Expected: FAIL (`Cannot find module '../../scratch/tsc-out/introGate.js'`).

- [ ] **Step 3: Crear `src/lib/introGate.ts`** — genérico, sin imports, para que `tsc` lo compile suelto

```ts
export interface InitialOverlayState<T> {
    overlayIntroVideo: T | null;
    isPreRollOverlayActive: boolean;
    isContentPlaying: boolean;
}

export function initialOverlay<T>(intro: T | null, hasUserInteracted: boolean): InitialOverlayState<T> {
    // Regla P2: sin interaccion previa, el contenido arranca sin branding (spec §9).
    if (!hasUserInteracted) return { overlayIntroVideo: null, isPreRollOverlayActive: false, isContentPlaying: true };
    return { overlayIntroVideo: intro, isPreRollOverlayActive: true, isContentPlaying: false };
}
```

- [ ] **Step 4: Cablear el store**

En la interfaz `PlayerState` (junto a `activeContentId`) agregar `hasUserInteracted: boolean;` y `markUserInteracted: () => void;`. En el estado inicial: `hasUserInteracted: false` y `markUserInteracted: () => set({ hasUserInteracted: true })`. En `loadInitialPlaylist`, reemplazar los dos bloques `set({ ... overlayIntroVideo: intro, isPreRollOverlayActive: true, isContentPlaying: false ... })` (deep link y Random Start) por `set({ currentVideo: <el de cada rama>, isPlaying: true, playbackState: '<el de cada rama>', ...initialOverlay(intro, get().hasUserInteracted) })`. El resto del cuerpo, incluido el `if (videoUrlToPlay)` y sus búsquedas, queda igual.

- [ ] **Step 5: Sumar `introGate.ts` al `tsc` del script y correr**

`package.json:10` agrega `src/lib/introGate.ts`.
Run: `npm run test:frontend` → Expected: `fail 0` (31 tras Task 2 + 7 de este task = 38).

- [ ] **Step 6: Lint y commit**

```bash
npx eslint --ext .ts src/lib/introGate.ts src/store/usePlayerStore.ts
git add src/lib/introGate.ts src/store/usePlayerStore.ts tests/frontend/intro_gate.test.cjs package.json
git commit -m "perf(player): la intro solo suena desde la primera interaccion de la pagina"
```

---

### Task 4: Listener de interacción en el layout cliente

**Files:**
- Modify: `src/app/ClientLayoutWrapper.tsx`
- Modify: `tests/frontend/intro_gate.test.cjs` (fix de review arrastrado de Task 3)
- Create: `tests/frontend/intro_interaction_listener.test.cjs`

**Interfaces:**
- Consumes: `markUserInteracted: () => void` de Task 3.
- Produces: nada (hoja del grafo).

- [ ] **Step 0 (fix de review de Task 3): cerrar el falso negativo del test 3 de `intro_gate.test.cjs`**

La review de Task 3 mutó las dos ramas de `loadInitialPlaylist` a `initialOverlay(intro, true)` (gate anulado) y la suite quedó verde 38/38: el test 3 cuenta ocurrencias de `initialOverlay(` pero no mira el segundo argumento. Agregar en ese mismo test, después del `assert.ok(uses >= 2)`:

```js
// El gate real: la intro solo se arma con el flag del store, no con un literal.
const gated = (body.match(/initialOverlay\(\s*intro,\s*get\(\)\.hasUserInteracted\s*\)/g) || []).length;
assert.ok(gated >= 2, 'ninguna rama de loadInitialPlaylist usa hasUserInteracted');
```

Comprobar que la aserción discrimina: con esa regex puesta, mutar TEMPORALMENTE el store a `initialOverlay(intro, true)` en las dos ramas, correr `npm run test:frontend`, confirmar FAIL, y descartar la mutación sin comitear (`git checkout -- src/store/usePlayerStore.ts`).

- [ ] **Step 1: Escribir el test que falla** — `tests/frontend/intro_interaction_listener.test.cjs`

```js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Spec 2026-12-04 §9: un unico listener { once: true } marca la interaccion.
const SRC = fs.readFileSync(path.join(__dirname, '../../src/app/ClientLayoutWrapper.tsx'), 'utf8');

test('ClientLayoutWrapper registra un listener de interaccion una sola vez', () => {
  assert.match(SRC, /addEventListener\(['"]pointerdown['"]/, 'no hay listener de interaccion');
  assert.match(SRC, /once:\s*true/, 'el listener no es { once: true }');
  assert.match(SRC, /markUserInteracted\(\)/, 'la interaccion no llega al store');
});

test('el listener se limpia al desmontar', () => {
  assert.match(SRC, /return\s*\(\)\s*=>/, 'el useEffect no devuelve cleanup');
  assert.match(SRC, /removeEventListener\(['"]pointerdown['"]/, 'no se remueve el listener');
});
```

- [ ] **Step 2: Correrlo y confirmar que falla**

Run: `node --test tests/frontend/intro_interaction_listener.test.cjs`
Expected: FAIL (no hay listener).

- [ ] **Step 3: Implementar en `ClientLayoutWrapper.tsx`**

Dentro del `useEffect` existente (o uno nuevo, antes del `return`), un único handler que llama a `usePlayerStore.getState().markUserInteracted()` registrado con `addEventListener('pointerdown', handler, { once: true })` y cleanup `removeEventListener('pointerdown', handler)`.

- [ ] **Step 4: Correr la suite completa**

Run: `npm run test:frontend` → Expected: `fail 0` (40 tests: 38 + los 2 bloques `test()` del archivo nuevo; Step 0 no suma tests, suma un assert). Corregido tras Task 4: el plan decía 39 porque contaba el archivo como un solo test.

- [ ] **Step 5: Lint y commit**

```bash
npx eslint --ext .tsx src/app/ClientLayoutWrapper.tsx
git add src/app/ClientLayoutWrapper.tsx tests/frontend/intro_gate.test.cjs tests/frontend/intro_interaction_listener.test.cjs
git commit -m "perf(player): listener once de interaccion en el layout cliente"
```

---

### Task 5: `preload` explícito en el overlay del preroll

**Files:**
- Modify: `src/components/layout/VideoSection.tsx` (el `<video>` del bloque `PERSISTENT INTRO OVERLAY`, ~línea 796)
- Create: `tests/frontend/intro_overlay_preload.test.cjs`

**Interfaces:**
- Consumes: nada.
- Produces: nada.

- [ ] **Step 1: Escribir el test que falla** — `tests/frontend/intro_overlay_preload.test.cjs`

```js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// El overlay esta montado con opacity-0 antes de que suene la intro: sin preload
// definido el navegador puede traer el archivo entero mientras se reproduce otro video.
const SRC = fs.readFileSync(path.join(__dirname, '../../src/components/layout/VideoSection.tsx'), 'utf8');
const start = SRC.indexOf('PERSISTENT INTRO OVERLAY');
const overlay = SRC.slice(start, SRC.indexOf('onError', start));

test('el video del preroll declara preload="metadata"', () => {
  assert.ok(start >= 0, 'no se encontro el bloque PERSISTENT INTRO OVERLAY');
  assert.ok(overlay.length > 100, 'no se encontro el <video> del bloque del preroll');
  assert.match(overlay, /preload="metadata"/, 'el <video> del preroll no declara preload');
  assert.doesNotMatch(overlay, /preload="auto"/, 'preload="auto" anula el ahorro del gate');
});
```

- [ ] **Step 2: Correrlo y confirmar que falla**

Run: `node --test tests/frontend/intro_overlay_preload.test.cjs`
Expected: FAIL (no hay atributo `preload`).

- [ ] **Step 3: Agregar `preload="metadata"` al `<video>` del overlay** (junto a `autoPlay playsInline muted`, `VideoSection.tsx:796-802`). No tocar `onLoadedData`, el watchdog ni `onEnded`.

- [ ] **Step 4: Correr la suite completa y lint**

Run: `npm run test:frontend` → Expected: `fail 0`.
Run: `npx eslint --ext .tsx src/components/layout/VideoSection.tsx` → Expected: **14 errores, todos preexistentes** (medido en 0e71d24: 14 problems, `no-empty` + `no-unused-vars` de `err` en `catch {}`; baseline de la rama, no introducidos por este task). El criterio es 0 errores NUEVOS, no 0 en el archivo. Corregido tras la revisión del plan: el texto original pedía 0.

- [ ] **Step 5: Commit**

```bash
git add src/components/layout/VideoSection.tsx tests/frontend/intro_overlay_preload.test.cjs
git commit -m "perf(intros): preload=metadata en el overlay del preroll"
```

---

### Task 6: Verificación end-to-end local, release y medición

**Files:**
- Create: `docs/perf/2026-12-04-carga-y-ejecucion.md` (registro de la medición P2)

**Interfaces:**
- Consumes: todo lo anterior.
- Produces: producción verificada + medición antes/después.

- [ ] **Step 1: Build limpio** (si hay un `next dev` corriendo, matarlo por PID de `ss -ltnp` antes: `.next` es compartido)

Run: `npm run build`
Expected: exit 0 + la tabla de prerender mostrando `/` como ruta estática prerenderizada (igual que en la medición P1 de `docs/perf/2026-12-03-carga-y-ejecucion.md`).

Nota de caché verificada en producción (medida con `curl -sSI` el 2026-12-04, antes de Task 6): `https://www.saladillovivo.com.ar/videos_intro/noticias.mp4` y `.../intro5.mp4` responden `cache-control: public, max-age=31536000, immutable` (Vercel lo aplica por defecto a `public/`, no hace falta un bloque `headers` en `vercel.json`), y `intro5.mp4` estaba servido con `age: 1124241` (~13 días en el edge cache). La premisa del §10 es real: sin la query nueva, el reemplazo de binarios no le llegaría a nadie con caché caliente.

- [ ] **Step 2: Servir el build (production mode) y medir la primera carga sin interacción**

Correr `npx next start -p 3011` como proceso en background (terminal background=true) y confirmar el puerto con `ss -ltnp`. Si hay un `next dev` vivo en 3000, matarlo por PID antes: `.next` es compartido.
Recipe de medición: `skill_view('saladillo-vivo/saladillo-vivo-repo-sync', 'references/verification-recipes.md')` (recursos vía `performance.getEntriesByType('resource')` en el browser tool).
Expected: **ninguna** entrada con `/videos_intro/` antes de interactuar; ningún `<video>` con `src` de intro montado.

- [ ] **Step 3: Disparar la interacción y confirmar que la intro vuelve**

Click en la página → Expected: aparece un request a `/videos_intro/introN.mp4?v=p2a`, el overlay pasa a `opacity-100`, y tras `onEnded` arranca el contenido (`isPreRollOverlayActive: false`).

Tres puntos que la review de Task 3 dejó abiertos sobre `VideoSection.tsx` (no tocó el diff, el gate los hace alcanzables por primera vez) y hay que mirar **en vivo** acá:
1. **Audio del contenido sin gesto** (`VideoSection.tsx:616/663` + `VideoPlayer.tsx:78`): con `isContentPlaying: true` desde el arranque deja de forzarse `muted` en el slot activo. La review verificó que `useVolumeStore.ts:16` arranca `isMuted: true` (persiste solo `volume`, no el mute) y que la Golden Rule de `VideoPlayer` mantiene el mute hasta `onPlay`, así que el riesgo de autoplay bloqueado es bajo — comprobarlo igual en el navegador (que el contenido suene tras el gesto y no quede mudo).
2. **`isInitialLoadRef` queda `true` toda la sesión** cuando el gate está cerrado: su única limpieza está en el `onEnded` del `<video>` de la intro (`VideoSection.tsx:816`), que ya no se monta. Consecuencia: `autoplay` (`:615/:662`) queda true siempre, incluso durante pre-rolls posteriores donde `isContentPlaying: false`. Observar si el contenido reproduce debajo del overlay; si se confirma, es fix aparte (limpiar el ref desde `finishIntro`).
3. **Audio Sync central corriendo desde t=0** (`VideoSection.tsx:278` ya no retorna por `isPreRollOverlayActive`): `audioRef.current.muted = false` + `play()` desde el arranque y el `slideCloseTimer` (`:716-731`) puede terminar en `resumeAfterSlide()` sin slide → `playRandomSequence()`, o sea un cambio de video espurio a ~duration+5s en la primera carga si el contenido trae `audioSourceUrl` (Noticias). Observar 30 s la primera carga sin interactuar.
4. Menor registrado: el `<video>` del overlay de intro está hard-muteado (`VideoSection.tsx:803`, `handleIntroMetadata` en `:515` sin usar), o sea el branding **sonoro** de la intro hoy no suena ni antes ni después de P2. Task 3 ahorra descarga y pantalla negra; el audio de la intro es un tema aparte que hay que decidir.

- [ ] **Step 4: Gate final de suite + push** (solo si el gate visual de Preparación quedó aprobado; si Matías pidió 300 kbps u otra variante, se vuelve a Task 1 editando `-maxrate`/`-bufsize` en `scripts/recode-intros.sh` y se repite Task 1 Step 5)

```bash
git diff origin/main..main --name-only | grep -x env   # Expected: vacio
npm run test:frontend && npm run build
git push origin main
```
Expected: push sale; Vercel despliega solo (production branch `main`).

- [ ] **Step 5: Confirmar el deploy y medir en producción**

```bash
sleep 60 && vercel ls            # Expected: fila Production ● Ready
vercel inspect <deployment-url>  # Expected: Aliases con https://www.saladillovivo.com.ar
curl -sS -D - -o /dev/null "https://www.saladillovivo.com.ar/videos_intro/intro5.mp4?v=p2a"   # Expected: content-length < 600000
curl -sS -D - -o /dev/null "https://www.saladillovivo.com.ar/videos_intro/intro5.mp4?v=20b"   # Expected: 200, content-length ~465000 (Vercel ignora la query; sirve el archivo nuevo)
```
Luego, en browser tool sobre `https://www.saladillovivo.com.ar`: sin interacción → 0 requests a `/videos_intro/`; con click → request presente. Base de comparación: `intro5.mp4` 1765 KB de 2365 KB totales (2026-12-04).

- [ ] **Step 6: Escribir la medición en `docs/perf/2026-12-04-carga-y-ejecucion.md`** (peso por archivo antes/después, KB de intros en la primera carga antes/después, SSIM registrado y su limitación con material granulado) y commit:

```bash
git add docs/perf/2026-12-04-carga-y-ejecucion.md
git commit -m "docs(perf): medicion P2 intros livianas + preroll diferido"
git push origin main
```

- [ ] **Step 7: Cierre** con el menú de 3 opciones de superpowers:finishing-a-development-branch.

---

## Reviewer Verdict (Phase 3, fable-advisor)

Auditoría en frío del plan contra `docs/superpowers/specs/2026-12-04-p2-intros-design.md` y contra el código real. Sin CLI de subagente disponible (`claude`, `codex`, `opencode`: NO; `slm_agent`: sin schema) → protocolo determinista interno con `references/reviewer-checklist.md`.

```
REVIEWER VERDICT: P2 intros livianas + preroll diferido (plan 2026-12-04)
--------------------------------
Verdict:   PASS (los hallazgos Critical/Important se corrigieron en este mismo pase)
Critical:  - Tareas 2 y 3 colocaban introAssets.ts / introGate.ts en src/store/. El script
             "tsc src/lib/... --outDir scratch/tsc-out" infiere rootDir de la raiz comun de
             los archivos listados: mezclar src/lib y src/store mueve la salida a
             scratch/tsc-out/lib|store/ y rompe los 2 tests existentes
             (tests/frontend/farmacia_cache.test.cjs:13, newscard_overlay.test.cjs:19).
             Corregido: ambos modulos en src/lib/ + pitfall escrito en Task 2 Step 5.
Important: - Task 1 reemplazaba los binarios antes del gate de calidad visual que exige la
             spec 6.8. Corregido: gate explicito en "Preparacion" y refuerzo antes del push
             (Task 6 Step 4).
           - Tests de Task 4/5 usaban new URL(..., import.meta.url) en archivos .cjs
             (import.meta no existe en CommonJS) y require('node:assert:strict') mal escrito.
             Corregido a path.join(__dirname, ...) y node:assert/strict.
           - Task 5 recortaba el bloque del overlay con SRC.indexOf('onError={(e) =>') desde
             el indice 0; un onError anterior al overlay dejaba el slice vacio. Corregido a
             indexOf('onError', start) + assert de existencia del bloque.
Minor:     - Task 6 Step 2 decia "npx next start -p 3011 &" en una shell de primer plano;
             reescrito como proceso en background + chequeo de puerto (pitfall .next compartido).
           - initialOverlay devuelve 3 campos (incluye isContentPlaying) mientras el pseudo-
             codigo de spec 9 mostraba 2. Ruling: se queda con 3 porque los dos bloques de
             loadInitialPlaylist seteian los tres juntos.
Justif:    - El plan cubre las 8 aristas de spec 6 (Review Focus 1-5 + tests de Task 3), deja
             intactos handleOnEnded / playSpecificVideo / playLiveStream / watchdog de 20s, y
             cada gate tiene comando real con salida esperada verificada en el repo (baseline
             medido hoy: npm run test:frontend = 24 pass / 0 fail en 4 archivos).
--------------------------------
```

