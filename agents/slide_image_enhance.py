# -*- coding: utf-8 -*-
"""
agents/slide_image_enhance.py — Pipeline de mejora de imágenes para slides
==========================================================================
Pipeline de 9 pasos:
1. Convertir a RGB
2. DENOISING (cv2.fastNlMeansDenoisingColored) — antes del upscale
3. COLOR BALANCE (histograma por canal) — reduce casts de color
4. Escalar a Full HD (Lanczos) si es pequeña
5. Autocontrast (cutoff 0.3)
6. Brillo adaptativo
7. Contraste, saturación y nitidez
8. JPEG quality=95, subsampling=0
"""

import io
import logging
from typing import Optional

try:
    from PIL import Image, ImageEnhance, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

_log = logging.getLogger(__name__)


def enhance_image(image_bytes: bytes, logger: Optional[logging.Logger] = None) -> bytes:
    """
    Mejora automáticamente brillo, contraste e intensidad (saturación) con perfil
    cinematográfico TV y garantiza alta resolución Full HD sin artefactos.

    Si no está Pillow, devuelve los bytes sin tocar.
    Si falla cualquier paso, loggea el warning y devuelve los bytes originales.
    """
    log = logger or _log

    if not HAS_PIL:
        return image_bytes

    try:
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode != 'RGB':
            img = img.convert('RGB')

        # 2. DENOISING: reducir ruido JPEG antes del upscale
        if HAS_CV2:
            try:
                bgr = np.array(img)[:, :, ::-1].copy()
                denoised = cv2.fastNlMeansDenoisingColored(
                    bgr, None,
                    h=10, hForDiverseComponents=10,
                    template_window_size=7, search_window_size=21
                )
                img = Image.fromarray(denoised[:, :, ::-1])
            except Exception:
                pass  # Si falla, sigo sin denoise

        # 3. COLOR BALANCE: normalizar canales para reducir casts de color
        if HAS_NUMPY:
            try:
                arr = np.array(img).astype(np.float32)
                means = arr.mean(axis=(0, 1))  # [R, G, B]
                if means.min() > 1:
                    global_mean = means.mean()
                    scale = np.where(means > 0, global_mean / means, 1.0)
                    # Suavizar: corregir 60% del cast para no destruir el tono natural
                    scale = 1.0 + (scale - 1.0) * 0.6
                    arr *= scale[np.newaxis, np.newaxis, :]
                    arr = np.clip(arr, 0, 255).astype(np.uint8)
                    img = Image.fromarray(arr)
            except Exception:
                pass

        # 4. Escalar a Full HD si la imagen es de baja resolución
        orig_w, orig_h = img.size
        if orig_w < 1200 and orig_h < 800 and orig_w > 0 and orig_h > 0:
            scale = min(1920 / orig_w, 1080 / orig_h)
            if scale > 1.0:
                new_w = int(orig_w * scale)
                new_h = int(orig_h * scale)
                resampling = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.BICUBIC)
                img = img.resize((new_w, new_h), resample=resampling)

        # 5. Autocontraste suave para estirar el rango dinámico
        img = ImageOps.autocontrast(img, cutoff=0.3)

        # 6. Brillo adaptativo basado en luminancia media
        if HAS_NUMPY:
            gray = img.convert('L')
            mean_lum = float(np.mean(np.array(gray)))
            if mean_lum < 85:
                b_factor = 1.18  # Foto oscura: realce limpio
            elif mean_lum < 115:
                b_factor = 1.08  # Foto algo apagada
            elif mean_lum > 185:
                b_factor = 0.96  # Foto sobreexpuesta
            else:
                b_factor = 1.03
        else:
            b_factor = 1.05

        img = ImageEnhance.Brightness(img).enhance(b_factor)

        # 7. Contraste cinematográfico (+10%)
        img = ImageEnhance.Contrast(img).enhance(1.10)

        # 8. Intensidad de color / saturación (+18% para impacto visual en pantallas)
        img = ImageEnhance.Color(img).enhance(1.18)

        # 9. Nitidez sutil para contornos definidos (+12%)
        img = ImageEnhance.Sharpness(img).enhance(1.12)

        buf = io.BytesIO()
        # CALIDAD CINEMATOGRÁFICA MÁXIMA Full HD
        img.save(buf, format='JPEG', quality=95, optimize=True, subsampling=0)
        return buf.getvalue()

    except Exception as e:
        log.warning(f"Error en mejora de imagen: {e}")
        return image_bytes
