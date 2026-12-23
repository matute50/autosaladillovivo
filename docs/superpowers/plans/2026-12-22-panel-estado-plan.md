# Panel de Estado Saladillo Vivo — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Servidito HTTP local (puerto 8090) que muestra en una página HTML auto-refrescante el estado vivo de Saladillo Vivo: vigía, servicios, cron 24h, pipeline, cuotas Gemini, reportes 9B y cola.

**Architecture:** 3 módulos en el repo (versionados y testables): `utils/panel_facts.py` (recolectores puros, sin I/O de red), `utils/panel_view.py` (render HTML/CSS estático), `scripts/panel_estado.py` (server HTTP stdlib + CLI). Unidad systemd `--user` para autostart. Solo lectura: el server jamás ejecuta jobs.

**Tech Stack:** Python 3 stdlib (http.server, sqlite3, subprocess, json, html). Sin Flask, sin requests, sin Chart.js, sin npm. pytest 9.2.0 en el venv del repo.

**Spec:** `docs/superpowers/specs/2026-12-22-panel-estado-design.md` (viajar con el plan; el ejecutor lee ambos).

## Global Constraints

- Solo stdlib de Python. Prohibido agregar dependencias al venv.
- Intérprete SIEMPRE `.venv/bin/python` del repo con `env -u PYTHONPATH` (lección 2026-12-09: PYTHONPATH heredado rompe imports → falsos rojos).
- Puerto **8090** (el 8080 es de llama-server). Bind default `127.0.0.1`; flag `--lan` → `0.0.0.0`.
- Nunca renderizar claves, tokens ni contenido del `.env`. Los recolectores solo leen archivos de estado.
- No modificar archivos existentes del pipeline ni del 9B (criterio de terminado: `git diff` solo toca archivos nuevos de este panel + docs).
- UI en español rioplatense, rótulos cortos, paleta de marca: fondo `#000`, `--sv-blue: #003399`, `--sv-sky: #38bdf8`, rojo `#ff0000`; verde `#22c55e` / ámbar `#f59e0b` / rojo para ok / warn / fail.
- Límite diario Gemini: `TTS_DAILY_LIMIT_DEFAULT = 10` (`constants/voice_directing.py:78`), override env `GEMINI_TTS_DAILY_LIMIT`.
- Cada tarea termina con commit propio. Mensajes en inglés (convención del repo).

## Review Focus

Clases de entrada que el spec implica pero ningún test de tarea ejercita; cada línea se fija con su test en la tarea dueña:

1. **Archivos fuente ausentes o JSON/sqlite rotos** (primer arranque, purga nocturna, escritura a medias) → el bloque muestra estado "sin datos" explícito, la página sigue viva. → Task 1, `test_collect_all_sin_fuentes_nunca_none`.
2. **`systemctl` lento, timeout o sin permisos** → valor `"?"` en el servicio, `/api/state` responde 200 igual, nunca 500. → Task 1, `test_read_services_runner_timeout`.
3. **Ruta maliciosa en `/reports/`** (`../`, `.env`, nombre inventado) → 404, jamás se lee fuera de `~/.hermes/reports`. → Task 3, `test_reports_traversal_404`.
4. **Quota con slot agotado por 429** (`exhausted_until` en el futuro) o **día viejo** (`day` ≠ hoy, `requests` sin resetear) → el slot se muestra agotado/consumido, no rompe el cálculo de `remaining`. → Task 1, `test_read_quota_slot_agotado` y `test_read_quota_requests_no_negativos`.
5. **Puerto 8090 ya ocupado** (segunda instancia, otro proceso) → mensaje claro por stderr y salida 1; systemd reintenta. → Task 3, `test_serve_bind_ocupado_exit_1`.
6. **Texto HTML-inseguro en datos** (título de reporte con `<`, `&`, acentos, emojis) → escapado, la página no se rompe ni inyecta. → Task 2, `test_render_escapa_html`.

---

### Task 1: Recolectores de hechos (`utils/panel_facts.py`)

**Files:**
- Create: `utils/panel_facts.py`
- Test: `tests/panel/test_panel_facts.py`

**Interfaces:**
- Consumes: nada (todo Path explícito o inyectado).
- Produces (usado por Tasks 2 y 3):
  - `read_vigia(hermes: Path) -> dict` → `{"state": str|None, "blackouts": list[str], "ok": bool}`
  - `read_services(runner=None) -> dict` → `{"openset-llm(9B)": str, "freellmapi": str}`; runner recibe `(unit: str, user: bool) -> str`
  - `read_cron(hermes: Path, since: datetime) -> dict` → `{"jobs": int, "runs": {name: {"ok": int, "failed": int}}, "last_error": str|None, "ok": bool}`
  - `read_quota(repo: Path) -> dict` → `{"updated": str|None, "limit": int, "slots": [{"slot": int, "requests": int, "remaining": int, "agotada": bool, "day": str}], "ok": bool}`
  - `read_cycle(repo: Path, now: datetime) -> dict` → `{"start": str|None, "duration_s": float|None, "scraped": int, "drafts": int, "slides": int, "audios": int, "published": int, "minutes_since": float|None, "ok": bool}`
  - `read_reports(hermes: Path) -> list[dict]` → `[{"name": str, "kind": str, "ext": str, "mtime_iso": str}]` descendente por mtime
  - `read_cola(hermes: Path) -> dict` → `{"pending": int, "generated": str|None, "ok": bool}`
  - `collect_all(hermes: Path, repo: Path, now: datetime|None = None, runner=None) -> dict` → `{"generated_at": str, "global": {...}, "pipeline": ..., "cron": ..., "quota": ..., "reports": [...], "cola": ...}`. Cada bloque lleva `ok`; `global` deriva `status: "OK"|"PRECAUCIÓN"|"CAÍDA"`.

**Fuentes (verificadas 2026-12-22):**
- `~/.hermes/cache/vigia_state` (texto `ONLINE`), `~/.hermes/cache/vigia_blackouts.log` (últimas 6 líneas).
- `~/.hermes/cron/jobs.json`: lista de dicts `{id, name, enabled}`. `~/.hermes/cron/executions.db`: tabla `executions(job_id, status, finished_at)`; status ∈ `completed|failed`; `finished_at` ISO con tz.
- `~/saladillo-vivo-pro/data/gemini_quota_state.json`: `{"slots": {"2": {"requests": int, "day": "YYYY-MM-DD", "exhausted_until": float}, ...}, "updated": "ISO"}`.
- `~/saladillo-vivo-pro/data/cycle_summary.json`: claves `start_time, end_time, duration_seconds, scraped_count, drafts_saved_to_db, slides_generated_count, audios_generated_count, published_count, success_rate, timestamp`.
- `~/.hermes/reports/`: prefijos whitelist `("parte-", "incidentes-", "auditoria-nombres-", "diagnostico-", "cola-")`, extensiones `.md/.txt/.mp3`.
- `~/.hermes/cache/cola_9b/queue-YYYY-MM-DD.json`: `{"generated": "ISO", "items": [...]}`.

- [ ] **Step 1: Escribir los tests que fallan** en `tests/panel/test_panel_facts.py` (fixtures con `tmp_path`; runner falso; sqlite de ejemplo). Casos: vigía presente/ausente; runner que lanza excepción → `"?"`; cron cuenta `completed`/`failed` por job en ventana; quota slot agotado (`exhausted_until = now+3600` → `agotada=True`) y `requests > limit` → `remaining=0` (nunca negativo); cycle `minutes_since` desde `end_time`; reports solo prefijos whitelist; cola con archivo del día y sin archivo; `collect_all` con directorios vacíos → ningún bloque `None`, cada uno con `ok: False`.

```python
from datetime import datetime as dt

def test_collect_all_sin_fuentes_nunca_none(tmp_path):
    st = collect_all(tmp_path / "hermes", tmp_path / "repo", now=dt(2026, 12, 22, 12, 0))
    for k in ("global", "pipeline", "cron", "quota", "reports", "cola"):
        assert st[k] is not None and st[k].get("ok") is False
    assert st["global"]["status"] == "PRECAUCIÓN"
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q`
Expected: FAIL con `ModuleNotFoundError: No module named 'utils.panel_facts'` (o import error).

- [ ] **Step 3: Implementar `utils/panel_facts.py`** — funciones puras con firma exacta de Interfaces. Constantes: `REPO_ROOT = Path(__file__).resolve().parents[1]`, `HERMES_DEFAULT = Path.home() / ".hermes"`, `REPORT_PREFIXES`, `LIMIT = int(os.getenv("GEMINI_TTS_DAILY_LIMIT", "10"))`. `read_services` default: `subprocess.run(["systemctl", ["--user"] if user else [], "is-active", unit], timeout=10)`; excepción o retorno no-`active` → el valor crudo; excepción → `"?"`. `remaining = max(0, limit - requests)`; `agotada = exhausted_until > time.time()`. `minutes_since`: `(now - end_time).total_seconds() / 60` (end_time ausente → `None`). Derivación de `global.status`: `CAÍDA` si el archivo `vigia_state` existe y su texto no es `ONLINE`; `PRECAUCIÓN` si falta el archivo, algún servicio no es `active`, hay fallos de cron en la ventana, o `free_slots == 0`; `OK` en el resto de los casos.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_facts.py -q`
Expected: PASS (verde).

- [ ] **Step 5: Commit**

```bash
git add utils/panel_facts.py tests/panel/test_panel_facts.py
git commit -m "feat: panel estado — recolectores de hechos (vigia, cron, quota, ciclo, reportes, cola)"
```

---

### Task 2: Vista HTML (`utils/panel_view.py`)

**Files:**
- Create: `utils/panel_view.py`
- Test: `tests/panel/test_panel_view.py`

**Interfaces:**
- Consumes: el dict de `collect_all` (Task 1).
- Produces: `render(state: dict) -> str` — HTML completo (doctype, `<head>` con CSS embebido, `<body>` con 6 secciones, JS que hace `fetch("/api/state")` cada 30 s y re-renderiza el DOM por `innerHTML`).

- [ ] **Step 1: Escribir los tests que fallan**

```python
def test_render_escapa_html():
    state = {"generated_at": "t", "global": {"status": "OK", "vigia": "ONLINE", "servicios": {}},
             "pipeline": {"ok": True}, "cron": {"ok": True, "jobs": 1, "runs": {}},
             "quota": {"ok": True, "slots": []}, "reports": [{"name": "<script>alert(1)</script>.md",
             "kind": "parte", "ext": ".md", "mtime_iso": "t"}], "cola": {"ok": True, "pending": 0}}
    html = render(state)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html

def test_render_muestra_sin_datos():
    state = {"generated_at": "t", "global": {"status": "CAÍDA", "vigia": None, "servicios": {}},
             "pipeline": {"ok": False}, "cron": {"ok": False}, "quota": {"ok": False},
             "reports": [], "cola": {"ok": False}}
    html = render(state)
    assert "sin datos" in html and "Cabina" in html
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_view.py -q`
Expected: FAIL (módulo inexistente).

- [ ] **Step 3: Implementar `utils/panel_view.py`** — `render(state)` con `html.escape` en TODO valor interpolado (nombres de reportes, fechas, estados). CSS con tokens `--sv-blue/#003399`, `--sv-sky/#38bdf8`; semáforo por `status` y por `ok` de cada bloque; badges "OK/PRECAUCIÓN/CAÍDA/sin datos"; JS `setInterval(fetch, 30000)` (el refresh es decisión del builder: template string + reemplazo del contenedor). Sin ninguna librería externa ni CDN.

- [ ] **Step 4: Correr y verificar que pasan**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_view.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add utils/panel_view.py tests/panel/test_panel_view.py
git commit -m "feat: panel estado — vista HTML auto-refrescante con paleta de marca"
```

---

### Task 3: Servidor HTTP + CLI (`scripts/panel_estado.py`)

**Files:**
- Create: `scripts/panel_estado.py`
- Test: `tests/panel/test_panel_http.py`

**Interfaces:**
- Consumes: `collect_all` (Task 1) y `render` (Task 2).
- Produces:
  - `class PanelState:` TTL cache — `__init__(self, provider, ttl: float = 15.0)`; `get(self) -> dict` (stale → re-llama al provider).
  - `make_server(host: str, port: int, state: PanelState) -> ThreadingHTTPServer` — handler con rutas: `GET /` → `render(state.get())`; `GET /api/state` → JSON `Content-Type: application/json`; `GET /reports/<name>` → sirve `~/.hermes/reports/<name>` solo si `name` está en `read_reports(hermes)` (whitelist por nombre, sin path traversal), texto plano, 404 si no.
  - `parse_args(argv: list[str] | None = None) -> argparse.Namespace` — `--port` (default 8090), `--lan` (store_true → host `0.0.0.0`), `--ttl` (default 15).
  - `main(argv=None) -> int` — arma `PanelState(collect_all)`, hace `serve_forever()`; `OSError` de bind → imprime mensaje claro en stderr (`Puerto X ocupado...`) y retorna 1.

- [ ] **Step 1: Escribir los tests que fallan** — servidor en hilo con `make_server("127.0.0.1", 0, state)` + `urllib.request`:

```python
import pytest
import threading
from datetime import datetime as dt
from urllib.error import HTTPError
from urllib.request import urlopen

def test_reports_traversal_404(tmp_path):
    hermes = tmp_path / "hermes"; (hermes / "reports").mkdir(parents=True)
    (hermes / "reports" / "parte-2026-12-22.md").write_text("# parte")
    prov = lambda: collect_all(hermes, tmp_path / "repo", now=dt(2026, 12, 22, 12, 0))
    srv = make_server("127.0.0.1", 0, PanelState(prov))
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with pytest.raises(HTTPError) as e:
            urlopen(base + "/reports/../../.env")
        assert e.value.code == 404
        assert urlopen(base + "/reports/parte-2026-12-22.md").status == 200
    finally:
        srv.shutdown()
```

- [ ] **Step 2: Correr y verificar que fallan**

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_http.py -q`
Expected: FAIL (módulo inexistente).

- [ ] **Step 3: Implementar `scripts/panel_estado.py`** — stdlib nomás: `http.server.BaseHTTPRequestHandler` + `ThreadingHTTPServer`, `argparse`, `sys.path.insert(0, repo_root)` antes de importar `utils.*` (mismo patrón que `tests/test_body_length_gate.py:15`). Whitelist de reportes = nombres devueltos por `read_reports()` (nunca construir rutas con input crudo). Cache TTL con `time.monotonic`. `main` captura `OSError` del bind → `print(..., file=sys.stderr)` + `return 1`. Con `--lan`, host `0.0.0.0`; si no, `127.0.0.1`. Log mínimo de requests a stdout.

- [ ] **Step 4: Correr y verificar que pasan** — incluido `test_serve_bind_ocupado_exit_1` (server en 127.0.0.1:0, luego `main` con `--port` ese mismo puerto → retorna 1 y stderr menciona el puerto).

Run: `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_http.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/panel_estado.py tests/panel/test_panel_http.py
git commit -m "feat: panel estado — servidor HTTP y CLI (puerto 8090, --lan, cache TTL)"
```

---

### Task 4: Unidad systemd + aceptación en vivo

**Files:**
- Create: `~/.config/systemd/user/panel-estado.service` (fuera del repo; documentado en el spec)
- Modify: `README.md` (sección "Panel de estado" con arranque/parada y flag `--lan`)

**Interfaces:**
- Consumes: `scripts/panel_estado.py` (Task 3).

- [ ] **Step 1: Crear la unidad** `~/.config/systemd/user/panel-estado.service`:

```ini
[Unit]
Description=Panel de estado Saladillo Vivo (cabina de mando local)
After=network.target

[Service]
ExecStart=/home/matias/saladillo-vivo-pro/.venv/bin/python /home/matias/saladillo-vivo-pro/scripts/panel_estado.py --port 8090
Restart=on-failure
RestartSec=5
WorkingDirectory=/home/matias/saladillo-vivo-pro

[Install]
WantedBy=default.target
```

- [ ] **Step 2: Activar y arrancar**

Run: `systemctl --user daemon-reload && systemctl --user enable --now panel-estado.service`
Expected: `systemctl --user is-active panel-estado.service` → `active`.

- [ ] **Step 3: Aceptación en vivo** (los 5 puntos del criterio de terminado del spec)

Run:
```bash
curl -s http://127.0.0.1:8090/api/state | .venv/bin/python -m json.tool   # 6 bloques, ninguno None
curl -s http://127.0.0.1:8090/ | grep -c "Cabina"                          # HTML sirve
curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8090/reports/../.env   # 404
systemctl --user status panel-estado.service --no-pager | head -8          # active (running)
git diff --stat | wc -l                                                     # solo archivos nuevos
```
Expected: JSON válido sin `null` en bloques, HTML con "Cabina", 404 en traversal, `active`, diff acotado a archivos nuevos.

- [ ] **Step 4: Probar reboot-safe** — verificar que la unidad está habilitada y que sobrevive un reinicio del servicio (no del host): `systemctl --user restart panel-estado.service` y repetir el curl de `/api/state` (200). El arranque con el host queda garantizado por `WantedBy=default.target` habilitado.

- [ ] **Step 5: Documentar en `README.md`** — sección corta: qué es, cómo se abre (`http://localhost:8090`), comandos `systemctl --user {start,stop,restart} panel-estado`, nota de `--lan` para el celular y recordatorio de que es solo lectura.

- [ ] **Step 6: Commit**

```bash
git add README.md
git commit -m "docs: panel de estado — runbook de arranque y uso"
```
