# Reviewer Verdict — Optimizaciones Gemini 3.8 Flash TTS (2026-12-07)

Modo: protocolo determinista interno (`NO_CLI_AVAILABLE`: sin claude/codex/opencode instalados).
Spec base: `docs/superpowers/specs/2026-12-07-gemini-tts-optimizations-design.md`.
Diff auditado en frío: `git diff f2653bd..HEAD` (5 commits: 4f8d134, 8731578, fe0514e, 0eebb56, 426d067).

## Checklist (rellenada)

### Disciplina de revisión en frío
- [x] Cambio leído de cero desde el diff (`git diff f2653bd..426d067`), no desde el resumen del Executor.
- [x] Hallazgos verificados contra fuente primaria (probe end-to-end real en `probe_ipa_e2e.py` + suite pytest).
- [x] Spec existe en archivo. **Hallazgo Important:** estaba sin commitear → corregido en el mismo pase.

### Chequeo de spec
- [x] Objetivos 1–5 implementados; desviaciones documentadas en §7 del spec (rulings), no escondidas.
- [x] Edge cases tratados: falsos positivos de `/.../` (fechas/fracciones), retrocompatibilidad singular/plural, clave `gruñido` inservible por `_strip_accents` (se agregó `grunido`), restauración de `asombro → gasp` borrada por accidente.
- [ ] Síntesis multi-hablante real: diferida con ruling explícito (wire 3.8: un voice por speech_config).

### Chequeo de regresión
- [x] Suite completa: **332 passed** (`tests/`) y **176 passed** (`tests/tts/` con test e2e IPA); salida leída, no supuesta.
- [x] Cadena de fallbacks intacta (no-objetivo §2 respetado en el diff).
- [x] `MAX_VOCAL_TAGS_PER_NEWS = 2` intacto.
- [x] Contrato `srcDoc`+`sandbox`+`--legacy-peer-deps` y pipeline de slides: sin cambios en el diff.
- [x] Sin modelos pagados: no se spawneó ningún CLI; las verificaciones son locales.

### Chequeo de verificación
- [x] RED observado antes de GREEN en cada micro-tarea (salidas de pytest leídas: 2 failed → 3 passed; 1 failed → passed).
- [x] Comportamiento end-to-end probado con evidencia real: `normalize_text → build_gemini_prompt → _interactions_body` preserva `/bos'kes/`, `/saɾaˈðiʝo/` y `\|mm-hmm\|`; la fonética sigue aspirando el texto común (`Cuidemohs`).
- [x] Fallo inicial de `test_prosody_fixes.py` diagnosticado (tags legacy `sigh`/`laugh` eliminados del whitelist) y corregido en la causa, no parcheado el síntoma.

## Verdict Card

```
REVIEWER VERDICT: Gemini 3.8 TTS — 5 oportunidades (tags, IPA, cast, conversacional)
--------------------------------
Verdict:   PASS
Critical:  ninguno.
Important: (1) spec sin commitear — corregido; (2) tests/tts/test_gemini_vocal_tags.py:
    traducciones con ñ inútiles por _strip_accents — corregido (grunido);
    (3) asombro→gasp borrado por accidente — restaurado;
    (4) tests/test_slide_image_analysis.py huérfano del task reencuadre — conmutado.
Minor:     smoke de síntesis real con tags nuevos pendiente por quota (se sugiere
    TTS_LITE_MODEL_DEFAULT); IPA aún no usado desde el glosario (tarea editorial);
    multi-hablante diferido con ruling; Pyright marca reportMissingImports en
    tests/tts/* (LSP, no runtime: pytest resuelve los imports desde la raíz).
Justif:    Diff coincide con el spec más rulings explícitos; toda afirmación está
    respaldada por salidas de pytest y probes end-to-end leídos en frío.
--------------------------------
```
