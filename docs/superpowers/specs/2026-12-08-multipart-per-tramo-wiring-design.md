# Spec — Wiring multipart por tramo hacia Gemini TTS (2026-12-08)

## Problema
El redactor ya produce `narracion_parts` (2–3 tramos con `speech_metadata.style`) pero la
síntesis Gemini los ignoraba: `text_to_speech` y `text_to_speech_rioplatense` sintetizaban
el texto completo con un único `STYLE_BOLETIN` estático. La dirección actoral por tramo
(ritmo/actitud del gancho vs. desarrollo vs. cierre) se perdía antes de llegar al modelo,
y `synthesize_parts` del rotador —construida para esto— no tenía ningún caller en producción.

## Diseño
1. **`utils/ssml_builder.py::build_gemini_parts(narracion_parts, default_style="")`**
   Equivalente por tramo de `build_gemini_prompt`: tag SOUL + fonética rioplatense + cierre
   oracional heredado. Style ausente → `STYLE_BOLETIN`. Salida: `[{"text": wire, "speech_metadata": {"style": ...}}]`.
2. **`utils/tts_normalizer.py::resolve_article_parts(article)`**
   Lee tramos desde un dict vivo (`narracion_parts`) o desde la fila DB
   (`body_voice_tuning`, string JSON compactado). Sin tramos válidos → `None` (mono intacto).
3. **`AudioGeneratorAgent`**: `process_article_audio` adapta cada tramo con
   `adapt_text_for_tts` (final_pause solo en el último) y los pasa a `text_to_speech`,
   que intenta `gemini_rotator.synthesize_parts(wire_parts, tono=...)` ANTES del mono.
   Si el multipart falla → reintento MONO de Gemini → recién ahí respaldos (Rime/Edge/gTTS).
   El motor principal nunca se saltea.
4. **`SlideGeneratorAgent`**: misma política en `text_to_speech_rioplatense` /
   `synthesize_audio_with_qa` / `process_article_slide`; fallback mono antes de Voxtral local.
5. **`OrchestratorAgent`**: propaga `art.get('narracion_parts')` y `art.get('tono')`
   (art viene de `art.update(ai_data)` del redactor, línea 334).
6. **Persistencia**: `storage_agent` guarda los tramos compactados
   `[{"text","style"}]` como string JSON en la columna existente `body_voice_tuning`.
   Funciona igual si la columna es `jsonb` o `text`.
7. **Regeneradores** (`scripts/regenerate_recent_audio.py`, `scripts/regenerar_slides.py`):
   consumen `resolve_article_parts(row)`; su SELECT trae `body_voice_tuning`.
   **La columna `tono` NO existe en Supabase** (verificado 2026-12-08 con GET: 42703):
   `row.get('tono')` devuelve `None` y `style_for_section` lo tolera; los estilos por tramo
   provienen del JSON persistido. Un SELECT con `tono` devolvería 400 y vaciaría el script.
8. **Prompt**: regla dura "CIERRE OBLIGATORIO POR TRAMO" en `REDACTOR_JSON_RULES` +
   ejemplos JSON con tramos cerrados.

## Edge cases tratados
- Multipart falla (cuota/formato) → mono Gemini reintenta, jamás respaldo secundario primero.
- Tramos con style ausente/inválido → preset boletín (gate `repair_parts` del rotador también repara).
- Sin `narracion_parts` (notas viejas) → comportamiento idéntico al anterior (mono).
- Tag whitelisted que el modelo inyecta a pesar del contrato → sobrevive CON ángulos
  (fix en `repair_parts`: placeholders `__VKEEP__` antes del strip de `[<>]`).
- `tono=None` → `style_for_section` lo trata como string vacío en la key, sin efecto.

## Gate de verificación
`env -u PYTHONPATH .venv/bin/python -m pytest tests/` verde completo (353 passed).
Tests nuevos: `tests/tts/test_gemini_parts_wiring.py` (8), preservación de tags en
`test_tts_normalizer.py` (1), más los previos de cierre oracional.
