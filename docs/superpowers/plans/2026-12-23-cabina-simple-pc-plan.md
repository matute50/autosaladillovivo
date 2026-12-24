# Cabina simple + bloque "La PC" — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Simplificar el vocabulario de la cabina de mando, mostrar los segundos como enteros y agregar un bloque "La PC" con CPU %, RAM % y temperatura del CPU.

**Architecture:** Se extiende el panel existente: un recolector nuevo `read_pc` en `utils/panel_facts.py` (stdlib-only, fuentes inyectables como el resto), ensamble en `collect_all`, y una nueva sección `_render_pc` + re-etiquetado en `utils/panel_view.py`. El servidor (`scripts/panel_estado.py`) no cambia.

**Tech Stack:** Python 3.12 (stdlib: pathlib, time), pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-cabina-simple-pc-design.md`

## Global Constraints

- Solo stdlib en `utils/panel_facts.py` y `utils/panel_view.py`.
- Ningún recolector lanza excepción ni devuelve None; fuente faltante → `ok=False`.
- Todo valor dinámico escapado con `html.escape` en la vista.
- Panel de solo lectura: sin rutas nuevas.
- Porcentajes y segundos enteros (round, recortados a [0,100] los porcentajes).
- Título "Cabina de mando", ids de sección existentes y refresco de 30000 ms intactos.
- Gate: `scripts/run_tests.sh --python` (o `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/ -q` desde la raíz del repo).
- Nombres propios intactos: `openset-llm(9B)`, `freellmapi`, nombres de jobs, "vigía", "9B", "slides", "audios".

## Review Focus

- `/proc/meminfo` sin línea `MemAvailable` → memoria "—", el resto del bloque vivo (Task 2).
- Zona `x86_pkg_temp` existe pero su `temp` no se puede leer → "—", sin excepción (Task 2).
- Delta total de las dos lecturas de CPU ≤ 0 → cpu "—", nunca negativo ni >100 (Task 2).
- Estado sin clave `pc` (fixture vieja / cliente viejo) → la página se renderiza igual con "sin datos" en La PC, nunca crash (Task 4).
- El servicio systemd corre el código viejo hasta el restart → chequeo vivo post-restart (Task 5).

---

### Task 1: Segundos enteros en `read_cycle`

**Files:**
- Modify: `utils/panel_facts.py` (`read_cycle`, campo `duration_s`)
- Test: `tests/panel/test_panel_facts.py`

**Interfaces:**
- Consumes: nada nuevo.
- Produces: `read_cycle(repo: Path, now: Optional[datetime] = None) -> dict` con `"duration_s": Optional[int]` (antes podía ser float).

- [ ] **Step 1: Write the failing test**

```python
def test_read_cycle_duration_entero(tmp_path):
    repo = make_repo(tmp_path, cycle=CYCLE_OK)  # duration_seconds: 36.789622
    r = read_cycle(repo, now=dt(2026, 12, 22, 22, 31, 41))
    assert r["duration_s"] == 37
```

- [ ] **Step 2: Run test to verify it fails**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py::test_read_cycle_duration_entero -v` (desde la raíz del repo)
Expected: FAIL (36.789622 != 37)

- [ ] **Step 3: Implement** — en `read_cycle`, `duration_s` pasa por `redondear_segundos(c.get("duration_seconds"))`: None si la fuente no la trae o no es numérica; si no, `int(round(float(valor)))`. El resto del dict igual.

- [ ] **Step 4: Run test to verify it passes**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q`
Expected: PASS (todos, incluidos los dos tests de read_cycle previos)

- [ ] **Step 5: Commit**

```bash
git add utils/panel_facts.py tests/panel/test_panel_facts.py
git commit -m "feat(panel): duration_s del ciclo como segundos enteros"
```

---

### Task 2: Recolector `read_pc` (CPU %, RAM %, temperatura)

**Files:**
- Modify: `utils/panel_facts.py` (nueva sección `# --- PC ---`, imports `time`)
- Test: `tests/panel/test_panel_facts.py`

**Interfaces:**
- Consumes: nada.
- Produces: `read_pc(lecturas: Optional[tuple[list[int], list[int]]] = None, meminfo: Path = Path("/proc/meminfo"), termicas: Path = Path("/sys/class/thermal")) -> dict` con claves `"cpu": Optional[int]`, `"ram": Optional[int]`, `"temp_c": Optional[int]`, `"ok": bool`. `lecturas` son las listas de enteros de la línea `cpu ` de /proc/stat en dos momentos; si es None, se muestrea `/proc/stat` dos veces con 0,5 s de espera.

- [ ] **Step 1: Write the failing tests** (helper de fixture al principio de la sección PC)

```python
def make_pc(tmp_path, *, meminfo_text=None, zones=None):
    """meminfo: archivo con contenido dado; zones: {nombre: (type, temp_text_o_None)}."""
    pc_dir = tmp_path / "pc"
    pc_dir.mkdir()
    if meminfo_text is not None:
        (pc_dir / "meminfo").write_text(meminfo_text)
    termicas = pc_dir / "thermal"
    termicas.mkdir()
    for nombre, (ztype, temp) in (zones or {}).items():
        zona = termicas / nombre
        zona.mkdir()
        (zona / "type").write_text(ztype)
        if temp is not None:
            (zona / "temp").write_text(temp)
    return pc_dir / "meminfo", termicas

LECTURAS_CPU = ([100, 0, 50, 800, 10, 0, 0, 0, 0, 0], [150, 0, 75, 1200, 15, 0, 0, 0, 0, 0])
# d_total = 480, d_idle = 405 → busy 75/480 → 15.6 % → redondea a 16

def test_read_pc_cpu_ram_y_temperatura(tmp_path):
    meminfo, termicas = make_pc(
        tmp_path,
        meminfo_text="MemTotal:  16000 kB\nMemFree:  1000 kB\nMemAvailable:  4000 kB\n",
        zones={"thermal_zone0": ("acpitz", "27800"), "thermal_zone1": ("x86_pkg_temp", "67400")},
    )
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["ok"] is True
    assert r["cpu"] == 16 and r["ram"] == 75 and r["temp_c"] == 67

def test_read_pc_sin_x86_pkg_temp_no_inventa(tmp_path):
    meminfo, termicas = make_pc(tmp_path, zones={"thermal_zone0": ("acpitz", "27800")})
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["temp_c"] is None and r["ok"] is True

def test_read_pc_sensor_sin_temp_lectura(tmp_path):
    meminfo, termicas = make_pc(tmp_path, zones={"thermal_zone0": ("x86_pkg_temp", None)})
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["temp_c"] is None

def test_read_pc_meminfo_sin_memavailable(tmp_path):
    meminfo, termicas = make_pc(tmp_path, meminfo_text="MemTotal:  16000 kB\nMemFree:  1000 kB\n")
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["ram"] is None

def test_read_pc_delta_cpu_invalido_nunca_negativo(tmp_path):
    meminfo, termicas = make_pc(tmp_path, meminfo_text="MemTotal:  16000 kB\nMemAvailable:  4000 kB\n")
    r = read_pc(lecturas=(LECTURAS_CPU[0], LECTURAS_CPU[0]), meminfo=meminfo, termicas=termicas)
    assert r["cpu"] is None

def test_read_pc_todo_faltante_sin_excepcion(tmp_path):
    r = read_pc(lecturas=None, meminfo=tmp_path / "noexiste", termicas=tmp_path / "tampoco")
    assert r["ram"] is None and r["temp_c"] is None  # cpu real puede venir de /proc/stat
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q -k read_pc`
Expected: FAIL (ImportError: cannot import name 'read_pc')

- [ ] **Step 3: Implement** — funciones privadas en la sección `# --- PC ---` de `utils/panel_facts.py`:
  - `_lectura_cpu(path: Path = Path("/proc/stat")) -> Optional[list[int]]`: primera línea que empieza con `"cpu "`, enteros sin el token inicial; None si falta o no parsea.
  - `_cpu_porcentaje(a, b) -> Optional[int]`: `total = sum(campos)`, `idle = campos[3] + campos[4]` (iowait si existe); delta total ≤ 0 → None; si no, `max(0, min(100, round(100 * (d_total - d_idle) / d_total)))`.
  - `_memoria_porcentaje(meminfo) -> Optional[int]`: lee `MemTotal` y `MemAvailable` (kB); falta alguna o total ≤ 0 → None; si no, `max(0, min(100, round(100 * (total - disponible) / total)))`.
  - `_temperatura_cpu(termicas) -> Optional[int]`: recorre `sorted(termicas.glob("thermal_zone*"))`, toma la primera cuyo archivo `type` sea exactamente `x86_pkg_temp` y devuelve `round(int(temp)/1000)`; lee `temp` con try (falta/permiso → sigue buscando); sin coincidencia → None.
  - `read_pc(...)` según la firma de Interfaces; cuando `lecturas` es None: `_lectura_cpu()`, `time.sleep(0.5)`, `_lectura_cpu()`; pareja incompleta → cpu None. `ok = any(v is not None ...)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add utils/panel_facts.py tests/panel/test_panel_facts.py
git commit -m "feat(panel): recolector read_pc (CPU %, RAM %, temperatura x86_pkg_temp)"
```

---

### Task 3: `collect_all` ensamble el bloque `pc`

**Files:**
- Modify: `utils/panel_facts.py` (`collect_all`)
- Test: `tests/panel/test_panel_facts.py`

**Interfaces:**
- Consumes: `read_pc(...)` de Task 2.
- Produces: `collect_all(..., pc: Optional[dict] = None) -> dict` con clave `"pc"`; `pc` NO entra en `global.sin_datos` ni modifica `global.status`.

- [ ] **Step 1: Write the failing tests**

```python
PC_CANNED = {"cpu": 42, "ram": 63, "temp_c": 67, "ok": True}

def test_collect_all_agrega_bloque_pc(tmp_path):
    ... mismo setup que test_collect_all_todo_online_status_ok, con pc=PC_CANNED ...
    assert st["pc"] == PC_CANNED
    assert "pc" not in st["global"]["sin_datos"]

def test_collect_all_pc_no_empuja_precaucion(tmp_path):
    ... mismo setup online, pc={"cpu": 99, "ram": 99, "temp_c": 95, "ok": True} ...
    assert st["global"]["status"] == "OK"
```

Además, en los dos tests `test_collect_all_*` existentes: agregar `"pc": PC_CANNED` a la llamada y `"pc"` a la tupla de claves del test `sin_fuentes` (sigue siendo "nunca None").

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q -k collect_all`
Expected: FAIL (TypeError: unexpected keyword argument 'pc')

- [ ] **Step 3: Implement** — parámetro `pc: Optional[dict] = None`; `pc_bloque = pc if pc is not None else read_pc()`; agregar `"pc": pc_bloque` al dict retornado. `sin_datos` y `status` quedan calculados igual (sin `pc`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add utils/panel_facts.py tests/panel/test_panel_facts.py
git commit -m "feat(panel): collect_all incluye el bloque pc (informativo)"
```

---

### Task 4: Vista — palabras simples y sección "La PC"

**Files:**
- Modify: `utils/panel_view.py`
- Test: `tests/panel/test_panel_view.py`

**Interfaces:**
- Consumes: bloque `"pc"` de Task 3 con claves `cpu`/`ram`/`temp_c`/`ok`.
- Produces: `render(state: dict) -> str` con sección `id="pc"` y las etiquetas nuevas; tolera estado **sin** clave `pc`.

**Etiquetas exactas (copiar literal de la spec):** "Ciclo de noticias", "noticias encontradas", "artículos escritos", "publicados en el sitio", unidad de duración "s", "Tareas programadas" (h2 del cron), "tareas programadas" (unidad del número), "X bien · Y no terminaron", "último error", "Voces de Gemini" (h2 cuota), "audios que quedan hoy (límite {limite} por clave)", "andando"/"desconocido"/"detenido" (mapeo de `active`/`?`/cualquier otro valor systemctl; la clase CSS sigue activa→`ok`, `?`→`mudo`, resto→`err`), "cortadas registradas", "pendientes". Footer: "Panel local de solo lectura: no arranca tareas ni publica. Para accionar está el comando del ciclo." La PC: tres `_dato`: `(cpu, "CPU en uso %")`, `(ram, "Memoria en uso %")`, `(temp_c, "CPU a °C")`; bloque `ok=False` o clave ausente → `_sin_datos()`; valores None individuales → `_dato` ya pinta "—".

- [ ] **Step 1: Write the failing tests** — actualizar `estado_base()` (`"duration_s": 37`, agregar `"pc": {"cpu": 42, "ram": 63, "temp_c": 67, "ok": True}`) y agregar:

```python
def test_render_incluye_seccion_pc():
    html = render(estado_base())
    assert 'id="pc"' in html
    assert "La PC" in html
    assert "CPU en uso" in html and "42" in html
    assert "Memoria en uso" in html and "63" in html
    assert "CPU a °C" in html and "67" in html

def test_render_pc_ausente_no_rompe():
    estado = estado_base()
    del estado["pc"]
    assert 'id="pc"' in render(estado)   # pinta "sin datos", no revienta

def test_render_usa_palabras_simple():
    html = render(estado_base())
    for etiqueta in ("noticias encontradas", "artículos escritos", "publicados en el sitio",
                     "tareas programadas", "no terminaron", "audios que quedan hoy",
                     "cortadas registradas", "andando"):
        assert etiqueta in html
    for tecnica in ("scrapeados", "requests libres", "blackouts registrados", "jobs"):
        assert tecnica not in html

def test_render_pc_ficha_sin_valor_pinta_guion():
    estado = estado_base()
    estado["pc"] = {"cpu": 42, "ram": None, "temp_c": None, "ok": True}
    assert "—" in render(estado)
```

Actualizar `test_render_es_una_pagina_completa_con_secciones` (tuple de secciones += `"pc"`) y `test_render_muestra_sin_datos` (agregar `estado["pc"] = {"ok": False}` → `count("sin datos") >= 5`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_view.py -q`
Expected: FAIL en los tests nuevos (sección pc faltante / etiquetas viejas)

- [ ] **Step 3: Implement** — en `utils/panel_view.py`: nuevo `_render_pc(estado)` (usa `estado.get("pc") or {}` y `_bloque_mudo`); agregarlo a la lista de `render` (después de `_render_cola`); aplicar el re-etiquetado literal de la tabla; en `_render_global`, mapear el valor mostrado de cada servicio con un dict `_AMABLE = {"active": "andando", "?": "desconocido"}` (`_AMABLE.get(valor, "detenido")`) manteniendo la clase CSS según el valor original.

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_view.py -q`
Expected: PASS (incluidos los tests viejos: "4/10", "agotada", "hace 30 min", "30000", "/api/state", escaping, "Cabina de mando")

- [ ] **Step 5: Commit**

```bash
git add utils/panel_view.py tests/panel/test_panel_view.py
git commit -m "feat(panel): vocabulario simple + sección 'La PC'"
```

---

### Task 5: Servidor, gate completo y servicio en vivo

**Files:**
- Modify: `tests/panel/test_panel_estado.py` (fixture `ESTADO`)
- Test: ya existente

**Interfaces:**
- Consumes: `render` y `collect_all` de Tasks 1–4.
- Produces: nada nuevo para otros tasks.

- [ ] **Step 1: Write the failing test** — en la fixture `ESTADO` del server agregar `"pc": {"cpu": 42, "ram": 63, "temp_c": 67, "ok": True}`; en `test_get_html_y_json` agregar `assert data["pc"]["cpu"] == 42`.

- [ ] **Step 2: Run panel tests, verify fail**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/ -q`
Expected: FAIL solo por la aserción nueva (el fixture sin pc ya renderizaba "sin datos" desde Task 4)

- [ ] **Step 3: Implement** — agregar la clave `pc` al fixture `ESTADO`.

- [ ] **Step 4: Gate completo**

Run: `scripts/run_tests.sh --python`
Expected: exit 0, suite Python completa verde.

- [ ] **Step 5: Commit**

```bash
git add tests/panel/test_panel_estado.py
git commit -m "test(panel): fixture del server incluye el bloque pc"
```

- [ ] **Step 6: Reiniciar el servicio y medir en vivo**

```bash
systemctl --user restart panel-estado.service
curl -s http://127.0.0.1:8090/ | grep -c -E "La PC|CPU en uso|noticias encontradas|tareas programadas"
curl -s http://127.0.0.1:8090/api/state | .venv/bin/python -c "import json,sys; d=json.load(sys.stdin); print(d['pc'])"
```
Expected: grep ≥ 4; `d['pc']` con `cpu`, `ram` y `temp_c` enteros (temp_c ≈ 60–70 en esta PC; `x86_pkg_temp` presente).
