# Reviewer Review — Wiring multipart por tramo (2026-12-08)

Auditoría en frío (protocolo determinista interno: sin CLI claude/codex/opencode disponible).
El diff completo se releyó de cero desde `git diff` (451 líneas) sin confiar en el resumen
del Executor; cada hallazgo se verificó contra la fuente primaria (firma real de
`synthesize_parts`, cuerpo de `repair_parts`, `_estructura_y_respiracion`, select strings,
`art.update(ai_data)`).

## Hallazgos y resolución

1. **IMPORTANTE → corregido en el pase**: los SELECT de los regeneradores no pedían
   `body_voice_tuning`, así que `resolve_article_parts(row)` devolvía `None` siempre →
   wiring muerto en regeneración. Fix: columna agregada en
   `scripts/regenerar_slides.py:48` y `scripts/regenerate_recent_audio.py:47`.
   (El fix original pedía también `tono`, que provocaba 400 `42703 column articles.tono
   does not exist`; verificado contra la API y retirado del SELECT. Roundtrip real de
   `body_voice_tuning` comprobado contra Supabase: JSON string escrito, releído idéntico,
   parseado por `resolve_article_parts`, limpiado a `[]`.)
2. **IMPORTANTE → corregido en el pase**: `repair_parts` preservaba tags whitelisted con
   `_TAG_RE` pero la línea siguiente borraba `<` y `>` sin condición → si el modelo viola
   el contrato e inyecta `<short pause>`, viajaba leído literal ("short pause") por el
   aire. El gate no tenía callers productivos hasta este wiring, así que el defecto
   nunca se había ejercitado. Fix: placeholders `__VKEEP__` en `utils/tts_normalizer.py`
   (repair_parts) + test de regresión
   `test_repair_parts_preserva_tags_whitelisted_con_angulos`.
3. **MINOR (no bloquea)**: la ruta mono de `AudioGeneratorAgent` manda `build_ssml(text)`
   a Gemini (preexistente, fuera de alcance; el multipart nuevo usa `build_gemini_prompt`,
   que es el formato correcto).
4. **MINOR (no bloquea)**: `DeprecationWarning: There is no current event loop` en
   `agents/audio_generator_agent.py:470` (preexistente).
5. **Verificado OK**: doble capa fonética en el path audio multipart
   (`adapt_text_for_tts` + `build_gemini_prompt`) es idéntica a la del mono actual — no es
   una aplicación duplicada de la misma transformación (son dos capas distintas, adapter ≠
   apply_rioplatense_phonetics). RIOP_LATENT_TAG es plaintext `[...]`: invisible al strip
   `[<>]` y a `_STAGE_DIR_RE` del gate. `art.update(ai_data)` (orchestrator:334) confirma
   que los tramos llegan vivos al pipeline. `synthesize_parts` existe con la firma usada
   (`parts, tono=`).

```
REVIEWER VERDICT: multipart-per-tramo-wiring
--------------------------------
Verdict:   PASS
Critical:  ninguno
Important: SELECT sin tono/body_voice_tuning (2 scripts) y strip de ángulos sobre tags
           whitelisted en repair_parts — AMBOS corregidos en este mismo pase, con test.
Minor:     build_ssml en la ruta mono del audio agent (preexistente); DeprecationWarning
           asyncio audio_generator_agent.py:470; gate nunca ejercitado antes (ahora sí).
Justif:    Diff releído de cero contra fuentes primarias; los dos defectos hallados fueron
           corregidos y el suite completo quedó 353 passed con el gate correcto del repo.
--------------------------------
```
