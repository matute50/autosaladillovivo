---
name: saladillo-vivo-image-pipeline
description: Use when modifying or debugging Saladillo Vivo images.
category: media
---

# Pipeline de Tratamiento de Imágenes — Saladillo Vivo

## Archivo principal
`agents/slide_image_enhance.py` → `enhance_image()` (función pura, sin estado)

## Flujo en el agente
`SlideGeneratorAgent.enhance_image_ai()` → thin delegate a `slide_image_enhance.enhance_image()`

## Dependencias
- **Pillow** (`PIL`) — obligatorio. Si no está, se devuelve el byte original sin tocar.
- **OpenCV** (`cv2`) — opcional. Solo para denoising (passo 2). Si falta, se saltea.
- **NumPy** — opcional. Usado en color balance (passo 3) y brillo adaptativo (passo 6). Si falta, se usan valores defaults.

## Los 9 pasos del pipeline

| Paso | Técnica | Detalle | Parámetro clave |
|------|---------|---------|----------------|
| 1 | RGB convert | `img.convert('RGB')` si el modo no es RGB | — |
| 2 | Denoising | `cv2.fastNlMeansDenoisingColored` | h=10, template_window=7, search_window=21 |
| 3 | Color balance | Normalización de histograma por canal (R/G/B) | Correción al 60% para no destruir el tono |
| 4 | Upscale a Full HD | Lanczos si W < 1200 y H < 800 | Escala a max(1920/W, 1080/H) |
| 5 | Autocontrast | `ImageOps.autocontrast(img, cutoff=0.3)` | Cutoff 0.3% en cada extremo |
| 6 | Brillo adaptativo | Factor según luminancia media | <85→1.18, <115→1.08, >185→0.96, else 1.03 |
| 7 | Contraste | `ImageEnhance.Contrast` | Factor 1.10 (+10%) |
| 8 | Saturación | `ImageEnhance.Color` | Factor 1.18 (+18%) |
| 9 | Nitidez + JPEG | `ImageEnhance.Sharpness` + save | Factor 1.12, quality=95, subsampling=0 |

## Reglas de orden (NO reordenar)
1. **Denoising ANTES del upscale** — amplificar ruido se nota en Full HD.
2. **Color balance ANTES del autocontrast** — si autocontrast va primero, estira los canales desbalanceados y amplifica el cast.
3. **Brillo antes de contraste/saturación/nitidez** — ajustar el nivel base primero permite calibrar el resto.

## Umbrales y parámetros calibrados
- **Imagen chica**: W < 1200 y H < 800 (pixel total < ~960K).
- **Luminancia media**: 85 = umbral de "foto oscura"; 115 = "apagada"; 185 = "sobreexpuesta".
- **Color balance al 60%**: no se corrige 100% porque las fotos de portales locales suelen tener cast leve intencional (tono cálido).
- **JPEG q95 + subsampling=0**: máximo para TV-Grade. El costo de tamaño (~500KB por imagen a 1920×1080) es aceptable para slides.

## QA gate integration
El `qa_agent.py` verifica tras el pipeline:
- `image_url` HEAD → 200 + `Content-Length` ≥ 10KB (si es < 10KB = warning "probable thumbnail").
- El pipeline no debería producir imágenes < 10KB si la entrada era válida.

## Testing
- 3 tests en `tests/test_slide_generator_agent.py` (denoising, color balance, pipeline completo).
- Para pruebas manuales: usar una foto real de los portales y comparar antes/después visualmente.

## Performance (i7-7560U, 2 núcleos)
- Denoise: ~80ms (cv2 es C++ multi-thread, usa los 2 núcleos).
- Color balance: ~5ms (NumPy vectorizado).
- Resto: ~5ms.
- Total: ~0.16s por imagen.
- En un ciclo de 5 slides: ~0.8s de sobra.

## Mejoras pendientes
- [ ] Verificar calidad real en producción (comparar con y sin pipeline en slides publicados).
- [ ] Ajustar h=10 del denoise si se ve "acuarelado" en fotos con detalles finos.
- [ ] Evaluar si subsampling=0 es necesario (a 720p con 600kbps de audio, el peso no es crítico).
