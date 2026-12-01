# -*- coding: utf-8 -*-
"""
Tests TDD (RED→GREEN) del reporte de ciclo y su código semántico de salida.

Oracle: un ciclo que no publica NADA debe reportarse como "sin noticias nuevas"
(exit 2), nunca como éxito. Bug detectado 2026-12-01 08:01: el ciclo vacío del
cron reportó "CICLO OK: noticias publicadas" porque `execute_full_pipeline()`
sale por `return True` en las ramas vacías (orchestrator_agent.py:183 y :247)
ANTES de escribir `data/cycle_summary.json`, y complete_automation.py lee el
resumen del ciclo anterior (stale) para decidir el exit code.
"""
import json
from datetime import datetime, timedelta

import pytest

from agents.orchestrator_agent import (
    build_cycle_report,
    semantic_exit_code,
    write_cycle_report,
)

# Claves que consume complete_automation.py para el código de salida.
REQUIRED_KEYS = {
    "execution_id",
    "start_time",
    "end_time",
    "duration_seconds",
    "scraped_count",
    "drafts_saved_to_db",
    "ai_modified_count",
    "audios_generated_count",
    "slides_generated_count",
    "db_updated_with_ai_audio_slide",
    "published_count",
    "success_rate",
    "timestamp",
}


def test_report_has_all_keys_the_entry_point_needs():
    report = build_cycle_report(datetime.now(), scraped_count=2)
    assert REQUIRED_KEYS <= set(report)


def test_empty_cycle_report_keeps_scrape_and_zero_publish():
    start = datetime.now() - timedelta(seconds=54)
    report = build_cycle_report(start, scraped_count=2)
    assert report["scraped_count"] == 2
    assert report["published_count"] == 0
    assert report["drafts_saved_to_db"] == 0
    assert report["duration_seconds"] > 0


def test_exit_code_empty_cycle_is_2_not_0():
    report = build_cycle_report(datetime.now(), scraped_count=2)
    assert semantic_exit_code(report, success=True) == 2


def test_exit_code_zero_scraped_is_2():
    report = build_cycle_report(datetime.now())
    assert semantic_exit_code(report, success=True) == 2


def test_exit_code_published_cycle_is_0():
    report = build_cycle_report(
        datetime.now(),
        scraped_count=8,
        drafts_saved=6,
        ai_modified=6,
        audios_generated=6,
        slides_generated=6,
        db_updated=6,
        published_count=6,
    )
    assert semantic_exit_code(report, success=True) == 0


def test_exit_code_failure_is_1_regardless_of_counts():
    assert semantic_exit_code(build_cycle_report(datetime.now()), success=False) == 1


def test_missing_report_is_never_read_as_success():
    # Resumen ausente (crash antes de escribir) no debe pasar por éxito.
    assert semantic_exit_code({}, success=True) == 2


def test_write_cycle_report_overwrites_the_previous_cycle(tmp_path):
    write_cycle_report(
        build_cycle_report(datetime.now(), scraped_count=8, drafts_saved=6,
                           ai_modified=6, published_count=6),
        data_dir=str(tmp_path),
    )
    write_cycle_report(build_cycle_report(datetime.now(), scraped_count=2), data_dir=str(tmp_path))
    data = json.loads((tmp_path / "cycle_summary.json").read_text(encoding="utf-8"))
    assert data["scraped_count"] == 2
    assert data["published_count"] == 0


def test_success_rate_is_100_when_nothing_was_rewritten():
    report = build_cycle_report(datetime.now(), scraped_count=2, ai_modified=0, published_count=0)
    assert report["success_rate"] == 100.0
