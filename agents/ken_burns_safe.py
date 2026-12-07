"""
ken_burns_safe.py — Safe-Zone Solver para reencuadre + Ken Burns (16:9).

Modelo matemático (spec: docs/superpowers/specs/2026-12-01-ken-burns-safe-recrop-design.md §3):
El template del slide fija SIEMPRE object-position == transform-origin == focal (fx,fy).
En unidades de píxeles de la imagen original:
  - Ventana cover base (s=1):  CW0 = min(W, ratio*H),  CH0 = CW0/ratio.
  - Con object-position fx: la ventana arranca en left0 = fx*(W - CW0).
  - Punto bitmap fijo durante el scale (origin fx sobre la ventana s=1):
        Bx = left0 + fx*CW0 = fx*W      (elegante: es la fracción fx de la imagen)
  - Ventana visible a escala s:
        [fx*W - fx*CW0/s , fx*W + (1-fx)*CW0/s]   (y análogo vertical con CH0,H)
  - Invariante: para s>=1 la ventana queda siempre dentro de la imagen
    (sin bordes vacíos) — las cotas inferiores son <=1.
  - Contención de una caja protegida B=[bmin,bmax]:
        s <= fx*CW0/(fx*W - bmin)     si fx*W > bmin
        s <= (1-fx)*CW0/(bmax - fx*W) si bmax > fx*W
    (monótonas en s => verificar en scale_end garantiza TODA la animación).
El solver:
  1. Prueba el foco sugerido (hint, definido por Reglas 1/2/3 en la capa de
     detectores). Si su escala segura máxima >= desired → se mantiene el hint.
  2. Si no, REDUCE dinámicamente la escala hasta la máxima segura en ese foco.
  3. Si ni eso alcanza (o el hint recorta cajas ya en s=1), busca el foco que
     maximiza la escala segura; si aún así es imposible proteger todo, static.
Solo stdlib (math) — liviano para CPU, testeable sin cv2.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

CONTAINER_RATIO = 16.0 / 9.0
EASING = "cubic-bezier(0.25, 0.1, 0.25, 1.0)"
SCALE_CEIL = 3.0
MIN_SCALE_MEANINGFUL = 1.02  # por debajo, la animación no se nota: static

# Regla 4 — umbral mínimo de resolución para animar
MIN_ANIM_W = 640
MIN_ANIM_H = 360


def cover_geometry(image_w: float, image_h: float, ratio: float = CONTAINER_RATIO) -> Dict[str, float]:
    """Geometría cover en unidades de píxel de la imagen original."""
    cw0 = min(image_w, ratio * image_h)
    ch0 = cw0 / ratio
    return {
        "w": float(image_w), "h": float(image_h),
        "ratio": ratio,
        "cw": float(cw0), "ch": float(ch0),
        # bitmap equivalente en unidades de contenedor (para depuración/audit)
        "r_w": float(image_w), "r_h": float(image_h),
        "s_cover": 1.0 if image_w / image_h >= ratio else (ratio * image_h / image_w),
    }


def visible_window(g: Dict[str, float], fx: float, fy: float, scale: float) -> Tuple[float, float, float, float]:
    """(left, top, right, bottom) de la ventana visible en px de imagen original."""
    W, H, CW0, CH0 = g["w"], g["h"], g["cw"], g["ch"]
    left = fx * W - fx * CW0 / scale
    right = fx * W + (1.0 - fx) * CW0 / scale
    top = fy * H - fy * CH0 / scale
    bottom = fy * H + (1.0 - fy) * CH0 / scale
    return left, top, right, bottom


def pad_box(x: float, y: float, w: float, h: float,
            top_pct: float = 0.12, side_pct: float = 0.08, bottom_pct: float = 0.04) -> Dict[str, float]:
    """Padding de seguridad sobre una caja (regla 1: 12% arriba, 8% laterales)."""
    pad_x = side_pct * w
    pad_top = top_pct * h
    pad_bottom = bottom_pct * h
    return {
        "x": x - pad_x,
        "y": y - pad_top,
        "w": w + 2.0 * pad_x,
        "h": h + pad_top + pad_bottom,
    }


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _axis_s_max(f: float, size: float, window: float,
                intervals: Sequence[Tuple[float, float]]) -> float:
    """Escala máxima segura sobre un eje para el foco fraccional f."""
    b = f * size  # punto fijo
    s_max = SCALE_CEIL
    for bmin, bmax in intervals:
        if b > bmin + 1e-9:
            bound = f * window / (b - bmin) if f > 0 else SCALE_CEIL
            if f > 0:
                s_max = min(s_max, bound)
        if bmax > b + 1e-9:
            denom = bmax - b
            bound = (1.0 - f) * window / denom if f < 1.0 else SCALE_CEIL
            if f < 1.0:
                s_max = min(s_max, bound)
    # verificación explícita s=1 (contención estática)
    L, T, R, B = None, None, None, None
    left = b - f * window
    right = b + (1.0 - f) * window
    for bmin, bmax in intervals:
        if left > bmin + 1e-6 or right < bmax - 1e-6:
            return 1.0  # ya recorta en escala 1: este foco es inválido
    return s_max


def _axis_contains_at_1(f: float, size: float, window: float,
                        intervals: Sequence[Tuple[float, float]]) -> bool:
    left = f * size - f * window
    right = f * size + (1.0 - f) * window
    return all(left <= bmin + 1e-6 and right >= bmax - 1e-6 for bmin, bmax in intervals)


def _solve_axis(size: float, window: float, intervals: Sequence[Tuple[float, float]],
                hint: float, desired: float) -> Tuple[float, float, bool]:
    """Devuelve (f_final, s_axis_max_logro, feasible). hint en [0,1]."""
    hint = _clamp(hint, 0.0, 1.0)
    s_hint = _axis_s_max(hint, size, window, intervals)
    if s_hint >= desired:
        return hint, s_hint, True
    if s_hint >= MIN_SCALE_MEANINGFUL:
        # el foco de regla es viable: se mantiene y se reduce dinámicamente la escala
        return hint, s_hint, True
    # hint inválido (recorta cajas ya en s=1) o insuficiente: grid 0.005..0.995
    # maximizando la escala segura; entre varios óptimos, gana el más cerca del hint
    best_f, best_s = hint, 0.0
    steps = 200
    for i in range(steps + 1):
        f = i / steps
        s = _axis_s_max(f, size, window, intervals)
        if s > best_s or (abs(s - best_s) < 1e-9 and abs(f - hint) < abs(best_f - hint)):
            best_f, best_s = f, s
    return best_f, best_s, best_s >= MIN_SCALE_MEANINGFUL


def compute_safe_ken_burns(image_w: int, image_h: int,
                           protected_boxes: List[Dict],
                           container_ratio: float = CONTAINER_RATIO,
                           desired_scale: float = 1.18,
                           focus_hint: Optional[Tuple[float, float]] = None,
                           min_scale: float = MIN_SCALE_MEANINGFUL,
                           scale_cap: Optional[float] = None,
                           forbidden_flags: Optional[List[str]] = None) -> Dict:
    """Safe-Zone Solver: reencuadre + escala máxima que NO recorta cajas protegidas."""
    g = cover_geometry(image_w, image_h, container_ratio)

    if forbidden_flags:
        # §4.2 / §4.3: riesgo semántico o menores -> estático full frame honesto
        return _finalize(g, 0.5, 0.5, 1.0, 1.0, "static", protected_boxes, violations=[],
                         reason=f"advisor_forbidden_{'_'.join(forbidden_flags)}")

    actual_desired = min(desired_scale, scale_cap) if scale_cap else desired_scale

    hint_pct = focus_hint or (50.0, 50.0)
    hx, hy = _clamp(hint_pct[0] / 100.0, 0.0, 1.0), _clamp(hint_pct[1] / 100.0, 0.0, 1.0)

    if not protected_boxes:
        fx, fy, s_end = hx, hy, min(actual_desired, SCALE_CEIL)
        mode = "zoom_in" if s_end > 1.0 else "static"
        return _finalize(g, fx, fy, 1.0, s_end, mode, protected_boxes, violations=[])

    x_int = [(b["x"], b["x"] + b["w"]) for b in protected_boxes]
    y_int = [(b["y"], b["y"] + b["h"]) for b in protected_boxes]

    fx, sx, feas_x = _solve_axis(g["w"], g["cw"], x_int, hx, actual_desired)
    fy, sy, feas_y = _solve_axis(g["h"], g["ch"], y_int, hy, actual_desired)

    s_max = min(sx, sy)
    if not (feas_x and feas_y) or s_max < min_scale:
        # protección imposible en ninguna configuración animable: static
        violations = _violations_at(g, hx, hy, 1.0, protected_boxes)
        return _finalize(g, hx, hy, 1.0, 1.0, "static", protected_boxes, violations)

    s_end = min(actual_desired, math.floor(s_max * 100.0) / 100.0)
    if s_end <= 1.0:
        return _finalize(g, fx, fy, 1.0, 1.0, "static", protected_boxes,
                         _violations_at(g, fx, fy, 1.0, protected_boxes))
    return _finalize(g, fx, fy, 1.0, s_end, "zoom_in", protected_boxes, [])


def _violations_at(g, fx, fy, scale, boxes) -> List[int]:
    L, T, R, B = visible_window(g, fx, fy, scale)
    out = []
    for i, b in enumerate(protected_boxes_enum(boxes)):
        if L > b["x"] + 1e-6 or R < b["x"] + b["w"] - 1e-6 or T > b["y"] + 1e-6 or B < b["y"] + b["h"] - 1e-6:
            out.append(i)
    return out


def protected_boxes_enum(boxes):
    return boxes


def _finalize(g, fx, fy, s_start, s_end, mode, boxes, violations, reason: Optional[str] = None) -> Dict:
    L, T, R, B = visible_window(g, fx, fy, max(s_end, 1.0))
    crop = {
        "left": round(max(0.0, L), 1),
        "top": round(max(0.0, T), 1),
        "width": round(R - L, 1),
        "height": round(B - T, 1),
    }
    res = {
        "mode": mode,
        "scale_start": round(float(s_start), 3),
        "scale_end": round(float(s_end), 3),
        "focus_x": round(fx * 100.0, 1),
        "focus_y": round(fy * 100.0, 1),
        "easing": EASING,
        "fit": "cover",
        "crop": crop,
        "max_safe_scale": round(min(SCALE_CEIL, max(s_end, 1.0)), 3),
        "violations": violations,
        "protected_boxes": boxes,
    }
    if reason:
        res["reason"] = reason
    return res


def focus_from_boxes(boxes: List[Dict], image_w: float, image_h: float) -> Tuple[float, float]:
    """Reglas 1/2 del punto focal a partir de cajas ya detectadas (px originales).

    1 rostro  -> centro visual (x centro, y + 0.38*h)   [zona ojos/frente]
    2+ rostros-> centro geométrico de la bounding box unión
    solo texto-> centro del bloque union de texto
    """
    faces = [b for b in boxes if b.get("type") == "face"]
    texts = [b for b in boxes if b.get("type") == "text"]
    chosen = faces if faces else (texts if texts else [])
    if not chosen:
        return 50.0, 50.0
    min_x = min(b["x"] for b in chosen)
    max_x = max(b["x"] + b["w"] for b in chosen)
    min_y = min(b["y"] for b in chosen)
    max_y = max(b["y"] + b["h"] for b in chosen)
    cx = (min_x + max_x) / 2.0
    if len(chosen) == 1 and faces:
        cy = chosen[0]["y"] + 0.38 * chosen[0]["h"]
    else:
        cy = (min_y + max_y) / 2.0
    return (cx / image_w) * 100.0, (cy / image_h) * 100.0


def build_pan_zoom_config(image_w: int, image_h: int,
                          protected_boxes: Optional[List[Dict]] = None,
                          is_banner: bool = False,
                          focus_hint: Optional[Tuple[float, float]] = None,
                          desired_scale: Optional[float] = None,
                          duration_ms: Optional[int] = None,
                          advisor_advice: Optional[Dict] = None) -> Dict:
    """Ensamble final del bloque pan_zoom_config por foto (Regla 4 incluida)."""
    boxes = protected_boxes or []
    advice = advisor_advice or {}
    scale_cap = advice.get("scale_cap")
    forbidden = advice.get("forbidden_flags")

    # Regla 4 — baja resolución: estática, sin detectar ni animar
    if image_w < MIN_ANIM_W or image_h < MIN_ANIM_H:
        cfg = {
            "mode": "static",
            "scale_start": 1.0, "scale_end": 1.0,
            "focus_x": 50.0, "focus_y": 50.0,
            "easing": EASING, "fit": "cover",
            "crop": {"left": 0, "top": 0, "width": image_w, "height": image_h},
            "max_safe_scale": 1.0, "violations": [],
            "protected_boxes": [],
            "reason": "baja_resolucion_estatica",
        }
        if advice: cfg["advisor"] = advice
        if duration_ms is not None:
            cfg["duration_ms"] = duration_ms
        return cfg

    # Banner digital directo: contain + pulso seguro (Regla 2: las cajas de texto
    # limitan el pico del pulso; si el texto toca los bordes, el banner queda fijo).
    if is_banner:
        safe_res = None
        if boxes and image_w >= MIN_ANIM_W and image_h >= MIN_ANIM_H:
            safe_res = compute_safe_ken_burns(
                image_w, image_h, boxes,
                container_ratio=(image_w / image_h) if image_h else CONTAINER_RATIO,
                desired_scale=1.06, focus_hint=focus_hint,
                scale_cap=scale_cap, forbidden_flags=forbidden
            )
        s_end = min(1.06, safe_res["max_safe_scale"]) if safe_res else 1.06
        s_start = min(1.03, s_end)
        if s_end <= 1.015:
            cfg = {
                "mode": "static",
                "scale_start": 1.0, "scale_end": 1.0,
                "focus_x": 50.0, "focus_y": 50.0,
                "easing": EASING, "fit": "contain",
                "crop": {"left": 0, "top": 0, "width": image_w, "height": image_h},
                "max_safe_scale": round(s_end, 3), "violations": [],
                "protected_boxes": boxes,
                "reason": ("banner_texto_proteccion_imposible_estatica"
                           if (safe_res and safe_res.get("mode") == "static")
                           else "banner_texto_al_borde_estatico"),
            }
            if advice: cfg["advisor"] = advice
            if duration_ms is not None:
                cfg["duration_ms"] = duration_ms
            return cfg
        fx, fy = (safe_res["focus_x"], safe_res["focus_y"]) if safe_res else (
            focus_hint if focus_hint else focus_from_boxes(boxes, image_w, image_h))
        cfg = {
            "mode": "banner_pulse",
            "scale_start": s_start, "scale_end": s_end,
            "focus_x": round(fx, 1), "focus_y": round(fy, 1),
            "easing": EASING, "fit": "contain",
            "crop": {"left": 0, "top": 0, "width": image_w, "height": image_h},
            "max_safe_scale": round(s_end, 3), "violations": [],
            "protected_boxes": boxes,
            "reason": "banner_directo_contain_pulso",
        }
        if advice: cfg["advisor"] = advice
        if duration_ms is not None:
            cfg["duration_ms"] = duration_ms
        return cfg

    has_faces = any(b.get("type") == "face" for b in boxes)
    if desired_scale is None:
        desired_scale = 1.18 if has_faces else 1.10
    hint = focus_hint or focus_from_boxes(boxes, image_w, image_h)
    cfg = compute_safe_ken_burns(image_w, image_h, boxes,
                                 desired_scale=desired_scale, focus_hint=hint,
                                 scale_cap=scale_cap, forbidden_flags=forbidden)
    if advice: cfg["advisor"] = advice
    cfg["reason"] = _reason(boxes, cfg)
    if duration_ms is not None:
        cfg["duration_ms"] = duration_ms
    return cfg


def _reason(boxes, cfg) -> str:
    n_faces = sum(1 for b in boxes if b.get("type") == "face")
    n_text = sum(1 for b in boxes if b.get("type") == "text")
    if cfg["mode"] == "static":
        return "proteccion_imposible_estatica"
    if n_faces == 1:
        return f"persona_rostro_unico_zoom_in_seguro_{cfg['scale_end']}"
    if n_faces > 1:
        return f"personas_{n_faces}_rostros_zoom_in_union_seguro_{cfg['scale_end']}"
    if n_text:
        return f"texto_protegido_zoom_in_seguro_{cfg['scale_end']}"
    return "saliencia_centro_zoom_in"
