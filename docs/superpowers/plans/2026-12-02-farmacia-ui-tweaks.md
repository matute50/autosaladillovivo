# Farmacia de turno — ajustes de UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (Native execution; en este harness no hay CLI de subagentes disponible). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dejar la cruz verde del header 50% más grande con tonos de verde animados, limpiar el overlay de la farmacia de turno (fondo más opaco, blur en la caja del nombre, dirección y teléfono más grandes, sin `Fuente:` ni `Actualizar`) y anclar la caché del hook al corte diario de las 08:00.

**Architecture:** La regla de caché pasa a funciones puras en un módulo nuevo (`src/lib/farmaciaCache.ts`) que no toca `window` ni Supabase, así que se prueba con el runner nativo de Node (`node --test`) sin instalar dependencias. `useFarmaciaTurno.ts` queda como adaptador flaco: lee `localStorage`, pregunta `cacheAction()` y escribe `makeEntry()`. Los cambios del header y del overlay son de clases y tamaños; la animación es CSS puro sobre `currentColor` del SVG de lucide.

**Tech Stack:** Next.js 15 + React 19 + Tailwind 3 + lucide-react + `@supabase/supabase-js`. Verificación JS con `node --test` (Node v22 del host) sobre una salida de `npx tsc`. Sin dependencias nuevas.

**Spec:** `docs/superpowers/specs/2026-12-02-farmacia-ui-tweaks-design.md`

## Global Constraints

- El turno de farmacias cambia **todos los días a las 08:00**: la caché se ancla a ese corte, no a un TTL fijo de 10 minutos.
- Cero dependencias nuevas: ni `jest`, ni `vitest`, ni `playwright`, ni ningún paquete extra. Solo Node v22 + `typescript` ya instalados.
- `FarmaciaTurno` (`src/lib/types.ts:99-107`) no cambia: `fecha`, `nombre`, `direccion`, `telefono`, `fuente`, `fuentes`, `discrepancia`, `stale`, `actualizado_at`.
- Pipeline Python (`agents/farmacia_turno_agent.py`), tabla `farmacia_turno` y cron: **intocables**.
- Copy visible en español rioplatense, sin anglicismos. Los textos de estado existentes ("Sin dato verificado para hoy", "Último dato verificado: ...", "Fuentes en desacuerdo: mostramos la fuente primaria") se conservan palabra por palabra.
- Toda clase nueva debe funcionar en tema claro y oscuro, igual que el resto del overlay.
- Lint: `npm run lint` está roto para TS en este repo (38 errores preexistentes en otros archivos). La puerta de lint es **por archivo tocado**: `npx eslint --ext .ts,.tsx <archivos>` y debe cerrar con 0 problemas en esos archivos.
- Puerta de build: `npm run build` (Next type-check incluido) sin errores nuevos.

## Review Focus

- **Fila cacheada de otro día con el botón `Actualizar` borrado:** el lector no puede quedar con el turno de ayer toda la mañana. Se re-consulta a los 30 minutos (cadencia del cron). Test: Task 1, `cacheAction` + `ttlFor`.
- **Reloj del dispositivo cruzado o consulta a caballo del corte de las 08:00:** TTL nunca 0 ni negativo, y nunca más de 24 h. Test: Task 1, `ttlFor` con `now` a las 07:59:57.
- **`localStorage` sucio (clave `v1` con forma vieja, JSON corrupto, campo ausente):** el hook no lanza y consulta de cero. Test: Task 1, `parseEntry`.
- **Animación de verde con `prefers-reduced-motion` o en tema claro:** la cruz tiene que seguir siendo verde y visible, sin parpadeo strobo ni contraste perdido. Verificación visual: Task 3.
- **Dirección/teléfono agrandados con teléfono ausente en pantallas chicas (375 px):** el bloque central no corta el nombre ni desborda el overlay. Verificación visual: Task 5.

---

### Task 1: Regla de caché anclada al corte de las 08:00 (funciones puras)

**Files:**
- Create: `src/lib/farmaciaCache.ts`
- Create: `tests/frontend/farmacia_cache.test.cjs`
- Modify: `.gitignore` (agregar `/scratch/tsc-out/`)
- Compilado efímero (no comitear): `scratch/tsc-out/farmaciaCache.js`

**Interfaces:**
- Consumes: nada (el módulo es autocontenido: ni `window`, ni Supabase, ni imports de `@/`).
- Produces:
  ```ts
  export const CACHE_KEY = 'saladil…h_v2';
  export const SHIFT_HOUR = 8;
  export const CACHE_FLOOR_MS = 60_000;
  export const RETRY_TTL_MS = 30 * 60_000;
  export const CACHE_MAX_TTL_MS = 24 * 60 * 60_000;

  export interface FarmaciaCacheEntry {
    data: Record<string, unknown> | null;
    savedAt: number;      // epoch ms
    expiresAt: number;    // epoch ms
    dateKey: string;      // 'YYYY-MM-DD' de la fila cacheada; '' si data === null
  }

  export function localDateKey(d: Date): string;
  export function rowDateKey(row: { fecha?: string } | null): string;
  export function msUntilNextShiftBoundary(now: Date): number;
  export function ttlFor(cachedDateKey: string, now: Date): number;
  export function makeEntry(row: { fecha?: string } | null, now: Date): FarmaciaCacheEntry;
  export function parseEntry(raw: string | null): FarmaciaCacheEntry | null;
  export function cacheAction(entry: FarmaciaCacheEntry | null, now: Date): 'use' | 'fetch';
  ```

- [ ] **Step 1: Escribir la prueba fallida** en `tests/frontend/farmacia_cache.test.cjs`, con `require('node:test')`, `require('node:assert/strict')` y las funciones desde `../../scratch/tsc-out/farmaciaCache.js`. Casos (horas locales construidas con `new Date(2026, 11, 2, H, M)`):
  - `ttlFor` de fila **del día** a las 07:30 -> `30 * 60_000`.
  - `ttlFor` de fila **del día** a las 21:00 -> `11 * 60 * 60_000`.
  - `ttlFor` de fila de **otro día** a las 09:00 -> `30 * 60_000` (recorte a cadencia de cron, no 23 h).
  - `ttlFor` con `dateKey` `''` (sin dato) a las 09:00 -> `30 * 60_000`.
  - `ttlFor` de fila del día a las 07:59:57 -> `>= CACHE_FLOOR_MS` y `<= CACHE_MAX_TTL_MS`.
  - `cacheAction` con entrada del día vigente -> `'use'`.
  - `cacheAction` con entrada de otro día guardada hace 5 minutos -> `'fetch'`.
  - `cacheAction` con entrada de otro día guardada hace 20 segundos -> `'use'` (piso anti-llamadas).
  - `cacheAction(null, now)` -> `'fetch'`.
  - `parseEntry(null)`, `parseEntry('{')`, `parseEntry('{"data":null}')` (sin `savedAt`) -> `null`.
  - Round-trip: `parseEntry(JSON.stringify(makeEntry({ fecha: '2026-12-02', nombre: 'X' }, now)))` conserva `dateKey` y `expiresAt === savedAt + ttlFor(...)`.

- [ ] **Step 2: Correr la prueba y confirmar que falla** (el módulo todavía no existe).

```bash
cd /home/matias/saladillo-vivo-pro
node --test tests/frontend/farmacia_cache.test.cjs
```
Expected: fallo `Cannot find module '../../scratch/tsc-out/farmaciaCache.js'`.

- [ ] **Step 3: Escribir `src/lib/farmaciaCache.ts`** con las firmas de arriba. Decisiones ya tomadas: `localDateKey` arma `YYYY-MM-DD` con `getFullYear`/`getMonth()+1`/`getDate()` y `String(...).padStart(2,'0')` (no `toISOString`, que usa UTC); `msUntilNextShiftBoundary` toma el día 08:00 local y suma 24 h si `now` ya pasó; `ttlFor` elige boundary puro si `cachedDateKey === localDateKey(now)` y `Math.min(boundary, RETRY_TTL_MS)` si no, acotado con `Math.min(Math.max(raw, CACHE_FLOOR_MS), CACHE_MAX_TTL_MS)`; `cacheAction` aplica en orden: `entry === null` -> `fetch`; `now < entry.savedAt` -> `fetch`; `entry.dateKey === localDateKey(now) && now < entry.expiresAt` -> `use`; `now - entry.savedAt < CACHE_FLOOR_MS` -> `use`; si no -> `fetch`. `parseEntry` valida que `savedAt`, `expiresAt` sean `Number.isFinite` y `dateKey` sea `string`, con `try/catch` sobre `JSON.parse`.

- [ ] **Step 4: Compilar y pasar la prueba.**

```bash
cd /home/matias/saladillo-vivo-pro
npx tsc src/lib/farmaciaCache.ts --outDir scratch/tsc-out --module commonjs --target es2020 --strict
node --test tests/frontend/farmacia_cache.test.cjs
```
Expected: `# pass 11`, `# fail 0`. (Si falla `npx tsc`, revisar que el módulo no tenga imports: es autocontenido a propósito.)

- [ ] **Step 5: Agregar `/scratch/tsc-out/` al `.gitignore`** y verificar que el compilado no entra al repo.

```bash
cd /home/matias/saladillo-vivo-pro && git status --short
```
Expected: `scratch/tsc-out/` no aparece; sí `src/lib/farmaciaCache.ts` y `tests/frontend/farmacia_cache.test.cjs`.

- [ ] **Step 6: Commit**

```bash
git add src/lib/farmaciaCache.ts tests/frontend/farmacia_cache.test.cjs .gitignore
git commit -m "feat(farmacia): regla de cache anclada al corte de las 08:00"
```

---

### Task 2: `useFarmaciaTurno` como adaptador flaco de la nueva regla

**Files:**
- Modify: `src/hooks/useFarmaciaTurno.ts` (reemplazo completo del cuerpo de `refrescar`)
- Test: `tests/frontend/farmacia_cache.test.cjs` (ya cubre la lógica; este task no agrega casos)

**Interfaces:**
- Consumes: `cacheAction`, `makeEntry`, `parseEntry`, `CACHE_KEY` de Task 1.
- Produces: misma firma pública que hoy -> `{ farmacia: FarmaciaTurno | null, loading: boolean, refrescar: () => void }`. `FarmaciaOverlay.tsx` y `FarmaciaWidget.tsx` no cambian su llamada.

- [ ] **Step 1: Reescribir el hook.** Borrar `FARMACIA_CACHE_KEY` (`..._v1`), `CACHE_DURATION` y la lectura de cache inline. Queda: leer `window.localStorage.getItem(CACHE_KEY)` -> `parseEntry` -> `cacheAction(entry, new Date())`; `'use'` -> `setFarmacia(entry.data)` y `setLoading(false)` sin query; `'fetch'` -> la misma consulta Supabase de hoy (`select('fecha,nombre,direccion,telefono,fuente,fuentes,discrepancia,stale,actualizado_at')`, `order('fecha', desc)`, `limit(1)`), y al exito `localStorage.setItem(CACHE_KEY, JSON.stringify(makeEntry(fila, new Date())))`. En error de Supabase: mantener la fila cacheada si existe (no `setFarmacia(null)`), `setLoading(false)`. `typeof window === 'undefined'` -> ignorar la cache, solo fetch. El guard de re-entrada: un `ref.inFlight` para que `refrescar(true)` y el `useEffect` no disparen dos queries a la vez.

- [ ] **Step 2: Puerta de lint y build.**

```bash
cd /home/matias/saladillo-vivo-pro
npx eslint --ext .ts,.tsx src/hooks/useFarmaciaTurno.ts src/lib/farmaciaCache.ts
npx tsc --noEmit -p tsconfig.json
```
Expected: eslint 0 problemas en esos dos archivos; `tsc` sin errores nuevos comparado con la base (`npx tsc --noEmit -p tsconfig.json` antes del cambio).

- [ ] **Step 3: Confirmar que no quedó nada de la regla vieja.**

```bash
grep -n "v1\|CACHE_DURATION" src/hooks/useFarmaciaTurno.ts
```
Expected: sin coincidencias.

- [ ] **Step 4: Commit**

```bash
git add src/hooks/useFarmaciaTurno.ts
git commit -m "feat(farmacia): hook lee la cache anclada al corte horario"
```

---

### Task 3: Cruz del header — 50% más grande, verde animado, sin punto verde

**Files:**
- Modify: `src/app/globals.css` (keyframes + clase, junto a `pulse-color-nav-light`, línea ~458)
- Modify: `src/components/ui/FarmaciaWidget.tsx`

**Interfaces:**
- Consumes: nada de tasks previos.
- Produces: clase CSS `farmacia-cross-anim` (usada solo por `FarmaciaWidget.tsx`).

- [ ] **Step 1: Agregar en `src/app/globals.css`, después del bloque `pulse-color-nav-light`**, los keyframes y la clase (fuera de `@layer`, como los keyframes vecinos). Tonos fijos: `0%/100% #10b981` (emerald-500), `33% #6ee7b7` (emerald-300), `66% #4ade80` (green-400); duración `4s`, `ease-in-out`, `infinite`. Más un bloque `@media (prefers-reduced-motion: reduce)` que pone `animation: none` en la clase.

- [ ] **Step 2: Editar `FarmaciaWidget.tsx`:** `<Cross size={22} className="text-emerald-500" />` -> `<Cross size={33} className="text-emerald-500 farmacia-cross-anim" />`. Borrar el `<span>` del puntito verde y, con él, la variable `tieneDatoDeHoy`, el helper `esHoyLocal` y el desestructurado `farmacia` del hook (dejan de usarse). `useFarmaciaTurno()` puede salir del import si queda sin uso. Botón y `className` del `<Button>` sin cambios (`size="icon"` es `h-10 w-10`, un ícono de 33 px entra con margen).

- [ ] **Step 3: Puerta de lint y build.**

```bash
cd /home/matias/saladillo-vivo-pro
npx eslint --ext .ts,.tsx src/components/ui/FarmaciaWidget.tsx
npm run build
```
Expected: eslint 0 problemas; build `Compiled successfully`.

- [ ] **Step 4: Verificar el CSS en la salida compilada** (que Tailwind/Next no se comieran la clase).

```bash
grep -o "farmacia-cross-anim" .next/static/css/*.css | head -3
grep -o "farmacia-cross-green" .next/static/css/*.css | head -3
```
Expected: ambas cadenas presentes.

- [ ] **Step 5: Commit**

```bash
git add src/app/globals.css src/components/ui/FarmaciaWidget.tsx
git commit -m "feat(header): cruz de farmacia 50% mas grande con tonos de verde animados"
```

---

### Task 4: Overlay — fondo más opaco, blur en la caja del nombre, tipografía más grande, pie limpio

**Files:**
- Modify: `src/components/tv/FarmaciaOverlay.tsx`

**Interfaces:**
- Consumes: nada de tasks previos (el hook ya devuelve lo mismo).
- Produces: nada consumido por otros tasks.

- [ ] **Step 1: Fondo del overlay** (`src/components/tv/FarmaciaOverlay.tsx:67`): `bg-black/50` -> `bg-black/60` y `bg-white/50` -> `bg-white/60`. `backdrop-blur-sm` del contenedor queda como está.

- [ ] **Step 2: Caja del nombre** (el `<motion.div>` de `FarmaciaOverlay.tsx:110-124`): agregar `backdrop-blur-md` a su `cn(...)`. Nota: se apila sobre el blur del contenedor; el efecto se confirma a ojo en Task 5.

- [ ] **Step 3: Tipografía.** Dirección (`:129`): `text-base md:text-lg` -> `text-lg md:text-2xl`. Teléfono (`:139`): `text-xl md:text-2xl` -> `text-2xl md:text-3xl`. `MapPin size={20}` -> `size={24}`, `Phone size={22}` -> `size={26}` para que los íconos no queden chicos al lado del texto nuevo.

- [ ] **Step 4: Pie ("sello de frescura", `:172-188`).** Eliminar el `<span>Fuente: {farmacia.fuente}</span>` y todo el `<button onClick={refrescar}>Actualizar</button>`. Dejar solo `Actualizado {horaActualizacion(...)}`, conservando el contenedor `flex ... justify-between` para no mover el borde inferior. `refrescar` deja de destructurarse del hook si queda sin uso (sino el linter lo marca). `farmacia?.fuente` pasa a no usarse en ningún lado del overlay.

- [ ] **Step 5: Puerta de lint y build.**

```bash
cd /home/matias/saladillo-vivo-pro
npx eslint --ext .ts,.tsx src/components/tv/FarmaciaOverlay.tsx
npm run build
```
Expected: eslint 0 problemas; build `Compiled successfully`.

- [ ] **Step 6: Commit**

```bash
git add src/components/tv/FarmaciaOverlay.tsx
git commit -m "feat(farmacia): overlay mas opaco, blur en la caja del nombre, tipografia mas grande"
```

---

### Task 5: Verificación visual real (claro/oscuro, con dato y sin dato) y limpieza

**Files:**
- Sin cambios de código salvo correcciones que surjan de la verificación.

**Interfaces:**
- Consumes: lo producido por Tasks 1-4.
- Produces: evidencia visual + limpieza de artefactos.

- [ ] **Step 1: Levantar el dev server** (fondo, en un puerto libre) y esperar el readiness.

```bash
cd /home/matias/saladillo-vivo-pro && npm run dev -- -p 3111
```
Expected: `Ready` en `http://localhost:3111`.

- [ ] **Step 2: Recorrer con el browser**: abrir la home, hacer clic en la cruz del header, capturar el overlay en tema oscuro y en tema claro (toggle de tema en el header). Chequear en cada captura: cruz de 33 px con el degradado de verdes (dos frames separados para ver el cambio de tono), ausencia del puntito verde, fondo del overlay notablemente más opaco que el estado anterior, caja del nombre con blur, dirección/teléfono más grandes, y pie sin `Fuente:` ni `Actualizar`.

- [ ] **Step 3: Verificar la caché en vivo.** Con las DevTools (vía CDP): leer `localStorage['saladillovivo_farmacia_turno_cache_v2']`, confirmar `expiresAt - savedAt` ≈ milisegundos hasta las 08:00 de mañana si la fila es de hoy, y que no queda ninguna clave `..._v1`. Recargar la página: no debe salir un segundo llamado a `/rest/v1/farmacia_turno`.

- [ ] **Step 4: Caso "pipeline caído".** Editar la fila cacheada a una `fecha` de otro día y recargar: el overlay debe mostrar "Sin dato verificado para hoy" + el bloque "Último dato verificado: ...", con `expiresAt - savedAt` recortado a 30 minutos.

- [ ] **Step 5: Detener el dev server y limpiar artefactos.**

```bash
cd /home/matias/saladillo-vivo-pro && rm -rf scratch/tsc-out && git status --short
```
Expected: working tree limpio salvo lo ya comiteado en Tasks 1-4.

- [ ] **Step 6: Commit de correcciones** (solo si la verificación obligó a ajustar tonos, tamaños o blur).

```bash
git add -A src && git commit -m "fix(farmacia): ajustes finos de la verificacion visual"
```
