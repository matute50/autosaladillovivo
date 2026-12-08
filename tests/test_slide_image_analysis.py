"""
Tests de regresión del pipeline de análisis de imágenes de slides.

Regresión detectada 2026-12-07: tras el refactor 4355b3a que extrajo el análisis
de imágenes a `agents/slide_image_analysis.py`, el módulo quedó USANDO `HAS_CV2`
y `HAS_NUMPY` sin definirlos → NameError en cada imagen → TODOS los slides
generados desde el 2026-12-05 caían al fallback genérico (fotos crudas de
WordPress, sin detección de rostros, sin realce Full HD, foco 50/48).

Estos tests garantizan que las funciones puras de análisis funcionan sobre
imágenes reales codificadas y devuelven las firmas contractadas.
"""
import numpy as np
import cv2

from agents import slide_image_analysis as sia
from agents.slide_image_analysis import detect_attention_center, extract_protected_boxes


def _fake_image(w=1280, h=720):
    """JPEG en memoria con bloques de alta saliencia (no vacío)."""
    arr = np.full((h, w, 3), 90, dtype=np.uint8)
    arr[100:400, 300:900] = (255, 240, 200)
    arr[450:650, 100:400] = (30, 60, 200)
    ok, buf = cv2.imencode(".jpg", arr)
    assert ok
    return buf.tobytes()


def test_module_expose_flags():
    """El módulo debe definir HAS_CV2 / HAS_NUMPY (contrato interno de guards)."""
    assert hasattr(sia, "HAS_CV2"), "falta HAS_CV2: NameError en cada imagen del slide"
    assert hasattr(sia, "HAS_NUMPY"), "falta HAS_NUMPY: NameError en cada imagen del slide"
    # Regresión 2026-12-07: el import roto (`from .ken_burns_safe import kb_pad_box`,
    # cuando ken_burns_safe exporta `pad_box`) dejaba protected_boxes=0 en todo slide.
    assert sia.KEN_BURNS_SAFE is True, "kb_pad_box sin importar: Ken Burns sin cajas protegidas"
    assert callable(sia.kb_pad_box)


def test_detect_attention_center_returns_4_tuple():
    focal_x, focal_y, is_banner, method = detect_attention_center(_fake_image(), "https://ejemplo.com/foto.jpg")
    assert isinstance(focal_x, float) and isinstance(focal_y, float)
    assert 0.0 <= focal_x <= 100.0 and 0.0 <= focal_y <= 100.0
    assert isinstance(is_banner, bool)
    assert isinstance(method, str) and method not in ("fallback", "fallback_sin_cv")


def test_extract_protected_boxes_shape():
    protected, faces = extract_protected_boxes(_fake_image())
    assert isinstance(protected, list)
    assert isinstance(faces, list)
    for box in protected + faces:
        assert {"x", "y", "w", "h"} <= set(box.keys())


def test_detect_attention_center_empty_bytes():
    """Bytes vacíos no deben reventar: cae al fallback contractual (50, 48)."""
    x, y, banner, method = detect_attention_center(b"")
    assert (x, y) == (50.0, 48.0)
    assert banner is False
    assert method == "fachada_equilibrio_visual"
