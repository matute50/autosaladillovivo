# Ken Burns & Photo Rotation Architecture

## Safe-Zone Solver (`agents/ken_burns_safe.py`)

The solver is the single source of truth for per-photo Ken Burns parameters.
`agents/pan_zoom_config.py` is a compatibility shim that re-exports from the solver.

### `detect_attention_center` Contract

```python
(focal_x, focal_y, is_banner, method) = detect_attention_center(img_bytes, image_url)
```

- `focal_x`, `focal_y`: percentage (0–100) of image width/height.
- `is_banner`: True if the image contains text/carteles that limit zoom to banner mode.
- `method`: detection method string (`"face"`, `"text"`, `"edge-density"`, `"default"`).

### Per-photo `pan_zoom` JSON (stored in `articles.pan_zoom_config` jsonb)

Each processed image dict carries:
- `focus_x`, `focus_y`: solver output (use these, NOT legacy `focal_x`/`focal_y`).
- `scale_start`, `scale_end`: solver-computed scale range.
- `is_banner`: banner detection flag.
- `enable_ken_burns`: False if resolution < 640×360 or protection makes zoom impossible.

### Scale-end Ladder (Faces)

With ≥1 face detected:
- Mode forced to `zoom_in`.
- Focus = eyes/forehead (1 face: y + 0.38·h) or centroid of union (2+ faces).
- Padding: 12% top / 8% lateral.
- `scale_end` reduced dynamically: 1.18 → 1.12 → 1.08 → … until 0% facial crop guaranteed.

### Banner Rule

- Bounding boxes of text/carteles enter the protected zone.
- Banner = `contain` mode + pulse 1.03→1.06 capped by solver.
- If text touches borders → static banner (no animation).

### Low Resolution

< 640×360: static, no detection, `enable_ken_burns = False`.

## Photo Rotation Protocol

### Timer

- ONE persistent `setInterval` of 100 ms created in `init()`.
- Measures `performance.now() - lastPhotoTick >= photoDurMs` to advance.
- PostMessage handlers (`SET_AUDIO_DURATION`, `AUDIO_TIME_UPDATE`) ONLY update
  `photoDurMs` and `--slide-photo-duration`. They NEVER call `clearInterval`
  or recreate the timer.

### Rotation Order

- Finite: `[0, 1, …, N-1, 0]` (starts and ends on main photo, index 0).
- `segmentCount = slides.length + 1` (the return-to-main adds one segment).
- Per-segment duration: `--slide-photo-duration = audio_duration / segmentCount`
  (set both in CSS `:root` by Python AND in JS `applyDuration` — keep in sync).
- After exhausting the order, `clearInterval(slideInterval)` stops the rotation.

### Ken Burns Activation

- `activatePhoto(idx)` applies the animation INLINE on the `.photo-main` element:
  - Even index → `kenBurnsZoomIn` (1.0 → 1.22)
  - Odd index → `kenBurnsZoomOut` (1.22 → 1.0)
  - Banner → `kenBurnsBanner` (1.0 → 1.06)
- Force reflow: `el.style.animation = 'none'; void el.offsetHeight;` then set new animation.
- `transform-origin` / `object-position` point to `img.pan_zoom.focus_x/focus_y`.

### CSS Keyframes (must have `-webkit-` prefix)

| Name | Path |
|------|------|
| `kenBurnsBanner` | 1.0 → 1.06 → 1.0 |
| `kenBurnsZoomIn` | 1.0 → 1.22 |
| `kenBurnsZoomOut` | 1.22 → 1.0 |
| `kenBurnsSinglePhoto` | 1.0 → 1.22 (40%) → hold (55%) → 1.0 |

### React iframe Key

- Always `key={rawUrl}` (or equivalent stable unique key) on the `<div>` wrapping
  the `<iframe>`. Without it, React reuses the DOM node between articles and
  orphan `setInterval` timers from the previous article bleed into the new one.

### Visibility Cleanup

- Register a `visibilitychange` listener that calls `destroySlide()` when the
  tab loses focus, preventing ghost timers when the iframe URL changes without
  a full unmount.

## Image Enhancement (`enhance_image` in `slide_image_enhance.py`)

- 8-step pipeline: RGB convert → NL-Means denoise (cv2) → Color balance 60% → Lanczos upscale (if < 1200×800) → Autocontrast (cutoff 0.3%) → Brightness adaptive (luminance thresholds) → Contrast +10% → Saturation +18% → Sharpness +12% → JPEG q95 subsampling=0.
- Denoise **antes** del upscale: amplificar ruido se nota en Full HD.
- Color balance **antes** del autocontrast: si autocontrast va primero, estira los canales desbalanceados y amplifica el cast.
- Brillo **antes** de contraste/saturación/nitidez: ajustar el nivel base primero permite calibrar el resto.
- Parámetros calibrados: h=10 denoise, 60% color balance, luminancia 85/115/185 thresholds, calidad 95.