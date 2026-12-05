# Safe-Zone Solver de Ken Burns — detalle técnico

Módulo: `~/saladillo-vivo-pro/agents/ken_burns_safe.py`. `agents/pan_zoom_config.py` es un shim que re-exporta su API pública (`build_pan_zoom_config`, `compute_safe_ken_burns`, `focus_from_boxes`, `pad_box`, `cover_geometry`, `visible_window`, constantes).

## API principal

- `compute_safe_ken_burns(image_w, image_h, protected_boxes, container_ratio=16/9, desired_scale=1.18, focus_hint=None)` → resuelve crop 16:9 que contiene todas las cajas, foco y `scale_end` máximo seguro (`max_safe_scale`); devuelve crop, foco, escalas y `violations` (debe quedar vacío).
- `build_pan_zoom_config(image_w, image_h, protected_boxes, is_banner, focus_hint, desired_scale, duration_ms)` → ensambla el dict final por foto: `mode` (`zoom_in` | `banner_pulse` | `static`), `scale_start`, `scale_end`, `focus_x/y` (%, 2–98), `easing` (`cubic-bezier(0.25, 0.1, 0.25, 1.0)`), `fit` (`cover` | `contain`), `crop`, `max_safe_scale`, `violations`, `protected_boxes`, `reason`, `duration_ms`.
- Detectores (en `slide_image_analysis.extract_protected_boxes`): MediaPipe LiteRT Face Detection (`face_detector_full.tflite`) con fallback OpenCV DNN SSD para rostros; texto/carteles por gradientes + contornos de alto contraste (EasyOCR/Tesseract no están instalados). CPU liviana: un paso de detección por imagen, sin reintentos.

## Modelo matemático de contención

Con `fit: cover`, la ventana visible inicial es `CW0 = min(W, ratio·H)`, `CH0 = CW0/ratio`. Para foco fraccional `f` y escala `s`, el viewport en un eje es lineal en `f`:
`left(f) = f·(size − window/s)` y `right(f) = left(f) + window/s`.
Contención de una caja `[bmin, bmax]` ⇔ intervalo factible `f_lo ≤ f ≤ f_hi`; el solver maximiza `s` (ladder 1.18→1.12→1.08…, ceil 3.0) y si `s < 1.02` (`MIN_SCALE_MEANINGFUL`) la animación no se nota → `static`. Con rostros, el foco queda FIJO en el hint geométrico y solo se reduce la escala; con solo texto, el foco se mueve lo mínimo necesario dentro del intervalo factible.

## Integración CSS/JS

- Inline style de `<img>`: `transform-origin` y `object-position` = `pan_zoom.focus_x/y` (fallback legacy solo si no hay pan_zoom); variables `--kb-scale-start/end`, `--kb-easing`, `--kb-mode`.
- Keyframes: `kenBurnsZoomIn/Out` usan `--kb-scale-end`; banner = `kenBurnsBanner` (alternate, duración = `--slide-audio-duration` o `calc(photo-duration × 0.7)` con varias fotos).
- JS `applySinglePhotoKenBurns(mainImg)`: lee `--kb-mode` (`static` → `animation: none`), recalcula los porcentajes del keyframe single-photo para que la pausa sea siempre 2000 ms y el zoom in/out se reparta el resto de la duración REAL del audio; aplica `--kb-easing`. La sincronización con el TTS es por duración real medida, `duration_ms` en el jsonb es informativo.
- Banners: `fit: contain` + pulso 1.03→1.06; si el solver marca que ningún zoom es seguro (texto al borde), banner estático con `reason: banner_texto_proteccion_imposible_estatica`.

## Validación

- Unitarios: `tests/test_ken_burns_safe.py` (pytest, ~15 casos: ladder de escala, banners, baja res, contención).
- Real: `scripts/test_ken_burns_real.py --limit 60` — clasifica fotos recientes de la DB en fríos (A multi-rostros, B texto/banner, C sin personas, D baja res), corre el pipeline completo sobre ellas e imprime mode/escalas/foco/crop + re-chequeo matemático de contención por caja (0% recorte exigido). Salida JSON en `data/kb_real_validation.json`.
- El script debe replicar los descartes del pipeline (keywords de ads/logos y `/uploads/2020..2024/`) al elegir candidatos.

## Persistencia Supabase

`articles.pan_zoom_config` jsonb (array, un objeto por foto). Migración en `migrations/2026-12-01-pan-zoom-config.sql` (ejecutar en SQL Editor o `supabase db push`). `save_pan_zoom_config()` captura 42703/columna inexistente, loguea el SQL a ejecutar y no rompe el ciclo.
