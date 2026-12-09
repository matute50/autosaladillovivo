# Necrológicas "Velador" Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native) o superpowers:subagent-driven-development para implementar task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tarjeta velador en la columna de anuncios: GIF de vela + rotación (4 s, fade to black) de los fallecidos de los últimos 2 días de InfoSaladillo con nombre, edad y fecha.

**Architecture:** Agente Python hermano de `farmacia_turno_agent.py` scrapea la WP-JSON API de InfoSaladillo (categoría 10) y hace upsert a la tabla nueva `necrologicas` en Supabase (SELECT público por RLS); el front (anon key) la lee en un componente client con framer-motion. Paso NO-fatal en `~/.hermes/scripts/saladillo_pipeline.sh`.

**Tech Stack:** Python 3 (.venv del repo, `requests`), Postgres/Supabase, Next.js 15 + React 19 + TypeScript, framer-motion (ya en deps), tests: pytest + `node --test` sobre TS compilado a `scratch/tsc-out`.

**Spec:** `docs/superpowers/specs/2026-12-09-necrologicas-velador-design.md`

## Global Constraints

- Gate obligatorio antes de cada commit declarable: `scripts/run_tests.sh` (python+frontend) verde; antes del deploy `scripts/run_tests.sh --build`.
- El paso necrológicas NO puede alterar el exit code 0/2/1 del pipeline de noticias.
- No dependencias nuevas (ni Python ni npm).
- Nunca imprimir valores de `.env` en logs ni en la salida de tests.
- Nombres de functions y columnas exactos como en este plan (viajan entre tasks).
- GIF: `public/assets/necrologicas/vela.gif` (origen: `/home/matias/incoming/Candle_flame_flickers_on_lily_d58330fa.gif`, ya validado: 480×270, fondo negro puro).
- Ventana visible: 2 días. Frecuencia de scrapeo: la del pipeline (`*/30 6-23`).

## Review Focus

- Variante de redacción de la edad: "a la edad de 78 años", "a los 78 años", "de 77 años" → el parser debe aceptar las tres (Task 2).
- Titles con typos reales del medio ("Mecrológica Marcó", "Ncerológica Ricazzi") → fallback por `ecrol[óo]gica` (Task 2).
- Formato de sepelio con dos puntos: "Sepelio: día 08/12/2026" y "Sepelio el día 09/12/2026" → ambos parsean (Task 2).
- Lista vacía: rotación sin división por cero y componente renderiza `null` (Tasks 5 y 6).
- Backfill: filas viejas en la tabla no deben verse fuera de la ventana de 2 días ni pasar los 7 días de retención (Tasks 3 y 5).

---

### Task 1: Tabla `necrologicas` en Supabase

**Files:**
- Create: `scripts/sql/2026-12-09-necrologicas.sql` (DDL exacto de la spec §6, ASCII, idempotente, bloques `-- PASO N`)
- Create (efímero, no comitear): HTML clipboard-friendly según skill `supabase-sql-schema` en `cache/scratch/necrologicas-sql.html`

**Interfaces:**
- Produces: tabla `public.necrologicas` con columnas `wp_id BIGINT UNIQUE, slug TEXT, title TEXT, nombre TEXT, edad INT, fecha_fallecimiento DATE, fecha_sepelio DATE, url TEXT, publicado_at TIMESTAMPTZ, scraped_at TIMESTAMPTZ DEFAULT now()`; RLS `SELECT USING (true)`; índice `idx_necrologicas_fecha`.

- [ ] **Step 1: Escribir el .sql** (copiado verbatim de spec §6 + `-- PASO 1 tabla / PASO 2 índice / PASO 3 RLS+policy`). Verificar: sin FK, sin CHECK con subquery, sin Unicode de puntuación.
- [ ] **Step 2: Generar el HTML con botones Copiar por bloque y abrirlo** en el navegador del usuario (`xdg-open`). Si `xclip` funciona con DISPLAY, cargar además el bloque 1 en el clipboard.
- [ ] **Step 3: El usuario pega los 3 bloques en Dashboard → SQL Editor** (project `otwvfihzaznyjvjtkvvd`), uno por uno. Si algo falla, pedir el mensaje exacto y corregir ese bloque.
- [ ] **Step 4: Verificar vía REST con anon key** (prueba de RLS, no DDL): `GET {SUPABASE_URL}/rest/v1/necrologicas?select=wp_id&limit=1` → `200 []` (sin error 42P01/42501). No imprimir la key.
- [ ] **Step 5: Commit** `feat(necrologicas): esquema SQL de la tabla velador` (solo el .sql; el HTML queda en cache/scratch, gitignored).

### Task 2: Parser del parte CESPAZ (TDD Python)

**Files:**
- Create: `agents/necrologicas_agent.py` (solo funciones puras de parsing en esta task)
- Test: `tests/necrologicas/test_necrologicas_parsing.py`

**Interfaces:**
- Produces:
  - `parse_necrologica(texto_plano: str, titulo: str, fecha_publicacion_local: str) -> Optional[dict]` con claves exactas `nombre: str`, `edad: Optional[int]`, `fecha_sepelio: Optional[str] (YYYY-MM-DD)`, `fecha_fallecimiento: str (YYYY-MM-DD)`.
  - `strip_html(html: str) -> str`.
- Consumes: nada (funciones puras).

- [ ] **Step 1: Escribir los tests fallidos** con los tres partes reales capturados hoy (Méndez 78 con "a la edad de… Sepelio el día 09/12/2026"; Azpeitia 77 con "Sepelio: día 08/12/2026"; Aguirre 72) y los casos Review Focus: variante "a los 80 años", título "Mecrológica Marcó" → fallback nombre "Marcó" (con edad ausente → `nombre` del título, `edad=None`), post sin ninguna señal de persona → `None`, y post sin fecha de sepelio → `fecha_fallecimiento` = fecha de publicación con `fecha_sepelio=None` (regla de honestidad del spec §3).
  ```python
  def test_mendez_edad_nombre_y_sepelio():
      r = parse_necrologica(TEXTO_MENDEZ, "Necrológica Méndez", "2026-12-09T10:10:23")
      assert r["edad"] == 78
      assert r["nombre"] == "LUCIA MATILDE MÉNDEZ de GRECO"
      assert r["fecha_sepelio"] == "2026-12-09"
      assert r["fecha_fallecimiento"] == "2026-12-09"
  ```
- [ ] **Step 2: Correr** `env -u PYTHONPATH .venv/bin/python -m pytest tests/necrologicas/test_necrologicas_parsing.py -q` → FAIL (ImportError).
- [ ] **Step 3: Implementar** `strip_html` y `parse_necrologica` con las regex de spec §7 (`RE_EDAD`, `RE_NOMBRE` desde la edad, `RE_SEPELIO` con `[^0-9]{0,20}`, fallback `RE_TITULO = ecrol[óo]gica\s+(.+)$`). Sin red/Supabase todavía.
- [ ] **Step 4: Correr los tests** → PASS.
- [ ] **Step 5: Commit** `feat(necrologicas): parser del parte CESPAZ con fixtures reales`.

### Task 3: Fetch WP-JSON + upsert + purga propia (TDD Python)

**Files:**
- Modify: `agents/necrologicas_agent.py` (agregar fetch/upsert/purga/run + `__main__` al estilo farmacia)
- Test: `tests/necrologicas/test_necrologicas_payload.py`

**Interfaces:**
- Consumes: `parse_necrologica` (Task 2).
- Produces:
  - `ventana_after_utc(now_utc: datetime, horas: int = 48) -> str` (ISO `YYYY-MM-DDTHH:MM:SS`).
  - `build_row(post: dict) -> Optional[dict]` → payload con claves exactas de columnas de Task 1 (`wp_id, slug, title, nombre, edad, fecha_sepelio, fecha_fallecimiento, url, publicado_at`); `None` si `parse_necrologica` devuelve `None`.
  - `class NecrologicasAgent` con `fetch() -> list[dict]`, `upsert(rows) -> int`, `purgar_viejas(dias: int = 7) -> int`, `run(dry_run: bool = False) -> int` (0 OK, 1 fallo de red/parse, nunca lanza).
  - Credenciales: reutilizar el mismo `load_env_credentials()` que farmacia (importarlo de `agents.farmacia_turno_agent`).

- [ ] **Step 1: Tests fallidos** de `build_row` con un fake post WP (dict con `id, slug, title.rendered, link, date, content.rendered` usando TEXTO_MENDEZ) → payload con fecha `2026-12-09` y `wp_id` correcto; post sin persona → `None`. Test de `ventana_after_utc(now=datetime(2026,12,9,15,0,tzinfo=timezone.utc)) == "2026-12-07T15:00:00"`.
- [ ] **Step 2: Correr pytest** → FAIL.
- [ ] **Step 3: Implementar** fetch con `requests` (URL de spec §2 con `after`, User-Agent Mozilla como farmacia, timeout 15, `params`); upsert `POST {url}/rest/v1/necrologicas?on_conflict=wp_id` headers `Prefer: resolution=merge-duplicates, return=minimal` con service key; `purgar_viejas` `DELETE {url}/rest/v1/necrologicas?publicado_at=lt.{iso}`; `run` encadena fetch→build→upsert→purgar y loguea counts sin imprimir claves.
- [ ] **Step 4: pytest PASS** + **smoke real sin escribir**: `env -u PYTHONPATH .venv/bin/python agents/necrologicas_agent.py --dry-run` → imprime las 3 filas parseadas hoy (Méndez/Azpeitia/Aguirre). (Agregá flag `--dry-run` que llama `run(dry_run=True)` sin upsert/purga.)
- [ ] **Step 5: Commit** `feat(necrologicas): scraper WP-JSON con upsert y retención de 7 días`.

### Task 4: Integración al cron del pipeline

**Files:**
- Modify: `~/.hermes/scripts/saladillo_pipeline.sh` (fuera del repo — documentar en el commit message del repo que este archivo fue tocado)

**Interfaces:**
- Consumes: `agents/necrologicas_agent.py` ejecutable con el mismo `$PYTHON` del runner (solo stdlib + `requests`, ya validadas por `PIPELINE_DEPS`).

- [ ] **Step 1: Insertar el paso NO-fatal inmediatamente después del bloque farmacia**:
  ```bash
  # --- Necrológicas: paso independiente y NO fatal (tabla necrologicas / columna velador) ---
  "$PYTHON" agents/necrologicas_agent.py >> "$RUN_LOG" 2>&1
  NECRO_EXIT=$?
  if [ "$NECRO_EXIT" -ne 0 ]; then
      echo "[$(stamp)] WARN necrologicas: scraper exit=$NECRO_EXIT (no afecta el ciclo de noticias)"
  fi
  ```
  (El exit final del script NO se toca.)
- [ ] **Step 2: Ejecutar el runner completo a mano**: `bash ~/.hermes/scripts/saladillo_pipeline.sh; echo "exit=$?"` → exit 0/2 y en `~/.hermes/logs/pipeline.log` las líneas `necrologicas`.
- [ ] **Step 3: Verificar datos reales** vía REST anon: `GET /rest/v1/necrologicas?select=nombre,edad,fecha_fallecimiento&order=fecha_fallecimiento.desc` → ≥3 filas correctas.
- [ ] **Step 4: Commit en el repo** (el .sh no versiona; registrar la integración): `chore(necrologicas): scraper integrado al runner del pipeline como paso no-fatal` con el snippet en el message.

### Task 5: Lógica pura de rotación (TDD frontend)

**Files:**
- Create: `src/lib/necrologicasRotation.ts`
- Modify: `package.json` (`test:frontend`: agregar `src/lib/necrologicasRotation.ts` a la lista de archivos `tsc`)
- Test: `tests/frontend/necrologicas_rotation.test.cjs` (requiere `../../scratch/tsc-out/necrologicasRotation.js`)

**Interfaces:**
- Produces:
  ```ts
  export interface Necrologica { nombre: string; edad: number | null; fecha_fallecimiento: string; }
  export const VENTANA_DIAS = 2;
  export const ROTACION_MS = 4000;
  export function enVentana(fechaFallecimiento: string, hoy: Date, dias?: number): boolean;
  export function ordenarParaRotacion(rows: Necrologica[]): Necrologica[]; // fecha desc, nombre asc; no muta input
  export function siguienteIndice(actual: number, total: number): number;  // total<=0 -> 0
  export function formatearFechaArg(fecha: string): string;                // "2026-12-09" -> "9 de diciembre"
  ```
- Consumes: nada (puro, sin React ni supabase).

- [ ] **Step 1: Tests fallidos** cubriendo: ventana (fecha de anteayer a las 23:59 + `hoy` al día siguiente 00:01 → true; 3 días → false; string inválido → false), orden determinista con fechas iguales (nombre asc), `siguienteIndice(2, 3) === 0` y `siguienteIndice(0, 0) === 0` (Review Focus), `formatearFechaArg("2026-12-09") === "9 de diciembre"`.
- [ ] **Step 2: `npm run test:frontend`** → FAIL (archivo no compilado/no existe).
- [ ] **Step 3: Implementar** el módulo (fecha parseada como `YYYY-MM-DD` local medianoche para evitar off-by-one de UTC; `Intl.DateTimeFormat('es-AR', { day: 'numeric', month: 'long' })`).
- [ ] **Step 4: `npm run test:frontend`** → PASS (suite farmacia/intro siguen verdes).
- [ ] **Step 5: Commit** `feat(necrologicas): rotación y ventana de 2 días como lógica pura testeada`.

### Task 6: Hook + componente velador + montaje

**Files:**
- Create: `src/hooks/useNecrologicas.ts`
- Create: `src/components/layout/NecrologicasVelador.tsx`
- Create (asset): `public/assets/necrologicas/vela.gif` (copiar desde `/home/matias/incoming/Candle_flame_flickers_on_lily_d58330fa.gif`)
- Modify: `src/components/layout/DesktopLayout.tsx` (dentro del `aside` de anuncios, antes de `<AdsSection …/>`, insertar `<NecrologicasVelador />`)

**Interfaces:**
- Consumes: `enVentana`, `ordenarParaRotacion`, `siguienteIndice`, `formatearFechaArg`, `ROTACION_MS`, `Necrologica` (Task 5); `supabase` de `@/lib/supabaseClient`; `AnimatePresence`/`motion` de `framer-motion`.
- Produces: componente client sin props, renderiza `null` si la ventana queda vacía.

- [ ] **Step 1: Copiar el GIF** a `public/assets/necrologicas/vela.gif`.
- [ ] **Step 2: Escribir el hook** (patrón `useFarmaciaTurno` sin caché localStorage): select `nombre,edad,fecha_fallecimiento` con `.gte('publicado_at', now-3d).order('fecha_fallecimiento', {ascending:false})`, estado `rows`, intervalo de 15 min, limpiar timeout en unmount.
- [ ] **Step 3: Escribir el componente** `'use client'`: fondo negro, `<img src="/assets/necrologicas/vela.gif" alt="" />` arriba, título "Necrológicas", bloque `AnimatePresence mode="wait"` sobre la persona actual (`key` = `nombre+fecha`): nombre, `de {edad} años` si `edad !== null`, fecha `formatearFechaArg`. `opacity` 0.8s in/out; `useEffect` con `setInterval(ROTACION_MS)` sobre `ordenarParaRotacion(rows.filter(r => enVentana(r.fecha_fallecimiento, new Date())))`. `total === 0 → return null`.
- [ ] **Step 4: Montar** en `DesktopLayout` antes de `<AdsSection ads={activeAds} title={adsTitle} />`.
- [ ] **Step 5: Typecheck + gate**: `npm run test:frontend` PASS y `npm run build` PASS.
- [ ] **Step 6: Verificación visual real**: `npm run dev` (puerto libre), abrir con el browser tool `http://localhost:3000`, confirmar: tarjeta negra arriba de anuncios, GIF animado, rotación con fade a negro cada 4 s, datos correctos. Screenshot a `cache/scratch/velador-check.png`.
- [ ] **Step 7: Commit** `feat(necrologicas): tarjeta velador con vela animada y rotación fade-to-black`.

### Task 7: Gate completo, release y documentación

**Files:**
- Modify: `docs/MEJORAS-2026-12-08.md` (ítem necrológicas/6 → `✅ RESUELTO (2026-12-09)` con resumen y puntero a este spec)
- Obsidian: nota `Saladillo Vivo - Necrológicas Velador` con wikilinks según convención.

- [ ] **Step 1: `scripts/run_tests.sh --build`** → verde completo.
- [ ] **Step 2: Push** a `origin/main` (sin secrets: verificar `git status` limpio de `.env`).
- [ ] **Step 3: Deploy** `npx --yes vercel deploy --prod --yes`; verificar alias `www.saladillovivo.com.ar` con browser tool: tarjeta visible con datos reales del día.
- [ ] **Step 4: Cron verify**: esperar/simular un ciclo del runner (Task 4 Step 2 ya lo ejercitó) y confirmar `hermes cron list` con `saladillo-news-pipeline` OK post-deploy.
- [ ] **Step 5: Commit final** `docs(necrologicas): ítem necrológicas resuelto + nota Obsidian`.
