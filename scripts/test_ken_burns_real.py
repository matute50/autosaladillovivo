#!/usr/bin/env python3
"""
Validación real del Safe-Zone Ken Burns (Rules 1-4) sobre fotos recientes
del scraper de Saladillo Vivo. NO sube nada a Supabase Storage (upload stubbeado).
Uso: .venv/bin/python3 scripts/test_ken_burns_real.py [--limit 40]
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests
from PIL import Image

from agents.slide_generator_agent import SlideGeneratorAgent

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "kb_real_validation.json")


def load_env():
    cfg = {}
    for line in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "env")):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def fetch_candidates(limit=40):
    cfg = load_env()
    url = cfg["SUPABASE_URL"]
    key = cfg["SUPABASE_SECRET_KEY"]
    r = requests.get(
        f"{url}/rest/v1/articles",
        params={
            "select": "id,title,images_urls,og_image_url,image_url,created_at",
            "order": "created_at.desc",
            "limit": limit,
        },
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        timeout=20,
    )
    r.raise_for_status()
    urls = []
    seen = set()
    for art in r.json():
        cand = []
        raw = art.get("images_urls")
        if isinstance(raw, list):
            cand += raw
        for k in ("og_image_url", "image_url"):
            if art.get(k):
                cand.append(art[k])
        for u in cand:
            if not u or not isinstance(u, str) or not u.startswith("http") or u in seen:
                continue
            lu = u.lower()
            # respetar los descartes del propio pipeline
            if any(k in lu for k in ['gravatar', 'avatar', 'logo', 'icon', 'pixel', 'banner',
                                     'advert', 'publicidad', 'sponsor']):
                continue
            if any(f"/uploads/{yy}/" in u for yy in ['2020', '2021', '2022', '2023', '2024']):
                continue
            seen.add(u)
            urls.append((art.get("id"), art.get("title", "")[:40], u))
    return urls


def download(url):
    try:
        r = requests.get(url, headers=UA, timeout=15)
        if r.status_code != 200 or not r.content:
            return None
        img = Image.open(io.BytesIO(r.content))
        img.load()
        return r.content, img.size
    except Exception:
        return None


def containment_check(cfg_dict, boxes, img_w, img_h):
    """Verificación INDEPENDIENTE (modelo CSS cover + transform-origin fx*W):
    el viewport final del zoom_in debe contener cada caja protegida."""
    ratio = 16.0 / 9.0
    if cfg_dict.get("fit") == "contain":
        # banner contain: la imagen completa es la ventana base
        cw0, ch0 = float(img_w), float(img_h)
    else:
        cw0 = min(img_w, ratio * img_h)
        ch0 = cw0 / ratio
    s = cfg_dict.get("scale_end", 1.0)
    fx, fy = cfg_dict.get("focus_x", 50.0) / 100.0, cfg_dict.get("focus_y", 50.0) / 100.0
    left = fx * img_w - fx * cw0 / s
    right = fx * img_w + (1.0 - fx) * cw0 / s
    top = fy * img_h - fy * ch0 / s
    bottom = fy * img_h + (1.0 - fy) * ch0 / s
    bad = []
    for b in boxes:
        if b["x"] < left - 0.5 or b["y"] < top - 0.5 or \
           b["x"] + b["w"] > right + 0.5 or b["y"] + b["h"] > bottom + 0.5:
            bad.append(b)
    return (not bad), (f"viewport_final=[{left:.0f},{top:.0f},{right:.0f},{bottom:.0f}] recortadas={len(bad)}")


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 40
    agent = SlideGeneratorAgent()
    # dry-run: no escribir en Supabase Storage durante la validación
    agent.upload_image_to_supabase = lambda image_bytes, filename: None

    print("=" * 78)
    print("KEN BURNS SAFE-ZONE — validación con fotos reales del scraper")
    print("=" * 78)

    candidates = fetch_candidates(limit)
    print(f"Candidatos de imágenes recientes en DB: {len(candidates)}")

    # Clasificación: descargar y detectar en frío
    found = {"A_multi_faces": [], "B_texto": [], "C_sin_personas": [], "D_baja_res": [], "A_single_face": []}
    scanned = 0
    for (art_id, title, u) in candidates:
        if all(len(v) >= 2 for v in found.values()) or scanned >= 60:
            break
        got = download(u)
        if not got:
            continue
        raw, (w, h) = got
        scanned += 1
        boxes, faces = agent.extract_protected_boxes(raw)
        n_faces = len(faces)
        text_boxes = [b for b in boxes if b.get("type") == "text"]
        text_area = sum(b["w"] * b["h"] for b in text_boxes) / float(w * h)
        entry = {"article": art_id, "title": title, "url": u, "w": w, "h": h,
                 "faces": n_faces, "text_boxes": len(text_boxes),
                 "text_area_pct": round(text_area * 100, 1)}
        if w < 640 or h < 360:
            found["D_baja_res"].append(entry)
        elif n_faces >= 2:
            found["A_multi_faces"].append(entry)
        elif n_faces == 1:
            found["A_single_face"].append(entry)
        elif text_boxes and text_area >= 0.03:
            found["B_texto"].append(entry)
        else:
            found["C_sin_personas"].append(entry)

    print(f"\nClasificación en frío (analizadas: {scanned}):")
    for k, v in found.items():
        print(f"  {k}: {len(v)}")

    picks = {
        "Caso A — foto grupal / 2+ rostros": (found["A_multi_faces"] or found["A_single_face"])[:1],
        "Caso B — cartel/banner/placa con texto (0 rostros)": found["B_texto"][:1],
        "Caso C — edificio/vehículo/animal sin personas": [
            c for c in found["C_sin_personas"] if c["faces"] == 0 and c["text_boxes"] == 0
        ][:1] or found["C_sin_personas"][:1],
        "Caso D — baja resolución (estática Regla 4)": found["D_baja_res"][:1],
    }

    results = {}
    audio_dur = 45.0
    for case_name, sel in picks.items():
        print("\n" + "-" * 78)
        print(case_name)
        if not sel:
            print("  ✗ No se encontró un caso real de este tipo en la DB.")
            continue
        # Caso C: descartar candidatos que el clasificador interno marque como banner
        if case_name.startswith("Caso C"):
            e = sel[0]
            got = download(e["url"])
            imgs = agent.process_images_for_slide(article_id="kbtest", image_urls=[e["url"]], audio_duration=audio_dur)
            im = imgs[0] if imgs else None
            if im and "banner" in str(im.get("method")):
                alternates = [c for c in found["C_sin_personas"][1:3] if c["url"] != e["url"]]
                for alt in alternates:
                    got = download(alt["url"])
                    imgs = agent.process_images_for_slide(article_id="kbtest", image_urls=[alt["url"]], audio_duration=audio_dur)
                    im = imgs[0] if imgs else None
                    if im and "banner" not in str(im.get("method")):
                        e, im = alt, im
                        break
        else:
            e = sel[0]
            imgs = agent.process_images_for_slide(article_id="kbtest", image_urls=[e["url"]], audio_duration=audio_dur)
            im = imgs[0] if imgs else None
        if not im:
            print(f"  ✗ No se pudo procesar {e['url']}")
            continue
        print(f"  artículo={e['article']}  {e['w']}x{e['h']}  faces={e['faces']} text_boxes={e['text_boxes']}")
        print(f"  url={e['url']}")
        cfg = im.get("pan_zoom") or {}
        boxes = cfg.get("protected_boxes") or []
        ok, detail = containment_check(cfg, boxes, e["w"], e["h"])
        print(f"    method={im.get('method')}  is_banner={im.get('is_banner')}")
        print(f"    mode={cfg.get('mode')}  scale {cfg.get('scale_start')}→{cfg.get('scale_end')} "
              f"max_safe={cfg.get('max_safe_scale')}  focus=({cfg.get('focus_x')}%, {cfg.get('focus_y')}%)")
        print(f"    crop={cfg.get('crop')}  duration_ms={cfg.get('duration_ms')}")
        print(f"    easing={cfg.get('easing')}  reason={cfg.get('reason')}")
        print(f"    cajas protegidas={len(boxes)}  violations={cfg.get('violations')}")
        for b in boxes:
            print(f"      [{b.get('type')}] x={b['x']:.0f} y={b['y']:.0f} w={b['w']:.0f} h={b['h']:.0f}")
        print(f"    ► validación matemática de contención: {'✅ 0% recorte' if ok else '❌ ' + detail}")
        results[case_name] = {"img": e, "cfg": cfg, "contained": ok}

    with open(OUT, "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\nResultado completo guardado en {OUT}")


if __name__ == "__main__":
    main()
