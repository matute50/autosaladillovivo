# Review en frío: cierre oracional por tramo (2026-12-08)

Auditado sin heredar el framing del Executor: diff completo releído desde
`git diff` (utils/tts_normalizer.py, utils/ssml_builder.py, tests/tts/test_tts_normalizer.py)
contra el spec `docs/superpowers/specs/2026-12-08-tramo-closing-punctuation-design.md`.

## Checklist

- [x] Cambio completo leído de cero (diff verbatim + funciones circundas del archivo).
- [x] Hallazgos verificados contra fuente primaria (no contra memoria):
  - `agents/ai_rewriter_agent.py:953` → `validate_parts` ANTES del join de :962. Confirmado leyendo el bloque.
  - `utils/gemini_tts_rotator.py:399` → la síntesis pasa por `repair_parts`, no directo a `validate_parts`. Confirmado con grep.
- [x] Spec en archivo existe y el código coincide (los 5 puntos de aplicación están los 5).
- [x] Edge cases del spec tratados: etiqueta final (insertar ANTES), coma/punto-y-coma final
  (reemplazo), ya cerrado (noop), vacío (noop), etiqueta intermedia (intacta), tag vetada
  caída en repair (cierre posterior).
- [x] Sin regresión en reglas de preservación: no se tocó contrato `srcDoc`+`sandbox`,
  timeouts, filtros de imágenes ni pausa de promo. Solo modelos free involucrados.
- [x] Import circular verificado: `tts_normalizer` no importa `ssml_builder`; probe runtime
  `from utils.ssml_builder import build_gemini_prompt` OK.
- [x] Tests corridos de verdad: `219 passed` (incluye 9 nuevos de
  TestEnsureClosingPunctuation). `18 failed` son exactamente el set preexistente de
  entorno (5 test_gemini_first_engine_policy + 12 test_gemini_tts_rotator + 1
  test_quota_isolation) — probado corriendo HEAD con `git stash`: mismos 18 + 6 PIL.
- [x] E2E con texto real de producción (tramos de la nota 1375): join sin costuras
  abiertas, wire con fonética rioplatense y cierre con punto final.

## Hallazgos del pase de revisión

- **Important (corregido en este mismo pase):** `repair_parts` re-stripeaba tags vetadas
  DESPUÉS del cierre de `validate_parts`; una etiqueta vetada pegada al final reabría el
  tramo justo antes de sintetizar (es la ruta que usa el rotador). Fix: cierre defensivo
  en el `out.append` de `repair_parts` + test dedicado.
- **Minor (corregido):** import funcional dentro de `build_gemini_prompt` → movido al
  encabezado del módulo (sin ciclo).
- **Minor (corregido):** aserción original con regex `[a-z]\s+[A-Z]` daba falsos positivos
  con nombres propios ("El Concejo", "Ana Rapanelli"); reemplazada por aserción
  por-tramo (cada parte cierra ⇒ costura imposible), que es la invariant correcta.
- **Minor (documentado, no bloquea):** venv del host roto (python 3.14 de Hermes con
  site-packages 3.12 → PIL._imaging/pydantic_core/google-genai). No es deuda de este
  cambio pero deja 24 tests locales sin correr; merece reparación aparte.

```
REVIEWER VERDICT: cierre oracional por tramo (run-on seams TTS)
--------------------------------
Verdict:   PASS
Critical:  ninguno
Important: repair_parts reabría tramos tras dropping de tags (utils/tts_normalizer.py:694)
           — corregido en el mismo pase con test dedicado.
Minor:     import local → top-level (ssml_builder.py:10); aserción regex → por-tramo
           (tests); venv host 3.14/3.12 roto, documentado en el spec.
Justif:    invariant verificada en las 5 rutas de partes + alambre, tests verdes (219)
           y fallas restantes demostradas preexistentes contra HEAD limpio.
--------------------------------
```
