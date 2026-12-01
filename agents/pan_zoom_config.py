"""Shim de compatibilidad — la lógica real vive en agents/ken_burns_safe.py.

El módulo original devolvía keyframes con escalas fijas (1.22) sin ninguna
validación de recorte. Desde el Safe-Zone Solver (2026-12) cada foto recibe su
propio pan_zoom_config dinámico (rostros + carteles/textos 100% contenidos).

Este archivo solo re-exporta la API nueva para no romper imports antiguos.
"""
from agents.ken_burns_safe import (  # noqa: F401
    CONTAINER_RATIO,
    EASING,
    MIN_ANIM_H,
    MIN_ANIM_W,
    MIN_SCALE_MEANINGFUL,
    SCALE_CEIL,
    build_pan_zoom_config,
    compute_safe_ken_burns,
    cover_geometry,
    focus_from_boxes,
    pad_box,
    protected_boxes_enum,
    visible_window,
)

DEFAULT_ZOOM_IN_SCALE = 1.18  # valor deseado; el solver lo reduce si hace falta

DEFAULT_SAFETY = {"scale_start": 1.0, "scale_end": 1.06, "easing": EASING}


def pan_zoom_config():
    """DEPRECATED: devolvía keyframes con scale 1.22 fijo.

    Las escalas ahora son por-foto y validadas matemáticamente; este dict
    queda solo como referencia documental de los keyframes base.
    """
    return {
        'banner': {
            'keyframes': {
                'kenBurnsBanner': {'0%': 'scale(1.0)', '50%': 'scale(1.06)', '100%': 'scale(1.0)'}
            },
            'duration_factor': 1.0,
            'easing': EASING,
        },
        'single_photo': {
            'keyframes': {
                # --kb-scale-end se inyecta por foto desde el Safe-Zone Solver
                'kenBurnsSinglePhoto': {
                    '0%': 'scale(1.0)',
                    '40%': 'scale(var(--kb-scale-end))',
                    '55%': 'scale(var(--kb-scale-end))',
                    '100%': 'scale(1.0)',
                }
            },
            'pause_duration_ms': 2000,
            'easing': EASING,
        },
    }
