#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Purga completa de noticias con más de N días de antigüedad (default: 2).

Alcance (decisión del usuario, 2026-11-30): "no debe quedar ningún tipo de
información de una noticia con más de 2 días en ninguna columna, fila o tabla".

Qué borra:
  1. Tabla `articles`: filas con created_at < cutoff (toda la fila).
  2. Archivos del Storage que esas noticias generan: bucket `audios`,
     `slides` y otros buckets propios referenciados en sus columnas
     (media, og-images, miniaturas-generadas, imagenes-noticias).
     Nunca toca buckets de contenido del sitio (banner, publicidad,
     imagenesheader, public-assets, imagenvideos, video-factory-assets).
  3. Tabla `news` (cola de scraping): filas viejas (< cutoff por created_at/
     scraped_at) o vinculadas a articles borrados vía article_id.
  4. Tabla `slides`: filas viejas o vinculadas (tabla vacía hoy, por las dudas).

Qué NO toca:
  - Tabla `videos`: son videos de programación (sesiones HCD en YouTube),
    no noticias generadas. Se preserva deliberadamente.
  - Archivos locales del proyecto (data/audios, data/slides, output).

Sin dependencias externas: solo stdlib (immune a venvs rotos).
Uso:
  python3 scripts/purge_old_news.py --dry-run [--days 2]
  python3 scripts/purge_old_news.py --confirm [--days 2] [--no-storage]
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.expanduser('~/.hermes/logs')
BUCKET_WHITELIST = {'audios', 'slides', 'media', 'og-images',
                    'miniaturas-generadas', 'imagenes-noticias'}
# campos de articles que pueden apuntar a archivos nuestros
MEDIA_FIELDS = ['audio_url', 'audio_urls_array', 'url_slide', 'video_path',
                'thumbnail_url', 'og_image_url', 'images_urls', 'image_url']


def load_env_credentials():
    env = {}
    for filename in ('.env.local', '.env'):
        path = os.path.join(BASE_DIR, filename)
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#') and '=' in line:
                            k, v = line.split('=', 1)
                            env.setdefault(k.strip(), v.strip().strip("'\""))
            except OSError:
                pass
    url = env.get('NEXT_PUBLIC_SUPABASE_URL') or env.get('SUPABASE_URL')
    key = (env.get('SUPABASE_KEY') or env.get('SUPABASE_SERVICE_ROLE_KEY')
           or env.get('SUPABASE_PUBLISHABLE_KEY')
           or env.get('SUPABASE_ANON_KEY'))
    if not url or not key:
        sys.exit('ERROR: faltan SUPABASE_URL/SUPABASE_KEY en .env')
    return url.rstrip('/'), key


def api(url_base, key, path, method='GET', body=None, want_status=False):
    req = urllib.request.Request(url_base + path, method=method)
    req.add_header('apikey', key)
    req.add_header('Authorization', 'Bearer ' + key)
    if body is not None:
        req.add_header('Content-Type', 'application/json')
        req.data = json.dumps(body).encode()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = resp.read().decode()
            return (resp.status, payload) if want_status else (payload or '[]')
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:300]
        return (e.code, detail) if want_status else ('HTTP-ERR', detail)
    except Exception as e:
        return ('ERR', str(e))


def parse_storage_paths(value):
    """Extrae (bucket, path) de columnas que pueden ser str, JSON-str o lista."""
    out = []
    if not value:
        return out
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (list, dict)):
                value = parsed
            else:
                value = [value]
        except (json.JSONDecodeError, TypeError):
            value = [value]
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, str):
        value = [value]
    for u in value:
        if not isinstance(u, str):
            continue
        u = u.split('?')[0]
        for marker in ('/storage/v1/object/public/', '/storage/v1/object/sign/',
                       '/storage/v1/object/'):
            if marker in u:
                rest = u.split(marker, 1)[1]
                bucket, _, path = rest.partition('/')
                if bucket in BUCKET_WHITELIST and path:
                    out.append((bucket, path))
                break
    return out


def fetch_all(url_base, key, table, query, order_col):
    """Pagina (limit 1000, desc) hasta agotar."""
    rows, offset = [], 0
    while True:
        path = f'/rest/v1/{table}?{query}&order={order_col}.desc&limit=1000&offset={offset}'
        st, body = api(url_base, key, path, want_status=True)
        if st != 200:
            sys.exit(f'ERROR consultando {table}: HTTP {st} {body[:200]}')
        chunk = json.loads(body)
        rows.extend(chunk)
        if len(chunk) < 1000:
            return rows
        offset += 1000


def delete_rows(url_base, key, table, ids, confirm):
    """DELETE por id in.(...) en chunks de 100."""
    deleted = 0
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        idlist = ','.join(str(x) for x in chunk)
        if not confirm:
            deleted += len(chunk)
            continue
        st, body = api(url_base, key,
                       f'/rest/v1/{table}?id=in.({idlist})',
                       method='DELETE', want_status=True)
        if st not in (200, 204):
            print(f'  WARNING DELETE {table} chunk {i}: HTTP {st} {body[:150]}')
        else:
            deleted += len(chunk)
    return deleted


def delete_storage(url_base, key, refs, confirm):
    """DELETE de objetos. 404/no_found es idempotente: el objetivo ya está logrado."""
    ok, missing, fail = 0, 0, 0
    for bucket, path in refs:
        if not confirm:
            ok += 1
            continue
        quoted = urllib.parse.quote(path)
        st, body = api(url_base, key, f'/storage/v1/object/{bucket}/{quoted}',
                       method='DELETE', want_status=True)
        if st in (200, 204):
            ok += 1
        elif st in (404, 400) and ('not_found' in body or 'NoSuchKey' in body):
            missing += 1
            if missing <= 10:
                print(f'  INFO storage {bucket}/{path}: ya no existía (HTTP {st})')
        else:
            fail += 1
            if fail <= 10:
                print(f'  WARNING storage {bucket}/{path}: HTTP {st} {body[:120]}')
        time.sleep(0.05)
    return ok, fail, missing


def collect_live_refs(url_base, key):
    """Ids vivos de articles + paths exactos del storage referenciados."""
    st, body = api(url_base, key, '/rest/v1/articles?select=id,' +
                   ','.join(MEDIA_FIELDS) + '&limit=1000', want_status=True)
    if st != 200:
        sys.exit(f'ERROR leyendo articles vivos: HTTP {st}')
    live_ids, livepaths = set(), set()
    for r in json.loads(body):
        live_ids.add(str(r['id']))
        for f in MEDIA_FIELDS:
            for bucket, path in parse_storage_paths(r.get(f)):
                livepaths.add((bucket, path))
    return live_ids, livepaths


def list_bucket_files(url_base, key, bucket):
    files, offset = [], 0
    while True:
        st, body = api(url_base, key, f'/storage/v1/object/list/{bucket}', 'POST',
                       {"prefix": "", "limit": 1000, "offset": offset,
                        "sortBy": {"column": "name", "order": "asc"}}, want_status=True)
        if st != 200:
            print(f'  WARNING list {bucket}: HTTP {st} {body[:120]}')
            return files
        chunk = json.loads(body)
        files.extend(chunk)
        if len(chunk) < 1000:
            return files
        offset += 1000


def sweep_orphans(url_base, key, days, confirm):
    """Borra del bucket archivos viejos (>=days) sin referencia viva."""
    import re
    live_ids, livepaths = collect_live_refs(url_base, key)
    now = datetime.now(timezone.utc)
    deleted, kept = 0, 0
    for bucket in sorted(BUCKET_WHITELIST):
        for f in list_bucket_files(url_base, key, bucket):
            name = f.get('name') or ''
            if not f.get('id') or name == '.emptyFolderPlaceholder':
                continue  # carpetas/marcadores
            if (bucket, name) in livepaths:
                kept += 1
                continue
            m = re.search(r'(?:article|img_opt)[_-](\d+)', name)
            if m and m.group(1) in live_ids:
                kept += 1
                continue
            d = f.get('created_at') or f.get('updated_at')
            try:
                age = (now - datetime.fromisoformat(d.replace('Z', '+00:00'))).days
            except (TypeError, ValueError):
                age = 10 ** 6
            if age < days:
                kept += 1  # ventana del pipeline en curso
                continue
            if not confirm:
                deleted += 1  # dry-run: solo conteo, no se borra nada
                continue
            quoted = urllib.parse.quote(name)
            st, _ = api(url_base, key, f'/storage/v1/object/{bucket}/{quoted}',
                        method='DELETE', want_status=True)
            if st in (200, 204):
                deleted += 1
            time.sleep(0.05)
    return deleted, kept


def main():
    ap = argparse.ArgumentParser(description='Purga completa de noticias viejas')
    ap.add_argument('--days', type=int, default=2, help='Antigüedad mínima (default 2)')
    ap.add_argument('--dry-run', action='store_true', help='Solo mostrar qué se borraría')
    ap.add_argument('--confirm', action='store_true', help='Ejecutar el borrado real')
    ap.add_argument('--no-storage', action='store_true', help='No borrar archivos del bucket')
    ap.add_argument('--sweep-orphans', action='store_true',
                    help='Borrar además archivos viejos del bucket sin referencia viva')
    args = ap.parse_args()
    confirm = args.confirm and not args.dry_run
    if not args.dry_run and not args.confirm:
        sys.exit('Usá --dry-run o --confirm explícito.')

    url_base, key = load_env_credentials()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    cutoff_q = urllib.parse.quote(cutoff)
    print(f'[purge] cutoff={cutoff} days={args.days} mode={"CONFIRM" if confirm else "DRY-RUN"}')

    # 1) articles viejos
    old_articles = fetch_all(url_base, key, 'articles',
                             f'created_at=lt.{cutoff_q}&select=id,' + ','.join(MEDIA_FIELDS),
                             'created_at')
    article_ids = [r['id'] for r in old_articles]
    print(f'[purge] articles >{args.days}d: {len(article_ids)} filas')

    # refs de storage de esos articles
    refs = set()
    for r in old_articles:
        for f in MEDIA_FIELDS:
            refs.update(parse_storage_paths(r.get(f)))
    refs = sorted(refs)
    if not args.no_storage:
        per_bucket = {}
        for b, _ in refs:
            per_bucket[b] = per_bucket.get(b, 0) + 1
        print(f'[purge] storage refs propios: {len(refs)} ({per_bucket})')

    # 2) news viejos o huérfanos
    old_news = fetch_all(url_base, key, 'news',
                         f'or=(created_at.lt.{cutoff_q},scraped_at.lt.{cutoff_q})&select=id,article_id',
                         'created_at')
    news_ids = [r['id'] for r in old_news]
    article_id_set = {str(a) for a in article_ids}
    extra_news = fetch_all(url_base, key, 'news', 'select=id,article_id', 'created_at')
    news_ids += [r['id'] for r in extra_news
                 if str(r.get('article_id') or '') in article_id_set]
    news_ids = sorted(set(map(str, news_ids)))
    print(f'[purge] news tabla: {len(news_ids)} filas a borrar (viejas/vínculo)')

    # 3) tabla slides (si tiene filas Y columna id utilizable)
    slide_ids = []
    st, body = api(url_base, key, '/rest/v1/slides?select=*&limit=1', want_status=True)
    if st == 200:
        sample = json.loads(body)
        if sample:
            cols = sample[0].keys()
            if 'id' not in cols:
                print(f'[purge] slides tabla: sin columna id utilizable (cols={list(cols)}) — se omite')
            else:
                date_col = next((c for c in ('created_at', 'createdAt') if c in cols), None)
                link_col = next((c for c in ('article_id', 'articleId') if c in cols), None)
                if date_col:
                    rows = fetch_all(url_base, key, 'slides', f'{date_col}=lt.{cutoff_q}&select=id', date_col)
                    slide_ids += [r['id'] for r in rows]
                if link_col and article_id_set:
                    rows = fetch_all(url_base, key, 'slides', 'select=id,' + link_col, 'id')
                    slide_ids += [r['id'] for r in rows if str(r.get(link_col) or '') in article_id_set]
    slide_ids = sorted(set(map(str, slide_ids)))
    print(f'[purge] slides tabla: {len(slide_ids)} filas a borrar')

    # ejecutar
    summary = {'cutoff': cutoff, 'dry_run': not confirm,
               'articles': 0, 'news': 0, 'slides': 0,
               'storage_deleted': 0, 'storage_failed': 0, 'storage_missing': 0,
               'orphans_deleted': 0, 'orphans_kept': 0}
    if refs and not args.no_storage:
        ok, fail, missing = delete_storage(url_base, key, refs, confirm)
        summary['storage_deleted'], summary['storage_failed'] = ok, fail
        summary['storage_missing'] = missing
        print(f'[purge] storage: {ok} borrados, {fail} fallos, {missing} ya inexistentes')
    if args.sweep_orphans and not args.no_storage:
        od, ok_ = sweep_orphans(url_base, key, args.days, confirm)
        summary['orphans_deleted'], summary['orphans_kept'] = od, ok_
        print(f'[purge] barrido huérfanos: {od} borrados, {ok_} preservados')
    summary['articles'] = delete_rows(url_base, key, 'articles', article_ids, confirm)
    summary['news'] = delete_rows(url_base, key, 'news', news_ids, confirm)
    if slide_ids:
        summary['slides'] = delete_rows(url_base, key, 'slides', slide_ids, confirm)

    print('[purge] resumen:', json.dumps(summary, ensure_ascii=False))
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(os.path.join(LOG_DIR, 'saladillo_purge.log'), 'a', encoding='utf-8') as f:
        f.write(f'{datetime.now(timezone.utc).isoformat()} {json.dumps(summary)}\n')
    if summary['storage_failed']:
        sys.exit(2)


if __name__ == '__main__':
    main()
