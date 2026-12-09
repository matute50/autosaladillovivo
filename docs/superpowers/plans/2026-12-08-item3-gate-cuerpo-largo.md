# Item 3 · Gate duro de longitud del cuerpo (QA-Paso3)

**Fecha:** 2026-12-08 (implementación) · **Framework:** Superpowers + Fable Advisor (Executor/Advisor/Reviewer)
**Ítem del backlog:** `docs/MEJORAS-2026-12-08.md` → P1-3 "Límite de cuerpo es blando".

## Problema

QA solo *sugería* ≤110 palabras y el ciclo desatendido publicó una nota de 464 palabras
(ID 1376). Un cuerpo por encima del máximo de locución (≈45 s) degrada el audio y el slide,
pero no había gate que lo impidiera.

## Objetivo (verbatim del backlog)

> gate duro con reintento de re-rewrite para >150 palabras, con excepciones por categoría.

## Diseño (ruling del Advisor)

1. **Detector determinista compartido** en `qa_agent.py`, fuente única QA + orchestrator:
   - `HARD_BODY_WORD_LIMIT = 150`
   - `body_word_count(text)` → tokens `\w+` (incluye acentos y números).
   - `body_length_issue(body, categoria)` → `(severity, msg)` si supera el límite; `None` si no.
2. **Excepciones por categoría:** `LONG_BODY_EXEMPT_CATEGORIES`. Categoría exenta → `warning`
   (publicable con log); resto → `error` (bloqueante).
3. **Quitar la señal blanda duplicada:** `_body_is_radioworthy` deja de reportar `>150`
   (ahora lo decide el gate); conserva `wc < 60`. Así un mismo defecto no emite dos señales.
4. **Gate en las dos auditorías:**
   - `audit_rewritten_article`: issue `cuerpo_largo` (pre-publicación, dispara reintento).
   - `audit_published_article`: issue `cuerpo_largo` (visibilidad post-publicación). NO reparable
     por `RepairLoop` (el cuerpo está acoplado a audio/slide) → decisión editorial manual.
5. **Orchestrator `_qa_paso3_audit_and_gate`:** `idioma` y `cuerpo_largo` comparten **UN solo
   reintento** con las directivas combinadas (`force_espanol` y/o `force_breve`). Si el issue
   persiste o el reintento es rechazado por el filtro editorial → NO se publica y el draft se
   descuelga con el motivo (`blocked_language` | `blocked_length`).
6. **`ai_rewriter_agent.create_prompt(force_breve=...)`:** preámbulo `REINTENTO OBLIGATORIO DE
   LONGITUD` (condensar a 80–110 palabras), **sin renumerar** las 5 directivas existentes.

## Alternativas evaluadas

- **Dos rewrites separados** (uno por idioma, otro por longitud): descartado — duplica el gasto
  de Gemini por nota y puede re-largar lo que el otro acorta. Se elige **un reintento combinado**.
- **Límite configurable por env:** no aplicado ahora; el backlog fija 150. Se puede derivar a
  config si aparece la necesidad.

## Edge cases tratados

- Reintento que traduce pero deja el cuerpo largo → queda `blocked_length` (correcto).
- Categoría exenta **solo baja la severidad**, nunca saltea la medición.
- `plan_repairs` (`agents/repair_agent.py`) no incluye `cuerpo_largo` en `_FIELD_ACTIONS` → no
  planifica reparación (no spam, no gasta ledger); queda visible vía `skipped_unreparable`.

## Reglas de preservación respetadas

- No se tocó el contrato `srcDoc` + `sandbox` + `--legacy-peer-deps`.
- No se relajó el filtro de imágenes ni la pausa de 1 s antes de la promo.
- Solo modelos free: ningún reintento introduce un tier de pago.

## Tests

`tests/test_body_length_gate.py` (25 tests): detector puro, gate en `audit_rewritten_article`
y `audit_published_article`, exemption por categoría (vía `monkeypatch`, sin poblar la lista),
reintento único combinado del orchestrator, motivos de bloqueo, y no-duplicación de señal.
