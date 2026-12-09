# -*- coding: utf-8 -*-
"""Agente de necrológicas: parsea partes CESPAZ de InfoSaladillo (WP-JSON cat 10).

Spec: docs/superpowers/specs/2026-12-09-necrologicas-velador-design.md
Hermano de agents/farmacia_turno_agent.py (misma API WP-JSON, otra categoría).

Este módulo hoy expone solo el parsing puro; fetch/upsert se agregan en Task 3.
"""
import html as html_lib
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# Cargamos farmacia_turno_agent POR RUTA (stdlib puro) para no disparar
# agents/__init__.py, que trae dependencias pesadas y falla fuera de pytest.
import importlib.util as _ilu

_farm_ruta = Path(__file__).resolve().parent / "farmacia_turno_agent.py"
_spec = _ilu.spec_from_file_location("saladillo_farmacia_turno", _farm_ruta)
assert _spec is not None and _spec.loader is not None
_farm_mod = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_farm_mod)
load_env_credentials = _farm_mod.load_env_credentials

WP_POSTS_URL = "https://infosaladillo.com.ar/wp-json/wp/v2/posts"
WP_HEADERS = {"User-Agent": "Mozilla/5.0"}
RECURSO = "necrologicas"
# Ruling plan Task3: ventana de scrapeo 7 días (no 48 h) — el front filtra 2 días de
# fecha_fallecimiento; con 48 h una nota publicada >2 días antes pero con sepelio vigente
# nunca entraría (spec §9 pide Méndez/Azpeitia/Aguirre). Retención de filas: 7 días.
VENTANA_SCRAPEO_HORAS = 168
RETENCION_DIAS = 7

RE_EDAD = re.compile(
    r"falleci[oó]\s+(?:a\s+la\s+edad\s+de|a\s+los|de)\s+(\d{1,3})\s*años?",
    re.IGNORECASE,
)
RE_SEPELIO = re.compile(
    r"sepelio[^0-9]{0,25}?(\d{1,2})/(\d{1,2})/(\d{4})",
    re.IGNORECASE,
)
RE_TITULO = re.compile(r"ecrol[oó]gica\s+(.+)$", re.IGNORECASE)


def strip_html(html_text: str) -> str:
    """HTML -> texto plano con whitespace colapsado."""
    text = re.sub(r"<[^>]+>", " ", html_text or "")
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _normalizar_nombre(nombre: str) -> str:
    """Conserva el nombre tal cual lo publica el parte; de/y sueltos en minúscula."""
    nombre = re.sub(r"\s+", " ", nombre).strip().rstrip(".,:;")
    nombre = re.sub(r"\bDE\b", "de", nombre)
    nombre = re.sub(r"\bY\b", "y", nombre)
    return nombre


def parse_necrologica(texto_plano: str, titulo: str, fecha_publicacion_local: str):
    """Extrae nombre/edad/fechas de un parte CESPAZ. None si no hay persona identificable.

    fecha_fallecimiento: fecha de sepelio si el parte la declara; si no, fecha de
    publicación (proxy conservador — spec §3, regla de honestidad).
    """
    edad = None
    nombre = None

    m = RE_EDAD.search(texto_plano or "")
    if m:
        edad = int(m.group(1))
        resto = texto_plano[m.end():]
        candidato = re.split(r"[.:]", resto, maxsplit=1)[0]
        nombre = _normalizar_nombre(candidato) or None

    if not nombre:
        mt = RE_TITULO.search(titulo or "")
        if mt:
            nombre = mt.group(1).strip() or None

    if not nombre:
        return None

    fecha_sepelio = None
    ms = RE_SEPELIO.search(texto_plano or "")
    if ms:
        dia, mes, anio = ms.groups()
        fecha_sepelio = f"{anio}-{int(mes):02d}-{int(dia):02d}"

    return {
        "nombre": nombre,
        "edad": edad,
        "fecha_sepelio": fecha_sepelio,
        "fecha_fallecimiento": fecha_sepelio or (fecha_publicacion_local or "")[:10],
    }


def ventana_after_utc(now_utc: datetime, horas: int = 48) -> str:
    """Parámetro `after` del WP-JSON: now_utc - horas, ISO sin offset (date_gmt)."""
    return (now_utc - timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%S")


def _iso_tz(valor: str) -> str:
    """Fecha WP (sin offset) -> TIMESTAMPTZ explícito. date_gmt se trata como UTC."""
    if not valor:
        return valor
    if re.search(r"(Z|[+-]\d{2}:?\d{2})$", valor):
        return valor
    return valor + "Z"


def build_row(post: dict):
    """Post WP-JSON -> payload de la tabla necrologicas. None si no hay persona."""
    parsed = parse_necrologica(
        strip_html(post.get("content", {}).get("rendered", "")),
        html_lib.unescape(post.get("title", {}).get("rendered", "")),
        post.get("date", ""),
    )
    if parsed is None:
        return None
    return {
        "wp_id": post["id"],
        "slug": post["slug"],
        "title": html_lib.unescape(post.get("title", {}).get("rendered", "")),
        "nombre": parsed["nombre"],
        "edad": parsed["edad"],
        "fecha_sepelio": parsed["fecha_sepelio"],
        "fecha_fallecimiento": parsed["fecha_fallecimiento"],
        "url": post["link"],
        "publicado_at": _iso_tz(post.get("date_gmt") or post.get("date", "")),
    }


class NecrologicasAgent:
    """Ciclo: fetch WP-JSON (cat 10, ventana 7 días) -> upsert Supabase -> purga >7 días."""

    def fetch(self, after_iso: str):
        resp = requests.get(
            WP_POSTS_URL,
            params={
                "categories": 10,
                "per_page": 10,
                "orderby": "date",
                "order": "desc",
                "after": after_iso,
            },
            headers=WP_HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def _supabase_headers(self, extra=None):
        supabase_url, supabase_key = load_env_credentials()
        if not supabase_key:
            raise RuntimeError("no hay clave de Supabase en .env (nunca se imprime)")
        headers = {
            "apikey": supabase_key,
            "Authorization": f"Bearer {supabase_key}",
            "Content-Type": "application/json",
        }
        headers.update(extra or {})
        return supabase_url, headers

    def upsert(self, rows) -> int:
        if not rows:
            return 0
        supabase_url, headers = self._supabase_headers(
            {"Prefer": "resolution=merge-duplicates,return=minimal"}
        )
        resp = requests.post(
            f"{supabase_url}/rest/v1/{RECURSO}",
            params={"on_conflict": "wp_id"},
            headers=headers,
            json=rows,
            timeout=15,
        )
        resp.raise_for_status()
        return len(rows)

    def purgar_viejas(self, dias: int = RETENCION_DIAS) -> int:
        corte = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")
        supabase_url, headers = self._supabase_headers({"Prefer": "return=headers-only"})
        resp = requests.delete(
            f"{supabase_url}/rest/v1/{RECURSO}",
            params={"publicado_at": f"lt.{corte}"},
            headers=headers,
            timeout=15,
        )
        resp.raise_for_status()
        try:
            return int(resp.headers.get("Content-Range", "0/-1").split("/")[0].split("-")[-1])
        except (IndexError, ValueError):
            return 0

    def run(self, dry_run: bool = False) -> int:
        """0 = OK, 1 = fallo de red/parse. Nunca lanza: el runner lo trata como paso no-fatal."""
        try:
            after_iso = ventana_after_utc(datetime.now(timezone.utc), horas=VENTANA_SCRAPEO_HORAS)
            posts = self.fetch(after_iso)
            rows = [r for r in (build_row(p) for p in posts) if r is not None]
            omitidos = len(posts) - len(rows)
            print(f"[necrologicas] posts={len(posts)} filas={len(rows)} omitidas={omitidos}")
            for r in rows:
                print(f"  - {r['nombre']} ({r['edad']} años) {r['fecha_fallecimiento']}")
            if dry_run:
                print("[necrologicas] dry-run: sin upsert ni purga")
                return 0
            escritos = self.upsert(rows)
            purgadas = self.purgar_viejas()
            print(f"[necrologicas] upsert={escritos} purga={purgadas}")
            return 0
        except Exception as exc:  # noqa: BLE001 — paso no-fatal por diseño
            print(f"[necrologicas] ERROR: {type(exc).__name__}: {exc}")
            return 1


if __name__ == "__main__":
    agent = NecrologicasAgent()
    sys.exit(agent.run(dry_run="--dry-run" in sys.argv))
