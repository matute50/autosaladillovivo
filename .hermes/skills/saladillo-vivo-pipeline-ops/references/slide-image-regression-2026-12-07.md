# Regresión del pipeline de imágenes de slides (refactor 4355b3a)

## Qué pasó
El refactor `4355b3a` (2026-12-05 10:49) extrajo el pipeline de imagen a `agents/slide_image_analysis.py` + `slide_image_enhance.py` pero dejó dos enlaces rotos en `slide_image_analysis.py`:
1. Usaba `HAS_CV2`/`HAS_NUMPY` sin definirlos (los try/except de imports quedaron sin las flags) → NameError al analizar cada imagen.
2. Hacía `from .ken_burns_safe import kb_pad_box`, pero `ken_burns_safe.py` exporta `pad_box` (el alias `kb_pad_box` solo existe en `slide_generator_agent.py:58`) → el `except (ImportError, AttributeError): KEN_BURNS_SAFE = False` se lo comía en silencio y el NameError saltaba al llamarlo.

## Impacto silencioso
Nada crasheaba: cada imagen caía al `method: "fallback"` (foto cruda de WordPress sin realce, foco 50/48, `cajas=0` → Ken Burns forzado a static). Afectó ~22 artículos publicados desde el 2026-12-05 (ids 1338–1367). Síntoma de usuario: "algunos slides no están bien confeccionados".

## Evidencia / detección
- `grep -h "Error procesando imagen" ~/.hermes/logs/pipeline.log | grep -o "artículo [0-9]*" | sort -u` (el log del cron de pipeline vive ahí, NO en `logs/automation.log`).
- `extract_protected_boxes falló: name 'kb_pad_box' is not defined` en el log de generación.
- Slide sano en Storage referencia `img_opt_<id>_*` en el bucket slides; slide degradado referencia URLs crudas del sitio origen (`ahorasaladillo.../wp-content/...`).

## Fix + guarda
Imports con flags en `slide_image_analysis.py` (`HAS_CV2`, `HAS_NUMPY`) y `from .ken_burns_safe import pad_box as kb_pad_box`. Regresión cubierta en `tests/test_slide_image_analysis.py`: flags definidas, `KEN_BURNS_SAFE is True` + `kb_pad_box` callable, fallback contractual `(50.0, 48.0, False, "fachada_equilibrio_visual")` con bytes vacíos.

## Gate post-refactor de este pipeline
Regenerar un artículo y exigir en el log: `Ken Burns seguro [...]: ... cajas=N` con N>0 (o `cajas=0` JUSTIFICADO por imagen sin rostros/texto, nunca con `extract_protected_boxes falló` al lado) y `img_opt_<id>_*` subidos. Suite mínima: `pytest tests/test_slide_image_analysis.py tests/test_ken_burns_safe.py tests/test_slide_generator_agent.py -q` + `scripts/test_ken_burns_real.py --limit 60`.

## Regeneración manual por fila
- Con audio OK y slide malo: reusar `audio_url`/`animation_duration` de la fila y llamar solo `SlideGeneratorAgent.process_article_slide(article_id, title, text, audio_url, image_urls, audio_duration)` + PATCH `url_slide` (no quema cuota TTS).
- Sin audio ni slide: `AudioGeneratorAgent.process_article_audio(...)` → `last_audio_duration` → slide → PATCH `audio_url`, `url_slide`, `animation_duration = round(dur+1, 1)`.
- Batch de slides sin tocar audio: `scripts/regenerar_slides.py [--limit N] [--dry-run]`.

## Necrológicas: por qué salen sin audio ni intro (no es este bug)
El orchestrador OMITE deliberadamente audio y slide cuando `es_necrologica=True` (`orchestrator_agent.py` PASO 4 y PASO 5, flag del scraper vía keywords `necrolog|esquela|obituario`), pero la fila igual se publica → `audio_url/url_slide/animation_duration` en `null`. El frontend trata como slide de noticias solo si `url_slide` contiene `.html` o `/slides/` (`VideoSection.tsx:63`), así que NUNCA arranca la cadena clic→intro `noticias.mp4`→slide: la noticia se ve sin audio y sin intro. QA-Final la marca cada ciclo como `['Audio vacío', 'Diapositiva vacío']` sin repararla. Para que una necrológica reproduzca: regenerar a mano (camino de arriba) o cambiar la política de omisión en el orchestrador (decisión editorial).

## Verificación final en producción
Con `references/browser-verification.md` (flag `--autoplay-policy=no-user-gesture-required` obligatoria, si no el "no suena" es falso). Slide vivo = `srcdoc > 10000`, `imgsOk >= 1`, `activeWord >= 1`, `audio.paused === false` con `dur` real, intro `noticias.mp4` corriendo `muted:false` (~4.6s) antes de la locución, `top === 'IFRAME'`, píxel mean 45–130.
