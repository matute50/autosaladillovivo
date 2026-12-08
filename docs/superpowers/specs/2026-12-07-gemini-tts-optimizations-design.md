# Especificación de Diseño: Optimización y Alineación Técnica de Gemini 3.8 Flash TTS

**Fecha:** 2026-12-07  
**Estado:** Propuesta de Diseño (Brainstorming / Spec)  
**Módulos afectados:** `constants/voice_directing.py`, `utils/tts_normalizer.py`, `utils/ssml_builder.py`, `utils/voice_cast.py`, `tests/tts/`  

---

## 1. Contexto e Intención

Integrar la especificación técnica completa de la documentación oficial de **Gemini 3.8 Flash TTS** en el pipeline de generación de audio de Saladillo Vivo. La meta es enriquecer las capacidades de dirección vocal y prosodia, manteniendo al 100% la inmunidad del texto ante distorsiones fonéticas y garantizando cero regresiones en los audios de producción.

---

## 2. Objetivos y No-Objetivos

### Objetivos
1. **Ampliación de etiquetas vocales oficiales:** Incorporar la lista completa de tags emocionales/físicos soportados por Gemini 3.8 (`sighs`, `whispers`, `laughter`, `throat-clearing`, `cough`, `yawn`, `giggle`, `snicker`, `groan`, `exhales`, `heavy breath`, `pant`, `argh`).
2. **Protección de la notación IPA (`/.../`):** Garantizar que expresiones en representación fonética internacional para topónimos locales (ej. `/sala'ðiʝo/`) se preserven mediante placeholders aislados antes de aplicar normalizaciones o la fonética rioplatense.
3. **Mapeo de traducciones vocales en español:** Permitir que los redactores/rewriters usen marcas como `<suspiro>`, `<risa>`, `<bostezo>`, `<carraspeo>`, `<susurro>` que el normalizador traducirá automáticamente a sus equivalentes oficiales en inglés.
4. **Resguardo estricto por Placeholders:** Asegurar que el mecanismo de aislamiento por placeholders (`__VTAG_x__` y `__IPA_x__`) en `ssml_builder.py` y `tts_normalizer.py` evite que la regla de debuccalización/aspiración de /S/ corrompa etiquetas con 's' (como `whispers` o `sighs`).
5. **Estructura para Voice Design y Diálogos:** Extender `constants/voice_directing.py` y `utils/voice_cast.py` para admitir `voice_id` personalizados y sintaxis conversacional con backchanneling (`|...|`).

### No-Objetivos
- No alterar la cadena de fallbacks (Rime -> Edge TTS -> gTTS).
- No eliminar el límite de seguridad `MAX_VOCAL_TAGS_PER_NEWS = 2` por noticia.
- No alterar las voces ni el comportamiento por defecto si no hay etiquetas en el texto input.

---

## 3. Arquitectura y Cambios Detallados

### A. Módulo `constants/voice_directing.py`
- Extender `ALLOWED_VOCAL_TAGS` con:
  `"short pause"`, `"long pause"`, `"breath"`, `"heavy breath"`, `"exhales"`, `"pant"`, `"sighs"`, `"chuckles"`, `"laughter"`, `"giggle"`, `"snicker"`, `"throat-clearing"`, `"cough"`, `"argh"`, `"groan"`, `"yawn"`, `"whispers"`
- Mantener `MAX_VOCAL_TAGS_PER_NEWS = 2` para evitar sobrecargar la locución.

### B. Módulo `utils/tts_normalizer.py`
- Extender `VOCAL_TAG_TRANSLATIONS` con mapeos en español:
  - `"suspiro"` / `"suspiros"` → `"sighs"`
  - `"susurro"` / `"susurros"` → `"whispers"`
  - `"risa"` / `"carcajada"` → `"laughter"`
  - `"risita"` → `"giggle"` / `"chuckles"`
  - `"carraspeo"` / `"tos"` → `"throat-clearing"` / `"cough"`
  - `"bostezo"` → `"yawn"`
  - `"queja"` / `"gruñido"` → `"groan"` / `"argh"`
- Agregar expresión regular de detección de notación IPA (`IPA_RE = re.compile(r"/[^/\n]{2,30}/")`) para abstraer secuencias fonéticas durante la limpieza de caracteres especiales.

### C. Módulo `utils/ssml_builder.py`
- Actualizar `build_gemini_prompt()` para:
  1. Extraer y convertir a placeholder tanto las etiquetas vocales `ALLOWED_VOCAL_TAGS` como los bloques `/IPA/`.
  2. Aplicar la transformación de ortografía/fonética rioplatense sobre el texto libre.
  3. Restaurar los placeholders intactos.
  4. Limpiar cualquier etiqueta `<...>` residual no autorizada o malformada.

### D. Módulo `utils/voice_cast.py`
- Soporte transparente para `voice_id` personalizados en la configuración del casting, manteniendo el fallback a prebuilt voices (`kore`, `algenib`, `puck`).

---

## 4. Plan de Pruebas (TDD RED-GREEN-REFACTOR)

1. `tests/tts/test_gemini_vocal_tags.py`:
   - Test de traducción de etiquetas en español (`<suspiro>` → `<sighs>`).
   - Test de protección por placeholder contra debuccalización de 's' (ej. `<whispers>` no debe convertirse en `<whihperh>`).
   - Test de límite máximo `MAX_VOCAL_TAGS_PER_NEWS`.
2. `tests/tts/test_ipa_pronunciation.py`:
   - Test de preservación de anotación `/IPA/` intacta a través de la normalización y el builder.
3. `tests/tts/test_voice_directing.py`:
   - Test de validación de `voice_id` y compatibilidad con `build_gemini_prompt`.

---

## 5. Matriz de Enfoques Aislados

| Enfoque | Pros | Contras | Selección |
|---|---|---|---|
| **Opción A: Cambios progresivos por capas con TDD (Recomendado)** | Cero riesgo de regresión, cada tag y regla probada individualmente con unit tests antes de tocar producción. | Requiere ejecutar suite de tests por micro-tarea. | **SÍ** |
| **Opción B: Reescritura masiva de normalizadores** | Rápido de escribir en un solo pase. | Alto riesgo de romper normalizaciones complejas de fechas, números y números ordinales. | NO |

---

## 6. Aprobaciones
- **Advisor:** Asistente (Fable / Superpowers)
- **Humano:** Aprobado (`adelante`, 2026-12-07).

---

## 7. Rulings de desviación (documentadas en la revisión en frío)

- **§3-B (ubicación del mapa):** `VOCAL_TAG_TRANSLATIONS` vive en `constants/voice_directing.py` (única fuente de verdad) y ahí se extendió; `utils/tts_normalizer.py` solo la importa. Sin cambio de módulo.
- **§3-B/C (IPA):** La detección se implementó como `IPA_BLOCK_RE` + heurística `looks_like_ipa()` en `constants/voice_directing.py`, no un `IPA_RE` plano, para evitar falsos positivos (fracciones y fechas tipo `20/30`). La protección se aplica en `build_gemini_prompt`. Se verificó empíricamente que `normalize_text()` preserva los bloques IPA (no existe sanitizador que borre caracteres fonéticos), y el recorrido completo quedó testeado en `tests/tts/test_ipa_pronunciation.py`.
- **§3-A (plural vs singular):** Se incorporaron los plurales oficiales (`sighs`, `whispers`, `laughter`…) manteniendo los singulares legacy (`sigh`, `laugh`, `chuckle`, `tsk`, `gasp`) porque tests y artículos de producción ya los usan; `chuckles` del spec se resolvió como `chuckle` (forma medida localmente).
- **§4 (nombres de archivos):** `test_phonetic_tag_protection.py` y `test_gemini_voice_cast_and_conversational.py` cumplen lo de §4-1 y §4-3; `test_ipa_pronunciation.py` quedó con el nombre del spec. El límite `MAX_VOCAL_TAGS_PER_NEWS` está cubierto por los tests de `validate_parts` en `test_tts_normalizer.py` (~líneas 195–224).
- **Objetivo 5 (multi-hablante):** Los backchannels `\|...\|` se preservan de punta a punta (testeado). La síntesis multi-hablante real (dos voces casteadas en una misma llamada) queda diferida: el wire multipart de 3.8 usa un solo `voice` por `speech_config`.
- **Transparencia ADEPA:** sigue pendiente de criterio editorial (lugar en el sitio: footer/términos). No bloquea el gate de código.
