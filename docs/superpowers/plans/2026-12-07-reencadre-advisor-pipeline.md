# Reencuadre Advisor (teoría editorial antes de cada slide) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Insertar una capa de criterio editorial fotoperiodístico (`reencadre_advisor_agent.py`) en `process_images_for_slide`, que aplica la teoría de `references/reencadre-fotos.md` vía Gemini Flash visión sobre cada foto ANTES de que el solver Safe-Zone genere el recorte del slide.

**Architecture:** El advisor (1 llamado REST de visión por foto) devuelve JSON estricto (intención, cajas probatorias extra, hint de foco, techo de zoom, banderas prohibidas). El solver determinista existente (`ken_burns_safe.build_pan_zoom_config`) sigue siendo el ejecutor geométrico y manda por encima del advisor. Cualquier falla del advisor degrada al comportamiento actual, nunca bloquea la publicación. Todo persiste en `articles.pan_zoom_config` bajo la clave `advisor`.

**Tech Stack:** Python 3 + `requests` + Pillow (ya usados), pytest, Gemini `generateContent` REST (`gemini-2.5-flash`, fallback `gemini-2.0-flash`) con el banco de claves `GEMINI_API_KEY_NN` (mismo patrón de `ai_rewriter_agent.py:143-153`).

**Spec:** `docs/superpowers/specs/2026-12-07-reencadre-teoria-pipeline-design.md` (teoría operativa: `~/.hermes/skills/superpowers-slide-generation/references/reencadre-fotos.md`)

## Global Constraints

- El cron `saladillo-news-pipeline` sigue `no_agent: true`: el advisor es código Python del pipeline, no un agente Hermes. Exit codes 0/2/1 y flock intactos.
- Feature flag `REENCADRE_ADVISOR_ENABLED` (leída del env cargado por `load_env_variables()`): valor `"1"` activa; ausente o cualquier otro valor = advisor inactivo y comportamiento idéntico al actual.
- Sin dependencias nuevas (stdlib + `requests` + Pillow ya en el repo). Sin modelos de pago nuevos: solo `gemini-2.5-flash` / `gemini-2.0-flash` sobre claves existentes.
- Timeout de red del advisor ≤ 20 s. Ningún fallo del advisor (timeout, 4xx/5xx, JSON inválido) puede propagarse como excepción al orquestador.
- Las invariantes geométricas de `ken_burns_safe.py` (crop dentro del bitmap, cajas protegidas intactas, estático cuando es imposible) prevalecen sobre lo que el advisor pida.
- Pruebas: pytest, archivos en `tests/` (convención existente: `test_ken_burns_safe.py`, `test_qa_pre_publish_gate.py`, `test_slide_generator_agent.py`).

## Review Focus

- **JSON válido pero absurdo del modelo** (cajas fuera del bitmap, `scale_cap: 5.0`, foco 300%) → debe quedar clampado o descartado sin romper el cfg. Test en Task 1.
- **Cuota/key agotada (429) o red caída** → pipeline continúa EXACTAMENTE como hoy (cfg idéntico, sin clave `advisor`… en realidad con `"advisor": {"status": "failed"}` para trazabilidad). Test en Task 2 y Task 4.
- **Foto sin caras/textos donde el advisor propone foco desplazado (tercios)** → el solver debe honrar el hint sin violar contención. Test en Task 4.
- **Nota sin título útil (headline vacío)** → advisor se saltea (contexto insuficiente), comportamiento actual. Test en Task 2.
- **Columna `pan_zoom_config` ausente en filas viejas** → el chequeo QA nuevo la trata como lista vacía, no error. Test en Task 5.

---

### Task 1: Núcleo del advisor — esquema de advice, parseo y validación

**Files:**
- Create: `agents/reencadre_advisor_agent.py`
- Create: `tests/test_reencadre_advisor_agent.py`

**Interfaces:**
- Consumes: nada (módulo raíz).
- Produces:
  - `advisor_enabled(env: Dict[str, str]) -> bool`
  - `parse_advice(raw_text: str, img_w: int, img_h: int) -> Optional[Dict]` — advice canónico:
    ```python
    {
      "intent": str,                                   # libre, ≤120 chars
      "probatory_boxes": [ {"x": int, "y": int, "w": int, "h": int, "label": str} ],  # píxeles del original
      "focus_hint": Optional[Tuple[float, float]],     # porcentajes, clampados a [2.0, 98.0]
      "scale_cap": Optional[float],                    # clampada a [1.0, 1.18]
      "forbidden_flags": List[str],                    # e.g. ["semantic_risk", "minors"]
      "rationale": str,                                # ≤240 chars
    }
    ```
  - Devuelve `None` si el texto no es JSON parseable o no trae `probatory_boxes`/`forbidden_flags` como listas.

- [ ] **Step 1: Escribir los tests fallidos** en `tests/test_reencadre_advisor_agent.py` con fixtures dorados:
  - `test_parse_advice_valid`: JSON completo válido → dict canónico con todos los campos.
  - `test_parse_advice_clamps_scale_cap`: `"scale_cap": 5.0` → 1.18; `"scale_cap": 0.4` → 1.0.
  - `test_parse_advice_clamps_focus_hint`: `"focus_hint": [300.0, -5.0]` → (98.0, 2.0).
  - `test_parse_advice_discards_impossible_boxes`: caja con `x+w > img_w` o `h < 0.02*img_h` → descartada; las demás sobreviven.
  - `test_parse_advice_invalid_json_returns_none`: texto basura → `None`.
  - `test_advisor_enabled_flag_semantics`: `{"REENCADRE_ADVISOR_ENABLED": "1"}` → True; `{}`, `{"...": "0"}` → False.

- [ ] **Step 2: Correr y verificar que fallan.** `pytest tests/test_reencadre_advisor_agent.py -v` → ModuleNotFoundError / asserts.
- [ ] **Step 3: Implementar** `advisor_enabled` y `parse_advice` en `agents/reencadre_advisor_agent.py` (docstring del módulo cita la teoría: "destilación operativa de references/reencadre-fotos.md §3-§6"). Clampado y descarte exactamente como los tests.
- [ ] **Step 4: Correr y verificar verde.** `pytest tests/test_reencadre_advisor_agent.py -v`.
- [ ] **Step 5: Commit.** `git add agents/reencadre_advisor_agent.py tests/test_reencadre_advisor_agent.py && git commit -m "feat(reencadre): advisor núcleo — esquema advice, parseo y validación"`

---

### Task 2: Llamado de visión Gemini + `advise_reencadre` de nivel superior

**Files:**
- Modify: `agents/reencadre_advisor_agent.py`
- Modify: `tests/test_reencadre_advisor_agent.py`

**Interfaces:**
- Consumes: Task 1 (`parse_advice`, `advisor_enabled`).
- Produces:
  - `resolve_gemini_key(env: Dict[str, str]) -> Optional[str]` — `GEMINI_API_KEY`/`GOOGLE_API_KEY` y si no el banco `GEMINI_API_KEY_01..14` (mismo patrón que `ai_rewriter_agent.py:143-153`).
  - `call_vision_gemini(image_bytes: bytes, prompt: str, api_key: str) -> Optional[str]` — POST `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=...` con `contents[0].parts = [{text: prompt}, {inline_data: {mime_type, data(base64)}}]`, `timeout=20`; ante status != 200 reintenta UNA vez con `gemini-2.0-flash`; cualquier falla → `None` (log warning). Extrae `candidates[0].content.parts[*].text`.
  - `advise_reencadre(image_bytes: bytes, headline: str, img_w: int, img_h: int, existing_boxes: Optional[List[Dict]] = None, env: Optional[Dict[str, str]] = None) -> Optional[Dict]` — flag off, `headline` vacío o key ausente → `None` sin llamar la red; si no: arma `REENCADRE_PROMPT` (constante del módulo, destilación autocontenida de §3 formato/narrativa, §4.2 abrir el ángulo, §4.3 prohibiciones, §5 protocolo con la afirmación de la noticia = headline, §6 menores/crédito; pide solo el JSON canónico) y llama parse_advice sobre la respuesta.
  - Constante `ADVICE_JSON_SHAPE` (string) pegada al final del prompt.

- [ ] **Step 1: Tests fallidos** (monkeypatch sobre `agents.reencadre_advisor_agent._post_json`, helper fino alrededor de `requests.post` para stubbarear sin red):
  - `test_advise_reencadre_skips_when_flag_off`: `env={}` → `None`, `_post_json` no llamado.
  - `test_advise_reencadre_skips_when_headline_empty`: flag on, `headline=""` → `None`.
  - `test_advise_reencadre_success`: stub devuelve body Gemini con text = JSON advice válido → dict canónico.
  - `test_advise_reencadre_429_returns_none`: stub status 429 → `None`, sin excepción.
  - `test_advise_reencadre_fallback_model_on_500`: primer modelo 500, fallback 2.0-flash 200 → advice OK.
  - `test_call_vision_timeout_returns_none`: `_post_json` lanza `requests.Timeout` → `None`.

- [ ] **Step 2: Correr y verificar RED.** `pytest tests/test_reencadre_advisor_agent.py -v`.
- [ ] **Step 3: Implementar** `_post_json(url, payload, timeout) -> Tuple[int, str]`, `resolve_gemini_key`, `call_vision_gemini`, `advise_reencadre`, `REENCADRE_PROMPT`.
- [ ] **Step 4: Correr y verificar GREEN** (tests de Task 1 siguen verdes).
- [ ] **Step 5: Commit.** `git commit -m "feat(reencadre): advisor visión Gemini (banco de claves, fallback, degradación)"`

---

### Task 3: Merge de cajas + full-frame static del solver + tests de regresión de invariantes (con citas §)

**Files:**
- Modify: `agents/reencadre_advisor_agent.py` (función `merge_advisor_boxes`)
- Modify: `agents/ken_burns_safe.py` (función nueva `full_frame_static_config`)
- Modify: `tests/test_ken_burns_safe.py` (tests de regresión nuevos)
- Modify: `tests/test_reencadre_advisor_agent.py` (tests de merge)

**Interfaces:**
- Consumes: Task 1 (advice canónico).
- Produces:
  - `merge_advisor_boxes(existing: List[Dict], advice: Optional[Dict], img_w: int, img_h: int) -> List[Dict]` — fusiona `probatory_boxes` como `{"type": "evidence", "x", "y", "w", "h", "label"}` validadas (dentro del bitmap, tamaño plausible, ya clampadas por parse_advice); dedupe contra `existing` por solapamiento >60% de área; preserva las cajas originales intactas. `advice=None` → devuelve `existing` sin tocar.
  - `full_frame_static_config(image_w: int, image_h: int, reason: str, duration_ms: Optional[int] = None) -> Dict` en `ken_burns_safe.py` — mismo shape que el bloque "baja_resolucion_estatica" de `build_pan_zoom_config` (`mode:"static"`, scale 1.0, foco 50/50, `fit:"cover"`, crop full frame, `protected_boxes: []`, `violations: []`, reason dado).

- [ ] **Step 1: Tests RED — merge** en `tests/test_reencadre_advisor_agent.py`:
  - `test_merge_preserves_existing_and_adds_evidence`: 2 cajas face + advice con 1 evidence → 3 cajas, faces intactas, nueva con `type=="evidence"`.
  - `test_merge_dedupes_overlapping_evidence`: evidence que solapa >60% una face existente → no se agrega.
  - `test_merge_advice_none_noop`: advice None → lista original idéntica.
- [ ] **Step 2: Tests RED — regresión de invariantes del solver** en `tests/test_ken_burns_safe.py` (nombres con la § de `references/reencadre-fotos.md`):
  - `test_invariante_crop_dentro_del_bitmap_toda_la_animacion` (§2, §4.1): para cfg zoom_in produced por `build_pan_zoom_config`, `visible_window` en `scale_start`, `scale_end` y `(start+end)/2` queda dentro del bitmap cover (left≥0, top≥0, right≤cover_w, bottom≤cover_h).
  - `test_invariante_cajas_intactas_toda_la_animacion` (§5 paso 2): con 3 protected_boxes, ninguna caja sale de la ventana en ninguno de los 21 muestreos entre scale_start y scale_end (`_violations_at(...) == []` para toda escala muestreada).
  - `test_invariante_estatico_honesto_cuando_proteccion_imposible` (§5): imagen 4:3 chica con cajas que fuerzan static → `mode=="static"` y crop == frame completo.
  - `test_full_frame_static_config_shape`: shape idéntico al branch baja_resolucion (comparar claves y valores fijos, reason custom).
- [ ] **Step 3: Correr y verificar RED** (`pytest tests/test_ken_burns_safe.py tests/test_reencadre_advisor_agent.py -v`): las invariantes ya se cumplen hoy → esos tests pasan directo; los de `merge_advisor_boxes` y `full_frame_static_config` fallan.
- [ ] **Step 4: Implementar** `merge_advisor_boxes` y `full_frame_static_config`.
- [ ] **Step 5: Correr y verificar GREEN** todos los archivos de test nombrados.
- [ ] **Step 6: Commit.** `git commit -m "feat(reencadre): merge de cajas probatorias + full_frame_static; tests de regresión de invariantes citando la teoría"`

---

### Task 4: Integración en `process_images_for_slide` (el advisor en el momento de producir)

**Files:**
- Modify: `agents/slide_generator_agent.py` (bloque `process_images_for_slide`, líneas ~486-613; call site ~856)
- Modify: `tests/test_slide_generator_agent.py`

**Interfaces:**
- Consumes: `advise_reencadre` (Task 2), `merge_advisor_boxes` (Task 3), `build_pan_zoom_config` y `full_frame_static_config` (Task 3).
- Produces:
  - `process_images_for_slide(..., headline: Optional[str] = None)` — nuevo kwarg al final.
  - Entre el paso "1b. Safe-Zone Solver" (`extract_protected_boxes`, ~línea 566) y la llamada a `build_pan_zoom_config` (~588): el bloque advisor (ver Step 3).
  - `pan_zoom_cfg["advisor"]` — resumen persistido: `{"status": "ok", "intent": ..., "n_evidence_boxes": int, "scale_cap": float|None, "forbidden_flags": [...]}` o `{"status": "failed"}` cuando `advise_reencadre` devolvió None con flag on (trazabilidad para QA del Task 5).

- [ ] **Step 1: Tests RED** en `tests/test_slide_generator_agent.py` (monkeypatch de `agents.slide_generator_agent.advise_reencadre`; instanciar el generador sin red, probar el bloque extraído como método propio `_apply_reencadre_advice(protected_boxes, advice, img_w, img_h, focal_x, focal_y, duration_ms) -> Tuple[List[Dict], Optional[float], Optional[Tuple[float,float]], Optional[Dict]]` para poder testearlo aislado):
  - `test_advisor_scale_cap_limita_desired_scale`: advice con `scale_cap=1.05` → cfg con `scale_end <= 1.05` (solver respeta techo; usar imagen 1600×900 con una caja face central).
  - `test_advisor_focus_hint_desplaza_foco_sin_faces`: advice `focus_hint=(30.0, 40.0)`, sin cajas → cfg `focus_x≈30`, `focus_y≈40` y `_violations_at` vacío en scale_end.
  - `test_advisor_forbidden_flags_fuerza_estatico_full_frame`: advice `forbidden_flags=["minors"]` sobre cfg que sería zoom_in → cfg final `mode=="static"`, crop == frame completo, `advisor.forbidden_flags==["minors"]`, `enable_kb` False.
  - `test_advisor_none_mantiene_comportamiento_actual`: advise → None, flag off → cfg bit a bit igual a sin advisor, y `"advisor" not in cfg`.
  - `test_advisor_failed_trazabilidad`: flag on + advise → None → cfg contiene `advisor == {"status": "failed"}`.
- [ ] **Step 2: Correr y verificar RED.** `pytest tests/test_slide_generator_agent.py -v`.
- [ ] **Step 3: Implementar** en `slide_generator_agent.py`:
  1. imports: `from .reencadre_advisor_agent import advise_reencadre, merge_advisor_boxes`; `from .ken_burns_safe import build_pan_zoom_config, pad_box as kb_pad_box, full_frame_static_config` (extender la línea 58).
  2. método `_apply_reencadre_advice` con la lógica: merge de cajas; hint del advisor gana sobre el focal geométrico (clamp 2–98); `desired_scale = advice["scale_cap"]` si existe (el solver ya aplica su propio default 1.18/1.10 cuando es None).
  3. En el bloque existente: `advice = advise_reencadre(raw_bytes, headline or article_title_disponible, img_w, img_h, protected_boxes)` — envuelto en `try/except Exception` → `advice=None` + warning. Después de `build_pan_zoom_config`: si `advice and advice["forbidden_flags"] and pan_zoom_cfg["mode"] != "static"` → `pan_zoom_cfg = full_frame_static_config(img_w or 1280, img_h or 720, "advisor_forbidden_flags_recorte_honesto", duration_ms)`. Attach del resumen `advisor`.
  4. Call site ~856: pasar `headline=` del título de la nota que el caller ya tiene (`article.get('title')` en el flujo `generate_slides...` ~964).
- [ ] **Step 4: Correr y verificar GREEN**: `pytest tests/test_slide_generator_agent.py tests/test_reencadre_advisor_agent.py tests/test_ken_burns_safe.py -v`.
- [ ] **Step 5: Commit.** `git commit -m "feat(reencadre): advisor editorial embebido en process_images_for_slide antes del solver"`

---

### Task 5: Trazabilidad en el gate QA pre-publicación

**Files:**
- Modify: `agents/qa_agent.py` (`audit_pre_publication`, ~línea 636+)
- Modify: `tests/test_qa_pre_publish_gate.py`

**Interfaces:**
- Consumes: `article["pan_zoom_config"]` (jsonb persistido por `save_pan_zoom_config`, que ahora incluye la clave `advisor` por cfg).
- Produces: nueva verificación 4 dentro de `audit_pre_publication` — para cada cfg en la lista:
  - `advisor.status == "failed"` → `add_issue("pan_zoom_config", "warning", "advisor de reencuadre falló (degradado)")`.
  - `advisor.forbidden_flags` no vacío → `add_issue("pan_zoom_config", "warning", f"flags de reencuadre: {flags} — recorte degradado a estático honesto")`.
  - Lista ausente/vacía (filas viejas, columna 42703) → sin issue (no error).

- [ ] **Step 1: Tests RED** en `tests/test_qa_pre_publish_gate.py`:
  - `test_qa_flags_advisor_forbidden`: cfg con forbidden_flags → issue severity 'warning', field 'pan_zoom_config'.
  - `test_qa_flags_advisor_failed`: advisor status failed → warning.
  - `test_qa_pan_zoom_missing_no_issue`: artículo sin clave `pan_zoom_config` → cero issues nuevas.
- [ ] **Step 2: Correr y verificar RED.** `pytest tests/test_qa_pre_publish_gate.py -v`.
- [ ] **Step 3: Implementar** la verificación 4. Verificar con grep que el caller del gate (flujo pre-publicación del orquestador) incluye la columna `pan_zoom_config` en el dict del artículo; si no, agregarla a ese select/fetch.
- [ ] **Step 4: Correr y verificar GREEN.** `pytest tests/test_qa_pre_publish_gate.py -v`.
- [ ] **Step 5: Commit.** `git commit -m "feat(qa): gate pre-publicación reporta banderas del advisor de reencuadre"`

---

### Task 6: Smoke en vivo, activación del flag y docs

**Files:**
- Create: `scripts/reencadre_advisor_smoke.py`
- Modify: `.env` (agregar `REENCADRE_ADVISOR_ENABLED=1` — solo tras aprobación explícita del socio humano)

**Interfaces:**
- Consumes: `advise_reencadre` (Task 2) con env real del repo.
- Produces: salida humana-legible para verificación visual.

- [ ] **Step 1:** Script CLI: toma URL de imagen + headline como args, fuerza flag on localmente, imprime el advice JSON formateado y (opcional `--boxes`) superpone las cajas en una copia `/tmp/advisor_boxes.jpg` para inspección visual. Sin credenciales hardcodeadas: usa `load_env_variables()`.
- [ ] **Step 2:** Ejecutar contra 2 fotos reales de notas recientes del storage de Supabase. Verificar manualmente que `probatory_boxes`/`scale_cap`/`rationale` son razonables contra la teoría (esto lo ve el socio humano, no pytest).
- [ ] **Step 3:** Con OK humano: agregar `REENCADRE_ADVISOR_ENABLED=1` a `.env`. Ciclo de pipeline siguiente: revisar en `articles.pan_zoom_config` que aparece `"advisor"` y en los logs que no hay warnings nuevos.
- [ ] **Step 4:** Commit del script + nota en AGENTS.md/docs del flag (`docs/superpowers/plans/2026-12-07-reencadre-advisor-pipeline.md` queda como registro). `.env` NO se commitea.

---

## Self-review (del plan contra el spec)

- Advisor en el loop antes del solver → Task 2 + 4. ✔
- JSON de 5 campos (`intent`, `probatory_boxes`, `emphasis`→`focus_hint`, `scale_cap`, `forbidden_flags`) → Task 1. ✔ (decisión: `emphasis` se materializa como `focus_hint` numérico; el texto queda en `rationale`)
- Solver manda sobre el advisor (invariantes duras) → Task 3 (regresión citando §) + Task 4 (cap y static por flags). ✔
- Modo degradado nunca bloquea publicación → Task 2 (`None` en toda falla) + Task 4 (try/except + cfg idéctico sin advisor). ✔
- Persistencia `pan_zoom_config.advisor` → Task 4. ✔
- QA gate con banderas → Task 5. ✔
- Auditor diario opcional → explícitamente fuera de este plan (el spec lo marca opcional; se planeará aparte si el socio lo pide). ✔
