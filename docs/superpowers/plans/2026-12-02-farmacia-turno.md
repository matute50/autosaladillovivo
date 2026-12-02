# Farmacia de turno (pipeline + Supabase + overlay) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (Native execution; en este harness no hay CLI de subagentes disponible). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publicar daily la farmacia de turno de Saladillo en Supabase desde el pipeline y mostrarla en una capa semi transparente sobre el reproductor, activada por una cruz verde en el header.

**Architecture:** Un agente Python nuevo (`FarmaciaTurnoAgent`) scrapea las tres fuentes locales vía WordPress REST, valida la vigencia del mes, resuelve con prioridad InfoSaladillo > Ahora Saladillo y hace upsert de UNA fila por dia en la tabla `farmacia_turno`. El cron que ya corre cada 30 min lo invoca como paso aparte y no fatal. El front lee esa tabla con el anon key y la monta en un overlay clonado del patron del clima extendido (`useFarmaciaUIStore` + overlay dentro de `VideoSection`).

**Tech Stack:** Python 3 (stdlib + `requests` que ya esta en requirements.txt), PostgREST/Supabase, Next.js + React + zustand + framer-motion + lucide-react.

**Spec:** `docs/superpowers/specs/2026-12-02-farmacia-turno-overlay-design.md`

## Global Constraints

- Códigos de salida del runner de noticias NO cambian: 0=publicado, 2=sin notas nuevas (reportado como OK), 1=fallo crítico. El paso farmacia jamas altera ese exit code.
- "Hoy" se calcula en hora de Saladillo: offset fijo UTC-3 (Argentina sin DST desde 2009). No usar `date.today()` del server si corre en UTC.
- El scraper NUNCA muestra datos de un mes que la fuente no declara vigente: si la fuente no declara el mes corriente, se marca `stale` y se descarta para "hoy" (ABC Saladillo esta congelado en Marzo 2026).
- DDL: PostgREST no ejecuta DDL. Se entrega SQL ASCII-only, idempotente, un solo bloque lógico por ejecución, para aplicar en el SQL Editor de Supabase.
- Front: sin dependencias nuevas. Solo `@supabase/supabase-js`, `zustand`, `framer-motion`, `lucide-react` (ya instalados).
- Ancho de la caja Buscar: 40% menor que `max-w-[200px] sm:max-w-[300px]` -> `max-w-[120px] sm:max-w-[180px]`.
- Copy en español rioplatense, sin anglicismos en la UI visible.

## Review Focus

- Fuente desactualizada que parece vigente: ABC `/farmacias-de-turno/` tiene su guard hardcodeado en `2026` / mes `2` (Marzo 2026). Debe entrar solo como directorio de contactos, nunca como calendario de hoy. Test: Task 4 y Task 5.
- Desfase slug vs contenido en Ahora: el slug es `farmacias-de-turno-julio-2026` y el contenido dice "MES DICIEMBRE 2026". La vigencia se lee del contenido, jamas del slug ni de la fecha de publicación del post. Test: Task 3.
- Discrepancia entre fuentes el mismo dia: se guarda el valor de la fuente primaria y se registra la diferencia en `discrepancia` (jsonb). Test: Task 5.
- Telefono ausente en la fuente calendarica (Ahora solo da nombre + direccion): se enriquece desde el directorio ABC; si aun asi no hay telefono, la UI muestra el bloque sin telefono sin romper el layout. Test: Task 4 (parser) + verificacion visual Task 9.
- Frontera de dia/timezone y fila vacia: a las 00:05 el pipeline debe pedir la fila del dia nuevo, no reutilizar la de ayer; y si no hay ninguna fuente valida, `valido=false` con aviso claro en la UI. Test: Task 5 y Task 6.

---

### Task 1: DDL de `farmacia_turno` + fixtures reales

**Files:**
- Create: `supabase/farmacia_turno.sql`
- Create: `docs/superpowers/sql/clipboard-2026-12-02-farmacia-turno.html`
- Create: `tests/farmacia_turno/fixtures/info_posts.json`, `tests/farmacia_turno/fixtures/ahora_post.json`, `tests/farmacia_turno/fixtures/abc_directory.html`

**Interfaces:**
- Consumes: nada.
- Produces: tabla `public.farmacia_turno` con columnas exactas `fecha date PRIMARY KEY`, `nombre text NOT NULL`, `direccion text`, `telefono text`, `fuente text NOT NULL`, `fuentes text[] NOT NULL`, `discrepancia jsonb`, `stale boolean NOT NULL DEFAULT false`, `actualizado_at timestamptz NOT NULL DEFAULT now()`. Fixtures usados por los tests de Tasks 2-5.

- [ ] **Step 1: Escribir los 3 bloques SQL** en `supabase/farmacia_turno.sql`, separados por una linea que diga `-- === BLOQUE N: pegar por separado ===`:
  - Bloque 1: `CREATE TABLE IF NOT EXISTS public.farmacia_turno (...)` con `fecha` como PRIMARY KEY (upsert target plano, sin indice parcial ni expresion).
  - Bloque 2: `ALTER TABLE public.farmacia_turno ENABLE ROW LEVEL SECURITY;`
  - Bloque 3: policy de lectura publica idempotente con `DO $$ ... IF NOT EXISTS (SELECT 1 FROM pg_policies ...) ... CREATE POLICY "farmacia_turno_select_public" ON public.farmacia_turno FOR SELECT USING (true); END $$;` (sin DROP).
  Solo ASCII en todo el SQL (los acentos van en la copy del front, no en DDL).

- [ ] **Step 2: Generar el HTML copy-paste** `docs/superpowers/sql/clipboard-2026-12-02-farmacia-turno.html`: un `<pre>` por bloque con `user-select:all`, aviso "pegar UN bloque a la vez".

- [ ] **Step 3: Aplicar los bloques** en Supabase Dashboard → SQL Editor (o psql). Uno por vez, esperar OK.

- [ ] **Step 4: Verificar por REST** (la tabla existe y RLS deja leer):

```bash
cd /home/matias/saladillo-vivo-pro
set -a; . ./.env; set +a
curl -s -o /dev/null -w "%{http_code}\n" \
  -H "apikey: $SUPABASE_ANON_KEY" -H "Authorization: Bearer $SUPABASE_ANON_KEY" \
  "$SUPABASE_URL/rest/v1/farmacia_turno?select=fecha&limit=1"
```
Expected: `200`. Si da 404, la tabla no se creo; si da 401/403, falta la policy.

- [ ] **Step 5: Capturar fixtures reales** con las respuestas vivas de hoy y guardarlas en `tests/farmacia_turno/fixtures/`:

```bash
mkdir -p tests/farmacia_turno/fixtures
curl -sL -A "$UA" "https://infosaladillo.com.ar/wp-json/wp/v2/posts?categories=41&per_page=6&orderby=date&order=desc" -o tests/farmacia_turno/fixtures/info_posts.json
curl -sL -A "$UA" "https://ahorasaladillo-diariodigital.com.ar/wp-json/wp/v2/posts?search=farmacias%20de%20turno&per_page=3&orderby=date&order=desc" -o tests/farmacia_turno/fixtures/ahora_post.json
curl -sL -A "$UA" "https://www.abcsaladillo.com.ar/farmacias-de-turno/" -o tests/farmacia_turno/fixtures/abc_directory.html
```
Expected: los tres archivos no vacios y JSON valido en los dos primeros (`python3 -c "import json;json.load(open(...))"`).

- [ ] **Step 6: Commit** `git add supabase docs/superpowers/sql tests/farmacia_turno/fixtures && git commit -m "feat(farmacia): DDL farmacia_turno y fixtures de las tres fuentes"`

---

### Task 2: Skeleton del agente + parser de la nota diaria de InfoSaladillo

**Files:**
- Create: `agents/farmacia_turno_agent.py`
- Create: `tests/farmacia_turno/test_farmacia_parsing.py`

**Interfaces:**
- Consumes: fixtures del Task 1.
- Produces: `FarmaciaTurnoAgent.parse_info_title(title: str) -> dict | None` que devuelve `{"nombre": str, "direccion": str, "telefono": str | None}`. `FarmaciaTurnoAgent.normalize_nombre(nombre: str) -> str`.

- [ ] **Step 1: Escribir el test fallido** (titulo real del fixture, con entidades HTML ya decodificadas y con/without telefono):

```python
class ParseInfoTitleTests(unittest.TestCase):
    def test_parsea_nombre_direccion_y_telefono(self):
        r = FarmaciaTurnoAgent.parse_info_title(
            "Libertad \u2013 Av. Rivadavia 3158 \u2013 \u260e 2345-532872")
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["direccion"], "Av. Rivadavia 3158")
        self.assertEqual(r["telefono"], "2345-532872")

    def test_devuelve_none_cuando_no_es_una_nota_de_turno(self):
        self.assertIsNone(FarmaciaTurnoAgent.parse_info_title(
            "La farmacia sindical del CUEC entreg\u00f3 botiqu\u00edn"))

    def test_normaliza_nombre_sin_acentos_y_sin_prefijo_farmacia(self):
        self.assertEqual(FarmaciaTurnoAgent.normalize_nombre("  FARMACIA LIBERTAD "), "libertad")
```

- [ ] **Step 2: Run** `python3 -m unittest tests.farmacia_turno.test_farmacia_parsing -v` Expected: FAIL (module/attribute no existe).

- [ ] **Step 3: Implementar** en `agents/farmacia_turno_agent.py`: imports stdlib (`re`, `html`, `json`, `os`, `sys`, `datetime`), clase `FarmaciaTurnoAgent` con `@staticmethod parse_info_title` y `normalize_nombre`. Regla de parsing: dividir por separadores `–`/`-`/`|` con espacios, exigir >= 2 partes donde la segunda empiece con algo que parezca direccion (contiene numero o `.`, `Nº`, `N°`); el telefono se extrae con regex de digitos (`\d{3,4}[- ]?\d{3,4}[- ]?\d{2,4}` o similar) quitando el glifo `☎`. `normalize_nombre`: `unicodedata` NFKD -> quitar diacríticos, minusculas, quitar prefijo `farmacia `.

- [ ] **Step 4: Run** Expected: PASS. Suite completa sin regresiones: `python3 -m unittest discover -s tests -p "test_*.py" -q` (los tests existentes no deben romperse).

- [ ] **Step 5: Commit** `git commit -m "feat(farmacia): parser de nota diaria InfoSaladillo"`

---

### Task 3: Parser del calendario mensual de Ahora Saladillo (vigencia por contenido)

**Files:**
- Modify: `agents/farmacia_turno_agent.py`
- Modify: `tests/farmacia_turno/test_farmacia_parsing.py`

**Interfaces:**
- Consumes: fixture `ahora_post.json` (lista de posts WP con `content.rendered`).
- Produces: `FarmaciaTurnoAgent.parse_ahora_calendar(content_html: str) -> dict` con forma `{"mes": int | None, "anio": int | None, "items": [{"dia": int, "nombre": str, "direccion": str}]}` donde `dia` es 1-indexado por posicion en el `<ol>`.

- [ ] **Step 1: Escribir el test fallido** con el fixture real:

```python
class ParseAhoraCalendarTests(unittest.TestCase):
    def setUp(self):
        posts = json.load(open(FIXTURES / "ahora_post.json"))
        self.content = html.unescape(posts[0]["content"]["rendered"])

    def test_detecta_el_mes_declarado_en_el_contenido(self):
        cal = FarmaciaTurnoAgent.parse_ahora_calendar(self.content)
        self.assertEqual(cal["mes"], 12)
        self.assertEqual(cal["anio"], 2026)

    def test_indexa_los_items_por_dia_del_mes(self):
        cal = FarmaciaTurnoAgent.parse_ahora_calendar(self.content)
        dia2 = next(i for i in cal["items"] if i["dia"] == 2)
        self.assertEqual(dia2["nombre"], "Libertad")
        self.assertEqual(dia2["direccion"], "RIVADAVIA 3158")

    def test_sin_calendario_devuelve_items_vacios(self):
        cal = FarmaciaTurnoAgent.parse_ahora_calendar("<p>nota suelta</p>")
        self.assertEqual(cal["items"], [])
        self.assertIsNone(cal["mes"])
```

- [ ] **Step 2: Run** Expected: FAIL.

- [ ] **Step 3: Implementar**: buscar en el texto el patron `(?:TURNOS|FARMACIAS) DE TURNO[^\d]*?(ENERO|FEBRERO|...|DICIEMBRE)\s+(\d{4})` para mes/anio (mapa nombre->numero en es); tomar el PRIMER bloque `<ol class="wp-block-list">` posterior a ese encabezado (no cualquier `<ol>` de la pagina) y sus `<li>`. Split de cada item por `–` o por el salto nombre/direccion cuando no hay guion (ej: `FUILLERAT RIVADAVIA 2449`, `CARTELLE MORENO 2734`): el nombre es la primera token/ tokens hasta que aparece un numero o una calle conocida del diccionario ABC. Guardar tal cual, en mayusculas.

- [ ] **Step 4: Run** Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "feat(farmacia): calendario mensual Ahora Saladillo con vigencia leida del contenido"`

---

### Task 4: Parser del directorio de farmacias de ABC (solo nombre -> direccion + telefono)

**Files:**
- Modify: `agents/farmacia_turno_agent.py`
- Modify: `tests/farmacia_turno/test_farmacia_parsing.py`

**Interfaces:**
- Consumes: fixture `abc_directory.html`.
- Produces: `FarmaciaTurnoAgent.parse_abc_directory(html_text: str) -> dict[str, dict]` mapeando nombre normalizado -> `{"direccion": str, "telefono": str}`. Clave normalizada con `normalize_nombre` del Task 2.

- [ ] **Step 1: Escribir el test fallido** contra el diccionario JS real `var farmacias = {...}`:

```python
class ParseAbcDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = FarmaciaTurnoAgent.parse_abc_directory(
            open(FIXTURES / "abc_directory.html", encoding="utf-8").read())

    def test_indexa_las_nueve_farmacias_por_nombre_normalizado(self):
        self.assertEqual(len(self.directory), 9)
        self.assertIn("libertad", self.directory)

    def test_aporta_direccion_y_telefono_que_ahora_no_tiene(self):
        libre = self.directory["libertad"]
        self.assertIn("3158", libre["direccion"])
        self.assertTrue(re.search(r"\d{4,8}", libre["telefono"]))
```

- [ ] **Step 2: Run** Expected: FAIL.

- [ ] **Step 3: Implementar**: extraer el objeto literal que sigue a `var farmacias` con regex balanceada (o `json5`-light manual: convertir claves a comillas), leer `dir` y `tel` de cada entrada. Ignorar todo lo demas de la pagina: su calendario esta congelado en Marzo 2026 y no se usa.

- [ ] **Step 4: Run** Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "feat(farmacia): directorio ABC como enriquecimiento de direccion y telefono"`

---

### Task 5: Resolucion multi-fuente (vigencia, prioridad, discrepancia)

**Files:**
- Modify: `agents/farmacia_turno_agent.py`
- Create: `tests/farmacia_turno/test_farmacia_resolve.py`

**Interfaces:**
- Consumes: `parse_info_title`, `parse_ahora_calendar`, `parse_abc_directory` de Tasks 2-4.
- Produces: `FarmaciaTurnoAgent.resolve(info_posts: list[dict], ahora_content: str, abc_html: str, ahora_date: str, hoy: datetime) -> dict` con claves exactas `fecha` (`YYYY-MM-DD`), `nombre`, `direccion`, `telefono`, `fuente`, `fuentes` (list), `discrepancia` (dict o None), `stale` (bool). Tambien `FarmaciaTurnoAgent.arg_today(now_utc: datetime) -> date` (offset -03).

- [ ] **Step 1: Escribir los tests fallidos** (fixtures reales + variantes construidas a proposito):

Helper del modulo de test (una sola vez, arriba de la clase): `resolve_with_fixtures(hoy, info_posts=None, ahora_content=None)` carga `info_posts.json` / `ahora_post.json` / `abc_directory.html` cuando el argumento viene `None` y delega en `FarmaciaTurnoAgent.resolve(...)` con `ahora_date` = fecha del post de Ahora del fixture.

```python
class ResolveTests(unittest.TestCase):
    HOY = datetime(2026, 12, 2, 9, 30)   # hora local de Saladillo

    def test_resuelve_el_dia_actual_con_la_fuente_diaria(self):
        r = resolve_with_fixtures(self.HOY)
        self.assertEqual(r["fecha"], "2026-12-02")
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["stale"], False)
        self.assertIn("infosaladillo", r["fuentes"])
        self.assertIn("ahora", r["fuentes"])

    def test_descarta_el_calendario_de_abc_aunque_tenga_formato_valido(self):
        # ABC declara Marzo 2026: nunca puede ganar para el dia de hoy
        r = resolve_with_fixtures(self.HOY, info_posts=[], ahora_content=ABC_CALENDARIO_MARZO)
        self.assertEqual(r["stale"], True)

    def test_registra_discrepancia_pero_se_queda_con_la_primaria(self):
        r = resolve_with_fixtures(self.HOY, ahora_content=AHORA_CON_DIA2_DISTINTO)
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["discrepancia"]["ahora"], "<el otro nombre>")
        self.assertEqual(r["stale"], False)

    def test_a_los_minutos_de_la_medianoche_pide_el_dia_nuevo(self):
        r = resolve_with_fixtures(datetime(2026, 12, 2, 0, 5))
        self.assertEqual(r["fecha"], "2026-12-02")

    def test_sin_fuente_valida_marca_stale_y_no_inventa_nombre(self):
        r = FarmaciaTurnoAgent.resolve([], "<p>vacio</p>", "", "2026-07-17T17:32:38", self.HOY)
        self.assertTrue(r["stale"])
        self.assertIsNone(r["nombre"])
```

- [ ] **Step 2: Run** Expected: FAIL.

- [ ] **Step 3: Implementar `arg_today`** (`now_utc - timedelta(hours=0)` con offset `timezone(timedelta(hours=-3))`, devuelve `.date()`) y `resolve` con esta politica, en este orden:
  1. InfoSaladillo: primer post cuyo `date` local sea `hoy` o `hoy - 1 dia` (tolerancia de publicacion) -> `fuente = "infosaladillo"`.
  2. Ahora: usar el calendario SOLO si `mes/anio` declarados coinciden con `hoy`. Si coincide y el nombre normalizado es igual -> agregar `"ahora"` a `fuentes`. Si difiere -> guardar `discrepancia = {"ahora": <nombre>}` y mantener InfoSaladillo.
  3. Si InfoSaladillo no aporta: usar Ahora vigente; enriquecer `telefono` (y `direccion` si falta) desde el directorio ABC por nombre normalizado.
  4. Si nada cubre el dia -> `{"stale": True, "nombre": None, ...}`.
  `fuentes` siempre lista; `fecha` siempre la de `hoy` cuando hay dato, `None` si stale.

- [ ] **Step 4: Run** Expected: PASS (5 tests).

- [ ] **Step 5: Commit** `git commit -m "feat(farmacia): resolucion multi-fuente con guardia de mes vigente"`

---

### Task 6: Fetch + upsert a Supabase + guard de frescura + CLI

**Files:**
- Modify: `agents/farmacia_turno_agent.py`
- Create: `tests/farmacia_turno/test_farmacia_storage.py`

**Interfaces:**
- Consumes: credenciales de `.env` (mismo patrón que `agents/storage_agent.py`: `load_env_credentials()`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`).
- Produces: `FarmaciaTurnoAgent.scrape(hoy) -> dict` (3 requests), `FarmaciaTurnoAgent.save(record: dict) -> bool` (upsert `on_conflict="fecha"`), `FarmaciaTurnoAgent.needs_refresh(hoy) -> bool`, `FarmaciaTurnoAgent.run(force: bool = False) -> int` (0 ok / 1 fallo), y CLI `python3 agents/farmacia_turno_agent.py [--force] [--dry-run]`.

- [ ] **Step 1: Escribir el test fallido** del upsert sin red real (stub del HTTP del agente, asserting sobre el payload y el `on_conflict`):

```python
class SavePayloadTests(unittest.TestCase):
    def test_upsert_usa_fecha_como_clave_de_conflicto(self):
        agente = FarmaciaTurnoAgent()
        capturado = {}
        def fake_request(method, url, payload, params):
            capturado.update({"method": method, "url": url, "payload": payload, "params": params})
            return 201, {}
        agente._request = fake_request
        ok = agente.save({"fecha": "2026-12-02", "nombre": "Libertad",
                          "direccion": "Av. Rivadavia 3158", "telefono": "2345-532872",
                          "fuente": "infosaladillo", "fuentes": ["infosaladillo", "ahora"],
                          "discrepancia": None, "stale": False})
        self.assertTrue(ok)
        self.assertEqual(capturado["method"], "POST")
        self.assertIn("farmacia_turno", capturado["url"])
        self.assertEqual(capturado["params"].get("on_conflict"), "fecha")
        self.assertEqual(capturado["payload"]["fecha"], "2026-12-02")
```

- [ ] **Step 2: Run** Expected: FAIL.

- [ ] **Step 3: Implementar** `load_env_credentials` (copiando el enfoque de `agents/storage_agent.py`: leer `.env` del proyecto, preferir `SUPABASE_SERVICE_ROLE_KEY` sobre `SUPABASE_KEY`; nunca imprimir la clave), `_request(method, url, payload, params)` con `requests` y reintentos cortos, `save` (POST a `${SUPABASE_URL}/rest/v1/farmacia_turno?on_conflict=fecha` con `Prefer: resolution=merge-duplicates`) y `needs_refresh` (GET de la fila de hoy; refrescar si falta, si `actualizado_at` tiene mas de 6 horas, o si `stale` es true).

- [ ] **Step 4: Run** Expected: PASS.

- [ ] **Step 5: Smoke real** (dry run primero, escritura despues):

```bash
cd /home/matias/saladillo-vivo-pro && python3 agents/farmacia_turno_agent.py --dry-run
python3 agents/farmacia_turno_agent.py --force
curl -s -H "apikey: $ANON" -H "Authorization: Bearer $ANON" \
  "$SUPABASE_URL/rest/v1/farmacia_turno?select=fecha,nombre,direccion,telefono,fuente,actualizado_at&order=fecha.desc&limit=1"
```
Expected: el JSON devuelve `2026-12-02` / Libertad / Av. Rivadavia 3158 / telefono / `fuente` con las dos fuentes respaldando. Si falla, revisar `discrepancia` y el log; NO editar los fixtures.

- [ ] **Step 6: Commit** `git commit -m "feat(farmacia): scrape multi-fuente y upsert a farmacia_turno con guard de frescura"`

---

### Task 7: Engranar el paso en el runner del cron sin tocar sus exit codes

**Files:**
- Modify: `/home/matias/.hermes/scripts/saladillo_pipeline.sh` (el runner que usa el job `saladillo-news-pipeline`, script-only, `*/30 * * * *`)
- Create: `/home/matias/.hermes/scripts/backups/saladillo_pipeline.sh.<fecha>.pre-farmacia.bak`

**Interfaces:**
- Consumes: `$PYTHON` ya resuelto por el runner (validado con `PIPELINE_DEPS`), `$PROJECT_DIR`, `$RUN_LOG`.
- Produces: paso farmacia posterior al ciclo de noticias, salida propia a `$RUN_LOG`, exit code final del runner intacto.

- [ ] **Step 1: Backup** del script actual segun la convencion de `saladillo-vivo-repo-sync` (`cp` a `~/.hermes/scripts/backups/` con sufijo `.pre-farmacia.bak`).

- [ ] **Step 2: Insertar el paso** justo antes de `case "$EXIT_CODE" in`, despues de capturar `EXIT_CODE`, para que no lo pise:

```bash
# --- Farmacia de turno: paso independiente y NO fatal ---
# No puede tumbar el pipeline de noticias ni su exit code (0/2/1).
"$PYTHON" agents/farmacia_turno_agent.py >> "$RUN_LOG" 2>&1
FARM_EXIT=$?
if [ "$FARM_EXIT" -ne 0 ]; then
    echo "[$(stamp)] WARN farmacia_turno: scraper exit=$FARM_EXIT (no afecta el ciclo de noticias)"
fi
```

- [ ] **Step 3: Verificar sintaxis y semantics** `bash -n /home/matias/.hermes/scripts/saladillo_pipeline.sh` (Expected: sin salida) y ejecutar el runner a mano una vez. Expected: log con `CICLO OK` o `CICLO VACÍO` y el bloque farmacia sin WARN; `echo $?` = 0 o 2->0 como antes.

- [ ] **Step 4: Documentar el cambio fuera del repo**: anexar al final de este plan un bloque `## Registro de cambio en el runner` con el diff exacto del paso insertado (el script vive en `~/.hermes/scripts/`, no esta versionado en el repo).

---

### Task 8: Lectura front — tipo, hook y store

**Files:**
- Modify: `src/lib/types.ts` (anadir `FarmaciaTurno`)
- Create: `src/hooks/useFarmaciaTurno.ts`
- Create: `src/store/useFarmaciaUIStore.ts`

**Interfaces:**
- Consumes: tabla `farmacia_turno` via `supabase` de `@/lib/supabaseClient` (anon key, RLS select del Task 1).
- Produces: `interface FarmaciaTurno { fecha: string; nombre: string | null; direccion: string | null; telefono: string | null; fuente: string; fuentes: string[]; discrepancia: Record<string, string> | null; stale: boolean; actualizado_at: string }`; `useFarmaciaTurno(): { farmacia: FarmaciaTurno | null; loading: boolean; refrescar: () => void }`; store zustand `useFarmaciaUIStore` con `isFarmaciaOverlayOpen: boolean`, `toggleFarmaciaOverlay()`, `closeFarmaciaOverlay()` (espejo exacto de `useWeatherUIStore`).

- [ ] **Step 1: Anadir el tipo** `FarmaciaTurno` en `src/lib/types.ts`, junto a los demas tipos de tabla.

- [ ] **Step 2: Escribir el hook** `useFarmaciaTurno`: fetch de la fila vigente (`select(fecha,nombre,direccion,telefono,fuente,fuentes,stale,actualizado_at).order('fecha',{ascending:false}).limit(1)`), estado `loading`, cache en memoria con TTL de 10 minutos (mismo espiritu que `useWeather`), y `refrescar()`. No usar `getServerSideProps`: el overlay vive dentro del reproductor client-side, igual que `WeatherOverlay`.

- [ ] **Step 3: Escribir el store** clonando la forma de `src/store/useWeatherUIStore.ts`.

- [ ] **Step 4: Verificar compilacion** `npx tsc --noEmit` (o `npm run build` al final del plan). Expected: sin errores nuevos.

---

### Task 9: Overlay semi transparente sobre el reproductor

**Files:**
- Create: `src/components/tv/FarmaciaOverlay.tsx`
- Modify: `src/components/layout/VideoSection.tsx` (montar junto a `<WeatherOverlay />`, linea ~947)

**Interfaces:**
- Consumes: `useFarmaciaUIStore` y `useFarmaciaTurno` del Task 8; `useNewsStore` para `isDarkTheme` (como `WeatherOverlay`).
- Produces: overlay `AnimatePresence` + `motion.div` con `absolute top-0 left-0 w-full h-full z-[60] pointer-events-auto`, `backdrop-blur-sm`, `bg-black/50` dark / `bg-white/50` light, sin pausar el video.

- [ ] **Step 1: Escribir el componente** con esta estetica de tema farmaceutico (no reutilizar los estilos del clima, si su estructura de animacion/cierre):
  - Barra superior: cruz verde SVG grande (`text-emerald-400` con `drop-shadow-[0_0_12px_rgba(52,211,153,0.55)]`) + titulo `FARMACIA DE TURNO` + fecha legada (`HOY`, `es-AR`; mismo helper de fechas que `WeatherOverlay` pero con locale `es-AR`). Boton de cierre `ChevronUp` identico al del clima.
  - Bloque central: nombre en tipografia grande bold; direccion con icono `MapPin`; telefono con icono `Phone` y enlace `tel:` normalizado (quitar espacios). Cada bloque solo se renderiza si el dato existe.
  - Sello de frescura: `Actualizado HH:mm` + `Fuente: <fuente>`; si `stale` o `discrepancia` no nulo, aviso explicito en gris (`Sin dato verificado para hoy` / `Fuentes en desacuerdo`) y nunca un numero inventado.
  - Accent theme: borde `border-emerald-500/30` y un halo verde; conservar legibilidad sobre video con `bg-black/50` + `backdrop-blur-sm`.

- [ ] **Step 2: Montar en `VideoSection`** justo debajo de `{!isNewsSlide && !isHtmlSlideActive && <WeatherOverlay />}`: `{!isNewsSlide && !isHtmlSlideActive && <FarmaciaOverlay />}`.

- [ ] **Step 3: Verificar build** `npm run build`. Expected: compile OK.

---

### Task 10: Cruz verde en el header + caja Buscar 40% mas corta

**Files:**
- Create: `src/components/ui/FarmaciaWidget.tsx`
- Modify: `src/components/Header.tsx` (entre `<WeatherWidget />` y `<SearchBar />`, linea ~224-227)
- Modify: `src/components/ui/SearchBar.tsx:30` (`max-w-[200px] sm:max-w-[300px]` -> `max-w-[120px] sm:max-w-[180px]`)

**Interfaces:**
- Consumes: `useFarmaciaUIStore().toggleFarmaciaOverlay`, `useFarmaciaTurno()`, `useNewsStore().isDarkTheme`, `lucide-react` (`Cross` existe en la version instalada).
- Produces: boton `size="icon"` con la cruz verde que abre/cierra el overlay del Task 9.

- [ ] **Step 1: Escribir `FarmaciaWidget.tsx`** clonando la estructura de `WeatherWidget.tsx` (mismo `Button variant="ghost" size="icon"`, mismos colores base `text-black dark:text-white hover:bg-black/10 dark:hover:bg-white/10`), con `aria-label="Farmacia de turno de hoy"`, icono `Cross` en `text-emerald-500` y punto verde de indicador cuando hay dato vigente para el dia de hoy. Si `farmacia` es null o `stale`, el boton sigue visible (el overlay explica la falta de datos).

- [ ] **Step 2: Enrocarlo en `Header.tsx`** como dynamic import igual que `WeatherWidget` (linea 14) y colocarlo ENTRE `<WeatherWidget />` y `<SearchBar />`, respetando que hoy el orden es WeatherWidget -> SearchBar.

- [ ] **Step 3: Achicar la caja Buscar** en `src/components/ui/SearchBar.tsx:30` a `w-full max-w-[120px] sm:max-w-[180px]` (40% menos).

- [ ] **Step 4: Verificar build + lint** `npm run build && npm run lint`. Expected: sin errores nuevos; revisar en el log que el header no desborda en mobile (el nav ya es `flex` con separadores).

---

### Task 11: Verificacion end-to-end y auditoria

**Files:**
- Ninguno nuevo (salvo correcciones que surjan).

- [ ] **Step 1: Suites** `python3 -m unittest discover -s tests -p "test_*.py" -q` (Expected: todo verde, sin regresiones en `ai_rewriter`, `cycle`, `qa`) y `npm run build && npm run lint`.

- [ ] **Step 2: Ciclo real del pipeline** ejecutando `bash /home/matias/.hermes/scripts/saladillo_pipeline.sh` y leyendo `~/.hermes/logs/pipeline.log`: Expected: paso farmacia OK o WARN aislado, exit code final identico al de antes del cambio.

- [ ] **Step 3: Verificacion visual en vivo** (browser): abrir la home, presionar la cruz verde, confirmar que (a) aparece la capa semi transparente con la farmacia de HOY y el video sigue reproduciendose, (b) cerrar con la flecha vuelve al estado anterior, (c) el ancho de Buscar es visiblemente menor y el header no rompe en viewport mobile (375px). Guardar capturas en `docs/superpowers/verification/` y citar los numeros reales que muestra la capa.

- [ ] **Step 4: Reviewer pass (fable-advisor, mente en blanco)** sobre el diff completo: checklist deterministica — credenciales no impresas en log, guardia de mes vigente no saltable, `on_conflict` coincide con el PK real de la tabla, exit codes del runner intactos, overlay no pausa el video, sin campos mostrados como "null". Corregir hallazgos y re-run de Task 11 Step 1.

- [ ] **Step 5: Cierre** — commit final y nota en el spec sobre como desactivar el paso (borrar el bloque farmacia del runner).

---

## Registro de cambio en el runner

El runner vive fuera del repo (`/home/matias/.hermes/scripts/saladillo_pipeline.sh`, script-only del job `saladillo-news-pipeline`). Backup: `/home/matias/.hermes/scripts/backups/saladillo_pipeline.sh.2026-12-02.pre-farmacia.bak`.

```diff
 "$PYTHON" complete_automation.py --once >> "$RUN_LOG" 2>&1
 EXIT_CODE=$?

+# --- Farmacia de turno: paso independiente y NO fatal ---
+# No puede tumbar el pipeline de noticias ni su exit code (0/2/1).
+"$PYTHON" agents/farmacia_turno_agent.py >> "$RUN_LOG" 2>&1
+FARM_EXIT=$?
+if [ "$FARM_EXIT" -ne 0 ]; then
+    echo "[$(stamp)] WARN farmacia_turno: scraper exit=$FARM_EXIT (no afecta el ciclo de noticias)"
+fi
+
 case "$EXIT_CODE" in
```

Verificado: `bash -n` sin errores. Ejecutado el paso farmacia suelto: `bash: exit_farm=1` con `[farmacia] upsert rechazado (HTTP 404)` porque la tabla todavia no fue creada en Supabase; el runner registra WARN y conserva el exit code del ciclo de noticias.
