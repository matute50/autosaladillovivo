#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eliminar_slides_farmacia.py — Limpieza única de slides de farmacia de turno.

La capa FarmaciaOverlay del reproductor ya muestra la farmacia de turno; los
artículos que InfoSaladillo publica como nota diaria (título con ☎ o frase
'farmacia de turno' al inicio) no deben tener slide.

Qué hace:
  1. Busca en `articles` las filas cuyo título pasa FarmaciaTurnoAgent.es_nota_de_turno.
  2. Borra el objeto .html del bucket 'slides' (404 = idempotente).
  3. Hace PATCH url_slide=null sobre esa fila.

Uso:
  python scripts/eliminar_slides_farmacia.py [--dry-run]
"""
import os
import sys
import urllib.parse

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from agents.farmacia_turno_agent import FarmaciaTurnoAgent  # noqa: E402


def load_credentials():
    env = {}
    for filename in (".env.local", ".env"):
        filepath = os.path.join(BASE_DIR, filename)
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip().strip("'\"")
                        if k not in env:
                            env[k] = v
    url = (os.environ.get("SUPABASE_URL") or env.get("SUPABASE_URL")
           or env.get("NEXT_PUBLIC_SUPABASE_URL") or "").rstrip("/")
    key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
           or env.get("SUPABASE_SERVICE_ROLE_KEY") or "")
    if not url or not key:
        sys.exit("ERROR: faltan SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY")
    return url, key


def headers(key):
    return {"apikey": key, "Authorization": f"Bearer {key}",
            "Content-Type": "application/json"}


def fetch_turno_rows(url_base, key):
    """Todas las filas de articles cuyo título es nota de farmacia de turno."""
    hits, offset = [], 0
    while True:
        r = requests.get(
            f"{url_base}/rest/v1/articles",
            params={"select": "id,title,url_slide,created_at",
                    "order": "id.desc", "limit": 1000, "offset": offset},
            headers=headers(key), timeout=30)
        if r.status_code != 200:
            sys.exit(f"ERROR consultando articles: HTTP {r.status_code} {r.text[:200]}")
        chunk = r.json()
        hits.extend(row for row in chunk if FarmaciaTurnoAgent.es_nota_de_turno(row.get("title")))
        if len(chunk) < 1000:
            return hits
        offset += 1000


def delete_slide_object(url_base, key, slide_url):
    """DELETE del objeto en el bucket 'slides'. 404/not_found es idempotente.

    Ojo: el endpoint de storage rechaza DELETE con Content-Type json y body
    vacío (Fastify 400), así que acá se mandan solo apikey/Authorization.
    """
    if not slide_url:
        return "sin_slide"
    marker = "/slides/"
    if marker not in slide_url:
        print(f"    ⚠️ url_slide inesperada (no es bucket slides): {slide_url[:90]}")
        return "no_borra"
    object_path = slide_url.split(marker, 1)[1].split("?")[0]
    r = delete_storage_name(url_base, key, object_path)
    return r


def delete_storage_name(url_base, key, object_path):
    quoted = urllib.parse.quote(object_path)
    r = requests.delete(
        f"{url_base}/storage/v1/object/slides/{quoted}",
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        timeout=30)
    if r.status_code in (200, 204):
        return "borrado"
    if r.status_code in (400, 404) and ("not_found" in r.text or "NoSuchKey" in r.text):
        return "ya_no_existe"
    print(f"    ⚠️ DELETE slide {object_path} HTTP {r.status_code}: {r.text[:150]}")
    return "fallo"


def find_slide_objects(url_base, key, article_ids):
    """Archivos slide_/img_opt_ del bucket 'slides' de los ids dados.

    El listing de Supabase solo agrupa por carpetas (no hace like sobre nombres
    planos), así que se lista el bucket paginado y se filtra client-side.
    Cubre el caso en que la fila ya tiene url_slide=null pero el .html sigue
    colgado en storage.
    """
    if not article_ids:
        return []
    wanted = tuple(f"{p}_{aid}_" for aid in article_ids for p in ("slide", "img_opt"))
    names, offset = [], 0
    while True:
        r = requests.post(
            f"{url_base}/storage/v1/object/list/slides",
            headers=headers(key),
            json={"prefix": "", "limit": 1000, "offset": offset},
            timeout=30)
        if r.status_code != 200:
            print(f"⚠️ listando bucket slides: HTTP {r.status_code} {r.text[:150]}")
            return names
        chunk = r.json()
        names.extend(obj["name"] for obj in chunk
                     if isinstance(obj.get("name"), str) and obj["name"].startswith(wanted))
        if len(chunk) < 1000:
            return names
        offset += 1000


def main():
    dry_run = "--dry-run" in sys.argv[1:]
    url_base, key = load_credentials()

    rows = fetch_turno_rows(url_base, key)
    print(f"Artículos de farmacia de turno encontrados: {len(rows)}")
    if not rows:
        print("Nada que limpiar.")
        return 0

    stats = {"borrado": 0, "ya_no_existe": 0, "fallo": 0,
             "patch_ok": 0, "patch_fail": 0}

    ids = [row["id"] for row in rows]
    # Archivos colgados en el bucket (aunque la fila ya esté con url_slide=null)
    targets = set(find_slide_objects(url_base, key, ids))
    for row in rows:
        slide = row.get("url_slide")
        if slide and "/slides/" in slide:
            targets.add(slide.split("/slides/", 1)[1].split("?")[0])

    if dry_run:
        for row in rows:
            print(f"  id={row['id']} | {(row.get('title') or '')[:70]}")
        print(f"dry-run:targets={sorted(targets)}")
        print("dry-run: no se tocó nada.")
        return 0

    for name in sorted(targets):
        quoted = urllib.parse.quote(name)
        r = requests.delete(
            f"{url_base}/storage/v1/object/slides/{quoted}",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            timeout=30)
        if r.status_code in (200, 204):
            stats["borrado"] += 1
            print(f"    🗑️ slide borrado: {name}")
        elif r.status_code in (400, 404) and ("not_found" in r.text or "NoSuchKey" in r.text):
            stats["ya_no_existe"] += 1
            print(f"    slide ya no existía: {name}")
        else:
            stats["fallo"] += 1
            print(f"    ⚠️ DELETE slide {name} HTTP {r.status_code}: {r.text[:150]}")

    for row in rows:
        if not row.get("url_slide"):
            continue
        art_id = row["id"]
        r = requests.patch(
            f"{url_base}/rest/v1/articles",
            params={"id": f"eq.{art_id}"},
            json={"url_slide": None},
            headers={**headers(key), "Prefer": "return=minimal"},
            timeout=30)
        if r.status_code in (200, 204):
            stats["patch_ok"] += 1
        else:
            stats["patch_fail"] += 1
            print(f"    ⚠️ PATCH url_slide=null HTTP {r.status_code}: {r.text[:150]}")

    if dry_run:
        print("dry-run: no se tocó nada.")
        return 0
    print(f"\nResumen: {stats}")
    return 0 if stats["fallo"] == 0 and stats["patch_fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
