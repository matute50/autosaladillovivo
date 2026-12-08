# Plan: wiring multipart por tramo (estilo real del redactor → wire Gemini)

Fecha: 2026-12-08 · Framework: Superpowers (brainstorm → plan → TDD → review en frío)

## Hallazgo raíz (verificado en código)

- `AiRewriterAgent` produce `narracion_parts` (2-3 tramos con `speech_metadata.style`) y los
  fusiona en `contenido_ia` (`agents/ai_rewriter_agent.py:962`). El orquestrador los conserva
  (`agents/orchestrator_agent.py:334 art.update(ai_data)`).
- PERO ninguna ruta de síntesis los usa: `synthesize_parts()` existe y está testada en
  `utils/gemini_tts_rotator.py:375` (unario, N tramos con su estilo sobre el mismo voice_id),
  y nadie la llama desde producción. Ambas rutas aplanan a `synthesize(text, STYLE_BOLETIN)`
  (`agents/audio_generator_agent.py:417`, `agents/slide_generator_agent.py:400`).
- Consecuencia: los tramos con progresión emocional (gancho → desarrollo → cierre) y sus
  estilos (`STYLE_ALERTA/COMUNITARIA/RURAL/CIERRE`) se pierden; la locución sale monótona.

## Micro-tareas (RED → GREEN)

1. **Helper `build_gemini_parts(narracion_parts)`** en `utils/ssml_builder.py`: arma el wire
   por tramo (cada text pasa por `build_gemini_prompt` → tag SOUL + fonética + cierre oracional;
   style ausente → `STYLE_BOLETIN`). Test dedicado.
2. **`audio_generator_agent`**: `text_to_speech(..., narration_parts=None, tono=None)`; rama
   Gemini usa `synthesize_parts(wire_parts, tono=...)` si hay tramos, si no queda mono exacto
   como hoy. `process_article_audio(..., narration_parts=None, tono=None)`: adapta cada tramo
   con `adapt_text_for_tts(final_pause=último)` y propaga. Fallbacks (Rime/Edge/gTTS) siguen
   con el texto unido adaptado → comportamiento idéntico sin tramos.
3. **`slide_generator_agent`**: misma propagación en `text_to_speech_rioplatense` /
   `synthesize_audio_with_qa` / `process_article_slide` (solo afecta when slide sintetiza
   porque no vino `audio_url`).
4. **`orchestrator_agent`**: pasa `narration_parts=art.get('narracion_parts')` y
   `tono=art.get('tono')` a audio y slide.
5. **Persistencia**: `storage_agent` guarda los tramos compactados como STRING JSON en la
   columna existente `body_voice_tuning` (funciona tanto si es `jsonb` como `text`).
   Helper `resolve_article_parts(article)` en `utils/tts_normalizer.py` los lee de vuelta
   (para scripts de regeneración).
6. **Prompt redactor (capa de origen)**: regla dura en `constants/voice_directing.py`
   (REDACTOR_JSON_RULES b) y en el JSON de ejemplo de `agents/ai_rewriter_agent.py`:
   cada `text` de tramo DEBE cerrar con signo oracional (`. ! ? ...`). Complementa el
   fix ya commiteado (cierre en gate + alambre).
7. **Higiene**: `requirements.txt` + `google-genai==3.6.1` (instalado pero ausente del
   manifest); `.gitignore` + `/scratch/`; `~/.hermes/scripts/saladillo_pipeline.sh` sanitiza
   `PYTHONPATH`/`PYTHONHOME` (la contaminación del entorno Hermes enmascara paquetes del
   `.venv` y puede tumbar el motor Gemini).
8. **Gate**: suite completa con `env -u PYTHONPATH .venv/bin/python -m pytest` (gate correcto
   según skill repo-sync).
9. **Reviewer en frío** (fable-advisor, NO_CLI_AVAILABLE → protocolo determinista): checklist
   + verdict card a `docs/superpowers/reviews/`.
10. Commit → push GitHub → `vercel deploy --prod` → verificación.

## Rulings autónomos

- Multipart solo cuando el rewriter proveyó tramos válidos; sin magic splitting dentro de los
  agents de síntesis (el fallback determinista vive en el rewriter). Menos sorpresas.
- No se toca el ensamblado cuerpo + 1s silencio + promo ni la selección determinística de
  frase institucional (contrato intacto).
- Mono path queda byte-exacto cuando no hay tramos (fallback de respaldo intacto).
- Persistencia en `body_voice_tuning` como string JSON (columna ya existe en Supabase,
  actualmente NULL) — cero DDL.
- Regeneradores viejos (`scripts/regenerate_recent_audio.py`) sin cambios de comportamiento
  obligatorio: usan mono salvo que `resolve_article_parts` encuentre tramos persistidos.

## Criterio de terminación

- Tests nuevos verdes + suites TTS/QA/rewriter verdes con gate limpio.
- Verdict card PASS del Reviewer.
- Push a origin/main y deploy Ready en Vercel.
- Evidencia en el siguiente ciclo real del pipeline (log `MULTIPARTE` o wire con estilos).
