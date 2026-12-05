---
name: superpowers-slide-generation
description: "Slides: Ken Burns rotation, karaoke, Safe-Zone focal points."
---

## Always-on Rules

- `agents/ken_burns_safe.py` is the source of truth for per-photo Ken Burns parameters (scale range, focal point, banner detection). `agents/pan_zoom_config.py` is a compatibility shim that only re-exports from the solver.
- Ken Burns animations are applied **inline via JS** on photo activation, NOT via static CSS classes. Static classes (`kb-zoomin`/`kb-zoomout`/`kb-banner`) make ALL photos start animating on document load and exhaust before rotation reaches them, leaving later photos static.
- Each `.photo-main` receives `kenBurnsZoomIn` (scale 1.0→1.22) or `kenBurnsZoomOut` (1.22→1.0) based on parity of the active photo index, set at activation time by `activatePhoto(idx)`. Banner photos get `kenBurnsBanner` (1.0→1.06).
- Use the solver's output (`img.pan_zoom.focus_x` / `focus_y`) for `transform-origin` / `object-position`. Never use the legacy `focal_x` / `focal_y` fields — wrong focal point + new scale = crop that unit tests pass but visuals break.
- `detect_attention_center(bytes, url)` en `slide_image_analysis.py` returns 4 values: `(focal_x, focal_y, is_banner, method)`. Every caller must unpack all 4.
- Photo rotation: create ONE persistent `setInterval` tick (100 ms) in `init()`. PostMessage handlers (`applyDuration`, `AUDIO_TIME_UPDATE`) ONLY update `photoDurMs` and `--slide-photo-duration`. NEVER clear and recreate the timer.
- Rotation order is finite: `[0, 1, …, N-1, 0]` (start and end on main photo). `segmentCount = slides.length + 1`. After exhausting the order, `clearInterval` stops — no infinite loop.
- React iframe: always set `key={rawUrl}` (or equivalent stable unique key) on the div wrapping the `<iframe>`. Without it, React recycles the DOM node and orphan timers from the previous article bleed into the new one.
- Per-segment duration: `--slide-photo-duration = audio_duration / segmentCount`. Set both in CSS `:root` by Python AND in JS `applyDuration` — keep in sync.
- Force reflow before re-assigning animation: `el.style.animation = 'none'; void el.offsetHeight;` then set the new animation value.
- All `@keyframes` declarations MUST be duplicated with `-webkit-` prefix BEFORE the standard form. Safari mobile and older iOS ignore unprefixed keyframes; the photo stays static.
- If the image has `enable_ken_burns: false` (low resolution < 640×360, or protected zone makes zoom impossible), skip the animation entirely — do not default to 1.0 scale.
- Register a `visibilitychange` listener that calls `destroySlide()` when the tab loses focus, preventing ghost timers when the iframe URL changes without a full unmount.

## Pitfalls

- **Static CSS classes for Ken Burns**: applying `kb-zoomin`/`kb-zoomout` as persistent classes makes all photos animate on page load and exhaust before rotation reaches them. The animation must be set inline in `activatePhoto(idx)` each time a photo becomes visible.
- **Re-creating the rotation timer in postMessage handlers**: `applyDuration` is called ~every 250 ms. If it calls `clearInterval` + `setInterval`, the timer resets to tick 0 every cycle and the gallery freezes on photo 1. The timer is created once in `init()` and lives for the iframe lifetime.
- **Missing `key` prop on iframe container**: React reuses the DOM node across articles. Orphan `setInterval` from the previous article superimposes its frames on the new one, breaking rotation timing. Always `key={rawUrl}`.
- **Using legacy `focal_x`/`focal_y` instead of `pan_zoom.focus_x/focus_y`**: the legacy fields predate the Safe-Zone Solver. Zooming to the wrong point crops faces or text off-frame.
- **Forgetting `-webkit-` prefix**: a `@keyframes` without the `-webkit-` duplicate is invisible to Safari and old iOS. The photo stays completely static. Both prefixes are mandatory.
- **Unpacking 2 values from `detect_attention_center`** (en `slide_image_analysis.py`): it returns a 4-tuple `(focal_x, focal_y, is_banner, method)`. Unpacking only 2 causes an UnboundLocalError or silent wrong banner detection.
- **Infinite rotation loop**: the rotation order is finite. After `[0,1,…,N-1,0]` completes, call `clearInterval`. An infinite loop keeps the timer alive and wastes CPU on a hidden tab.

## References

- `references/ken-burns-architecture.md` — Safe-Zone Solver contract, per-photo `pan_zoom` JSON schema, photo rotation protocol, CSS keyframe names.
- `agents/ken_burns_safe.py` — the solver (face/text detection, scale-end ladder, banner rules).
- `agents/slide_generator_agent.py` — HTML template generation, `create_slide_html()` (delegado a `slide_html_builder.build_slide_html()`), `process_images_for_slide()`.
- `agents/slide_image_enhance.py` — `enhance_image()` (8-step pipeline: RGB → NL-Means denoise → color balance 60% → Lanczos upscale → autocontrast → brightness → contrast/sat/sharp → JPEG q95).
- `saladillo-vivo-pipeline-ops` — full pipeline context, cross-browser CSS rules, postMessage protocol, Supabase storage URLs.