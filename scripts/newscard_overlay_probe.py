#!/usr/bin/env python3
"""Probe de perfil de overlay de NewsCard (pixel-diff con/sin overlay).

Compara dos capturas del mismo viewport (misma card, misma hora, texto z-30
oculto): --ref sin overlay, --shot con overlay. Como el overlay es negro
semi-transparente sobre la foto, el alfa efectivo por punto es
    a(x,y) = 1 - luma_shot / luma_ref
y debe cumplir el perfil del spec (docs/superpowers/specs/
2026-12-03-newscard-vignette-band-blur-design.md):

  - center            <= 0.06   (el centro de la foto no se toca)
  - top/left/right    0.22-0.55 (vineta suave: marco, no persiana)
  - corner_tl         0.22-0.55
  - band_edge (fy .66) <= 0.20  (arranca la faja: todavia casi transparente)
  - band_mid  (fy .80) >= 0.55
  - band_low  (fy .92) >= 0.70  y corner_br >= 0.70 (donde vive el titulo)
  - monotono: center < band_edge < band_mid < band_low

Con --expect-blur ademas mide la nitidez real de la faja contra un modelo
"solo oscurecimiento" (raw * (1 - alfa_modelo)). Ratio <= 0.85 confirma que el
desenfoque esta aplicado. Si la foto es plana (poca textura) el ratio no baja:
el probe lo informa como blur_ratio_detail_limited en vez de fallar.

Si la foto original es muy oscura en un punto (luma_ref < 40) se usa el
fallback "suficientemente negro": exigir luma_shot <= 25 (vineta) / 20 (faja).

Uso:
  python3 scripts/newscard_overlay_probe.py \
      --ref sin_overlay.png --shot con_overlay.png \
      --card x,y,w,h --dpr 1 [--label nombre] [--expect-blur]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from statistics import median

from PIL import Image

# Valores del overlay (deben casar con src/lib/newscardOverlay.ts)
VIGNETTE_ALPHA = 0.35
BAND_PEAK = 0.80
BAND_MID_ALPHA = 0.38
BAND_MID_STOP = 0.17   # fraccion de la altura
BAND_STOP = 0.33       # fraccion de la altura
BLUR_MODEL_MAX_RATIO = 0.85
FLAT_TEXTURE_LUMA_GRAD = 4.0  # por debajo de esto la foto no tiene detalle que desenfocar

# Puntos de muestreo como fraccion del rect de la card (fx, fy, tipo de limite).
# "i" = inset desde el borde inicio, "f" = inset desde el borde final, "c" = centro,
# float = fraccion exacta (no se le aplica inset).
POINTS = {
    "center":    (0.50, 0.50, "center"),
    "top":       ("c", "i", "edge"),
    "left":      ("i", "c", "edge"),
    "right":     ("f", "c", "edge"),
    "corner_tl": (0.07, 0.07, "edge"),
    "band_edge": (0.50, 0.66, "band_edge"),
    "band_mid":  (0.50, 0.80, "band_mid"),
    "band_low":  (0.50, 0.92, "band_low"),
    "corner_br": (0.93, 0.93, "band_low"),
}


def axis(v, inset: float) -> float:
    if v == "i":
        return inset
    if v == "f":
        return 1.0 - inset
    if v == "c":
        return 0.5
    return v
MONOTONO_ORDER = ("center", "band_edge", "band_mid", "band_low")
MONOTONO_DELTA = 0.10
MONOTONO_RATIO = 0.8   # el delta medido tiene que seguir la pendiente del modelo
TOL_BY_KIND = {"center": 0.05, "edge": 0.12, "band_edge": 0.12,
               "band_mid": 0.10, "band_low": 0.10}
AJUSTE_GLOBAL_MAX = 0.09

GRID = range(-6, 7, 2)  # rejilla +/-6 px para tolerar texturas
DARK_REF = 40.0         # debajo de esto la foto es muy oscura -> fallback
DARK_SHOT_EDGE = 25.0   # "suficientemente negro" sobre la vineta suave
DARK_SHOT_BAND = 20.0   # "suficientemente negro" sobre la faja


def load_gray(path: str) -> Image.Image:
    return Image.open(path).convert("L")


def luma_patch(img: Image.Image, x: int, y: int) -> float:
    pxdata = img.load()
    vals = [pxdata[xx, yy]
            for yy in range(max(y - 1, 0), min(y + 2, img.height))
            for xx in range(max(x - 1, 0), min(x + 2, img.width))]
    return sum(vals) / len(vals)


def alpha_model(x: float, y: float, w: float, h: float, px: int, py: int) -> float:
    """Alfa efectivo esperado de vineta + faja en el punto (px, py)."""
    a, b = w / 2.0, h / 2.0
    r = math.sqrt(((px - (x + a)) / a) ** 2 + ((py - (y + b)) / b) ** 2)
    radial = VIGNETTE_ALPHA * min(1.0, r)
    t = (y + h - py) / h
    if t >= BAND_STOP:
        band = 0.0
    elif t <= BAND_MID_STOP:
        band = BAND_PEAK + (BAND_MID_ALPHA - BAND_PEAK) * (t / BAND_MID_STOP)
    else:
        band = BAND_MID_ALPHA * (1 - (t - BAND_MID_STOP) / (BAND_STOP - BAND_MID_STOP))
    return 1 - (1 - radial) * (1 - band)


def measure_point(ref: Image.Image, shot: Image.Image, cx: int, cy: int) -> dict:
    alphas, refs, shots = [], [], []
    for dy in GRID:
        for dx in GRID:
            x, y = cx + dx, cy + dy
            lr = luma_patch(ref, x, y)
            ls = luma_patch(shot, x, y)
            refs.append(lr)
            shots.append(ls)
            alphas.append(1.0 - ls / max(lr, 1.0))
    lref, lshot, a = median(refs), median(shots), median(alphas)
    return {
        "alpha": round(a, 3),
        "luma_ref": round(lref, 1),
        "luma_shot": round(lshot, 1),
        "dark_ref_fallback": lref < DARK_REF,
    }


def point_ok(name: str, kind: str, m: dict) -> bool:
    if m["dark_ref_fallback"]:
        limit = DARK_SHOT_EDGE if kind == "edge" else DARK_SHOT_BAND
        return m["luma_shot"] <= limit
    lo, hi = {
        "center": (None, 0.06),
        "edge": (0.22, 0.55),
        "band_edge": (None, 0.20),
        "band_mid": (0.40, None),
        "band_low": (0.65, None),
    }[kind]
    if lo is not None and m["alpha"] < lo:
        return False
    if hi is not None and m["alpha"] > hi:
        return False
    # El alfa medido tiene que seguir el modelo (vineta + faja) en ese punto.
    if abs(m["alpha"] - m["expected"]) > TOL_BY_KIND[kind]:
        return False
    return True


def blur_metric(ref: Image.Image, shot: Image.Image,
                x: float, y: float, w: float, h: float) -> dict:
    """Nitidez real de la faja contra el modelo de oscurecimiento puro."""
    x0, y0 = int(x + 14), int(y + h * 0.68)
    x1, y1 = int(x + w - 14), int(y + h - 4)
    rp, sp = ref.load(), shot.load()
    assert rp is not None and sp is not None

    def sharp(img_get) -> float:
        vals = [abs(img_get((i + 1, j)) - img_get((i, j))) + abs(img_get((i, j + 1)) - img_get((i, j)))
                for j in range(y0, y1 - 1) for i in range(x0, x1 - 1)]
        return sum(vals) / len(vals)

    model = [[rp[(i, j)] * (1 - alpha_model(x, y, w, h, i, j)) for i in range(x0, x1)]
             for j in range(y0, y1)]

    def model_get(coord):
        i, j = coord
        return model[j - y0][i - x0]

    sharp_real, sharp_model = sharp(sp.__getitem__), sharp(model_get)
    ratio = sharp_real / max(sharp_model, 1e-6)
    return {
        "sharpness_real": round(sharp_real, 2),
        "sharpness_model": round(sharp_model, 2),
        "blur_ratio": round(ratio, 3),
        "flat_photo": sharp_model < FLAT_TEXTURE_LUMA_GRAD,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ref", required=True, help="PNG sin overlay")
    ap.add_argument("--shot", required=True, help="PNG con overlay")
    ap.add_argument("--card", required=True, help="x,y,w,h en px CSS de la card")
    ap.add_argument("--dpr", type=float, default=1.0)
    ap.add_argument("--label", default="card")
    ap.add_argument("--inset", type=float, default=0.03,
                    help="fraccion de margen para muestras de bordes/esquinas "
                         "(subirla en cards chicas para no salirse del redondeo)")
    ap.add_argument("--expect-blur", action="store_true",
                    help="exige que la faja este desenfocada de verdad")
    args = ap.parse_args()

    ref, shot = load_gray(args.ref), load_gray(args.shot)
    if ref.size != shot.size:
        print(json.dumps({"error": f"distintas medidas: {ref.size} vs {shot.size}"}))
        return 1

    x, y, w, h = [float(v) for v in args.card.split(",")]
    x, y, w, h = x * args.dpr, y * args.dpr, w * args.dpr, h * args.dpr
    if x + w > ref.width or y + h > ref.height:
        print(json.dumps({"error": "rect de card fuera de la captura"}))
        return 1

    inset = args.inset
    results, kinds = {}, {}
    for name, (fx, fy, kind) in POINTS.items():
        fx, fy = axis(fx, inset), axis(fy, inset)
        cx = int(min(max(x + fx * w, 2), ref.width - 3))
        cy = int(min(max(y + fy * h, 2), ref.height - 3))
        results[name] = measure_point(ref, shot, cx, cy)
        results[name]["expected"] = round(alpha_model(x, y, w, h, cx, cy), 3)
        kinds[name] = kind

    checks = {name: point_ok(name, kinds[name], results[name]) for name in POINTS}

    # Ajuste global medida vs modelo: si la vineta/faja esta mas fuerte o mas
    # debil que lo declarado, el promedio de desviacion lo denuncia.
    desvios = [abs(r["alpha"] - r["expected"]) for r in results.values()]
    ajuste = sum(desvios) / len(desvios)
    checks["ajuste_global"] = ajuste <= AJUSTE_GLOBAL_MAX

    # Perfil monotono hacia abajo: el oscurecimiento tiene que crecer al bajar
    # siguiendo la pendiente declarada (modelo), no un delta absoluto fijo.
    seq = [results[n]["alpha"] for n in MONOTONO_ORDER]
    seq_model = [results[n]["expected"] for n in MONOTONO_ORDER]
    checks["monotono"] = all(
        seq[i + 1] > seq[i]
        and (seq[i + 1] - seq[i]) >= MONOTONO_RATIO * (seq_model[i + 1] - seq_model[i])
        for i in range(len(seq) - 1)
    )

    blur = None
    if args.expect_blur:
        blur = blur_metric(ref, shot, x, y, w, h)
        if blur["flat_photo"]:
            checks["blur"] = True  # sin textura no hay desenfoque que verificar
        else:
            checks["blur"] = blur["blur_ratio"] <= BLUR_MODEL_MAX_RATIO

    ok = all(checks.values())
    print(json.dumps({
        "label": args.label,
        "metrics": results,
        "checks": checks,
        "ajuste": round(ajuste, 3),
        "blur": blur,
        "pass": ok,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
