# Spec — gemini-3.8-flash-tts como motor de voz SIN EXCEPCIÓN

Fecha: 2026-12-01 · Executor: Hermes · Método: Superpowers + fable-advisor (sin CLI → protocolo
determinista: spec → TDD → Reviewer en frío)

## 1. Problema reportado

> "El pipeline está usando Edge TTS como primera opción en los audios de los slides. Siempre la
> primera opción debe ser gemini-3.8-flash-tts sin excepción."

## 2. Evidencia real (no interpretación)

- `.venv/bin/python3` + rotador real, texto corto, **una sola key viva (key_02, quota 1/10)**:
  - `synthesize(text)` sin style → `None`, log: `Gemini TTS: JSON multipart rechazado →
    tramo 1: speech_metadata.style ausente` → **cero llamadas a la API**.
  - `synthesize(text, style="formal news broadcast, authoritative")` → **96.428 bytes de audio
    real**, `HTTP 200`, `gemini-3.8-flash-tts`, voice `kore (prebuilt)`.
- `~/.hermes/logs/pipeline.log` (ciclos 07:40 y 08:31 de hoy): **6× por ciclo**
  `Gemini TTS: JSON multipart rechazado → tramo 1: speech_metadata.style ausente` seguido de
  `⚠️ Gemini TTS sin audio, intentando fallback Rime Coda...` y
  `⚠️ Rime TTS falló (400): Invalid argument: Invalid speaker: es-ar-tomasneural`.
  Resultado: la voz publicada sale del respaldo (Edge/gTTS), nunca de Gemini 3.8.
- `data/cycle_summary.json`: `audios_generados: 0` (el pipeline publica 6 audios igual).
- Salud de keys (1 dic): 9/10 VIVAS con cuota; o sea **Gemini no está roto: está siendo salteado**.

## 3. Causa raíz (3 defectos)

**A. El gate de normalización puede cambiar el motor.**
`tts_normalizer.validate_parts()` agrega los problemas de **style** sin distinguir severidad
(`problemas.extend(...)`), y al final hace `if not limpias or problemas: return [], problemas`.
Como `build_ssml()` emite `speech_metadata: {}` (style vacío) y el pipeline llama
`gemini_rotator.synthesize(prompt)` sin style, **todo request se rechaza localmente** con
`GEMINI_TTS_STRICT=0` (default). El gate nació para no gastar cuota en texto podrido; terminó
silenciando al motor principal.

**B. Rime recibe identificadores de Edge.**
`text_to_speech()` pasa `voice="es-AR-TomasNeural"` a `text_to_speech_rime()`, que la usa como
`speaker`. Rime Coda solo acepta `cielo`/`abril`/`solsticio` → 400 garantizado → el respaldo 2°
también está muerto y el audio cae en Edge/gTTS.

**C. Los logs mienten.**
El fallback loggea `✅ Edge TTS (principal)` y `voice: es-AR-TomasNeural`. El banner de
`complete_automation.py` dice "Audio: Edge-TTS / gTTS". Nadie ve que Gemini fue descartado.

## 4. Principios (los que definen el diseño)

1. **El motor principal es `gemini-3.8-flash-tts` sin excepción.** Ningún fallback puede elegirse
   sin que Gemini haya sido intentado de verdad (HTTP real), y eso debe quedar en el log.
2. **El gate de QA no decide el motor.** Su trabajo es *reparar* la carga útil (style ausente o
   inválido → preset válido de `constants/voice_directing.py`; texto → normalización
   determinista). Solo puede rechazar cuando **no hay texto sintetizable** o cuando el operador
   pide explícitamente el modo estricto viejo.
3. **Los fallbacks existen, pero se llaman respaldo** y solo entran por falla real de la API
   (401/403/404 cuota agotada, error de red, respuesta sin audio).
4. No se toca el contrato `srcDoc + sandbox` ni nada del front; no se hardcodean claves.

## 5. Alternativas evaluadas

| Opción | Idea | Veredicto |
|---|---|---|
| 1 | Que `build_ssml()` emita un style y el caller lo pase | ❌ Parchea un solo camino. El gate sigue pudiendo silenciar a Gemini por style inválido, y no cubre el camino de slides ni `synthesize_parts` de otros agentes. |
| 2 | Hacer que los problemas de style dejen de ser bloqueantes en `validate_parts` | ❌ Rompe `test_style_invalido_se_reemplaza_por_preset` y `test_parte_sin_texto_se_reporta`, que codifican a propósito la semántica estricta del QA. |
| 3 | **Modo `repair` en el rotador + garantías en el caller** | ✅ `validate_parts` queda intacto (QA intacto). El rotador, si el gate bloquea en modo no-strict, **repara** (`repair_parts`) y llama igual a la API. Knob `GEMINI_TTS_GATE=repair|enforce` para volver al behavior viejo. + fix de voces Rime + fix del camino de slides + logs honestos. |

## 6. Micro-tareas (RED → GREEN)

1. `tts_normalizer.repair_parts(partes, section)` — normaliza texto y **fija style** con
   `style_for_section()`; solo devuelve `[]` si no queda texto utilizable. (tests nuevos)
2. `GeminiTTSRotator.synthesize_parts` — si el gate bloquea y `GEMINI_TTS_GATE=repair` (default),
   reintenta con `repair_parts` y **llama a la API**; log explícito de qué se reparó.
   `GEMINI_TTS_GATE=enforce` conserva el rechazo (tests viejos intactos).
3. `AudioGeneratorAgent.text_to_speech` — Gemini 1° garantizado (si devuelve None sin haber
   llamado a la API por gate, se reintenta con gate reparado antes de cualquier respaldo);
   Rime **nunca** recibe voces Edge (usa su ciclo AR); logs `respaldo N/3`.
4. `SlideGeneratorAgent` — el audio de emergencia de un slide pasa por el rotador Gemini 3.8
   (con fonética rioplatense ya aplicada al texto) y Voxtral local queda como último recurso.
5. Suite completa `tests/` verde + `py_compile`.
6. dry-run real (`--once --dry-run`) y chequeo de que el log dice Gemini 3.8 y no "principal Edge".

## 7. Edge cases

- **Cuota diaria agotada** (10 req/día/key × ~10 keys): Gemini se intenta igual; si todas las
  keys están en 429, el fallback queda permitido pero el log debe decir
  `cuota Gemini agotada` (nunca "principal").
- **Style con identidad/geografía** (`voz masculina bonaerense de 42 años`): en `repair` se
  reemplaza por el preset de sección y **no se reenvía** la descripción (cuesta 400).
- **Texto vacío / sin partes**: `None` sin fallback (no hay nada que narrar).
- **`GEMINI_TTS_STRICT=1`**: comportamiento histórico intacto (gate rechaza antes de gastar cuota).
- **Voces**: el cast por slot (`data/voice_cast.json`) puede estar vacío → usa prebuilt (`kore`);
  no es un bloqueo, se reporta aparte.

## 8. Skills a reconciliar

`saladillo-vivo-tts-adapter` (hoy pregona Edge como destino), `saladillo-vivo-pipeline-ops`
(pitfall nuevo), `gemini-keys-bank-ops` (gate style ausente), `tts-rioplatense-phonetics`
(§9 motores), `saladillo-news-pipeline` (orden de motores en PASO 4).
