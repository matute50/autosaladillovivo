#!/usr/bin/env python3
"""
backfill_gancho.py — Regenera el gancho visual de noticias YA publicadas.

Por qué existe: las noticias publicadas antes del arreglo del rewriter (OpenRouter
devolvía content=None → fallback heurístico) quedaron con titulo_gancho_imagen
literalmente copiado del título de la nota. La columna ya existe y funciona, pero
el contenido viejo no se arregla solo.

Qué hace por nota:
  1. Lee title/text/image_url desde Supabase.
  2. Pasa el texto YA publicado por el rewriter → 5 opciones de gancho + mejor elegida.
  3. PATCHea SOLO titulo_gancho_imagen y titulo_gancho_imagen_opciones.

Qué NO hace: no re-redacta el text publicado, no toca title, audio_url, url_slide,
animation_duration ni updatedAt (para no desordenar el feed del sitio).

Uso:
  .venv/bin/python scripts/backfill_gancho.py --ids 1266            # preview, no escribe
  .venv/bin/python scripts/backfill_gancho.py --ids 1266 --apply    # escribe
"""
import argparse
import os
import sys
from datetime import datetime

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agents.ai_rewriter_agent import AiRewriterAgent  # noqa: E402
from agents.storage_agent import StorageAgent  # noqa: E402

FIELDS = "id,title,text,image_url,titulo_gancho_imagen,titulo_gancho_imagen_opciones,created_at"


def fetch_article(storage, article_id):
    resp = requests.get(
        storage.base_rest_url,
        params={"select": FIELDS, "id": f"eq.{article_id}", "limit": "1"},
        headers=storage.get_headers(False),
        timeout=25,
    )
    resp.raise_for_status()
    rows = resp.json() or []
    return rows[0] if rows else None


def word_count(text):
    return len((text or "").split())


def looks_like_title_copy(gancho, title):
    """True si el gancho es solo el título recortado (el bug que queremos borrar)."""
    g = (gancho or "").strip().lower().rstrip(".…")
    t = (title or "").strip().lower()
    return bool(g) and (g == t or t.startswith(g))


def process(rewriter, article):
    """Devuelve (gancho, opciones, provider) o None si la IA rechaza la nota."""
    ai = rewriter.rewrite_article({
        "original_title": article.get("title") or "",
        "original_text": article.get("text") or "",
        "image_url": article.get("image_url"),
    })
    if not ai or ai.get("rejected"):
        return None
    opciones = ai.get("titulo_gancho_imagen_opciones")
    opciones = [o.strip() for o in opciones if isinstance(o, str) and o.strip()] \
        if isinstance(opciones, list) else []
    gancho = (ai.get("titulo_gancho_imagen") or "").strip()
    return gancho, opciones, ai.get("ai_provider") or "?"


def persist(storage, article_id, gancho, opciones):
    patch = {
        "titulo_gancho_imagen": gancho,
        "titulo_gancho_imagen_opciones": opciones,
    }
    resp = requests.patch(
        storage.base_rest_url,
        params={"id": f"eq.{article_id}"},
        json=patch,
        headers=storage.get_headers(False),
        timeout=25,
    )
    return resp.status_code, resp.text[:300]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", required=True, help="IDs separados por coma, ej: 1266 o 1266,1265")
    ap.add_argument("--apply", action="store_true", help="Escribir en Supabase (sin este flag solo preview)")
    args = ap.parse_args()

    ids = [int(i) for i in args.ids.split(",") if i.strip()]
    storage = StorageAgent()
    rewriter = AiRewriterAgent()

    print(f"\n🛠️  Backfill de gancho — {len(ids)} nota(s) — modo: "
          f"{'APLICAR' if args.apply else 'PREVIEW (no escribe)'}")
    print(f"    horario: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

    ok, failed = 0, 0
    for article_id in ids:
        art = fetch_article(storage, article_id)
        if not art:
            print(f"❌ {article_id}: no existe en Supabase")
            failed += 1
            continue

        print(f"── {article_id} ── {art['title'][:70]}")
        print(f"   gancho actual ({word_count(art.get('titulo_gancho_imagen'))} pal): "
              f"{art.get('titulo_gancho_imagen')}")
        print(f"   ¿copia del título? {'SÍ (esto es lo que hay que arreglar)' if looks_like_title_copy(art.get('titulo_gancho_imagen'), art.get('title')) else 'no'}")

        res = process(rewriter, art)
        if not res:
            print("   ⚠️  la IA rechazó la nota (orden nacional/internacional) → se saltea\n")
            failed += 1
            continue
        gancho, opciones, provider = res

        if len(opciones) != 5:
            print(f"   ⚠️  {len(opciones)} opciones (se esperaban 5) → se saltea por seguridad")
            print("       opciones:", opciones, "\n")
            failed += 1
            continue

        print(f"   provider: {provider}")
        for i, o in enumerate(opciones, 1):
            marca = "  ← elegida" if o == gancho else ""
            print(f"     {i}. ({word_count(o):>2} pal) {o}{marca}")
        if word_count(gancho) > 14:
            print(f"   ⚠️  el gancho elegido tiene {word_count(gancho)} palabras (>14) → se saltea")
            failed += 1
            continue

        if not args.apply:
            print("   preview: nada escrito. Repasar y repetir con --apply\n")
            continue

        status, body = persist(storage, article_id, gancho, opciones)
        if status not in (200, 204):
            print(f"   ❌ PATCH falló {status}: {body}\n")
            failed += 1
            continue

        verify = fetch_article(storage, article_id)
        if not verify:
            print(f"   ⚠️  PATCH {status} pero no se pudo volver a leer la nota para verificar\n")
            failed += 1
            continue
        stored = verify.get("titulo_gancho_imagen_opciones") or []
        print(f"   ✅ PATCH {status} | verificado en DB: gancho='{verify.get('titulo_gancho_imagen')}' "
              f"| opciones={len(stored)}")
        ok += 1
        print()

    print(f"🏁 Backfill terminado: {ok} aplicada(s), {failed} con problema(s).")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
