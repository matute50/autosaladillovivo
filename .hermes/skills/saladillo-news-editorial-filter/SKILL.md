---
name: saladillo-news-editorial-filter
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [news, editorial, filter, saladillo, local, regional, argentina]
    related_skills: [tts-rioplatense-phonetics]
version: 1.0.0
description: Use when filtering news; enforces local/regional-only rules.
category: media
tags:
  - news
  - editorial
  - filter
  - saladillo
  - local-news
  - regional-news
  - argentina
---

# Saladillo Vivo — Filtro Editorial Estricto (Solo Local y Regional)

## When to Use

Usa esta skill cuando el pipeline de noticias de Saladillo Vivo necesite filtrar o clasificar noticias provenientes de scraping. Define las reglas editoriales estrictas para descartar contenido nacional e internacional y mantener únicamente noticias locales y regionales con prioridad jerárquica.

**Regla de oro:** Saladillo Vivo publica ÚNICAMENTE noticias de orden LOCAL primero, luego REGIONAL. Cualquier noticia de orden NACIONAL o INTERNACIONAL sin anclaje local/regional se descarta de inmediato.

---

## 1. Jerarquía de Prioridad Editorial

1. **LOCAL** (máxima prioridad): Noticias de Saladillo y sus parajes/localidades del partido.
   - Saladillo, Del Carril, Cazón, Polvaredas, Álvarez de Toledo, Saladillo Norte, Blaquier, La Barrancosa.

2. **REGIONAL** (segunda prioridad): Noticias de partidos vecinos y la Séptima Sección bonaerense.
   - Roque Pérez, 25 de Mayo, General Alvear, Las Flores, Lobos, Tapalqué, Bolívar, Azul, Olavarría, Navarro, Mercedes, San Miguel del Monte, Cañuelas, Chivilcoy, Bragado, Alberti, Suipacha, Norberto de la Riestra, Pedernales, Ernestina, Beguérie.

3. **NACIONAL / INTERNACIONAL** (DESCARTADA): Cualquier noticia sin anclaje local o regional.

---

## 2. Descalificadores Nacionales/Internacionales (lista exhaustiva)

### Política y líderes internacionales
- Países: Brasil, Rusia, Ucrania, Israel, Irán, Líbano, Venezuela, China, Taiwán, España, Francia, Alemania, Reino Unido, Estados Unidos, México, Colombia, Chile, Perú, Uruguay, Paraguay, Bolivia, Cuba, etc.
- Líderes: Trump, Biden, Putin, Zelenski, Netanyahu, Maduro, Xi Jinping, Bolsonaro, Lula, Macron, etc.
- Conflictos: Gaza, Hamás, Hezbollah, Ucrania, Siria, etc.
- Organismos: ONU, OTAN, FMI, Unión Europea, Banco Mundial.

### Política nacional argentina (sin anclaje local)
- Gobierno nacional, Casa Rosada, Senado de la Nación, Congreso Nacional, INDEC, economía nacional macro.
- Inflación nacional sin impacto local, deuda externa, presupuesto nacional, elecciones nacionales sin candidato local.
- Reformas nacionales (jubilatoria, laboral, fiscal) sin impacto local directo.

### Deportes nacionales sin jugador/equipo local
- Boca Juniors, River Plate, Superclásico, Selección Argentina (sin jugador local), Copa Libertadores, Champions League.
- Fútbol de Primera División (AFA) sin equipo/jugador saladillense.
- F1, NBA, tenis internacional sin jugador saladillense.

### Farándula y espectáculos nacionales
- Gran Hermano, Wanda Nara, L-Gante, Marcelo Tinelli, Susana Giménez, escándalos de famosos, Premios Martín Fierro.
- Reseñas de autos (test drive), lanzamientos comerciales nacionales.

### Temas recurrentes de portales locales que se disfrazan de noticias
- "Noticias municipales" (genéricas sin detalle específico).
- "About" / "Contacto" / páginas institucionales.
- Publicidad encubierta sin valor noticioso.

---

## 3. Reglas de Aplicación

### Filtro por Términos Locales (OR)
Una noticia se considera **local** si su título, texto o URL contiene al menos UNO de estos términos:
```
saladillo, del carril, cazón, polvaredas, álvarez de toledo, saladillo norte,
blaquier, barrancosa, roque pérez, 25 de mayo, general alvear, las flores,
lobos, tapalqué, bolívar, azul, olavarría, navarro, mercedes, san miguel del monte,
cañuelas, chivilcoy, bragado, alberti, suipacha, riestra, pedernales, ernestina,
intendente, municipalidad, comuna, CES, cooperativa eléctrica, hospital,
concejo deliberante, HCD, sociedad rural, defensa civil, bomberos voluntarios,
comisaría, CPR, patrulla rural, policía comunal, aeroclub, ruta 205, ruta 51,
huracán de saladillo, deportivo cazón, defensores de del carril, cuenca del salado
```

### Regla de Descalificación (AND/OR mejorada)
**La presencia de términos nacionales/internacionales descalifica LA NOTICIA SIEMPRE, sin excepción**, aunque contenga algún término local.

Excepción permitida: si la noticia menciona términos nacionales/internacionales **SOLO como contexto** para un hecho local (ej. "el intendente Salomón viaja a la Casa Rosada a gestionar obras"). En ese caso, debe verificar que el titular y el foco principal sea el hecho local.

### Doble Filtro
El filtro se aplica en **dos etapas**:

**Etapa 1 (Heurística local, en scraper):** Filtro rápido por keywords. Descarta lo obvio. Es el primer gate.

**Etapa 2 (IA, en AiRewriterAgent):** La IA reevalúa y rechaza cualquier noticia nacional/internacional que haya pasado el filtro heurístico. El campo `es_local_regional` del JSON de IA es el gate definitivo.

### Pitfalls de implementación
- **Descalificador en el TÍTULO = descarte incondicional**: una mención local incidental no "rescata" una noticia nacional (ej. una nota de Boca que menciona hinchada local se descarta igual). En el cuerpo, descalificar solo cuando los términos nacionales/internacionales superan en cantidad a las menciones locales.
- **El prompt de la IA nunca es suficiente**: aplicar post-procesamiento duro (strip de medios, clamp de palabras) sobre la salida de CADA proveedor Y del fallback heurístico. El prompt es soft; el código es la garantía.
- **`strip_media_mentions` queda duplicado** entre scraper y rewriter: todo cambio de regex se replica en ambos y se valida con la tabla de la sección 6 más casos de prosa temporal.
- **Regla nueva = prompt + código a la vez**: una directiva editorial que solo vive en el prompt se viola; una que solo vive en el código hace gastar tokens reescribiendo lo que igual se descarta.

---

## 4. Pseudocódigo de Referencia

```python
def is_local_or_regional_strict(title, text="", url="", section=None):
    """
    Versión estricta: descalifica SIEMPRE si hay términos nacionales/internacionales
    dominantes, incluso si hay menciones locales.
    """
    # 1. Normalizar texto
    combined = f"{title} {text[:600]} {url}".lower()
    combined_norm = normalize_text(combined)

    # 2. Verificar términos locales
    has_local = any(loc in combined_norm for loc in LOCAL_TERMS)
    if not has_local:
        return False, "Sin anclaje local/regional"

    # 3. Verificar descalificadores nacionales/internacionales
    # Si hay un descalificador en el TÍTULO, descartar siempre
    title_norm = normalize_text(title)
    for disq in NON_LOCAL_DISQUALIFIERS:
        if disq in title_norm:
            return False, f"Título con contenido nacional/internacional ({disq})"

    # 4. Si el descalificador solo aparece en el cuerpo (no en título):
    #    - Si el cuerpo NO tiene términos locales: descartar
    #    - Si el cuerpo SÍ tiene términos locales: aceptar SOLO si la noticia
    #      trata predominantemente del hecho local (verificar contexto)
    for disq in NON_LOCAL_DISQUALIFIERS:
        if disq in combined_norm:
            # Contar menciones locales vs. descalificadores en el texto completo
            local_count = sum(1 for loc in LOCAL_TERMS if loc in combined_norm)
            disq_count = sum(1 for d in NON_LOCAL_DISQUALIFIERS if d in combined_norm)
            if disq_count >= local_count:
                return False, f"Dominan términos nacionales/internacionales ({disq})"

    # 5. Verificar sección
    if section:
        s_norm = normalize_text(section)
        if any(bad in s_norm for bad in ['nacional', 'internacional', 'mundo', 'pais', 'espectaculo', 'farandula']):
            return False, f"Sección nacional/internacional: {section}"

    return True, "Local/Regional verificado"
```

---

## 5. Implementación en el Pipeline

### ScraperAgent (Etapa 1 - Heurística)
En `agents/scraper_agent.py`:
- La función `is_local_or_regional()` debe implementar el pseudocódigo estricto.
- Los `NON_LOCAL_DISQUALIFIERS` deben ser exhaustivos y cubrir los términos de la sección 2.
- Cualquier URL que contenga `/nacional/`, `/internacional/`, `/mundo/`, `/el-pais/`, etc. se descarta de inmediato.

### AiRewriterAgent (Etapa 2 - IA)
En `agents/ai_rewriter_agent.py`:
- El prompt del LLM ya contiene las directivas del filtro editorial. Debe verificar:
  - El LLM responde `es_local_regional: false` para noticias nacionales/internacionales.
  - El pipeline descarta artículos con `es_local_regional: false`.
- Si la IA no puede determinarlo, el fallback debe ser conservador y descartar.

---

## 6. Validación Rápida

Verificar con estos casos de prueba:

| Entrada | Resultado esperado |
|---|---|
| "Boca le ganó 1-0 a River en un Superclásico caliente" | DESCARTADA |
| "El intendente Salomón anuncia nuevas obras en Saladillo" | ACEPTADA (local) |
| "WhatsApp prueba una de sus funciones más pedidas" | DESCARTADA |
| "Harry Kane ganó el Balón de Oro 2026" | DESCARTADA |
| "Corte de luz en Saladillo para mañana" | ACEPTADA (local) |
| "Reunión de trabajo en la Escuela Técnica sobre el proyecto del Tren Solar" | ACEPTADA (local) |
| "Bomberos de Del Carril celebró 42 años" | ACEPTADA (local) |
| "Las cinco claves de las elecciones en EE.UU." | DESCARTADA |
| "LULA: EL ETERNO GLADIADOR EN DEFENSA DE LOS SECTORES" | DESCARTADA |
| "La Escuela 38 de Saladillo inauguró el espacio Patios para Armar" | ACEPTADA (local) |
| "Kimi Antonelli, el chico prodigio que conquistó la F1" | DESCARTADA |
| "El casamiento de Lali Espósito y Pedro Rosemblat" | DESCARTADA |
| "El Gobierno nacional anunció un nuevo paquete de medidas" | DESCARTADA |
| "Registro de lluvias en Saladillo y la región" | ACEPTADA (local) |

---

## 7. Reglas de Contenido Prohibido (Títulos y Locución)

### 7.0 Límites de palabras en títulos
- **`titulo_gancho_imagen`** (el texto que aparece sobre la miniatura de la noticia): **máximo 14 palabras, completo y coherente**. El frontend muestra hasta 3 líneas (`line-clamp-3`) sin cortar. El QA y el rewriter deben garantizar ambos límites simultáneamente.
- **`titulo_radial`** (el titular para locución): **máximo 12 palabras**. El `AiRewriterAgent` aplica clamping en dos puntos: tras mapear las claves del LLM y al final antes de devolver. El QA valida por conteo de palabras (`len(title.split()) <= 12`), nunca por caracteres.
- Si se modifica uno de estos límites, hay que sincronizarlo en el agente, el QA y el frontend.

**Regla de coherencia del gancho (aplicar siempre, no solo límite de palabras):**
- El gancho debe ser un titular completo: sujeto + acción + complemento, o un sintagma nominal cerrado. Nunca una idea cortada a mitad.
- Prohibido cerrar en preposición, conjunción o artículo suelto. El conjunto `_DANGLING` está en `agents/qa_agent.py` y `agents/ai_rewriter_agent.py` — si se agrega un término a uno, agregarlo al otro en la misma sesión.
- El `_clamp_title_to_max_words` es solo fallback: busca el corte más limpio hacia atrás desde el límite, saltando palabras colgantes. La garantía primaria es el prompt: "REESCRIBIR condensando la idea, NUNCA truncar".
- El QA publica con warning si el gancho termina en una palabra del `_DANGLING` o excede 14 palabras (`_gancho_is_coherent` en `agents/qa_agent.py`, paso 2b del pipeline QA).

#### Workflow de 5 opciones creativas (implementado en `create_prompt`)

La LLM genera **exactamente 5 opciones** por noticia; el backend elige la mejor automáticamente. Este es el flujo obligatorio:

| Opción | Enfoque | Nota |
|---|---|---|
| 1 | **Paradoja / Contraste** | Resalta lo insólito o contradictorio del hecho real |
| 2 | **Juego de palabras / Creativo** | Doble sentido o metáfora visual sin perder rigor informativo |
| 3 | **Intriga / Pregunta de suspenso** | Despierta curiosidad por la consecuencia principal (intriga legítima, no clickbait) |
| 4 | **Acción ultra-corta** | 5–6 palabras máximo, verbo de acción directo e impactante |
| 5 | **Estructura de dos puntos** | `"[Sujeto/concepto clave]: [Gancho visual u oración de impacto]"` |

**Principios periodísticos aplicados a las 5 opciones:**
- **Hecho extraordinario**: priorizar el ángulo que rompe la normalidad ("el hombre que muerde al perro").
- **Veracidad estricta**: cada opción debe reflejar con 100% de precisión el contenido real de la noticia. Prohibido prometer información que la nota no contiene.
- **Cero clickbait**: intriga legítima, jamás exageración amarillista ni distorsión de hechos.
- **Voz activa**: sujeto + verbo de acción en indicativo (presente o pasado). Evitar voz pasiva y adjetivos vacíos.

**`_pick_best_gancho(opciones, radial)`** — scoring automático tras la respuesta del LLM:
- **+30** si la opción tiene entre 4 y 9 palabras (rango ideal).
- **+15** si tiene 10–12 palabras; **+5** si tiene 13–14.
- **+20** si contiene un verbo de acción (sufijos: `an, en, ó, ió, eron, aron, íaron, íaron, ía, aba, ará, ería`).
- **+10** si incluye un topónimo local (Saladillo, Cazón, Del Carril…).
- **+5** si usa estructura de dos puntos.
- **−50** si la última palabra está en `_DANGLING` (final colgante). **−100** si tiene <3 o >14 palabras.
- Si hay menos de 2 opciones válidas o la LLM no genera array, se usa el fallback `_clamp_title_to_max_words`.

**Almacenamiento:** el pipeline persiste ambas cosas en la tabla `articles` de Supabase:
- `titulo_gancho_imagen` → la opción elegida (≤14 palabras).
- `titulo_gancho_imagen_opciones` → array JSONB con las 5 opciones completas (columna añadida en migración `2026-12-01-titulo-gancho-opciones.sql`; índice GIN para búsquedas).

**Checklist al cambiar un límite de palabras:**
1. `ai_rewriter_agent.py` — prompt (texto del LLM), `_clamp_title_to_max_words` (default y callers), constante `_GANCHO_MAX_WORDS` si existe.
2. `qa_agent.py` — `_gancho_is_coherent`, `_title_is_radial_friendly`.
3. `src/components/NewsCard.tsx` — `truncateWords`, `line-clamp-*` CSS.
4. Skills: `saladillo-news-editorial-filter`, `saladillo-vivo-pipeline-ops`, `saladillo-vivo-newscard-fit-test`.

### 7.1 La meta_description JAMÁS forma parte de la locución
- La `meta_description` es un campo **exclusivo de SEO** (resultado de Google y previews al compartir el link).
- **NUNCA** debe formar parte del texto enviado al motor TTS, ni concatenarse en la locución.
- El audio se arma únicamente con: `titulo_radial` + `contenido_optimizado` + frase institucional de cierre.

### 7.2 PROHIBICIÓN absoluta de mencionar los medios de origen
En el **título gancho de imagen**, el **título radial** y el **texto de locución** NO debe aparecer jamás ningún medio del cual se hace scraping:

| Medio | Jamás mencionar |
|---|---|
| ABC Saladillo | "ABC Saladillo", "abcsaladillo.com.ar", "www.abcsaladillo.com.ar" |
| Ahora Saladillo | "Ahora Saladillo", "Ahora Saladillo Diario Digital", "ahorasaladillo-diariodigital.com.ar" |
| InfoSaladillo | "InfoSaladillo", "infosaladillo.com.ar" |

Tampoco fórmulas de atribución: "según informó...", "publicado en...", "fuente:...", "como publicó...".

**La noticia debe leerse como producción propia e independiente de Saladillo Vivo.**

### 7.3 Limpieza obligatoria en el pipeline
- El scraper debe strippear sufijos tipo "– Ahora Saladillo Diario Digital" de títulos y cuerpos antes de redactar (función `strip_media_mentions` con `MEDIA_MENTION_RE`).
- El `AiRewriterAgent` aplica el strip sobre `titulo_radial`, `titulo_gancho_imagen` y `contenido_optimizado` incluso cuando vienen de la IA.
- El `AudioGeneratorAgent` aplica el strip en `clean_text_for_speech` como última barrera antes del TTS.
- **Case-sensitivity del nombre pelado**: "Ahora Saladillo" como medio exige mayúscula inicial al matchear — en prosa, "…y ahora Saladillo tendrá cloacas" es referencia temporal y NO debe borrarse. Dominios y nombres completos ("Ahora Saladillo Diario Digital", sufijos tras `–`/`|`) sí van IGNORECASE.

---

## 8. Estilo Definitivo de Producción (títulos, locución, imágenes y slides)

**Este es el estándar fijo del Productor General automatizado de Saladillo Vivo.** Directiva dada por el usuario el 2026-11-06; implementada en `create_prompt` de `ai_rewriter_agent.py` y en `audio_generator_agent.py`.

### 8.1 Interfaz gráfica (metadatos web)
- **Título visual (gancho)**: persuasivo, para clic, alineación centrada, máximo 14 palabras, compuesto para ocupar máximo 3 líneas.
- **Imagen principal**: mejora automática de brillo/contraste/intensidad; reencuadre basado SOLO en el centro de atención detectado algorítmicamente (`detect_attention_center` en `slide_image_analysis.py`).

### 8.2 Guion TTS (estilo noticiero de radio)
- **Duración total ≤ 45 segundos** calculando 160–180 palabras/minuto (cuerpo de 80–110 palabras + promo).
- **Título NO se locuta** (directiva 2026-11-11): el audio lee SOLO el cuerpo de la noticia + silencio 1s + promo. El título solo va en pantalla/UI, nunca en el TTS. Regresión: si `body_speech` vuelve a incluir `clean_title`, el audio se alarga y la duración horneada queda desfasada.
- **Estructura narrativa**: SIN pirámide invertida; abrir con gancho sonoro, sin amontonar datos, intensidad constante hasta el cierre.
- **Sintaxis hablada**: oraciones de 15–20 palabras, orden directo S+V+C, verbos simples y de acción; prohibidos incisos largos, paréntesis y comillas.
- **Adaptación auditiva**: redondear cifras ("casi medio millón" por "478.610") y traducir datos abstractos en comparaciones impactantes.

### 8.3 Renderizado del slide multimedia
- Imágenes reencuadradas al centro de atención; Ken Burns SOLO si hay resolución suficiente y SIEMPRE convergiendo al centro de atención; si no, imagen fija al 100% del reproductor.
- **Audio**: **gemini-3.8-flash-tts (voz cast:conductor) es el motor principal SIEMPRE** (preferencia explícita del usuario, cadena congelada 2026-12-05). El `text_to_speech` intenta primero `gemini_rotator.synthesize(build_gemini_prompt(text))` (rotador multi-key REST de `GEMINI_API_KEY_01.._14`, SOUL.md rioplatense vía `build_gemini_prompt()`, SIN SSML). Solo si todas las keys de Gemini fallan o devuelven audio ≤1000 bytes, baja al siguiente motor.
- **Orden de prioridad de motores (nunca reordenar)**: 1. gemini-3.8-flash-tts (cast:conductor) → 2. Rime Coda (voces argentinas cielo/abril/solsticio) → 3. Edge TTS (es-AR-TomasNeural / es-AR-ElenaNeural, `next_voice()` rotando con `itertools.cycle`) → 4. gTTS (`tld='com.ar'`). El parámetro `prefer_engine` fuerza el MISMO motor para la promo de cierre que para el cuerpo.
- **Edge TTS parámetros** (solo si llega como respaldo): `rate=-4%` institucional / `+0%` cuerpo, `volume=+0%`, `pitch=+2Hz`.
- **Ensamblaje final**: cuerpo + exactamente 1,000 ms de silencio absoluto + promo institucional aleatoria de `INSTITUTIONAL_CLOSING_PHRASES`. El cuerpo y el cierre se sintetizan por separado y se unen con pydub (`AudioSegment.silent(duration=1000)`) — nunca concatenados en un solo texto TTS.
- La `meta_description` NO va en la locución (regla 7.1, corregido en código el 2026-11-06: se había colado `clean_desc` en `process_article_audio`).

### 8.4 Notas de implementación
- `text_to_speech(text, language, institutional_tone, voice)` acepta `voice` explícito; sin él rota el ciclo Tomas/Elena SOLO en el respaldo Edge TTS, no en el motor Gemini principal.
- Gemini TTS usa el rotador multi-key `utils/gemini_tts_rotator.py`: keys `GEMINI_API_KEY_01.._14`, round-robin, cuota diaria `DAILY_LIMIT_REQUESTS`, desactiva una key en 401/402/403/429 y prueba la siguiente; solo se rinde si ninguna generó audio. La voz `GEMINI_VOICE = "cast:conductor"` (definida en `utils/gemini_tts_rotator.py`).
- El motor Gemini 3.8 NO recibe SSML: usa `build_gemini_prompt()` (tag tonal SOUL.md + reescritura fonética, sin etiquetas angulares) y `speech_metadata.style` para dirección de actitud/ritmo. Los detalles de tags vocales y pipeline de protección están en la skill `saladillo-vivo-tts-adapter`.
- Tras cualquier cambio: `ast.parse` + import de los agents (gate de la skill `saladillo-vivo-pipeline-ops`) y test de síntesis directo sin Supabase.

---

## 9. Adaptador fonético determinista (`utils/tts_phonetic_adapter.py`)

**Directiva editorial definitiva (2026-11-06).** Es la capa de normalización previa a la locución, independiente de cuál motor TTS se use. Todo el texto de locución (cuerpo con `final_pause=True`; promo de cierre con `final_pause=False`) pasa por `adapt_text_for_tts(text, final_pause=...)`. El motor Gemini principal aplica además su propia reescritura fonética SOUL.md vía `build_ssml`, y el respaldo Edge TTS (es-AR-TomasNeural / es-AR-ElenaNeural) aplica este adaptador como última barrera antes de la síntesis.

### Qué hace (en orden):
1. Expande abreviaturas (`Ing.`→ingeniero, `N°`→número, etc.) y títulos.
2. Expande moneda (`$300.000`→pesos trescientos mil, `u$s 500`→dólares quinientos).
3. Expande porcentajes y unidades (`25%`→veinticinco por ciento, `10 km/h`→diez kilómetros por hora, `400 m`→cuatrocientos metros, `hs`→horas).
4. Expande fechas (`04/11`→cuatro de noviembre) y ordinales (`9ª`→novena, `1°`→primero).
5. Expande números cardinales en palabras (`478.610`→cuatrocientos setenta y ocho mil seiscientos diez).
6. Reemplaza extranjerismos por su forma rioplatense (WhatsApp→uatsap, streaming→stríming, online→onláin, wi-fi→guai-fai, web app→béc-ap, etc.).
7. Desglosa siglas letra por letra (CES→C-E-S, E.N.R.E.→E-N-R-E, CH→C-H). Elimina los puntos dentro de siglas punteadas.
8. Normaliza encabezados de gacetilla totalmente en mayúsculas a minúsculas con mayúscula inicial (evita que el TTS grite).
9. Divide oraciones largas (>18 palabras) en fragmentos de 12–18 palabras, priorizando cortes en: comas cercanas al centro → conjunciones oracionales (que/pero/aunque/además/también/mientras/donde/cuando) → inserción de coma de respiro (nunca dentro de frases numéricas contiguas ni entre dos nombres propios titlecase con +2 letras ni antes de artículos definidos).
10. Inserta micro-pausas: comas antes de conectores breves; después de "sin embargo" y de conectores al inicio de oración.
11. Limpia paréntesis y guiones largos (se convierten en comas); colapsa comas duplicadas y comas pegadas a puntos.
12. Sustituye el punto final por `...` cuando `final_pause=True` (para desaceleración de cierre); la frase institucional de cierre se procesa con `final_pause=False`.

### Pitfalls conocidos / límites
- Un ciclo de 4 iteraciones como máximo por oración (preserva oraciones de hasta ~72 palabras como límite práctico).
- No protege contra splits ilegales en nombres propios muy largos seguidos; sin embargo, el filtro editorial descarta la mayor parte de estos casos (regla 7).
- `adapt_text_for_tts` devuelve ÚNICAMENTE texto; no genera audio, no hace logging, no escribe archivos.
- Es un módulo de utilidad determinista; no requiere LLM ni conexión a internet.
- Si la importación falla (ej. entorno sin `utils/` en path), la función fallback es la identidad (`return text`).

### Integración y gate
Sempre que se modifique `utils/tts_phonetic_adapter.py`, ejecutar:
```bash
cd ~/saladillo-vivo-pro
python3 -c "import ast; [ast.parse(open(f).read()) for f in ['utils/tts_phonetic_adapter.py','agents/audio_generator_agent.py']]"
python3 -c "import sys; sys.path.insert(0,'.'); from utils.tts_phonetic_adapter import adapt_text_for_tts; assert adapt_text_for_tts('') == ''"
```
 Este skill define el estándar editorial. Cualquier noticia nacional/internacional que pase al pipeline de publicación es un bug que debe corregirse en el filtro, no una desviación aceptable. Cualquier mención a los medios de origen o meta_description locutada es un bug del pipeline.
