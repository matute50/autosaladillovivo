#!/usr/bin/env python3
"""
backfill_language_gate.py — Diagnóstico del gate de idioma (Item 2, 2026-12-08)
sobre noticias YA publicadas.

Por qué existe: el gate duro actúa sobre el pipeline en vuelo. Este script
releva qué filas publicadas en las últimas N horas disparan el detector de
idioma NO español, y clasifica el caso para decidir la acción:

  - 'block_new'    : nota en idioma no español que entró como nueva. Con el
                     gate activo esto no debería volver a ocurrir; si aparece,
                     revisar el gate o el proveedor.
  - 'block_updated': UPDATE sobre una base en idioma no español → el pipeline
                     NO debe reparar el audio (título/texto nuevo sobre audio
                     viejo desacoplado). Queda bloqueado por diseño.
  - 'block_stale'  : nota en idioma no español de más de --stale-hours (o sin
                     audio_url) → NO auto-reparable; revisión editorial manual.
  - 'ok'           : español, nada que hacer.

Qué NO hace: es REPORT-ONLY. No escribe en Supabase, no repara, no toca nada.
Los bloqueos de publicación los aplica el pipeline (qa_agent + orquestador).

Uso:
  .venv/bin/python scripts/backfill_language_gate.py                 # últimas 72h
  .venv/bin/python scripts/backfill_language_gate.py --hours 24
  .venv/bin/python scripts/backfill_language_gate.py --ids 1376 1375
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agents.qa_agent import _is_non_spanish  # noqa: E402
from agents.storage_agent import StorageAgent  # noqa: E402

FIELDS = "id,title,text,created_at,updatedAt,audio_url,url_slide"


def _parse_dt(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _is_update(row):
    """`is_updated` es flag de pipeline en memoria, NO columna de Supabase
    (42703). Proxy: updatedAt claramente posterior a created_at."""
    if row.get('is_updated'):  # si algún día se persiste, manda
        return True
    created = _parse_dt(row.get('created_at'))
    updated = _parse_dt(row.get('updatedAt'))
    return bool(created and updated and (updated - created).total_seconds() > 60)


def plan_row(row, now=None, stale_hours=48):
    """Clasifica una fila publicada según el gate de idioma (sin escribir nada).

    Devuelve {'action': 'ok'|'block_new'|'block_updated'|'block_stale', 'reason': str}.
    """
    title = row.get('title') or ''
    text = row.get('text') or ''
    bad_title = _is_non_spanish(title, kind='title')
    bad_body = _is_non_spanish(text, kind='body')
    if not bad_title and not bad_body:
        return {'action': 'ok', 'reason': 'español'}

    partes = [p for p, bad in (('title', bad_title), ('text', bad_body)) if bad]
    base = f"idioma no español en {', '.join(partes)}"

    if _is_update(row):
        return {'action': 'block_updated',
                'reason': f"{base} — UPDATE sobre base existente (updatedAt posterior "
                          f"a created_at): no se repara (audio/slide/gancho desacoplados), "
                          f"decisión editorial"}

    created = _parse_dt(row.get('created_at'))
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    if created is None or (now_dt - created) > timedelta(hours=stale_hours):
        return {'action': 'block_stale',
                'reason': f"{base} — nota de más de {stale_hours}h (o sin created_at): "
                          f"no auto-reparable, revisión editorial manual"}

    return {'action': 'block_new',
            'reason': f"{base} — con el gate activo no debería publicarse; revisar "
                      f"proveedor/gate"}


def fetch_rows(storage, hours=72, ids=None):
    params = {"select": FIELDS, "order": "created_at.desc", "limit": "200"}
    if ids:
        params["id"] = "in.(" + ",".join(str(i) for i in ids) + ")"
    else:
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        params["created_at"] = f"gte.{since}"
    resp = requests.get(
        storage.base_rest_url,
        params=params,
        headers=storage.get_headers(False),
        timeout=25,
    )
    resp.raise_for_status()
    return resp.json() or []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hours', type=int, default=72,
                        help='ventana de created_at a relevar (default 72)')
    parser.add_argument('--ids', type=int, nargs='*', help='ids específicos (omite la ventana)')
    parser.add_argument('--stale-hours', type=int, default=48,
                        help='umbral de antigüedad para block_stale (default 48)')
    args = parser.parse_args()

    storage = StorageAgent()
    rows = fetch_rows(storage, hours=args.hours, ids=args.ids)
    print(f"[backfill-language] Relevadas {len(rows)} filas "
          f"({'ids' if args.ids else f'últimas {args.hours}h'})\n")

    report = {'generated_at': datetime.now(timezone.utc).isoformat(),
              'rows': len(rows), 'plans': []}
    counts = {'ok': 0, 'block_new': 0, 'block_updated': 0, 'block_stale': 0}
    for row in rows:
        plan = plan_row(row, stale_hours=args.stale_hours)
        counts[plan['action']] += 1
        report['plans'].append({'id': row.get('id'),
                                'title': (row.get('title') or '')[:80],
                                'is_updated': bool(row.get('is_updated')),
                                'created_at': row.get('created_at'),
                                **plan})
        mark = '✅' if plan['action'] == 'ok' else '🚫'
        print(f"  {mark} #{row.get('id')} [{plan['action']}] {(row.get('title') or '')[:60]}"
              f"  updated={_is_update(row)}")
        if plan['action'] != 'ok':
            print(f"      → {plan['reason']}")

    print(f"\n[backfill-language] Resumen: ok={counts['ok']} "
          f"block_new={counts['block_new']} block_updated={counts['block_updated']} "
          f"block_stale={counts['block_stale']}")
    out = os.path.join('data', 'language_gate_backfill.json')
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"[backfill-language] Reporte escrito en {out}")


if __name__ == '__main__':
    main()
