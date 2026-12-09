# Re-procesamiento de noticias existentes con reglas actualizadas

Escenario: se modificaron las reglas del `AiRewriterAgent` (prompt de redacción, glosario, restricciones) y hay que reaplicarlas a artículos ya publicados sin perder los audios/slides actuales de fondo.

## Patrón general

```bash
# Ejemplo: re-redactar + regenerar audio+slide de las últimas N noticias
python3 scripts/re-rewrite_and_regenerate.py
```

El script en `scripts/re-rewrite_and_regenerate.py` automatiza todo el flujo.

## Flujo interno del script

Cada artículo se procesa en **5 pasos secuenciales**:

### Paso 1 — Leer datos RAW desde Supabase
Consultar `articles` con campos: `id`, `title`, `text`, `meta_description`, `image_url`, `images_urls`, `created_at`.
Filtro: `is_published = true`, orden descendente por `created_at`, límite 3.

> **IMPORTANTE:** estos campos son la entrada original. El campo `text` contiene el cuerpo SIN reescribir; `title` es el título periodístico completo. NO usar `titulo_ia` ni `contenido_ia` aquí: esos campos NO existen en la tabla `articles`.

### Paso 2 — Re-redactar con AiRewriterAgent
Instanciar `AiRewriterAgent()` y llamar directamente a `rewrite_article(article_data)` donde `article_data` tiene:
```python
{
    'title': row['title'],           # título completo periodístico
    'text': row['text'],             # cuerpo original sin transformar
    'image_url': row.get('image_url')
}
```

Esto ejecuta el prompt IA con las reglas de redacción más recientes (puntuación respiratoria, siglas desglosadas, texto plano, guía S aspirada bonaerense, etc.) y devuelve un dict con `titulo_radial`, `contenido_optimizado`, `meta_description`, `featureStatus`, `titulo_gancho_imagen`.

> **Pitfall crítico de nombres de columna:** el agente devuelve claves como `titulo_ia` y `contenido_ia` internamente en su dict Python, pero **en Supabase las columnas reales se llaman `titulo_radial` y `text`**. Si se hace PATCH a la DB usando los nombres erróneos (`titulo_ia`, `contenido_ia`) se recibe PGRST204 "Could not find the column". Siempre verificar en la lista de columnas confirmadas antes de construir el payload.

### Paso 3 — Generar audio con el nuevo texto
Llamar `AudioGeneratorAgent.process_article_audio(article_id, title=new_titulo, text=new_text, description=...)`. Esto:
- Aplica `adapt_text_for_tts()` fonético rioplatense
- Sintetiza con Gemini TTS (rotor Aoede) con tag tonal al inicio
- Ensambla cuerpo + promo en una sola corrida continua
- Agrega silencio exacto de 1s entre cuerpo y cierre institucional
- Sube MP3 a bucket `audios` de Supabase

La duración real queda disponible en `agent.last_audio_duration` tras la llamada.

### Paso 4 — Generar slide con nueva duración
Llamar `SlideGeneratorAgent.process_article_slide(article_id, title, text, audio_url, image_urls, audio_duration)`. Usa la duración REAL del audio para configurar Ken Burns y subtítulos sincronizados. Sube HTML a bucket `slides`.

### Paso 5 — PATCH a Supabase con campos correctos
Payload correcto (campos reales de la tabla `articles`):
```python
patch = {
    "titulo_radial": new_title,        # ← NO titulo_ia
    "text": new_text,                  # ← NO contenido_ia
    "audio_url": audio_url,
    "url_slide": slide_url,
    "meta_description": meta_desc,
    "featureStatus": feature_status,
    "titulo_gancho_imagen": hook_title,
    "animation_duration": round(audio_dur + 1.0, 1),
    "updatedAt": datetime.now().isoformat()
}
```

Usar POST method REST con `params={'id': f'eq.{art_id}'}` y header Authorization con `SUPABASE_SERVICE_ROLE_KEY` (no anon key).

## Pitfalls específicos

1. **Columnas inexistentes:** `titulo_ia` y `contenido_ia` NO son columnas de Supabase. Son keys internas del dict Python. PATCHear con ellas genera error 400 PGRST204. Las columnas reales son `titulo_radial` y `text`.

2. **Keys de Gemini agotadas rápido:** al correr 3 o más regeneraciones en secuencia rápida, todas las keys rotativas dan 429 "cupo diario agotado" en segundos. Cada ejecución consume ~150 requests del daily quota. Si se agotan, esperar ~1-2 minutos entre llamadas o cambiar a otra key. El script tiene un `time.sleep(1.5)` entre artículos para reducir la presión, pero si se necesitan 10+ regeneraciones considerar dividir en lotes.

3. **Texto original vs transformado:** siempre pasar `row['text']` (raw) al rewriter, nunca `row.get('contenido_ia', '')` — si usamos el campo ya transformado, las nuevas reglas no tienen nada nuevo sobre qué actuar y el resultado puede ser idéntico al anterior o perderse correcciones anteriores.

4. **CV2 CascadeClassifier warning:** durante generación de slides aparece `module 'cv2' has no attribute 'CascadeClassifier'`. Es un warning no-fatal; el agente usa fallback heurístico y el slide se genera correctamente igual. No requiere acción.

## Verificación post-ejecución

Confirmar actualización exitosa:
```bash
# Verificar que las 3 últimas tengan audio y slide nuevos
python3 -c "
import requests
keys = {}
with open('.env') as f:
    for line in f:
        if '=' in line and not line.startswith('#'):
            k,v = line.split('=',1); keys[k]=v
h = {'apikey': keys['NEXT_PUBLIC_SUPABASE_ANON_KEY'], 'Authorization': f\"Bearer {keys['NEXT_PUBLIC_SUPABASE_ANON_KEY']}\"}
r = requests.get('https://otwvfihzaznyjvjtkvvd.supabase.co/rest/v1/articles?select=id,title,audio_url,url_slide,animation_duration&order=id.desc&limit=5&is_published=eq.true', headers=h)
for a in r.json(): print(f\"#{a['id']} audio={'OK' if a.get('audio_url') else 'MISSING'} slide={'OK' if a.get('url_slide') else 'MISSING'} dur={a.get('animation_duration')}s\")
"
```
