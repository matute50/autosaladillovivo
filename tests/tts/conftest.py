"""Aislamiento del estado compartido para toda la suite tests/tts.

Cada test recibe su propio archivo de cuota (GEMINI_QUOTA_STATE_FILE -> tmp_path),
así:
  - la suite nunca escribe data/gemini_quota_state.json (estado real de las keys),
  - los tests dejan de depender del orden ni del estado dejado por corridas previas.
"""
import pytest


@pytest.fixture(autouse=True)
def cuota_de_tests_aislada(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "GEMINI_QUOTA_STATE_FILE", str(tmp_path / "gemini_quota_state_test.json"))
