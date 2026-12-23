# -*- coding: utf-8 -*-
"""Tests de la vista HTML del panel de estado (Task 2).

La vista solo formatea el dict de collect_all: escapa todo valor, marca los bloques sin
fuente y monta el refresco cada 30 s contra /api/state.
"""
from utils.panel_view import render


def estado_base() -> dict:
    return {
        "generated_at": "2026-12-22T22:31:41-03:00",
        "global": {
            "status": "OK",
            "vigia": "ONLINE",
            "servicios": {"openset-llm(9B)": "active", "freellmapi": "active"},
            "blackouts": ["2026-12-16T07:05:00 UP"],
            "sin_datos": [],
        },
        "pipeline": {
            "start": "2026-12-22T22:01:04.693147",
            "duration_s": 36.79,
            "scraped": 0,
            "drafts": 1,
            "slides": 0,
            "audios": 0,
            "published": 0,
            "minutes_since": 30.0,
            "ok": True,
        },
        "cron": {
            "jobs": 15,
            "runs": {"saladillo-news-pipeline": {"ok": 4, "failed": 0}},
            "last_error": None,
            "ok": True,
        },
        "quota": {
            "updated": "2026-12-22T20:32:39",
            "limit": 10,
            "slots": [
                {"slot": 2, "requests": 4, "remaining": 6, "agotada": False,
                 "exhausted_until": 0.0, "day": "2026-12-22"},
                {"slot": 12, "requests": 10, "remaining": 0, "agotada": True,
                 "exhausted_until": 1798013191.44, "day": "2026-12-22"},
            ],
            "ok": True,
        },
        "reports": [
            {"name": "parte-2026-12-22.md", "kind": "parte", "ext": ".md",
             "mtime_iso": "2026-12-22T21:40:00"},
        ],
        "cola": {"pending": 3, "generated": "2026-12-22T21:40:00", "ok": True},
    }


def test_render_es_una_pagina_completa_con_secciones():
    html = render(estado_base())
    assert html.startswith("<!DOCTYPE html>")
    for seccion in ("global", "pipeline", "cron", "quota", "reports", "cola"):
        assert f'id="{seccion}"' in html
    assert "Cabina de mando" in html


def test_render_refleja_estado_global_y_semaphoros():
    html = render(estado_base())
    assert "OK" in html and "ONLINE" in html
    estado_precaucion = estado_base()
    estado_precaucion["global"]["status"] = "PRECAUCIÓN"
    assert "PRECAUCIÓN" in render(estado_precaucion)


def test_render_muestra_sin_datos(tmp_path):
    estado = estado_base()
    estado["global"]["status"] = "PRECAUCIÓN"
    estado["global"]["sin_datos"] = ["pipeline", "cron", "quota", "cola"]
    estado["pipeline"] = {"ok": False}
    estado["cron"] = {"jobs": 0, "runs": {}, "last_error": None, "ok": False}
    estado["quota"] = {"updated": None, "limit": 10, "slots": [], "ok": False}
    estado["cola"] = {"pending": 0, "generated": None, "ok": False}
    html = render(estado)
    assert html.count("sin datos") >= 4


def test_render_escapa_html():
    estado = estado_base()
    estado["reports"] = [
        {"name": "<script>alert(1)</script>.md", "kind": "parte", "ext": ".md",
         "mtime_iso": "2026-12-22T21:40:00"}
    ]
    html = render(estado)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_render_no_filtra_claves_ni_tokens():
    html = render(estado_base())
    for prohibido in ("GEMINI_API_KEY", "API_KEY", "token", "sk-"):
        assert prohibido not in html


def test_render_muestra_numeros_clave():
    html = render(estado_base())
    assert "4/10" in html          # requests vs límite diario, clave 2
    assert "agotada" in html       # clave 12 con cooldown activo
    assert "hace 30 min" in html   # ciclo del pipeline
    assert "15" in html            # jobs configurados
    assert "3" in html             # items en cola


def test_render_refresca_solo_y_enlaza_reportes():
    html = render(estado_base())
    assert "30000" in html and "/api/state" in html
    assert 'href="/reports/parte-2026-12-22.md"' in html
