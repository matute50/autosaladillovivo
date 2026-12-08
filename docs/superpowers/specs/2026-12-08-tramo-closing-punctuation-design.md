# Spec: cierre oracional por tramo (costuras run-on en locución)

Fecha: 2026-12-08 · Área: redacción → TTS Gemini 3.8

## Problema (evidencia de producción)

Notas publicadas 1373, 1374 y 1375 muestran oraciones pegadas entre tramos:

- `…estacionamiento de camiones La norma actual…` (1375)
- `…documental Volver al abrazo Participaron…` (1374)

El motor Gemini 3.8 Flash TTS no tiene `<break>`; infiere cadencia, respiración
y descenso tonal **únicamente de la puntuación oracional**. Un tramo sin signo
final deja la entonación suspendida y el empalme con el siguiente suena acorrado.

## Causa raíz

`agents/ai_rewriter_agent.py` arma `final_contenido = " ".join(p['text'] for p in narracion_parts)`
(~línea 962). Los tramos que devuelve el LLM suelen terminar sin punto (el prompt
lo pide, el modelo lo olvida) y `validate_parts` no los cerraba → join con costura abierta
que se propaga a lo publicado y a lo locutado.

## Diseño elegido

Helper único `ensure_closing_punctuation(text)` en `utils/tts_normalizer.py`:

- Inserta `.` antes de cualquier **etiqueta vocal final** (`<short pause>`, etc.),
  no después (si no, la etiqueta quedaría fuera del cierre o el punto se traga el respiro).
- Tramo terminado en `,` `;` `:` → se reemplaza por `.`.
- Tramo ya cerrado (`. ! ? …`) o vacío → intacto.

Puntos de aplicación (defensa en profundidad, capa de partes + alambre):

1. `validate_parts` (ruta principal del redactor, vía `ai_rewriter_agent.py:953`)
2. `normalize_parts` (uso interno del TTS)
3. `build_parts_from_text` (fallback determinista, ambas ramas)
4. `repair_parts` (cierre **después** del sub de tags vetadas: si la etiqueta caída
   estaba pegada al final, el tramo volvería a quedar abierto)
5. `utils/ssml_builder.build_gemini_prompt` (garantía de último mil en el wire)

## Alternativas descartadas

- **Arreglar solo el join del redactor:** no cubre `repair_parts` ni textos que llegan
  por otras rutas; el gate seguiría validando tramos abiertos.
- **Insertar pausas fijas SSML:** Gemini TTS no soporta `<break>`; va contra el enfoque
  de prosodia inferida de la primera optimización (spec 2026-12-07).
- **Regex de costuras en el join** (`minúscula + espacio + Mayúscula`): falsos positivos
  con nombres propios ("Ana Rapanelli", "El Concejo"). La aserción correcta es
  por-tramo (cada parte cierra ⇒ ninguna costura puede quedar abierta).

## Tests

`tests/tts/test_tts_normalizer.py::TestEnsureClosingPunctuation` (9 casos):
cierre simple, ya-cerrados, coma final, coma+etiqueta, etiqueta intermedia intacta,
vacío, validación por tramo, fallback desde texto, repair con tag final vetada.

Validación e2e con los tramos reales de la nota 1375: las 4 costuras tramo→tramo
quedan cerradas y el wire final cierra con entonación descendente.

## Nota de entorno (preexistente, no introducida por este cambio)

En este host `.venv/bin/python` resuelve contra un intérprete 3.14 de Hermes con
site-packages 3.12: las extensiones binarias (`PIL._imaging`, `pydantic_core`,
import de `google-genai`) fallan. Provocado contra HEAD limpio: 18 tests
(rotator/quota/policy) + 6 (slide_generator PIL) fallan igual sin este diff.
Todo lo puro-Python del gate (144+ tests) corre verde.
