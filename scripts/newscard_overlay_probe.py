#!/usr/bin/env python3
"""Probe de perfil de overlay de NewsCard (pixel-diff con/sin overlay).

Compara dos capturas del mismo viewport (misma card, misma hora, texto z-30
oculto): --ref sin overlay, --shot con overlay. Como el overlay es negro
semi-transparente sobre la foto, el alfa efectivo por punto es
    a(x,y) = 1 - luma_shot / luma_ref
y debe cumplir el perfil del spec (docs/superpowers/specs/
2026-12-03-newscard-radial-overlay-design.md):
  - center <= 0.08
  - top/bottom/left/right >= 0.85   (puntos medios de los 4 bordes)
  - corner_tl/corner_br >= 0.85
  - center < min(4 bordes) - 0.30   (monotono hacia afuera)
Si la foto original es muy oscura en un punto (luma_ref < 40) se usa el
fallback "suficientemente negro": exigir luma_shot <= 20.

Uso:
  python3 scripts/newscard_overlay_probe.py \
      --ref sin_overlay.png --shot con_overlay.png \
      --card x,y,w,h --dpr 1 [--label nombre]
"""
from __future__ import annotations

import argparse
import json
import sys
from statistics import median

from PIL import Image

# Puntos de muestreo como fraccion del rect de la card
POINTS = {
    "center": (0.50, 0.50),
    "top": (0.50, 0.02),
    "bottom": (0.50, 0.98),
    "left": (0.02, 0.50),
    "right": (0.98, 0.50),
    "corner_tl": (0.02, 0.02),
    "corner_br": (0.98, 0.98),
}
EDGES = ("top", "bottom", "left", "right")
CORNER_KEYS = ("corner_tl", "corner_br")

GRID = range(-6, 7, 2)  # rejilla +/-6 px para tolerar texturas
DARK_REF = 40.0         # debajo de esto la foto es muy oscura -> fallback
DARK_SHOT = 20.0        # "suficientemente negro"
ALPHA_CENTER_MAX = 0.08
ALPHA_EDGE_MIN = 0.85
MONOTONO_DELTA = 0.30


def load_gray(path: str) -> Image.Image:
    return Image.open(path).convert("L")


def luma_patch(img: Image.Image, x: int, y: int) -> float:
    pxdata = img.load()
    vals = [pxdata[xx, yy]
            for yy in range(max(y - 1, 0), min(y + 2, img.height))
            for xx in range(max(x - 1, 0), min(x + 2, img.width))]
    return sum(vals) / len(vals)


def measure_point(ref: Image.Image, shot: Image.Image,
                  cx: int, cy: int) -> dict:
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
    dark_ref = lref < DARK_REF
    return {
        "alpha": round(a, 3),
        "luma_ref": round(lref, 1),
        "luma_shot": round(lshot, 1),
        "dark_ref_fallback": dark_ref,
        "dark_enough": lshot <= DARK_SHOT,
    }


def point_ok(name: str, m: dict) -> bool:
    if m["dark_ref_fallback"]:
        return m["dark_enough"]
    lim = ALPHA_CENTER_MAX if name == "center" else ALPHA_EDGE_MIN
    return m["alpha"] <= lim if name == "center" else m["alpha"] >= lim


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ref", required=True, help="PNG sin overlay")
    ap.add_argument("--shot", required=True, help="PNG con overlay")
    ap.add_argument("--card", required=True, help="x,y,w,h en px CSS de la card")
    ap.add_argument("--dpr", type=float, default=1.0)
    ap.add_argument("--label", default="card")
    ap.add_argument("--inset", type=float, default=0.02,
                    help="fraccion de margen para muestras de bordes/esquinas "
                         "(subirla en cards chicas para no salirse del redondeo)")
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

    results = {}
    for name, (fx, fy) in POINTS.items():
        if name != "center":
            fx = args.inset if fx < 0.5 else 1 - args.inset
            fy = args.inset if fy < 0.5 else 1 - args.inset
        cx = int(min(max(x + fx * w, 2), ref.width - 3))
        cy = int(min(max(y + fy * h, 2), ref.height - 3))
        results[name] = measure_point(ref, shot, cx, cy)

    checks = {name: point_ok(name, results[name]) for name in POINTS}
    edge_alphas = [results[n]["alpha"] for n in EDGES if not results[n]["dark_ref_fallback"]]
    monotono_ok = bool(edge_alphas) and results["center"]["alpha"] < min(edge_alphas) - MONOTONO_DELTA
    if not edge_alphas:
        checks["monotono"] = False  # sin bordes medibles no se puede verificar el perfil
    else:
        checks["monotono"] = monotono_ok

    ok = all(checks.values())
    print(json.dumps({
        "label": args.label,
        "metrics": results,
        "checks": checks,
        "pass": ok,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
