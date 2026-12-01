# Spec: Reencuadre inteligente + Ken Burns safe-zone (saladillo-vivo-pro)
Fecha: 2026-12-01 · Executor: Hermes · Método: fable-advisor (Advisor diseña, Executor implementa, Reviewer audita)

## 1. Contexto / estado actual (verificado en código)
- `agents/slide_generator_agent.py` (1823 líneas):
  - `process_images_for_slide` (líneas ~517-614): sube imagen optimizada, llama `detect_attention_center` (retorna 4-tupla focal_x, focal_y, is_banner, method), guarda `img_dict['pan_zoom'] = {'focal_x','focal_y','method'}` → descarta el resto.
  - `detect_attention_center` (~272-451): Haar cascades (frontal/profile/upperbody) sin umbral de confianza; detección de banner por gradiente morfológico + `detect_banner_or_sign_title` (líneas 201-270, retorna 1 caja de título); saliencia SpectralResidual ~línea 500.
  - CSS/JS del slide (~1046-1120, 1419-1470): keyframes hardcodeados `kenBurnsZoomIn 1→1.22`, `kenBurnsZoomOut 1.22→1`, dirección alternada `idx % 2 === 0`; imagen activa usa animación JS `applySinglePhotoKenBurns` con scale 1.22. `object-position` y `transform-origin` ya comparten el focal (invariante clave, ver §3).
  - Banners: `.photo-slide.is-banner` → `object-fit: contain` + keyframes `kenBurnsBanner` 1.03↔1.06 alternate (texto ya 100% visible por contain).
- `agents/pan_zoom_config.py`: fábrica de keyframes CSS (skill superpowers-slide-generation). Se actualiza para exponer escala/easing parametrizables, manteniendo API legacy.
- Supabase: PostgREST. `storage_agent.update_with_ai` ya tolera columnas inexistentes (borra la columna del payload y reintenta en 400 "schema cache") → degradación suave hasta aplicar la migración.
- Entorno: `.venv` Python 3.12 con `numpy 2.3.x`, `opencv-python-headless 5.1`, `pillow 12.2`, `mediapipe 1.2.3` (API Tasks; `solutions` ya NO existe en 1.2.3). Faltan: `bs4` (crítico), `pytest`. No hay tesseract binario. MediaPipe Tasks trae BlazeFace integrado; el modelo `.tflite` se descarga una vez a `assets/models/`.
- Runner cron `~/.hermes/scripts/saladillo_pipeline.sh` usa PYTHON genérico sin `bs4` → fix: PYTHON=`.venv/bin/python3` + probe incluye bs4.

## 2. Detectores elegidos (según dependencias reales)
| Objetivo | Detector | Justificación |
|---|---|---|
| Rostros | **MediaPipe Tasks FaceDetector** (BlazeFace short-range, score≥0.6), fallback Haar cascades actuales | Pedido explícito en reglas; Tasks API disponible en 1.2.3; CPU <50 ms |
| Texto/carteles | Contornos de alto contraste (morphology gradient + OTSU + cierre (17,3), candidato ratio 1.8–8.5) — refactor de `detect_banner_or_sign_title` para devolver **todas** las cajas relevantes, no solo una | Sin dependencias nuevas; tesseract/easyocr/EAST no instalados ni justificables en CPU liviana |
| Saliencia (sin personas) | Spectral Residual en numpy (ya presente ~línea 500) + densidad de bordes | `cv2.xphoto.StaticSaliencyFineGrained` NO existe en opencv-python-headless (es contrib) → se descarta |
| Objetos/vehículos | No se agregan (ultralytics/torch descartado por peso) | Regla 3 se satisface con saliencia + cajas de texto |

**Descartes documentados:** ultralytics YOLO y easyocr (torch, pesado, free-tier host), pytesseract (binario ausente), OpenCV caffe SSD ResNet-10 (requiere descarga externa y es inferior a BlazeFace), precrop de la imagen subida (riesgo visual; se resuelve con object-position, ver §3).

## 3. Modelo matemático (Safe-Zone Solver)
Trabajo en **unidades de bitmap** tras `object-fit: cover`. Sean imagen W×H, contenedor de aspecto `a=16/9`.
- Cover: ventana del contenedor en unidades de bitmap `CW×CH` con `CW/CH=a`, conteniendo el frame: si `W/H ≥ a`: `CW=W`, `CH=W/a` (R = imagen, `s_cover=1`); si no: `CH=H`, `CW=H·a`, `s_cover=CW/W`, `R_w=W·s_cover`, `R_h=H·s_cover`.
- El template ya fija `object-position = transform-origin = focal (fx,fy)` → invariante demostrable:
  - Ventana visible a escala s: `[fx·R_w − fx·CW/s, fx·R_w + (1−fx)·CW/s]` (y análogo vertical).
  - Para s=1 es exactamente el recorte cover centrado deslizables por object-position.
  - **Ventana ⊆ R para todo s≥1** (sin bordes vacíos garantizado): cota inferior `s ≥ CW/R_w ≤ 1`.
- Puntos fijos del zoom: el bitmap `fx·R_w` queda inmóvil durante el scale.
- Protección: para cada caja B (con padding) se exige `L(s) ≤ B_min` y `Rt(s) ≥ B_max` →
  `s ≤ fx·CW/(fx·R_w − B_minx)` y `s ≤ (1−fx)·CW/(B_maxx − fx·R_w)` (solo si el denominador >0; si la contención falla en s=1 → reencuadre imposible con ese focal: se re-optimiza fx o se declara static con violación logueada).
- Óptimo cerrado para conjunto protegido de centro c y span d (eje dado): `fx* = clamp(c/R_w)`; luego búsqueda numérica fina (grid 0..100% paso 0.5) que maximiza `s_max = min(cotas de todas las cajas, ambos ejes)` sujeto a `fx*` como semilla.
- Foco según reglas:
  - 1 rostro: caja = rostro; foco `(cx, y + 0.38h)`. Padding protección: 12% de h del bbox arriba, 8% del w total lateral (mínimo 12 px), 4% abajo.
  - ≥2 rostros: caja = unión de todos (conf≥0.6); foco = centro geométrico de la unión (= punto medio entre los rostros más alejados en x).
  - Banner/texto: cajas detectadas entran a `protected_boxes`; foco en centro del bloque de título principal. Banner digital directo mantiene `is-banner` (contain + pulse 1.06) — texto 100% visible por diseño.
  - Sin personas: reencuadre equilibrado por centroide de saliencia → ese centroide ES el focal (fx,fy); zoom al centro del frame reencuadrado (origin == focal ⇒ foco visual = centro geométrico del recorte). Scale deseado 1.10.
- `scale_end` deseado: 1.18 (personas) → se reduce dinámicamente (1.18→1.12→1.08→… hasta `s_max`) garantizando 100% de cajas dentro del viewport **en todo momento** (monotonía de L/Rt en s ⇒ basta verificar en `scale_end`).
- Si `s_max < 1.02` → `mode: "static"` (scale 1.0) con `reason` explicativo.
- Imagen baja resolución (Regla 4): `W < 640 or H < 360` → static (1.0,1.0,50,50), **sin correr detectores** (liviano). Nuevas constantes de clase `MIN_ANIM_W=640`, `MIN_ANIM_H=360`.
- Easing: `cubic-bezier(0.25, 0.1, 0.25, 1.0)`; duración por foto = `audio_duration / n_fotos` → `duration_ms`; en CSS se inyecta como `--kb-duration`/`--kb-easing` por slide.
- `crop` (auditoría): rect de la ventana final a `scale_end` en px de imagen original (`left,top,width,height`) → columnas `crop_left/crop_top/crop_width/crop_height`.

## 4. Contrato `pan_zoom_config` (jsonb en `articles`)
```json
{"photos": [{
  "url": "...", "mode": "zoom_in | static | banner_pulse",
  "scale_start": 1.0, "scale_end": 1.18,
  "focus_x": 51.1, "focus_y": 31.9,
  "easing": "cubic-bezier(0.25, 0.1, 0.25, 1.0)",
  "duration_ms": 12000,
  "protected_boxes": [{"x":412,"y":88,"w":240,"h":260,"type":"face"},{"x":100,"y":700,"w":600,"h":90,"type":"text"}],
  "crop": {"left":0,"top":120,"width":1280,"height":720},
  "reason": "personas_2_rostros_safe_zone",
  "validation": {"faces_total": 2, "faces_contained_at_scale_end": 2, "max_safe_scale": 1.12}
}], "generated_at": "...", "detector": "mediapipe-blazeface-short|haar-cascade|none"}
```
DDL (idempotente, ASCII): `ALTER TABLE public.articles ADD COLUMN IF NOT EXISTS pan_zoom_config jsonb;` → `scripts/migrations/2026-12-01_pan_zoom_config.sql` (se aplica desde dashboard; PostgREST no permite DDL).

## 5. Microtasks TDD (RED→GREEN→REFACTOR)
1. RED: `tests/test_ken_burns_safe.py` — solver puro (matemática sin cv): rostro único centrado (s_max=CW/span), dos rostros asimétricos (fx*=centro unión, escala reducida), rostro pegado a borde en vertical (no bordes vacíos, escala recortada), banner full-width (scale→~1.03), caja imposible → static, baja res no llama solver, easing exacto.
2. GREEN: módulo nuevo `agents/ken_burns_safe.py` (solo stdlib math) con `compute_safe_ken_burns(...)` + docstring del modelo §3.
3. RED→GREEN: detectores en `slide_generator_agent.py`: `_detect_faces` (MediaPipe Tasks → fallback Haar), refactor `detect_banner_or_sign_title`→`detect_text_protected_boxes` (retorna lista), `_spectral_saliency_centroid`. `detect_attention_center` conserva firma 4-tupla + nuevo kwarg `return_boxes=True` que agrega dict.
4. GREEN: `process_images_for_slide` arma `img['pan_zoom']` completo (mode/scale_end/boxes/crop) y `self.last_pan_zoom_config`; `process_article_slide` parcha `duration_ms` con `audio_duration`.
5. GREEN: template/JS: variables `--kb-scale-end`, `data-kb-dir` (faces⇒zoom_in; static⇒`none`), keyframes usan `var(--kb-scale-end, 1.22)`, easing `cubic-bezier(0.25,0.1,0.25,1.0)`; `applySinglePhotoKenBurns` lee escala/dir del dataset; multi-foto mantiene `idx % 2 === 0` como default (tests actuales no se rompen).
6. GREEN: payload DB: `orchestrator_agent` PASO 5 copia `last_pan_zoom_config` a `art['pan_zoom_config']`; `storage_agent.update_with_ai` lo sube (loop tolerante ya existente). Archivo de migración SQL.
7. GREEN: `pan_zoom_config.py` fábrica: nuevos parámetros `scale_end`/`easing` manteniendo API legacy.
8. FIX infra: runner cron PYTHON→`.venv/bin/python3`, probe con bs4; `requirements.txt` suma bs4/pytest/numpy/opencv-headless/mediapipe; backup previo de archivos tocados.
9. VALIDACIÓN real: ≥4 imágenes reales recientes del scraper (2 rostros, cartel, edificio sin personas, baja res) → tabla en consola con cajas, escalas y assert de contención.
10. Reviewer checklist (fable-advisor) con mente en blanco + veredit card. Suite completa verde con intérprete del venv.

## 6. Riesgos / mitigaciones
- MediaPipe 1.2.3 Tasks API cambió (no `solutions`): verificar `RunningOptions`/`BaseOptions` reales antes de fijar import; fallback Haar cubre cualquier fallo.
- Cascade `frontalface_default` marcó exists()=False en probe previo aunque el archivo figura en `cv2/data`: verificar en test; MediaPipe es primario igual.
- HTML sandbox (iframe srcDoc) y contratos de NewsCard/VideoSection no se tocan: el reproductor lee solo CSS/JS del slide; `pan_zoom_config` es columna nueva aditiva.
- Regression: `tests/test_slide_generator_agent.py` exige `'idx % 2 === 0'` y `'kenBurnsZoomIn'`/`'kenBurnsZoomOut'` en el HTML → se preservan esas cadenas exactas.
