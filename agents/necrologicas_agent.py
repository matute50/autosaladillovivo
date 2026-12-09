# -*- coding: utf-8 -*-
"""Agente de necrológicas: parsea partes CESPAZ de InfoSaladillo (WP-JSON cat 10).

Spec: docs/superpowers/specs/2026-12-09-necrologicas-velador-design.md
Hermano de agents/farmacia_turno_agent.py (misma API WP-JSON, otra categoría).

Este módulo hoy expone solo el parsing puro; fetch/upsert se agregan en Task 3.
"""
import html as html_lib
import re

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
