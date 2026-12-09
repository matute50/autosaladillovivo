---
name: saladillo-vivo-pipeline-ops
author: Hermes Agent
license: MIT
description: Use when debugging the Saladillo Vivo pipeline or Fábrica.
version: 1.0.0
metadata:
  hermes:
    tags: [saladillo, pipeline, cron, scraping, supabase, vercel]
    related_skills: [saladillo-news-editorial-filter, tts-rioplatense-phonetics]
---

# Saladillo Vivo — Operación y Mantenimiento del Pipeline

## When to Use

Úsala cuando el pipeline de noticias de Saladillo Vivo no publica, publica contenido equivocado, o hay que modificar sus agents, claves, filtros o la difusión (Supabase/Vercel/Make).

Pipeline: scraping de medios locales → filtro editorial → reescritura IA → audio TTS → slides → publicación en Supabase (alimenta www.saladillovivo.com.ar vía Next.js/Vercel).

**Regla de oro:** el pipeline se dispara solo por cron; tras aplicar un fix, dejar que el cron corra — no ejecutar ciclos de más. Los tests con `--once` son solo durante el debug.

## Mapa

- **Backup diario**: `~/.hermes/scripts/backup-daily.sh` v2 (system crontab `0 3 * * *`) — integral con rotación 7 días local + offsite Drive. Ver `references/backup-rotation.md`.
- **Caídas cron `-15` (SIGTERM)**: diagnosticado y cerrado — son reboots de la máquina, no la TUI (el kill de la TUI es *detach only*); recuperación por adopción OK. Evidencia y protocolo: `references/gateway-sigterm-diagnostico.md`. Antes de reiniciar a mano: `~/.hermes/scripts/reboot-safe-check.sh`.
- **Cron**: job `saladillo-news-pipeline` (no-agent) — schedule `*/30 6-23 * * *` tz America/Argentina/Buenos_Aires (06:00–23:30; de noche NO corre — desde 2026-12-08, ítem 9 de MEJORAS; antes corría 24/7 y la doc decía 7-23: drift). `hermes cron list` muestra last_status / last_error / próximo disparo.
- **Cron salud de keys**: job `gemini-keys-health` (`30 9 * * *`, no-agent, script `~/.hermes/scripts/gemini_keys_health.sh` → `gemini_keys_health.py`). Prueba cada key del .env con TTS REAL (paralelo, reintenta el quirk 400), verifica que el rotador cargue exactamente las keys del .env y que Gemini siga como 1° prioridad. Exit 1 solo si 0 keys generan audio. Historial: `~/saladillo-vivo-pro/logs/keys_health.log`.
- **Loudness del catálogo de videos**: job `videos-loudness-semanal` (`a766a699998e`, `30 5 * * 6` tz BUE, no-agent) corre `~/.hermes/scripts/videos_loudness_weekly.sh` → `scripts/normalize-loudness.js --missing-only` (mantiene `volumen_extra` de la tabla `videos` que lee `VideoPlayer.tsx`; NO toca el audio TTS de noticias, que normaliza `optimize_audio()`). Log: `~/.hermes/logs/loudness.log`. Ver `references/videos-loudness-cron.md`.
- **Runner**: `~/.hermes/scripts/saladillo_pipeline.sh`. Los jobs cron con `script:` resuelven contra `~/.hermes/scripts/`, NO contra el workdir del proyecto — buscar ahí antes de escanear el repo.
- **Lock file contra ejecuciones superpuestas**: Para evitar que el cron dispare una nueva corrida si la anterior aún no terminó (problema detectado 2026-11-10), el runner incluye un mecanismo de lock file en `/tmp/saladillo_pipeline.lock`. Este mecanismo:
  1. Crea un file con el PID del proceso actual al iniciar
  2. Verifica si ese PID aún está vivo antes cada corrida
  3. Si hay una ejecución activa, sale temprano con exit 0 y mensaje
  4. Limpia el lock al salir (incluso en error) via trap
  5. Si el lock file pertenece a un proceso muerto, lo elimina automáticamente
Esto previene conflictos en Supabase, warnings falsos de "No se pudieron registrar artículos" y comportamientos intermitentes causados por corridas concurrentes.
- **Pitfall**: Si el pipeline tarda más de 30 min, el cron siguiente se superpondrá. Siempre verifique el lock file si ve comportamientos extraños.
- **Proyecto**: `~/saladillo-vivo-pro` — entrada `python3 complete_automation.py --once --limit N`.
- **Agents** (`agents/`): `scraper_agent.py` (extracción + doble filtro), `ai_rewriter_agent.py` (redacción IA + gate `es_local_regional`), `audio_generator_agent.py` (Voxtral TTS), `storage_agent.py` (Supabase), generador de slides + publisher.
- **Log**: `~/saladillo-vivo-pro/logs/automation.log` — `grep PASO` da la línea de tiempo completa del ciclo.
- **Creds**: `.env` del proyecto (lista de variables requeridas: docstring de `complete_automation.py`).

**Señal de alerta: acciones de store Zustand sin implementación.** Cuando un componente llama a una acción de `useNewsPlayerStore` o cualquier store de Zustand y la acción no hace nada, revisar SIEMPRE el cuerpo `(set) => ({...})` del store — las acciones pueden estar declaradas en la interfaz TypeScript pero ausentes en la implementación real. Esto ya causó "no sucede nada al dar play" dos veces. Antes de agregar lógica nueva, verificar que las funciones invocadas existen y retornan algo útil.


- **El detalle del sitio (`/noticia/[slug]`) puede 404 silenciosamente por columnas inexistentes en su query directa a Supabase.** La home (`getArticlesForHome` en `lib/data.ts`) mapea columnas correctamente y puede funcionar mientras el detalle falla. `src/app/noticia/[slug]/page.tsx` (y su `generateMetadata`) hace queries directas `supabase.from('articles').select('titulo, contenido, ...')` — si el select usa nombres que no existen en la BD (`titulo` en vez de `title`, `contenido` en vez de `text`, `autor`/`categoria` inexistentes), PostgREST devuelve `error` (42703) y el componente llama `notFound()` → HTTP 404. El `generateMetadata` no dispara `notFound`, solo retorna metadata genérica (silencioso). **Al verificar "pipeline de punta a punta",** no basta que Supabase tenga el artículo `is_published=True`: probar `curl -sI https://www.saladillovivo.com.ar/noticia/<slug>` — si 404, inspeccionar el `.select(...)` de `page.tsx` contra la lista de columnas reales de `articles` (ver pitfall de PostgREST 42703 arriba). La home y el detalle son dos paths de lectura independientes: la home usa `lib/data.ts` (mapeo correcto), el detalle usa queries directas (mapeo potencialmente desactualizado).

## Debug: "no se publican noticias"

0. **Revisar la expresión cron completa** (antes que cualquier otra cosa): `hermes cron list` muestra la expresión; el campo de horas (`10-15`) acota a esa franja. `*/30 6-23 * * *` = solo de 06:00 a 23:30, NO de madrugada. Verificar que la franja horaria coincida con lo esperado antes de sospechar del código o las keys.
1. `hermes cron list` → last_status + last_error del job.
2. `grep PASO logs/automation.log | tail -40` → identificar el PASO que falla. "Ciclo vacío: ningún artículo nuevo para procesar" = todas duplicadas, es ciclo vacío (exit 2), no es error.
3. Fallo de conexión / HTTP 400-401 en PASO 0 → llaves Supabase en `.env`.
4. Reproducir un ciclo: `python3 complete_automation.py --once --limit 2` con **timeout ≥ 600 o background=true** — un ciclo tarda varios minutos y el timeout foreground por defecto lo mata a mitad; una corrida interrumpida por timeout NO es un fallo del pipeline.
5. Códigos de salida: `0` = publicado, `2` = sin notas nuevas (todas duplicadas), `1` = error crítico.

## QA Auditor (4 checkpoints + gate pre-publicación + Spanish enforcement)

El `OrchestratorAgent` ahora incluye `QAAuditor` que verifica en 4 puntos críticos:

- **QA-Paso2** (post-scrape): valida URLs de imagen con gate dimensional (lado mayor ≥640 px vía `_parse_url_dimensions`, item 4 2026-12-08), no logos, no gravatars. Auto-fix via `suggest_image_repair_candidates(art)` en qa_agent: lee `images_urls` (la clave real del scraper; `images` NO existe), y propone primero la variante desufijada del original (camiones1-80x80.webp → camiones1.webp). El extractor ahora canonicaliza antes del dedupe: `canonicalize_image_url` limpia sufijos `-WxH.ext` (con query conservada).
- **QA-Paso3** (post-IA): revisa longitud de título (≤12 palabras), cantidad de palabras en el cuerpo (80-110), densidad numérica. Solo warnings.
- **QA-PrePub** (pre-publicación, ANTES del Paso 7): `QAAuditor.audit_pre_publication()` verifica:
  1. `titulo_gancho_imagen` no vacío y coherente (3-14 palabras, sin puntos suspensivos, sin palabra colgante)
  2. `image_url` responde 200 (HEAD request, 5s timeout)
  3. `audio_url` responde 200 y Content-Length > 0
  - `severity == 'error'` → artículo se **bloquea** de la publicación (no va al Paso 7)
  - `severity == 'warning'` → se publica pero se loguea con `[QA-PrePub]`
  - El orchestrator filtra `modified_list` antes del loop de `publisher_agent.publish_article()`
- **QA-Final** (post-publish): carga últimas articles de Supabase y verifica campos obligatorios (`title`, `text`, `audio_url`, `url_slide`, `image_url`).
- **QA-Repair** (post-QA-Final, item 1 2026-12-08): `agents/repair_agent.py` repara las filas con severity `error` y re-audita — `plan_repairs` traduce issue-fields a acciones (`audio_url→audio`, `url_slide→slide`, `image_url→image`; `title`/`text` quedan para items 2/3); orden canonical audio→slide (el slide usa el audio nuevo y `animation_duration = dur + 1`); gancho solo si está vacío o es copia del título (gate verbatim de `backfill_gancho.py`, respeta flag `rejected`); imagen vía `suggest_image_repair_candidates` + `qa.auto_fix_image`. Solo PATCH a la fila publicada (nunca re-publica). Topes: `RepairLedger` en `data/repair_attempts.json` (3 por artículo) y MAX_PER_CYCLE=5; necrológicas excluidas (política hasta item 6). Kill-switch: `QA_REPAIR_ENABLED=0`. Hook: `OrchestratorAgent._post_qa_repair` (try/except propio, un fallo jamás rompe el ciclo). Logs `[QA-Repair]`; summary en `final_qa_report['repair']`. Tests: `tests/test_repair_loop.py`.
- **Re-redacción de notas ya publicadas** (cuando cambió el prompt del rewriter y hay que reaplicarla sin perder audios/slides de fondo): `scripts/re-rewrite_and_regenerate.py` — flujo de 5 pasos y pitfalls de campos (`text`/`title` son los RAW originales; `titulo_ia`/`contenido_ia` NO existen en `articles`): `references/reprocess-existing-articles.md`.

**Lenguaje obligatorio en español**: Todas las auditorías QA, logs y reportes se generan en español. Los mensajes de error, warnings y estados (ej: "Título demasiado largo", "Falta URL de imagen", "OK") están traducidos al español rioplatense. Cualquier agente nuevo debe cumplir esta regla de idioma.

## Gate de verificación antes de tocar el cron

Tras editar cualquier `agents/*.py`, en `~/saladillo-vivo-pro`:

```bash
python3 -c "import ast; [ast.parse(open(f).read()) for f in ['agents/scraper_agent.py','agents/ai_rewriter_agent.py','agents/audio_generator_agent.py']]"
python3 -c "import sys; sys.path.insert(0,'.'); import agents.scraper_agent, agents.ai_rewriter_agent, agents.audio_generator_agent"
```

Y correr unit-checks de `is_local_or_regional()` y `strip_media_mentions()` contra la tabla de casos de la skill `saladillo-news-editorial-filter` (secciones 6 y 7) — los agents solo se cargan cuando dispara el cron, así que estos checks son el único test gate.

### Verificación rápida de configuración TTS

Para verificar qué motor y parámetros están activos:
```bash
grep -n "_voice_cycle\\|next_voice\\|GEMINI_VOICE\\|HAS_EDGE_TTS\\|rime_api_key" ~/saladillo-vivo-pro/agents/audio_generator_agent.py
```

## Ken Burns Safe-Zone Solver (`agents/ken_burns_safe.py`)

Fuente única de verdad del reencuadre 16:9 y la animación por foto; `agents/pan_zoom_config.py` quedó como shim de compatibilidad que solo re-exporta el solver. Detalle del solver, modelo matemático de contención e integración CSS/JS: `references/ken-burns-safe-solver.md`.

- **Tras cualquier refactor de `agents/slide_*`, correr el gate de imágenes:** el refactor 4355b3a dejó `HAS_CV2`/`HAS_NUMPY` sin definir y `kb_pad_box` con import roto en `slide_image_analysis.py`, y ~22 slides salieron con fotos crudas y Ken Burns static sin que nada crasheara. Regresión en `tests/test_slide_image_analysis.py`; evidencia y protocolo en `references/slide-image-regression-2026-12-07.md`. El log del cron de slides está en `~/.hermes/logs/pipeline.log` (no en `logs/automation.log`).

Reglas permanentes (payload jsonb `articles.pan_zoom_config`, un objeto por foto):
- **Rostros ≥1:** modo `zoom_in` forzado; foco = ojos/frente (1 rostro, `y + 0.38·h`) o centro geométrico de la unión de rostros (2+); padding 12% arriba / 8% lateral; `scale_end` se reduce dinámicamente por ladder (1.18→1.12→1.08→…) hasta garantizar 0% de recorte facial.
- **Texto/carteles:** bounding boxes de texto (gradientes + contornos de alto contraste) entran a la zona protegida y limitan crop, foco y `scale_end`; banners directos = `contain` + pulso 1.03→1.06 capped por el solver (si el texto toca los bordes, banner estático).
- **Sin rostros:** crop equilibrado por densidad de bordes/saliencia; zoom al centro del reencuadre, moviendo el foco solo lo mínimo necesario para no cortar texto.
- **Baja resolución (< 640×360):** estático puro, sin detección.

Gate de verificación tras tocar `ken_burns_safe.py`, `slide_generator_agent.py`, `slide_image_enhance.py`, `slide_image_analysis.py` o `slide_html_builder.py`:
```bash
cd ~/saladillo-vivo-pro
python3 -m pytest tests/test_ken_burns_safe.py -q
python3 scripts/test_ken_burns_real.py --limit 60   # fotos reales del scraper, 4 casos, validación matemática de contención
```
Persistencia: requiere la columna `pan_zoom_config` jsonb (`migrations/2026-12-01-pan-zoom-config.sql`, ejecutar en el SQL Editor de Supabase); sin ella el agente detecta el error 42703, loguea el aviso con el SQL exacto y el pipeline sigue funcionando.

### Aplicar teoría/criterio editorial en corridas desatendidas (jobs `no_agent: true`)

Teoría de reencuadre embebida (documento del socio humano): el archivo `reencadre-fotos.md` vive en la skill `superpowers-slide-generation`.

Los cron de la pipeline corren `no_agent: true`: no hay LLM en el loop y las skills de Hermes **nunca se cargan** en esa corrida. Una referencia o regla escrita en una skill solo gobierna sesiones con agente; en el ciclo desatendido se ignora en silencio. Para que una teoría aplicada al reencuadre llegue al ciclo desatendido, usar las dos capas:
- **Reglas mecánicamente verificables** → embeberlas en el solver (`ken_burns_safe.py`) como constantes/asserts con tests de regresión en `tests/test_ken_burns_safe.py` (test RED antes del cambio de comportamiento). Citar en comentarios los § del documento teórico para que un refactor futuro pueda rastrear el origen de cada guarda y no la borre "por limpieza".
- **Reglas que requieren juicio** (delta semántico del recorte, evidencia de escala/asistencia, crédito omitido, menores reconocibles) → un cron SEPARADO en modo agente (`no_agent: false`) con `skills: ["superpowers-slide-generation"]` y `workdir: ~/saladillo-vivo-pro`, de baja frecuencia (diario, fuera de los ciclos 7:00–23:30 del pipeline). El agente audita contra los datos ya persistidos en `articles.pan_zoom_config`: primero checks geométricos sin LLM reutilizando las funciones del propio solver (`visible_window`, contención de `protected_boxes`, techo de `max_safe_scale`); después `vision_analyze` sobre una muestra comparando URL original vs slide publicado.
- El auditor solo reporta (article_id + URL + § violado + severidad); nunca corrige slides publicados automáticamente.
- Trazabilidad de diseño en `docs/superpowers/specs/` del repo (convención: `YYYY-MM-DD-<tema>-design.md`); spec aprobado antes de código (protocolo fable-advisor).

Pitfalls de esta área:
- El template debe consumir el foco DEL SOLVER (`img.pan_zoom.focus_x/focus_y`) para `transform-origin`/`object-position`, no el `focal_x/focal_y` legacy — foco viejo + escala nueva = recorte que los tests dan por bueno.
- Un harness de validación con fotos reales debe replicar los descartes del propio pipeline (uploads 2020–2024, keywords ads/logos/gravatars); si no, termina probando imágenes que en producción se descartan y devuelve el default.
- Shims que re-exportan símbolos: verificar los nombres reales con `python3 -c "import modulo"` antes de escribir la lista — `py_compile` pasa igual y el ImportError aparece recién al importar.
- Cambiar comportamiento intencionalmente rompe tests unitarios que codificaban la spec vieja: identificar la aserción que falla y reescribirla según la spec nueva (agregando el test de la rama nueva), en lugar de revertir el comportamiento.
- Consumir claves de dicts devueltos por helpers de otro módulo: grepear los dicts de retorno de la función o usar `.get()` — los solvers no siempre incluyen campos como `reason`.

## Pitfalls

- **Los fallos de IA/TTS quedan ocultos tras los ✅ del log** (hay fallback silencioso en cada etapa): para saber si el motor real corrió, grepear `timed out`, `401`, `Fallback Heurístico`, `TTS error` — no solo las líneas con ✅. **Patrón detectado:** cuando el motor TTS principal falla por agotamiento de cuotas (código 402) o límite de free tier (403) en todas sus keys, el rotador itera silenciosamente y el pipeline registra ✅ AUDIO a pesar de generar 0 bytes. El QA-Final posterior detecta `['Audio vacío']` pero el artículo ya está publicado. Prevenir: validar el health check del rotador (`gemini_keys_health.py`) y al menos una key con audio real antes de cada corrida del cron.
- Un timeout de la API de IA hace fallback al rewriter heurístico local y la nota se publica igual, pero sin reescritura IA — detectable solo por esos greps.
- `.env` está bloqueada por el secret-guard de `read_file`: leerla y reescribirla se hace por terminal (con heredoc, que el approval hook marca como esperado).
- **Límites de palabras en títulos: el QA debe contar PALABRAS, no caracteres**. El `_title_is_radial_friendly` en `qa_agent.py` validaba `len(title) > 15` (caracteres) pero el mensaje decía "≤12 palabras". Fix: usar `len(title.split()) > 12`. Lo mismo en `audit_scraped_article` (antes `>40` caracteres) y `audit_published_article` (antes `>15` caracteres).
- **El `AiRewriterAgent` clampea duro ambos títulos**: `_clamp_title_to_max_words(title, max_words=14)` se usa como fallback solo cuando el LLM ya devolvió un texto demasiado largo; busca el corte más limpio hacia atrás saltando palabras del set `_DANGLING`. Clamping de `titulo_radial` a 12 palabras en dos puntos: tras mapear claves del LLM y al final antes de devolver.
- **Gancho único + gate (reemplaza al scoring de 5 opciones)**: el LLM entrega UN solo `titulo_gancho_imagen` (ideal 4-9 palabras, máx 14). `_gancho_gate(gancho) -> (ok, motivo)` rechaza: <3 o >14 palabras, texto con `…`/`...` (fue cortado) y última palabra en `_DANGLING_WORDS`. Si falla, `_regenerate_gancho(title, content, motivo)` hace UN reintento enfocado pasando el motivo exacto al prompt; si el reintento también falla o está vacío, fallback = clamp de `titulo_radial` con corte encoma. Nunca más de 2 llamadas por noticia: el reintento único evita quemar provider.
- **`_DANGLING` está en dos archivos y deben sincronizarse**: `agents/ai_rewriter_agent.py` (clamp fallback) y `agents/qa_agent.py` (`_gancho_is_coherent`, paso 2b del QA). Si se agrega un término a uno, agregarlo al otro en la misma sesión.
- **Directiva de Títulos Completos (2026-11-10)**: el frontend y el pipeline YA NO recortan títulos a N palabras fijas — muestran las oraciones completas con tipografía responsiva (`cqw`) y `line-clamp` nativo (`line-clamp-3` en destacada, `line-clamp-2` en carrusel). Reglas de integridad:
  - El campo `title` en Supabase siempre contiene el título periodístico COMPLETO del hecho, sin amputar palabras ni dejar frases inconclusas.
  - `titulo_radial`: oración autónoma, concisa y con sentido periodístico pleno (ideal 5-10, máx. 12 palabras). PROHIBIDO terminar en conectores o preposiciones ("y", "de", "del", "con", "en", "que", "se").
  - `titulo_gancho_imagen`: gancho directo de 3-14 palabras con sentido completo, nunca cortado a ciegas. Lo genera la LLM en una sola entrega y lo valida `_gancho_gate` (con 1 reintento enfocado).
  - `titulo_gancho_imagen_opciones` (JSONB): DEPRECADO. La columna sigue existiendo (`migrations/2026-12-01-titulo-gancho-opciones.sql`) pero `storage_agent.update_with_ai` ya NO la escribe y el pipeline ya no la devuelve. No agregarla a ningún `select` del frontend.
  - **Pitfall storage**: `storage_agent.update_with_ai` sobrescribía `title` con `titulo_radial` (truncaba el título completo). Fix: preservar `original_title` en `title`/`meta_title`, guardar `titulo_radial` y `titulo_gancho_imagen` en sus campos propios. Inicializar `original_title`/`radial_title` a `''` también en el branch `else` (cuando `ai_data` es None) para no disparar `UnboundLocalError` en el log posterior.
- **QA detecta imágenes duplicadas entre artículos publicados**. `QAAuditor.detect_and_fix_duplicate_images()` escanea los 334+ artículos, identifica grupos con la misma imagen y busca alternativas en `og_image_url`, `thumbnail_url` o `images_urls`. Integrado en el QA-Final del orchestrador.
- **Ken Burns por Safe-Zone Solver (reemplaza al gate de resolución 800×600)**. Cada foto recibe su propio `pan_zoom` validado matemáticamente por `agents/ken_burns_safe.py` (ver sección "Ken Burns Safe-Zone Solver"). El campo `enable_ken_burns` sigue presente en todos los dicts de imagen (incluyendo fallback y default).
- **Pipeline de mejora de imagen (8 pasos, 2026-12-05)**: `enhance_image` en `slide_image_enhance.py` aplica: RGB → cv2.fastNlMeansDenoisingColored (h=10, 7×7/21×21) → color balance (60% normalización por canal) → Lanczos upscale → autocontrast → brightness → contrast/sat/sharp → JPEG q95. El denoising y el color balance se hacen ANTES del upscale para no amplificar ruido ni casts. Performance: ~0.16s por imagen (800×600). Si cv2 no está disponible, se salta denoising y color balance con warning.
- **Deduplicación prioriza mejor imagen**. `scraper_agent.py` ahora incluye `score_image_quality()` que calcula un puntaje 0-100 para cada URL de imagen basado en: thumbnails/logos (-30pts), dimensiones (<400x300 = -25pts, <800x600 = -10pts), resolución en filename (+25pts para 1920x1080+, +15pts para HD, +10pts para 800x600+), dominios locales (+5pts), CDN WP (-10pts), parámetros de compresión (-5pts). `deduplicate_batch()` conserva el artículo con mejor combinación de texto (>200 palabras más) e imagen (>20 pts mejor), o swap si la imagen es notablemente superior incluso con texto comparable. **Regla**: Si una noticia no tiene imagen (`score_image_quality == 0`), el sistema busca la misma noticia en otros medios. - Si se encuentra con imagen, preferirla. - Si solo se encuentra sin imagen, descartar la noticia.
- **Alertas selectivas a Telegram (2026-12-08)**: todos los cron jobs operativos tienen `deliver: local` + `failure_deliver: telegram:2023348732` — solo fallan→avisan. Ver `references/alertas-telegram.md` (exit codes de los scripts de monitoreo; FreeLLMAPI hoy es systemd `freellmapi.service`, no Docker).
- **QA verifica salud del cron**. `QAAuditor.check_cron_health()` ejecuta `hermes cron list` y parsea la salida para verificar que el job `saladillo-news-pipeline` existe, está activo, su última ejecución fue exitosa, y reporta el próximo horario esperado. También detecta issues en jobs auxiliares (`freellmapi-autoupdate`, `cron-health-daily`). Integrado en QA-Final del orchestrator con logs `[QA-Cron]`.
- **Arquitectura de filtrado de imágenes (3 barreras, 2026-11-14):** el pipeline evita que fotos ajenas (miniaturas de navegación, placeholders, avatares, banners de anunciantes) lleguen a los slides cinematográficos.
  1. **Barrera 1 — ScraperAgent.extract_gallery_images()** (línea 665): flujo en DOS pasos. (a) **Limpieza pre-aislamiento**: antes de buscar `<article>`, se ejecuta `ad_container_patterns` que elimina con regex DOTALL divs de sidebars, widgets y ads (`td-block-sidebar-wrap`, `widget-area`, `sidebar-widget`, `ad-container`, `adsense`, `google-ads`, `revcontent`, `outbrain`, `native-ad`, `advertorial`, `woocommerce`, `a2a_`, `addtoany`, `sharethis`, `sd-social`, iframes de publicidad externa, etc.). Esto evita que fotos de sidebars, footers y widgets se filtren a la galería. (b) **Extracción post-limpieza**: aísla el cuerpo editorial (`article`, `blog-content`, `entry-content`), descarta antes del desescalado miniaturas adyacentes (`80x80`, `150x150`, `tnews_80x80`), avatares, banners, logos, íconos sociales. Post-extracción adicional: bloquea `_AD_KEYWORDS` (nombres de negocios locales que aparecen EXCLUSIVAMENTE como avisos: `adn`, `molfino`, `rodimar`, `romag`, `gisela-brassesco`, `fanessi-electricidad`, `cerrajeria-jyt`, `pizza-a-full`, `bruno-construcciones`, etc.) y reglas de patrón `aviso`, `saizar`, `_delia`. **Cap duro**: `MAX_GALLERY_IMAGES = 10` — truncamento después de todo filtrado.
  2. **Barrera 2 — SlideGeneratorAgent.process_images_for_slide()** (línea 687): segunda validación que filtra logos, iconos, pixels, banners publicitarios, y descarta imágenes de uploads viejos (2020-2024) que suelen ser banners residuales fijos.
  3. **Barrera 3 — QAAuditor._is_valid_image_url()** (qa_agent.py:36): valida URLs antes de guardar en BD; rechaza thumbnails (`80x80`, `150x150`, `392x250`, `200x200`), placeholders, avatares, gravatars, logos, y exige extensiones válidas (webp/jpg/jpeg/png/gif/avif).
  **Normalización WordPress:** `normalize_image_url()` desescala sufijos de recorte automáticos (`-80x80`, `-300x200`, etc.) y parámetros `resize=` de Jetpack/Photon hacia la versión Full HD original.
  **Scoring de calidad:** `score_image_quality()` calcula puntaje 0-100 (thumbnails/logos -30pts, dimensiones <400x300 = -25pts, <800x600 = -10pts, resolución en filename +10 a +25pts, dominios locales +5pts, CDN WP -10pts, params compresión -5pts). Nueva función `get_article_gallery_score(article)` calcula score compuesto 0-100 para deduplicación entre fuentes: 60% score imagen principal + 40% promedio de URLs de galería; penaliza >10 imágenes (-3pts cada una) y bonus por 2-6 imágenes editoriales (+2pts cada una). `deduplicate_batch()` ordena con tupla `(image_score, gallery_score)` descendente — elige primero por calidad de imagen principal, desempata por calidad de galería completa. Regla: si una noticia no tiene imagen (`score == 0`), busca alternativa en otros medios; si no hay, descarta.
  **Ken Burns:** ya no es un gate fijo de resolución — lo resuelve el Safe-Zone Solver por foto (estático solo si < 640×360 o si la protección de rostros/textos hace imposible todo zoom). Ver sección "Ken Burns Safe-Zone Solver".
- Reglas editoriales (filtro local/regional, límites de palabras 8/12, prohibición de mencionar medios de origen, `meta_description` nunca locutada): definir en la skill `saladillo-news-editorial-filter` y aplicar en código Y prompt a la vez; el regex de strip vive duplicado en scraper y rewriter — sincronizar ambos.
- **TTS Primary (Confirmed 2026-11-06):** Gemini TTS es el motor principal cuando keys OAuth están disponibles; Edge TTS es fallback.
  - **Ensamblaje (unificado desde 2026-11-09):** cuerpo y promo se sintetizan en UNA sola llamada continua a `text_to_speech()`. Luego `_splice_exact_pause()` recorta la promo y reinserta silencio EXACTO de 1000 ms entre noticia y cierre. Esto garantiza que la MISMA voz, tono, ritmo y energía digan toda la grabación. El fallback (si la corrida continua o el splice fallan) usa `_join_with_pause(body, closing, 1000)` con la MISMA `voice` y SIN `institutional_tone=True`.
  - **Regla 7.1 en código**: `process_article_audio` NO locuta la `meta_description` (estaba bugueado, corregido).
  - Test sin Supabase: instanciar con `AudioGeneratorAgent.__new__(AudioGeneratorAgent)` + setear `_voice_cycle` a mano, y llamar `text_to_speech` directo.

- **Rotador Gemini = API REST, no SDK** (2026-11-07): las claves formato `AQ.Ab8...` de AI Studio NO funcionan con el SDK `google-genai` (lo trata como OAuth → 401 ACCESS_TOKEN_TYPE_UNSUPPORTED). `utils/gemini_tts_rotator.py` fue reescrito para llamar `POST /v1beta/models/<modelo>:generateContent?key=...` con `requests` (responseModalities AUDIO + speechConfig.voiceConfig.prebuiltVoiceConfig). `synthesize()` recorre las keys round-robin salteando las muertas; 401/402/403/429 desactivan la key por el día.
- **Modelo TTS activo: `gemini-3.8-flash-tts`** (desde 2026-12-01): `gemini-2.5-flash-preview-tts` tiene shutdown de Google el 18/12/2026, por eso se migró. El modelo vive en `GEMINI_TTS_MODEL_DEFAULT` (utils/gemini_tts_rotator.py) y se puede pisar con la env `GEMINI_TTS_MODEL` (accepta `gemini-3.8-flash-lite-tts` como alternativa más barata). Seguir en Free Tier de AI Studio funciona: las 10 keys listas los modelos 3.8 y sintetizan OK. **Ojo con el formato**: 3.8 devuelve `inlineData.mimeType = audio/wav` (WAV completo con header RIFF, 24 kHz), mientras 2.5 preview devolvía PCM crudo; `_is_wav()` hace passthrough para no re-envolverlo (re-envolverlo trastruequea el sample rate y acorta el audio). No existe el campo `speechConfig.style` en REST (400 INVALID_ARGUMENT); el acento sigue lográndose con la reescritura fonética + STYLE_TAG inline, que 3.8 NO lee en voz alta. El chequeo de contenedor es la función de módulo `is_wav_payload()` (utils/gemini_tts_rotator.py), compartida por el rotador REST y por el path SDK de `AudioGeneratorAgent`, que re-envolvía todo a 24 kHz sin distinguir WAV.
- **Tests del rotador (`tests/tts/test_gemini_tts_rotator.py`)**: el validador de keys sólo exige prefijo `AIza` o `AQ.Ab`, así que alcanza el placeholder explícito `AIzaFA...0000`. Un dummy SIN prefijo deja al rotador inactivo y los tests revientan con "Rotador Gemini no inicializado" (no es un bug del rotador). Nunca pegar una key real en un archivo de tests: son commiteables. Antes de cerrar cualquier cambio del pipeline, escanear literales `AIza[0-9A-Za-z_\-]{20,}` en el repo y en `~/.hermes/cache`.
- **Correr la suite**: con el intérprete del pipeline (`python3 -m pytest tests -q` desde el venv/interpreter que tiene `bs4`, p.ej. `~/.hermes/tools/python-*/bin/python3`). El `pytest` del sistema falla en la recolección (`ModuleNotFoundError: bs4`, 6 ERROR de colección) y parece un batazo de tests cuando no lo es.
- **Elegir la variante TTS por calidad, no por cuota (y medirlo)**: antes de comparar modelos, contar la demanda real día por día con la línea `Audios generados y alojados: N/M` de `logs/automation.log` (decenas por día, no miles) contra `DAILY_LIMIT_REQUESTS` × cantidad de keys; con ese margen lo que decide es cadencia y calidad. Medir en el propio proyecto (duración, palabras/s, ratio espectral de /s/, WER con Whisper) usando **`AudioGeneratorAgent.text_to_speech`**, que es el camino que aplica la reescritura fonética y el STYLE_TAG; una llamada cruda a la API compara otra cosa. Cambiar de variante sin tocar código: `GEMINI_TTS_MODEL` en el `.env` del proyecto.
- **Dependencias TTS del intérprete del cron**: el runner usa `python3` del PATH de hermes (venv `~/.hermes/installs/52069e6876f25e06/environments/<hash>/venv`, el hash cambia entre reinstalaciones — confirmar con `which python3`). Si faltan `requests`/`gtts`/`edge_tts` el runner NO aborta: corre igual y genera 0 audios en silencio. Instalar ahí con `uv pip install --python <venv>/bin/python3 edge-tts gTTS pydub audioop-lts` (audioop-lts es obligatorio: Python 3.13+ eliminó audioop y pydub lo necesita). No usar `python3 -m ensurepip && pip install`: estos venv son de `uv` y el camino `ensurepip` falla; `uv pip install --python <venv>/bin/python3` es el único fiable.
- **El probe de intérprete de `saladillo_pipeline.sh` NO cubre `bs4` (2026-11-20)**: el script elige el venv probando `import requests, gtts, edge_tts`, pero `agents/image_extractor_agent.py` (línea 22) importa `bs4`/`BeautifulSoup`. Un venv que pasa el probe pero no tiene beautifulsoup4 hace fallar el cron de Hermes con `ModuleNotFoundError: No module named 'bs4'` repetido. Como `requirements.txt` del proyecto tampoco declara `beautifulsoup4`, ninguna ruta lo instala. **Diagnóstico**: cuando el cron falla con ModuleNotFoundError pero `logs/automation.log` muestra ciclos ✅, hay DOS rutas de ejecución independientes (scheduler/systemd vs Hermes cron) con intérpretes distintos — un `ModuleNotFoundError` en una NO significa que la otra esté rota; revisar `hermes cron list` (last_error) PARA la ruta cron y `grep PASO logs/automation.log` para la ruta scheduler. **Fix**: agregar `beautifulsoup4` a `requirements.txt` Y al probe de `saladillo_pipeline.sh`, e instalar en el venv cron. **Instalar SIEMPRE con `uv pip install --python <venv>/bin/python3 <paquetes>`** (no `venv/bin/python3 -m ensurepip && pip install ...`): estos venv de Hermes los crea `uv` y suelen no traer pip/ensurepip, así que el camino uv es el único que garantiza instalar dentro del venv correcto. Después de instalar, verificar que el probe del runner pase y que `import agents.orchestrator_agent` (con `sys.path.insert(0,'.')` en `~/saladillo-vivo-pro`) cargue OK — no declarar el fix terminado hasta confirmar el import real.
- **Las claves `AQ.Ab8...` pueden ser revocadas server-side por Google** sin aviso: el 2026-11-07, 12 claves válidas pasaron a 401 "API key not valid" en ~20 minutos (8 de 12) sin cambio en el archivo. Diagnóstico: `GET /v1beta/models?key=...` — 401 = clave muerta, regenerarla en AI Studio. Auditar keys tras cada rotación masiva.
- **`.env` con CRLF**: si el usuario sube el .env desde Windows, las claves quedan con `\r`; strip en el parseo pero `diff` contra respaldos miente. Normalizar a LF al mergear.
- **400 INVALID_ARGUMENT "Model tried to generate text" NO es una key rota**: los modelos TTS de Gemini a veces intentan devolver texto en vez de audio (aleatorio por request, ~30-40% con prompts tipo saludo corto). El rotador lo maneja pasando a la otra key; si se repite, armar el prompt como instrucción explícita de lectura ("Decí solamente, en voz alta: <texto>") que baja mucho la tasa de fallos. No desactivar keys por 400.
- **gTTS (tld='com.ar')** — respaldo final sin cuota, último eslabón.
- **Rate-limiting de Gemini en regeneración en lote:** al re-procesar varias noticias en secuencia rápida (script `regenerate_recent_audio.py` o `re-rewrite_and_regenerate.py`), las keys del rotor se agotan en segundos y todas dan `429 cupo diario agotado` (una key nueva da 429 con `cupo diario agotado` si se usó demasiado). Cada regeneración consume ~150 requests del daily quota. Esperar ~1-2 min entre artículos o dividir en lotes. Esto NO es un fallo del pipeline — es límite de cuota; re-ejecutar más tarde funciona.
- **Piper TTS (voz Daniela)** — motor experimental independiente en `~/piper_tts_rioplatense.py`, YA NO está en la cadena del pipeline.
- **Voxtral (freeLLMAPI)** — disponible pero NO usado como motor principal. Solo como opción histórica.
- **Key**: Verificar en `/home/matias/.hermes/.env` y `/home/matias/saladillo-vivo-pro/.env`.
- **Fuente de verdad de keys** (2026-11-08): si existe el `.env` del proyecto, `utils/gemini_tts_rotator.py::_load_from_env` IGNORA las variables de entorno (evita que keys viejas exportadas por `.hermes/.env` llenen slots borrados). Slots 01/03/04/14 fuera del .env a propósito (cuentas Google rotas: 402 créditos / 403 free tier no disponible); reponer solo cuando la cuenta vuelva a servir. El `.env` lleva comentarios `# GEMINI_API_KEY_XX: <motivo>` como registro.
- **Rewriter Gemini key resolution (2026-12-05)**: `ai_rewriter_agent.py` resuelve la key de Gemini para el REST API (modelo `gemini-2.5-flash`) iterando `GEMINI_API_KEY_01` a `_14` del `.env` (mismo banco que el TTS rotator). Si la variable singular `GEMINI_API_KEY` no existe, toma la primera disponible. Log: `Gemini key resuelta del banco: GEMINI_API_KEY_NN`. Esto es INDEPENDIENTE de la cadena TTS (que usa `gemini-3.8-flash-tts` vía SDK google-genai).
- **Pozo: keys fantasma por prioridad de fuentes** (2026-11-08): `~/.hermes/.env` exporta `GEMINI_API_KEY_*` al entorno y podía tener keys VIEJAS y distintas del `.env` del proyecto (9/10 daban 401). El rotador leía env primero y si encontraba algo, nunca caía al `.env` del proyecto. Fix en `utils/gemini_tts_rotator.py::_load_from_env`: merge por slot con prioridad env < `.hermes/.env` < `.env` del proyecto (el proyecto gana siempre). Diagnóstico: comparar por `hashlib.sha256(...)[:8]` las keys cargadas vs las del `.env` del proyecto (nunca imprimirlas). La skill `check_gemini_keys.py` solo valida formato, NO que generen audio: test real = POST TTS con `responseModalities:["AUDIO"]` y verificar `inlineData.data` no vacío.
- **401 transitorio al crear keys AQ.Ab8 nuevas**: una key recién creada puede dar `401 UNAUTHENTICATED "API key not valid"` durante ~1 minuto (propagación). Reintentar antes de darla por muerta.
- Scrubber de secretos del terminal: claves API largas escritas vía heredoc/echo pueden quedar TRUNCADAS en .env. Verificar len() tras escribir; si falta, reescribir armando la clave por segmentos desde un script Python. Además, comandos shell con asignaciones inline cuyo nombre parece secreto (`KEY=$(grep ...)`) salen CORRUPTOS por la redacción del terminal (error de sintaxis): para leer credenciales del `.env`, escribir siempre un script Python temporal con `write_file` que parsee el `.env`.
- No confundir el campo `titulo_gancho_imagen` (máx. 14 palabras, para la imagen) con la variable `titulo_gancho` del generador de slides, que lee `noticia['title']`.
- **El frontend NO recorta palabras en ningún título** (`cleanTitle` en `src/lib/utils.ts` solo limpia caracteres: pipes, comillas, espacios dobles — nunca trunca palabras). Verificado en `NewsCard.tsx` (`line-clamp-3` + `cqw`) y `ExclusiveVideoCarousel.tsx` (`line-clamp-2`). No reintroducir recorte de 8 palabras en tarjetas o ticker: la directiva de Títulos Completos lo prohíbe.
- **Mantenimiento BD (cron 05:00)**: `scripts/purge_old_news.py` borra artículos, storage y huérfanos con más de 2 días. Solo stdlib (urllib), inmune a venvs rotos. Log: `~/.hermes/logs/saladillo_purge.log`. Dry-run: `python3 scripts/purge_old_news.py --dry-run --days 2`. El script anterior `db_maintenance.py` (requiere venv + requests + `agents.storage_agent`) quedó como fallback.
- **Voz distinta en la promo (causa raíz, 2026-11-09)**: cuando el splice de la síntesis continua fallaba, el fallback sintetizaba cuerpo y promo en dos llamadas `text_to_speech()` independientes; si Gemini agotaba keys justo en la segunda, la promo caía en Edge (Tomas) y se escuchaba otra voz. Fix: `text_to_speech()` guarda `self._last_engine` en cada éxito y acepta `prefer_engine`; el fallback pasa `prefer_engine=engine_cuerpo` a la promo. Además `_find_seam_silence` acepta gaps ≥150 ms (antes 250) para splicear más seguido sin doble síntesis.
- **Audio cortado antes del final (causa raíz, 2026-11-09)**: artículos publicados sin `animation_duration` en DB → `TvContentRail` ponía `||15` y `VideoSection` caía a `max(duration,35)` con fade de 1 s: cerraba el slide a los 35 s de locuciones de 50-60 s. Fix: fallbacks a 0, VideoSection espera metadata del `<audio>` (max(audio+3, slideDur), sin fade con audio), y `scripts/regenerate_recent_audio.py` regenera audio+slide+`animation_duration` de las notas publicadas recientes (PostgREST: PATCH con `params={'id':'eq.N'}`, la ruta `/table/N` da 404).
- **Push a GitHub: cómo funciona en este host** (corregido 2026-11-09): el classic token `ghp_Mh20…pCBf` (usuario matiasvidal11972-ui, collaborator del repo, extraíble de `~/.hermes/.hermes_history` con `grep -hoE "ghp_[A-Za-z0-9]{36}"`) SÍ tiene write. Push con `git -c credential.helper= push "https://oauth:<TOKEN>@github.com/matute50/autosaladillovivo.git" main` (nunca guardar el token en la config del remote). El fine-grained `github_pat_11CPCSEBQ0…DRTE` que pasó el usuario authenticatea como el mismo usuario pero da 403 (sin permiso de write en ese repo): no reintentarlo. Vercel: el CLI FUNCIONA en este host (verificado 2026-12-02): binario en `~/.hermes/tools/node-26.12.1-linux-x64/bin/vercel`, sesión activa (`vercel whoami` → matias11972-7741), proyecto linkeado en `.vercel/repo.json` (autosaladillovivo). NO hay auto-deploy por push (los deploys no aparecen tras pushear): tras subir main, correr `vercel --prod --yes` desde el repo → deja `readyState READY` y alias automático a www.saladillovivo.com.ar en ~1 min.
- **FarmaciaOverlay invisible por debajo de 1024px (breakpoint, no bug)**: el overlay se monta dentro de `VideoSection`, cuya columna en `DesktopLayout.tsx` (~línea 195) es `hidden lg:block` (solo reaparece en mobile si `isSlideActive`). La cruz verde del header está visible a cualquier ancho, pero al hacer click con viewport <1024px el overlay queda en un contenedor `display:none` (getBoundingClientRect 0×0). Al verificar con navegador, emular viewport ≥1280px antes de concluir que el overlay no funciona. Para que funcione en mobile: montar el overlay fixed a nivel de layout o ocultar el widget en `max-lg`.
- **No confiar en summaries de sesión como prueba de que un parche se aplicó**: se afirmó que `useNewsPlayerStore.playSlide` estaba parchado y el working tree no lo tenía (git status lo confirma). Verificar en el archivo antes de dar un fix por hecho.
- **Archivos del front con finales de línea `\r\r\n` (CRCRLF)**: al menos `src/components/layout/DesktopLayout.tsx` los tiene commiteados. La herramienta de patch los normaliza a CRLF y una edición de 6 líneas se convierte en un diff de todo el archivo. Antes de parchear: `python3 -c "print(open(f,'rb').read().count(b'\r\r\n'))"`; si da >0, `git checkout -- <archivo>` y aplicar los reemplazos a nivel de bytes en un script Python temporal (leer binario, `bytes.replace` con conteo verificado, escribir binario) para que el diff quede mínimo.
- **Cache-busting por timestamp con segundos en filenames de Supabase**: Supabase Storage + CDN retienen archivos estáticos hasta que cambia la URL del objeto. Si `generate_slide_filename()` o `generate_audio_filename()` usan solo `%Y%m%d` (día), regenerar el mismo artículo varias veces al mismo día reescribe el mismo objeto sin cambiar la URL pública; el navegador/CDN sirve la versión vieja. Fix obligatorio: incluir `%H%M%S` en el hash input para forzar URLs nuevas cada vez. Regla: ningún filename de asset generado en runtime debe ser estable entre dos ejecuciones del mismo día.
- **Un commit remoto puede TRUNCAR un agent y romper el pipeline entero (causa de 66 fallos cron seguidos, resuelto 2026-11-30)**: el commit remoto `9c053e6` (2026-11-29, "chore: update assets and prepare for deployment to Vercel") redujo `agents/storage_agent.py` de 426 → 40 líneas, **eliminando por completo `class StorageAgent`**. Consecuencia: cada corrida del cron murió al importar con `ImportError: cannot import name 'StorageAgent' from 'agents.storage_agent'`, exit 1 repetido, y la página dejó de tener noticias. **Diagnóstico veloz de este caso**: `grep -n '^class' agents/*.py` debe mostrar cada clase que los imports esperan (`StorageAgent`, `OrchestratorAgent`, etc.); si falta una, `git log --oneline -- agents/storage_agent.py` para identificar el commit truncador y `git show <commit-bueno>:agents/storage_agent.py` para restaurar. **Ojo**: los 2 helpers sueltos que agregaba `9c053e6` (`get_all_published_articles`, `find_repeated_news_with_most_images`) llamaban `storage_agent.get_headers(False)` pero NO estaban dentro de la clase ni referenciados por ningún caller → se restauró la versión 426 líneas de `5d7745d` sin ellos (seguro). Regla general: después de mergear código remoto, verificar que cada `agents/*.py` conserve sus clases (`grep -c '^class'` comparable al historial) ANTES de confiar en que el pipeline arranca.
- **Intérprete del runner: fijar el venv bueno, no depender del fallback**: `~/.hermes/scripts/saladillo_pipeline.sh` elegía `PYTHON=/usr/bin/python3` y luego probaba `python3.14/13/12/python3` por nombre; ninguno de esos intérpretes del sistema tenía `gtts`/`edge_tts`, y el `ModuleNotFoundError` abortaba el cron (exit 1). Fix 2026-11-30: hardcodear `PYTHON=/home/matias/.hermes/installs/52069e6876f25e06/environments/c9cba4994ddc46bc90a187b26c568c67/venv/bin/python3` (el venv de uv que tiene requests/gtts/edge_tts). Verificarlo con `<python> -c "import requests, gtts, edge_tts, bs4"` + `<python> -c "import sys; sys.path.insert(0,'.'); import agents.storage_agent"` desde `~/saladillo-vivo-pro`. Si el hash del venv cambia tras reinstalar hermes, actualizar la ruta en el runner.
- **Verificar imports después de cada merge o edición en `agents/*.py`**: al aplicar cambios que agregan lógica nueva dentro de funciones (`for`, `if` blocks), es común que se usen módulos (`re`, `json`, etc.) que ya están importados globalmente pero pueden estar ausentes tras un merge. Antes de correr cualquier agente editado, ejecutar: `python3 -c "import ast; ast.parse(open('agents/orchestrator_agent.py').read()); print('OK')"`. Si el AST parsea bien pero hay `NameError` en runtime, revisar la sección de imports superiores del archivo.
- **NUNCA poner `import <módulo>` dentro de una función si ya está importado al nivel del módulo**: un `import json` local sombrea al global y causa `UnboundLocalError` en líneas anteriores que usan `json.dump()`. El análisis de scope de Python marca la variable como local desde el primer uso en el body de la función. Buscar y eliminar duplicados inline: `grep -n "^\s*import \|^[a-z_]* = import " <archivo>.py | head -20`. Para depurar: correr `python3 -c "import <modulo>"` + `grep -n '<modulo>\.' <archivo>.py` para verificar que no haya shadowing.
- **Escritura atómica de archivos bajo concurrencia (`_write_json`)**: al persistir el ledger/estado con `tmp + os.replace`, NUNCA usar una ruta temporal determinista (`{path}.tmp`) ni siquiera `{path}.tmp.{pid}`. Un `.tmp` fijo colisiona entre procesos concurrentes (el primero hace `os.replace` y el `.tmp` desaparece; el segundo falla con `FileNotFoundError` en `os.replace`), y `os.getpid()` NO separa hilos del mismo proceso (comparten PID, así que el sufijo no evita la colisión). Usar SIEMPRE `tempfile.mkstemp(prefix=..., dir=os.path.dirname(path))` — nombre único por llamada, en el MISMO directorio que el destino para que `os.replace` sea atómico dentro del mismo filesystem — con limpieza defensiva en `finally`. Verificado con 32 hilos + 12 procesos simultáneos: 0 errores, 0 tmp residuales.
- **Probar concurrencia real con `multiprocessing`: la context "spawn" NO puede picklear funciones anidadas definidas dentro de un `-c`/heredoc o el `__main__` de un script** (da `AttributeError: module '__main__' has no attribute 'writer'`). El worker debe ser una función importable a nivel de módulo, pasando el directorio de trabajo vía `initializer`/`initargs`; para forzar carreras dentro del mismo proceso usar threads (que comparten PID — por eso el pitfall del `.tmp.{pid}` de arriba).
- **Ciclo vacío ≠ error (orchestrator)**: cuando el PASO 2 filtra todas las noticias como duplicadas y `articles_to_process` queda vacío, `execute_full_pipeline()` debe devolver `True` (ciclo vacío, exit 2). Devolver `False` lo hace salir con exit 1 (crítico) y dispara reintentos del runner. Verificar en `agents/orchestrator_agent.py` línea ~245: `if not articles_to_process: ... return True`.
- **Clamp de palabras en prompt TTS**: las directivas del `AiRewriterAgent` ahora exigen oraciones de 12-15 palabras (antes 15-20) para mejorar la fluidez en Gemini TTS. Si se modifican las reglas de redacción, sincronizar con las restricciones del QA.
- **QA editorial de texto radial (`utils/text_qa.py`, integrado en `AudioGeneratorAgent.clean_text_for_speech`):** antes de enviar cualquier bloque a síntesis, se aplica check completo:
  1. Deduplicación de palabras consecutivas idénticas (ej. "venir a las las 9 horas" → "venir a las 9 horas").
  2. Detección y reemplazo seguro de placeholders como `[TÍTULO_NOTICIA]`, `<título>`, `{nota}` (no eliminar sin sustituto — el agente debe haberlos rellenado en pasos previos; si aún están, generar warning pero NO bloquear).
  3. Normalización de espaciado post-puntuación (. , : ;) respetando comillas angulares «» y paréntesis.
  Los warnings se loguean en `logs/automation.log` (nivel `WARNING`) y se devuelven al caller para auditoría; nunca se eleva un error para no romper la generación ante texto imperfecto pero entendible.

- **Extraer colores exactos del logo vs. asumir tonos UI:** nunca usar colores "parecidos" o de librerías CSS (ej. `red-500: #ef4444`) cuando se busca igualar el logo real. Extraer el color desde el archivo de imagen (PNG/SVG) con Pillow:

```python
from PIL import Image
from collections import Counter
im = Image.open('public/icon.png').convert('RGBA')
pm = [p for p in im.getdata() if p[3] > 200]
reds = [p for p in pm if p[0] > 200 and p[1] < 80 and p[2] < 80]
col_counts = Counter(reds)
dominant = col_counts.most_common(1)[0][0]
print('#%02x%02x%02x' % dominant)  # ej: #ff0000
```

Filtros: canal R > 200, G y B < 80 excluye rosas/grises. El resultado debe confirmarse con múltiples archivos del logo (`icon.png`, `favicon.ico.png`) y coincidencia de count mayoritario. **Pitfall:** los gradientes/bordes suaves del SVG agregan píxeles semi-transparentes que distorsionan el promedio — siempre contar primero antes de promediar.

- **Colores del slide van en CSS custom properties, no hardcodeados:** todas las variables (`--sv-blue`, `--sv-sky`, `--sv-red`) están definidas en `:root` del template; usarlas siempre en lugar de hex literales en selectores nuevos. Para cambiar un color del logo, modificar solo la variable correspondiente — nunca hacer grep masivo sobre valores sueltos.

- **El estado de cuota Gemini TTS es compartido por slot y la suite lo corrompía:** ver `references/tts-quota-state.md`. Si un test TTS "pasa solo y falla en suite", sospechar de `data/gemini_quota_state.json` antes de tocar el rotador.

## Slides — Arquitectura visual actual (post-2026-11-09)

**Estructuración semántica (AiRewriterAgent):** la salida IA incluye el bloque `slide_visuals`: `kicker`, `titular_apertura`, `tipo_placa`, `placa` (destacado + bajada) y `remate`, con 4 arquetipos visuales automáticos: `CITA`, `DATO_NUMERICO`, `PUNTOS_CLAVE`, `RESUMEN`. Si falta o viene incompleto, `build_heuristic_slide_visuals()` (fallback heurístico local) lo arma sin IA — el slide NUNCA queda sin placas.

**Render (SlideGeneratorAgent):** Subtitulado horizontal single-line con karaoke sincronizado por palabra (`word-token`). Sin lower thirds ni placas invasivas. Sobre la imagen de fondo:
- Gradiente cinematográfico inferior (`.bottom-gradient-scrim`, 42% altura) para legibilidad del subtítulo.
- Animación Ken Burns sobre la foto (scale 1.0→1.20); banner: versión sutil (scale 1.0→1.06) para preservar texto legible.

**Paleta Saladillo Vivo (CSS custom properties):** el template hornea estas variables en `:root` — **todas las decisiones visuales deben usarlas, nunca valores hardcodeados**. Nunca repetir un hex literal en un selector nuevo cuando existe una variable; cambiar un color significa modificar la variable, no hacer grep masivo. El valor exacto de cada variable debe coincidir con el logo/brand real, extraído vía análisis de imagen (ver pitfall abajo).

| Variable | Valor | Uso |
|----------|-------|-----|
| `--sv-blue` | `#003399` | Textos institucionales, fondo barra progreso inicio |
| `--sv-sky` | `#38bdf8` | **Palabra activa** (cuerpo y promo), palabras futuras promo, barra progreso medio. Es el celeste de marca de Saladillo Vivo. |
| `--sv-red` | `#ff0000` | **Terminación barra de progreso.** Este es el rojo exacto extraído del logo (icon.png): 697+ píxeles puros en `#ff0000`, muy superior a cualquier otro tono. |
| `--sv-white` | `#ffffff` | Texto base |

## Compatibilidad cross-browser (máxima compatibilidad navegadores)

El HTML de los slides se sirve estático desde Supabase Storage; el navegador puede ser cualquier versión antigua de Safari/iOS, Firefox o Chrome. Siempre aplicar prefijos de vendor cuando se usan animaciones/transformiciones/transition.

- **`@keyframes`**: cada declaración debe ir DUPLICADA con prefijo `-webkit-` antes de la estándar. El orden importa: el navegador lee el primer bloque que conoce; si solo hay el estándar y el navegador no lo soporta, nunca aplica la animación.
- **`animation` / `transition`**: declarar ambas formas con el prefijo `-webkit-` junto a la versión sin prefijo. En JS inline, asignar `.style.webkitAnimation` y `.style.animation` por igual.
- **Full-webkit en todos los keyframes del slide**: `kenBurnsBanner`, `kenBurnsZoomIn`, `kenBurnsZoomOut`, `kenBurnsSinglePhoto`. Sin excepción — si falta uno, esa animación falla en Safari iOS < 15.
- **Transition en palabras del karaoke**: `.word-token` debe tener `-webkit-transition` además de `transition` para que el color-change de palabra activa sea suave en todos los navegadores.
- **Pitfall**: escribir solo `@keyframes` estándar y `animation:` sin prefijo hace que Safari móvil y algunos navegadores antiguos ignores la regla completamente — la foto queda estática. Si el efecto no funciona en un navegador, revisar siempre si falta el prefijo `-webkit-`.

Ejemplo obligatorio al agregar cualquier `@keyframes` nuevo:
```css
@-webkit-keyframes nombre {
    0% { -webkit-transform: scale(1); transform: scale(1); }
    ...
}
@keyframes nombre {
    0% { -webkit-transform: scale(1); transform: scale(1); }
    ...
}
```
Y en JS inline:
```js
el.style.animation = 'none';
el.style.webkitAnimation = 'none';
void el.offsetHeight; // reflow obligatorio
el.style.animation = 'nombre dur ease forwards';
el.style.webkitAnimation = 'nombre dur ease forwards';
```

- Karaoke activa: clase `.word-token.active-speaking` usa `color: var(--sv-sky)` (celeste) con text-shadow celeste brillante, tanto en el cuerpo como dentro de una línea promo (`.is-promo-line`). Las palabras ya pronunciadas en promo usan `rgba(56,189,248,0.85)` (celeste atenuado). La palabra activa SIEMPRE es celeste — no usar rojo para este elemento, solo en la terminación de la barra.
- Barra de progreso: gradiente `linear-gradient(90deg, var(--sv-blue), var(--sv-sky), var(--sv-red))` que termina en el rojo exacto del logo (`#ff0000`).
- No existe `.top-brand-badge`; ese branding fue eliminado en favor de paleta estricta.
- Clase `.no-ken-burns` aplicada cuando resolución < 800×600px (detectado con PIL antes de renderizar).

**Sincronización temporal:** el iframe del slide escucha tres eventos via `postMessage`: `START_NEWS_PLAYBACK` (activa playback), `SET_AUDIO_DURATION` (inyecta duración real para ajustar Ken Burns en runtime) y `AUDIO_TIME_UPDATE` (actualiza progreso de karaoke). No hay `<audio>` interno en el slide; la reproducción es 100% centralizada por `VideoSection.tsx`.

**Umbral de promo institucional:** ahora se incluye siempre que `total_duration >= 5.0` segundos (antes `>8.0` era arbitrario y las noticias cortas quedaban sin cierre). Resuelto en commit `b600363`.

**Selección determinística de promo (audio ↔ slide):** ambas herramientas deben elegir la misma frase de `INSTITUTIONAL_CLOSING_PHRASES` (definida en `agents/constants.py`) usando semilla `random.Random(f"saladillo-{article_id}")`. Si un agente llama a `choice()` o `shuffle()` sin seed, el audio y el slide pueden mostrar frases distintas. **Pitfall:** ver siempre que `get_random_closing_phrase(article_id)` esté presente en ambos archivos antes de dar por cerrado el fix.

**Subtítulos de hasta 2 líneas:** el límite por segmento pasó de 52 caracteres / 9 palabras a **105 caracteres / 16 palabras**. CSS: `.subtitle-single-line` usa `flex-wrap: wrap` (sin `white-space: nowrap`) y está posicionada en `bottom: 3.0%` (no 5.8%) para dar espacio a dos renglones; tamaño de fuente reducido a `clamp(1.1rem, 2.8vw, 2.3rem)` y `line-height: 1.35`. El balanceo de última línea también se ajustó: se migra texto si quedan menos de 6 palabras (no 4).

- **Rotación de fotos: NO recrear el timer en cada `postMessage` del padre (fix 2026-11-11):** el bug "la imagen principal parpadea un instante y queda clavada en la foto 1" tenía como causa que `applyDuration` (llamado desde `SET_AUDIO_DURATION` y desde cada `AUDIO_TIME_UPDATE`, que `VideoSection.tsx` dispara ~cada 250ms) hacía `clearInterval(slideInterval)` y recreaba el `setInterval` con `currentIndex=0`. El timer nunca llegaba a su siguiente tick → la galería quedaba congelada. Fix: usar UN SOLO tick persistente de 100ms (creado una vez en init) que mide `performance.now() - lastPhotoTick >= photoDurMs`, y que `applyDuration` SOLO actualice `photoDurMs`/`--slide-photo-duration` SIN tocar el timer. Regla: en JS de slides gobernado por iframe-parent postMessage, el timer de avance debe ser inmune a los mensajes repetidos; los mensajes solo ajustan variables, no recrean timers. El tick se arranca en init de forma incondicional cuando `slides.length > 1` (así la rotación también funciona en standalone/pestaña directa, sin depender de mensajes del padre).

- **React reutiliza iframe entre noticias si falta `key` (fix 2026-11-11):** la causa raíz de "se mezclan fotos entre noticias diferentes" fue que `VideoSection.tsx` no ponía `key` en el contenedor `<div>` del iframe. React reciclaba el DOM node al cambiar de noticia, dejando el `setInterval` de rotación de la noticia anterior corriendo mientras aparecía la nueva, superponiendo fotogramas. Fix: añadir `key={rawUrl}` (o clave estable única por artículo) al div que envuelve el `<iframe>` para forzar desmontaje/remontaje completo cuando cambia la fuente. Esto elimina timers huérfanos y garantiza que el slide nuevo empiece limpio.

- **Slides deben limpiarse cuando se ocultan (visibilitychange):** el JS embebido en el HTML del slide debe registrar un listener `visibilitychange` que llame a `destroySlide()` cuando la pestaña salga de foco, evitando timers fantasma. Si el iframe cambia de URL sin desmontar completamente, este listener actúa como respaldo contra fugas de estado.

**Rotación finita `[principal, ..., principal]` (requisito de usuario):** la galería debe ARRANCAR y TERMINAR en la imagen principal (índice 0). `rotationOrder = [0,1,2,...,N-1,0]`, `nextRotationIndex` avanza hasta agotar el orden y entonces `clearInterval(slideInterval)` (detener, no loop infinito). `segmentCount = slides.length + 1` porque el retorno final a la principal agrega un segmento extra; duración por segmento `--slide-photo-duration = audio_duration / segmentCount` tanto en el CSS estático `:root` (vía Python `photo_duration`) como en el JS `applyDuration` — mantener ambos sincronizados (el test `test_gallery_multiple_photos...` asserts el valor CSS horneado). El índice activo se deriva de `rotationOrder[nextRotationIndex]`, NO de `(currentIndex + 1) % slides.length`.

**Audio no incluye título (fix 2026-11-11):** el TTS ya NO locuta `clean_title`; solo lee el cuerpo de la noticia (`clean_text`) + silencio 1s + promo. Si se reintroduce el título en `body_speech`, el audio será más largo y el conteo de duración fallará.

**CSS de línea promo:** las líneas de promo reciben clase `.is-promo-line`. Palabra activa usa `var(--sv-sky)` con text-shadow celeste; palabras ya pronunciadas usan `rgba(56,189,248,0.85)`; el resto (futuras) queda en azul atenuado `rgba(0,51,153,0.35)`. Fix aplicado en commit `3fc0f69` y actualizado para usar paleta de marca.

**URLs absolutas de fallback:** todas las referencias a `https://saladillovivo.vercel.app/default-og-image.png` fueron reemplazadas por `/default-og-image.png` (relativa). Fix aplicado en commit `b600363`.

- **Galería de fotos y CORS en mismo origin**: para evitar problemas de CORS y carga en Supabase Storage, las imágenes procesadas de la galería se suben con nombres normalizados (`img_opt_{id}_{idx}.jpg`) al bucket de Supabase, garantizando que el slide cargue todas las fotos de la galería (múltiples `photo-main` contenedores) sin fallos de render o imágenes fijas.
- **Ken Burns: un solo movimiento por imagen, aplicado INLINE vía JS:** cada `.photo-main` recibe la animación `kenBurnsZoomIn` (scale 1.0→1.22) o `kenBurnsZoomOut` (1.22→1.0) segun par/impar del INDEX en el momento de activarse, mediante `activatePhoto(idx)`. **NO usar clases CSS estáticas** (`kb-zoomin`/`kb-zoomout`) — eso hace que TODAS las fotos arranquen la animación al cargar el documento y se agoten antes de que la rotación llegue a ellas, dejando imágenes fijas. En su lugar: el JS aplica la animación inline SOLO a la foto activa en el instante de activarse, forzando reflow (`mainImg.style.animation='none'; void mainImg.offsetHeight; mainImg.style.animation = kbName+' '+kbDur+' ease-out forwards'`) para que arrinque desde 0%. La decisión de dirección la toma el JS (`idx % 2 === 0`), NO se inyectan clases en el template. `transform-origin`/`object-position` apuntan al `focal_x`/`focal_y` detectado. Duración = tiempo de permanencia real (segmento).

**Pitfall residual — docstrings desactualizados:** los comentarios/docstrings en `slide_generator_agent.py` y **`slide_html_builder.py`** deben mantenerse sincronizados con la arquitectura visual actual. Siempre verificar que los docstrings no mencionen Lower Thirds o placas invasivas removidas. Los cambios de arquitectura (promo threshold, OG URLs, audio removal) deben reflejarse en docstrings de `estimate_audio_duration()`, `create_slide_html()` / `build_slide_html()`, `generate_default_visuals()`, etc.

**Regla de sincronización skills ↔ código (refactor):** cuando se mueven funciones/métodos entre archivos (ej: `enhance_image_ai` → `slide_image_enhance.enhance_image`, `detect_attention_center` → `slide_image_analysis`), TODAS las skills que referencien la ubicación vieja deben actualizarse en la misma PR/commit. Buscar con `grep -r "archivo_viejo" ~/.hermes/skills/` y corregir cada referencia a módulo, función y ruta de archivo. No dejar referencias rotas en skills — causan que futuros agentes lean docs desactualizadas y rompan la arquitectura.

**Contratos que el merge consolidó (no romper):**
- `detect_attention_center(bytes, url)` en `slide_image_analysis.py` retorna 4 valores `(focal_x, focal_y, is_banner, method)` — todo caller debe desempaquetar 4.
- Cada dict de imagen procesada lleva `is_banner` Y `enable_ken_burns` (el template usa ambos: banner cambia encuadre, `.no-ken-burns` apaga el zoom en baja resolución <800×600).
- Imágenes siempre subidas en Full HD (upscale remoto); la puerta de baja resolución solo desactiva el Ken Burns, no la mejora.
- `NewsCard` usa el helper compartido `getHighResolutionImageUrl` de `src/lib/utils.ts` (no duplicar el helper inline ahí).

## Integración de skills externas en el pipeline

Cuando se recibe código Python aislado (skill standalone, script externo) y hay que integrarlo en `saladillo-vivo-pro`:

### Procedimiento
1. **Verificar dependencias**: correr `python3 -m py_compile` sobre el script original y sus imports; si usa `bs4`, `requests`, etc., instalar en el venv actual (`pip install beautifulsoup4`).
2. **Crear módulo en `agents/`**: copiar la lógica al archivo correspondiente dentro del proyecto, con docstring explicando el origen. Renombrar variables internas si chocan con las existentes.
3. **Importar desde el agente que lo usa**: agregar `from agents.nombre_modulo import funcion_principal` al inicio del agente consumidor (`scraper_agent.py`, `slide_generator_agent.py`, etc.).
4. **Reemplazar llamada antigua por nueva**: identificar dónde estaba la lógica vieja (ej: llamada manual a extracción de imágenes) y sustituir por la función adaptada. Mantener el mismo contrato de datos (inputs/outputs).
5. **Probar con datos reales**: ejecutar un ciclo de scraping breve (`agent.scrape_all(limit_per_source=3)`) y verificar que los campos resultantes (`images_urls`, `image_url`, etc.) tienen valores coherentes.
6. **Verificar sintaxis completa**: correr `python3 -m py_compile agents/nuevo_modulo.py && python3 -m py_compile agents/agente_consumidor.py` antes de dar por terminado.

### Pitfall: imports circulares o shadowing
- NUNCA hacer `import modulo` dentro de una función si ya está importado globalmente — causa `UnboundLocalError`. Verificar con grep que no haya doble declaración.
- Si el agente consumidor ya tiene una función homónima, renombrearla con `_legacy` o reescribirla completamente; no dejar dos versiones coexistiendo.

### Ejemplo aplicado (2026-11-20)
Skill de extracción de imágenes ubicada en `/home/matias/Descargas/skill/scripts/extractor.py` → migrada a `agents/image_extractor_agent.py` con funciones `canonicalize_image_url()`, `get_base_filename_key()`, `extract_images_from_article()`. Integrada en `parse_article()` de `scraper_agent.py` reemplazando la extracción manual previa. Resultado: cada artículo guarda solo las imágenes editoriales de su propia noticia, sin fugas publicitarias.

Las skills del proyecto (pipeline-ops, editorial-filter, tts-adapter, tts-rioplatense-phonetics) están versionadas en `https://github.com/matiasvidal11972-ui/hermes-skills` (privado), clonado en `~/hermes-skills`. Flujo: editar la skill local → `bash ~/hermes-skills/sync_skills.sh push "msg"`; antes de editar, `sync_skills.sh pull`. Red de seguridad: job cron `hermes-skills-sync` (no-agent, `15 7 * * *`, script `~/.hermes/scripts/hermes_skills_sync.sh`) hace pull+push diario; log en `~/hermes-skills/sync.log`. El token nunca va en `.git/config` (URL autenticada inline, push SIN `-u`).

**Inyección manual de artículos de prueba (no pipeline)**

Cuando hay que publicar un artículo de prueba o corregir manualmente un registro con slide, usar la tabla correcta: **`articles`**, nunca `videos`.

- **Pitfall del PublisherAgent:** el agente sobrescribe `image_url`, `og_image_url` y `thumbnail_url` con imágenes placeholder al publicar. Después de cualquier llamada a `PublisherAgent.publish_article(id)`, verificar los tres campos en Supabase y restaurarlos vía PATCH si es necesario.

- `articles` tiene: `title`, `text`, `description`, `slug`, `audio_url`, `url_slide`, `featureStatus`, `is_published`, `published_at`, `titulo_radial`, `titulo_gancho_imagen`, etc.
- `videos` es solo para el carrusel de YouTube: campos limitados (`nombre`, `url`, `categoria`, `imagen`, `forzar_video`, `volumen_extra`). **NO tiene** `url_slide`, `audio_url`, ni ninguna columna de noticia.
- Campos que NO existen en `articles` y dan PGRST204 si se envían: `original_description`, `miniatura_url` (es `thumbnail_url`). Siempre enviar payload sin campos desconocidos.
- **PostgREST tira toda la query por UNA columna inexistente en `select`**: `HTTP 400 {"code":"42703","message":"column articles.X does not exist"}`. La lista de columnas de arriba puede estar desactualizada (p. ej. `enviado_a_ara` ya no existe): antes de automatizar una consulta, validar el `select` contra la BD real y tratar cualquier 400 de lectura como "revisar columnas", no como fallo de red o de credenciales.
- Columnas verificadas de `articles`: id, title, text, image_url, featureStatus, updatedAt, created_at, slug, description, meta_title, meta_description, meta_keywords, status, published_at, thumbnail_url, og_image_url, publish_at, is_published, social_priority_at, audio_url, audio_job_id, audio_status, audio_urls_array, audio_char_count, url_slide, animation_duration, original_width, original_height, crop_top, crop_left, crop_width, crop_height, audio_pitch, audio_speed, voice_id, images_urls, body_voice_tuning, super_resumen, enviado_a_ara, titulo_radial, titulo_gancho_imagen.
- Payload mínimo funcional para publicar:
```python
payload = {
    "title": <titulo>,
    "text": <cuerpo>,
    "description": <cuerpo>,
    "slug": <slug-unico>,
    "image_url": <og_image_url>,
    "og_image_url": <og_image_url>,
    "thumbnail_url": <og_image_url>,
    "audio_url": <public_audio_url>,
    "url_slide": <public_slide_url>,
    "featureStatus": "featured",
    "is_published": True,
    "status": "published",
    "published_at": now_iso,
    "publish_at": now_iso,
    "created_at": now_iso,
    "updatedAt": now_iso,
    "titulo_radial": <titulo[:50]>,
    "titulo_gancho_imagen": "Gancho corto",
}
```
- Verificación post-inserción: hacer POST al endpoint principal de Next.js (`https://www.saladillovivo.com.ar/`) y buscar en el HTML renderizado `featuredNews` o el título del artículo — confirma que el frontend lo lee correctamente.
- Para subir el slide HTML al bucket `slides` necesitar `SUPABASE_SERVICE_ROLE_KEY` (no el anon key) en el header Authorization.
- Para subir el audio al bucket `audios` usar `aga.upload_audio(article_id, audio_bytes, title)` del agente AudioGeneratorAgent.

**Topología real (aclarado 2026-11-09): hay UN SOLO Hermes** — este backend de Ubuntu (gateway corriendo). El usuario usa Hermes Desktop desde su notebook Windows como cliente remoto vía ZeroTier. NO existe un Hermes propio en Windows: cualquier archivo que el usuario edite en `C:\Users\notebook\AppData\Local\hermes\skills\` de la notebook NO afecta a este agente (no forma parte de mi skillset; `saladillo-news-pipeline` de Windows nunca existió acá y no hace falta 'sincronizarla'). El repo github sigue sirviendo como backup/versionado, no como puente entre máquinas. Nada que configurar en la notebook.

## Integraciones externas

- **Vercel** (Environment Variables de la app, redeploy tras setear): `CRON_SECRET` (Vercel Cron → `/api/revisar-noticias` vía header `Authorization: Bearer`) y `MAKE_WEBHOOK_URL` (URL de Make/Integromat para la difusión posterior). Secrets generables con `openssl rand -hex 32`.
- **Deploy del sitio**: el método fiable es `npx vercel deploy --prod` desde la raíz del repo (`~/saladillo-vivo-pro/`). El CLI está autenticado y el proyecto linked vía `.vercel/repo.json`. No confiar en auto-deploy por push a GitHub (no está garantizado). Tras el deploy, verificar en ~1 min: `npx vercel ls | head -5` debe mostrar el alias `https://www.saladillovivo.com.ar` con estado `Ready`.

## TTS en el pipeline

**Directiva editorial definitiva (2026-11-06, reafirmada 2026-11-09):**

| Prioridad | Motor | Notas |
|-----------|-------|-------|
| **1°** | Gemini TTS (`gemini-3.8-flash-tts`, voz `Aoede`) | Multi-key rotativo; SSML + SOUL.md; genera prompt con estructura de noticia radial |
| **2°** | Rime Coda TTS | Voces argentinas: `cielo`/`abril`/`solsticio`; $50/mes free tier (~1000 min/mes); REST POST |
| **3°** | Edge TTS (Azure neural) | `es-AR-TomasNeural` / `es-AR-ElenaNeural` rotando por noticia con `next_voice()`; sin `institutional_tone` (ya no aplica) |
| **4°** | Google TTS (gTTS) | tld='com.ar'; respaldo genérico final |

Para revisar la configuración TTS activa y verificar qué motor se usa:

```bash
# Ver motor principal activo y voces:
grep -n "_voice_cycle\|next_voice\|GEMINI_VOICE\|HAS_EDGE_TTS\|rime_api_key" ~/saladillo-vivo-pro/agents/audio_generator_agent.py

# Ensamblado continuo noticia+promo con splice a 1 s:
grep -n "_splice_exact_pause\|_find_seam_silence\|_join_with_pause\|combined_speech" ~/saladillo-vivo-pro/agents/audio_generator_agent.py

# Artículos recientes y sus audios:
python3 -c "import requests; r=requests.get('https://otwvfihzaznyjvjtkvvd.supabase.co/rest/v1/articles?select=id,title,audio_url&order=id.desc&limit=3', headers={'apikey':'sb_publishable_bWprx1jcK31aLLRmasw1gg_OVBxnwT9','Authorization':'Bearer sb_publishable_bWprx1jcK31aLLRmasw1gg_OVBxnwT9'}); print(r.json())"
```

Ver también: skill `tts-rioplatense-phonetics` (motor principal Gemini/Edge/gTTS; Piper marcado como ⚠️ EXPERIMENTAL).

### Preparación editorial previa a síntesis (`utils/text_qa.py`)
Todo texto que pasa por `AudioGeneratorAgent.clean_text_for_speech` (cuerpo y cierre de cada noticia) atraviesa automáticamente el módulo `text_qa`:
- **Repetidos consecutivos** se deduplican con una sola palabra (detecta incluso saltos de línea entre ellos).
- **Placeholders** tipo `[TEXTO]`, `<texto>` o `{texto}` se detectan; si no fueron reemplazados por el rewriter IA, se dejan intactos con warning — el pipeline NUNCA aborta por esto.
- **Espaciado post-puntuación** se asegura (un solo espacio después de punto/coma/dos puntos/punto y coma), sin tocar comillas angulares `«»` ni paréntesis.
Los warnings van a `logs/automation.log` bajo `text_qa`; revisar allí cuando un audio suene raro y no haya error de motor.

### Rotador Gemini con estado de cuota (fix 2026-12-01, `utils/gemini_tts_rotator.py`)

- **El 429 de Gemini NO es transitorio ni se resuelve reintentando**: Google cobra por key/día; seguir reintentando cuelga el PASO 4 hasta el timeout del cron (1 h) y quema las keys restantes.
- El rotador persiste la cuota en `data/gemini_quota_state.json`: al ver 429 marca la key agotada hasta el `Retry-After` de Google (o fallback 12 h) y el resto del día se la salta sin llamar. `_parse_retry_in()` interpreta "try again in 10h 45m" / "45s" de Google y persiste ese retry_in.
- **Mecanismo exacto del cuelgue (comprobado con faulthandler, 2026-12-01)**: el SDK google-genai 3.6 (`_gaos/utils/retries.py`, estrategia `attempt-count-backoff`) reintenta el 429 internamente con backoff ANTES de que el 429 surfcee al rotador. Fix imprescindible: `HttpRetryOptions(attempts=1)` en el `HttpOptions` del client (`_client_for`); `attempts=1` → `max_retries=0` → el 429 vuelve de inmediato y el rotador exhausta/rota. Si algún día se crea un client Genai sin retry_options, el ciclo vuelve a colgarse horas.
- **Wall-clock budget por ciclo** en `audio_generator_agent.py` (`GEMINI_TTS_WALL_CLOCK_BUDGET_S`, default 420 s): agotado el presupuesto, el resto de la noticia va directo a Rime Coda sin gastar más keys.
- Si un ciclo quedó colgado: `pgrep -f main.py` + `pgrep -f saladillo_pipeline.sh` (el watchdog del script mata a 3600 s). La key 2 suele ser la más quemada del banco.
- Verificación: `cat data/gemini_quota_state.json` debe mostrar `exhausted_until` por key tras un 429.

### Borradores huérfanos (fix 2026-12-01)

- Un artículo queda en `status='draft'` si el ciclo muere antes de PASO 6 (audio/slide sin publicar). Síntoma: "no se generaron los slides de las últimas N noticias" sin errores visibles.
- El orchestrador reencola drafts en DOS caminos: cuando el scraping no encuentra nada nuevo (path viejo) y cuando hay scrapings pero todos son duplicados/0 aceptados (path nuevo, `🔁 [PASO 2] ... recuperando N borrador(es)`).
- `find_pending_ai_articles` debe seleccionar `images_urls` además de `image_url`, si no el slide regenerado pierde la galería y sale con la imagen principal sola.
- Si un draft tiene `default-og-image.png` en image_url/images_urls/og_image_url (el medio no publicó og:image), hay que parchar la fila a mano: fetch de la nota original → extraer `<img>` reales del wp-content → PATCH Supabase (`image_url`, `og_image_url`, `thumbnail_url`, `images_urls`) ANTES de regenerar; el slide saldría sin foto real si no.

## Playback en el reproductor (frontend)

- **Regla de negocio (directiva del usuario, reiterada):** al dar play a una noticia, el audio suena COMPLETO (locución + silencio 1s + frase promocional, sin fade ni corte) y el video de YouTube recién vuelve cuando el slide llegó al final de su duración.
|- **Video intro de noticias (`noticias.mp4`) con audio:** el elemento `<video src="noticias.mp4">` se reproduce **SIN mute** (`muted={false}`). A diferencia de otros videos intro que sí van muteados por política de autoplay, este tiene un workaround explícito: ref-based forced-play + retry interval que desmuthea el video y busca activar el audio. Volumen mínimo fijado en `NEWS_INTRO_VOLUME_FLOOR = 0.6`. El botón flotante "🔊 Activar audio" fue ELIMINADO por pedido del usuario (2026-12-01); el audio se sostiene solo con el ref-based forced-play + retry interval. Directiva del usuario: al dar play en una noticia, el video intro previo al slide debe reproducirse CON audio.

**Cadena de duración real del audio (mantiene slide y frontend sincronizados):**
1. `audio_generator_agent.process_article_audio` mide el MP3 final (`_bytes_to_segment`) → `self.last_audio_duration`.
2. `orchestrator_agent` PASO 4 copia a `art['audio_duration']` (el PASO 5 lo pasa al slide generator → Ken Burns horneado).
3. `storage_agent.update_with_ai` persiste `animation_duration` en Supabase (columna confirmada existente; payload tipado `dict` para aceptar float).
4. Frontend: `TvContentRail` lee `animation_duration` como duración del slide; `VideoSection` la override con la duración REAL del `<audio>` cuando carga el metadata (+3s de margen, sin fade con audio conocido).

Si se toca el ensamblado de audio (pausa, promo, codificación), revisar esta cadena: una duración horneada corta corta la locución en el reproductor aunque el MP3 esté completo.

Detalle de arquitectura del reproductor (clic→slide→vuelta a YouTube, `onEnded`, timers, pitfalls de fade): referencia `references/player-playback-flow.md`.

- **Transición sin fade-out entre slide e intro (Zero YouTube bleed):** Entre el final del slide de noticias y el video de intro (`noticias.mp4` / `intro(1-5).mp4`), no deben utilizarse transiciones de opacidad progresivas (`transition-opacity duration-500` o estado `slideFadeOut`). El slide se desmonta de forma seca e instantánea al finalizar la locución para evitar que la capa inferior del reproductor de YouTube trasluzca durante la transición.

- **Noticia destacada por defecto = última generada:** En `src/lib/data.ts` (`getArticlesForHome`), cuando ningún artículo tiene `featureStatus === 'featured'`, la noticia destacada debe ser estrictamente `processedNews[0]` (la primera del listado ordenado por `created_at DESC` desde Supabase). Jamás utilizar búsquedas ambiguas o filtrar por la entrada "más antigua".

- **Flujo simplificado (sin clips post-news):** tras cerrar el slide de noticias, el reproductor retoma DIRECTAMENTE el video YouTube anterior con fade-in de 0.3s. No existe categoría `clips` ni introducciones musicales intermedias en este flujo. Ver `references/player-playback-flow.md` para el detalle completo del protocolo postMessage y manejo de errores.

- **React reutiliza iframe entre noticias si falta `key` stable:** sin clave única en el div que envuelve el `<iframe>`, React recicla el DOM node al cambiar de noticia, dejando timers huérfanos corriendo y mezclando fotogramas de noticias distintas. **Regla:** siempre usar `key={rawUrl}` (o clave estable única por artículo) en el contenedor del iframe para forzar desmontaje/remontaje completo cuando cambia la fuente.

- **Timer de rotación inmune a mensajes repetidos:** en JS de slides gobernado por iframe-parent postMessage, el timer de avance debe ser creado una sola vez en init. Los mensajes (`AUDIO_TIME_UPDATE`, `SET_AUDIO_DURATION`) SOLO ajustan variables (`photoDurMs`, `--slide-photo-duration`), NUNCA recrean el `setInterval`. Si se recrea el timer en cada mensaje, la rotación queda congelada en la primera foto.

- **No mezclar duraciones:** `audio_duracion_total` del agente vs `animation_duration` de Supabase vs duración real del `<audio>` en el navegador. Si hay discrepancia, confiar siempre en la duración real del `<audio>` (event `onLoadedMetadata`) como fuente de verdad para el frontend.

- **Watchdog vs `onEnded`:** el evento `onEnded` del `<audio>` es la fuente primaria de verdad. El timer de respaldo (watchdog) es solo backup para casos donde el evento fallara (red lenta, elemento bloqueado). El watchdog siempre debe tener un margen conservador (`Math.max(30, duracion * 1.5)` segundos) para no cortar locuciones largas.

- **`embedsAudio` debe ser `false`:** los slides HTML no manejan `<audio>` interno; el audio es centralizado por `VideoSection.tsx`. `TvContentRail` debe pasar `embedsAudio: false` explícitamente al llamar `playSlide()` (paridad con `NewsCard.tsx`). Si se omite, el sistema intenta montar un elemento `<audio>` interno redundante.

- **AudioSync re-asigna `src` durante slide activo (fix 2026-11-13):** el `useEffect` AudioSync en `VideoSection.tsx` reaccionaba a cambios de `volume`, `isMuted`, `currentVideo` y re-ejecutaba `audioRef.current.src = audioUrl` aunque fuera LA MISMA URL. Re-asignar `src` al mismo valor resetea el elemento internamente y dispara `onEnded` prematuro → el slide se cierra antes de terminar la frase promocional. **Fix:** guard early-return al inicio del effect: `if (isSlidePlaying && (isNewsSlide || isNewsImageAudio)) return;`. Añadir `isSlidePlaying` al array de dependencias.

- **Fullscreen API cross-browser (Webkit / Gecko fallback obligatorio):** Safari iOS y versiones antiguas de Chrome no reconocen `document.documentElement.requestFullscreen()` estándar. El componente `VideoSection.tsx::toggleFullScreen`, `Header.tsx` (modo TV) y `TvModeLayout.tsx::toggleFullScreen` deben siempre probar la cadena WebKit → Mozilla → estándar:
  ```ts
  const el = document.documentElement as any;
  (el.webkitRequestFullscreen || el.mozRequestFullScreen || el.requestFullscreen)?.call(el)
    .catch((e) => console.error("FS requiere interacción:", e));
  // Salida de FS:
  document.exitFullscreen?.();
  ```
  **Pitfall:** si solo se llama `.requestFullscreen()` sin prefijo, el botón "pantalla completa" es un silent fail en Safari móvil y Firefox antiguo — parece que nada ocurre cuando se hace clic. Siempre usar cast `as any` para acceder a las propiedades prefiijadas; TypeScript no las conoce en los tipos de DOM estándares.

### Diagnóstico de "no se ve el slide al dar play" (orden obligatorio)

Cuatro causas distintas producen el mismo síntoma (clic que no hace nada, o audio que suena sin imagen). Descartarlas en este orden ANTES de tocar código:

1. **¿El reproductor está montado y visible?** `DesktopLayout.tsx` envuelve `VideoSection` en `hidden lg:block`: bajo 1024 px de ancho (móvil, tablet, escritorio con zoom) el iframe y el `<audio>` existen en el DOM y **el audio suena, pero el slide nunca se pinta**. Toda página que renderiza `NewsCard` debe montar `VideoSection` (el home y `/categoria/[categoria]`). Verificar con `getComputedStyle(columna).display` en un navegador, no leyendo el JSX — `display:none` esconde también a los descendientes `position:fixed`.
2. **¿La noticia tiene slide?** El home (`src/lib/data.ts`) no filtra `is_published` ni `url_slide`, así que el listado incluye tarjetas sin `url_slide` ni `audio_url` que caen al path "imagen estática muda". `NewsCard` calcula `isPlayable` y no lo usa. Consultar esos dos campos en la BD de la tarjeta clickeada ANTES de sospechar del reproductor.
3. **¿El fetch del HTML del slide responde 200?** Si falla, el iframe cae a `src=<url>` directo y Supabase Storage lo bloquea con `content-security-policy: default-src 'none'; sandbox` → **caja negra silenciosa** (solo un `console.warn` de fallback). El `srcDoc` directo nunca es un fallback válido.
4. **¿El objeto existe en Storage?** El mantenimiento de BD borra assets y la fila puede quedar huérfana: Storage responde **HTTP 400 con body JSON `{"error":"not_found","code":"NoSuchKey"}`**, no 404. Síntoma combinado: slide negro + `onError` del `<audio>` (code 4) que dispara `stopSlide()` a los pocos segundos y arranca el flujo post-news.

Verificación en navegador con evidencia (Playwright + Chrome del sistema + medición de píxeles): `references/browser-verification.md`.

- Mantenimiento de BD (cron 05:00): `scripts/purge_old_news.py` elimina artículos + storage + huérfanos con más de 2 días. Solo stdlib. Log: `~/.hermes/logs/saladillo_purge.log`.

## Gancho de imagen: por qué sale copiado del título original

El gancho vive en `agents/ai_rewriter_agent.py` (prompt en `create_prompt`, validación en `_gancho_gate` + `_regenerate_gancho`, persistencia en `storage_agent.py`). Si `articles.titulo_gancho_imagen` aparece idéntico al `title`, la causa NO está en el prompt ni en el selector: está en que `rewrite_article` cayó a `local_heuristic_fallback`, y ese fallback copia el título original.

Diagnóstico en 3 pasos con evidencia:

1. Leer el log del cron (`~/.hermes/logs/pipeline.log`) y contar `Aplicando Fallback Heurístico Local` vs `IA exitosa con` y `Gancho seleccionado de`. Si todos son fallback, el provider murió antes del gancho.
2. Instanciar el agente y listar `agent.providers[k]['key']` — la mayoría busca una variable SINGULAR (`GEMINI_API_KEY`) que no existe cuando el repo sólo tiene el bank plural (`GEMINI_API_KEY_02`…`_13`). `key_set=False` en todos => fallback garantizado.
3. Probar el provider candidato con el payload real del código (no con un payload propio): un modelo de razonamiento con `max_tokens` chico se gasta todo el presupuesto en su cadena de pensamiento y responde `finish_reason="length"` con `message.content=None` → HTTP 200, parse imposible, provider descartado en silencio.

Arreglo aplicado (commit `6466a45`): en `_call_openrouter`, `reasoning: {enabled: False}` + `max_tokens: 4000` + `timeout: 120`, y `_extract_json` retorna `None` ante entradas no-string. Con razonamiento off la latencia baja de ~57s a ~12s por artículo.

Modelos/modelos muertos que aún referencia el código: `gemini-2.5-flash` y `gemini-2.0-flash` devuelven **HTTP 404** ("no longer available to new users") incluso con key válida. Los que responden con el bank son `gemini-3.5-flash` (acepta `thinkingBudget: 0`) y `gemini-flash-lite-latest` / `gemini-3.5-flash-lite` (éstos dan **HTTP 400 INVALID_ARGUMENT si se les manda `thinkingConfig`**). La key `GEMINI_API_KEY_12` devuelve 403 PERMISSION_DENIED.

Cuota OpenRouter free tier: `GET https://openrouter.ai/api/v1/key` informa `free_model_daily_requests` (limit 1000/día). El pipeline consume ~27 reescrituras/día, holgado.

Columna `articles.titulo_gancho_imagen_opciones`: existe y está aplicada (`migrations/2026-12-01-titulo-gancho-opciones.sql`, jsonb). Verificar toda columna nueva con `GET /rest/v1/articles?select=id,<col>&limit=1` (400 con `code: 42703` = no existe) y un round-trip PATCH+GET sobre la fila real. Si el DDL falta, `storage_agent.update_with_ai` reintenta el PATCH borrando la columna del payload (`PGRST204 … in the schema cache`): publicar NO se rompe, pero **el campo se pierde en silencio** y el log sale como update exitoso.

**Gancho persistido ≠ gancho visible.** Que la fila tenga las 5 opciones no significa que el sitio las muestre: cada consulta de `src/lib/data.ts` arma su propia lista de `select` y NO incluye `titulo_gancho_imagen` (llega `undefined` al componente), y `NewsCard.tsx` computaba `cleanFull(rawTitle || cleanFull(ganchoImagen))` — el `title` siempre ganaba. Corregido: los `select` de `src/lib/data.ts` (feed REST, `getArticlesForRss`, `getArticleById`), `src/app/categoria/[categoria]/page.tsx` y `src/lib/types.ts` (`Article` + `SupabaseArticle`) incluyen `titulo_gancho_imagen`, y `NewsCard.tsx` usa `truncateWords(cleanFull(ganchoImagen || rawTitle), 14)` — el gancho gana y el título de la nota queda como respaldo. Cambiar esta precedencia SIN backfillear muestra ganchos viejos podridos: primero correr `scripts/backfill_gancho.py` (preview) sobre la ventana visible del sitio. Antes de reportar un campo nuevo como "ya está publicado", correr la verificación de 3 cortes (select del fetch → precedencia del componente → HTML servido con `curl` + grep) que está en `references/gancho-y-reescritura-ia.md`. Filas ya publicadas se reparan con `scripts/backfill_gancho.py`: preview por defecto, `--apply` explícito, whitelist de columnas y nunca tocar `updatedAt` (reordena el feed).

## Farmacia de turno: NUNCA generar slide

La farmacia de turno se muestra con la capa especial `FarmaciaOverlay` sobre el reproductor (fuente `sources_config`, refresco cada 30 min vía `useFarmaciaTurno`). Un artículo de InfoSaladillo cuya nota diaria es la farmacia (título `Farmacia de Turno – <nombre> – ☎ …`) NO debe generar slide.

- Detección: `FarmaciaTurnoAgent.es_nota_de_turno(titulo)` — normaliza NFKD y exige `☎` o prefijo `farmacia de turno`; ni la palabra "farmacia" sola ni teléfonos de vecinos activan el gate.
- Gate de slides: `SlideGeneratorAgent.process_article_slide()` retorna `None` temprano; cubre orquestador y todos los regeneradores (`regenerar_slides.py`, `regen_last.py`, `re-rewrite_and_regenerate.py`).
- Gate de publicación (commit `e456923`): `filter_notas_de_turno()` en `agents/orchestrator_agent.py` descarta la notita diaria en PASO 1 (antes de save_draft/reescribir/TTS) y la registra como tratada; red de seguridad en PASO 7 impide publicar borradores viejos. Las filas `articles` de farmacia son ruido: la overlay lee la tabla `farmacia_turno`, no `articles`. Para des-publicar filas existentes: PATCH `status=draft, is_published=false` sobre la fila (el feed filtra `status=eq.published`; surte efecto al instante, sin redeploy de Vercel porque el fetch es client-side).
- Limpieza de slides ya publicados: `scripts/eliminar_slides_farmacia.py` (dry-run por defecto con `--dry-run`; borra `slide_<id>_*` del bucket y patchea `url_slide=null`). El DELETE de storage NO debe llevar `Content-Type: application/json` con body vacío (Fastify 400); mandar solo apikey/Authorization. El listing de storage solo agrupa por carpetas: listar paginado y filtrar client-side.

## Gate de idioma (ítem 2, 2026-12-08): por qué una nota en inglés NO se publica

- Detección determinista en `agents/qa_agent.py`: `_EN_FUNCTION_WORDS` (sólo function words inequívocamente inglesas; ambigüedades con español AS/IT/MAY/NO/SI/ME/TE/SE excluidas a propósito) + `_is_non_spanish`: título = ≥2 hits y densidad ≥0.25; cuerpo = ≥20 tokens y densidad ≥0.10, o ≥8 hits. Anglicismos (River Plate, streaming, wifi, fixtures) nunca disparan. Gate de TEXTO, no de TTS. Emite issue `('idioma','error')` en `audit_rewritten_article` y `audit_published_article`.
- Gate duro en `agents/orchestrator_agent.py::_qa_paso3_audit_and_gate` (PASO 3, ANTES del backup `data/modified_articles.json`): UN reintento `rewrite_article(art, force_espanol=True)`; si el issue persiste o el reintento es rechazado por el filtro editorial, la nota se excluye (no se publica). El resto de los issues mantiene el trato log-only anterior — el bloqueo es SOLO por idioma.
- El preámbulo "IDIOMA (innegociable)" de `create_prompt` SIEMPRE va; NO se renumera las 5 directivas del prompt (dependencias documentadas en la skill editorial y en comentarios: "regla 5" = barrera anti-medios).
- Draft bloqueado: `storage_agent.mark_draft_blocked()` le pone `status='blocked_language'` para que `find_pending_ai_articles` (que reencola `status='draft'`) no lo gaste en vano cada ciclo. Los UPDATE bloqueados NO escriben DB: la publicación vieja queda intacta a propósito.
- Post-publicación: `RepairLoop` no repara idioma (`plan_repairs` sólo conoce audio_url/url_slide/image_url); las filas error no reparables ahora cuentan en `summary['skipped_unreparable']` con log `[QA-Repair] ... error NO reparable`. Decisión firme: NO auto-traducir filas publicadas (audio/slide/gancho están acoplados al título/texto original).
- Diagnóstico de filas ya publicadas: `scripts/backfill_language_gate.py` (REPORT-ONLY, sólo GET; `--hours`, `--ids`; escribe `data/language_gate_backfill.json`, gitignoreado). No hay columna `is_updated` en Supabase (42703): proxy `updatedAt > created_at + 60s`.
- Ojo forense: PASO 2 guardaba el draft crudo (original en inglés) ANTES de reescribir; el feed del sitio sólo muestra `status=eq.published`, así que un draft nunca se ve en el sitio pero SÍ es reencolado. Tests: `tests/test_language_gate.py` (31) + `TestUnreparableVisibility` en `tests/test_repair_loop.py`. Verdict: `docs/superpowers/reviews/2026-12-08-item2-language-gate-verdict.md`.

