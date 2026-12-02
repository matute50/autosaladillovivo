"""Aislamiento del estado de cuota del rotador Gemini TTS.

Por qué existe: la cuota diaria se persiste en data/gemini_quota_state.json indexada
por N° de slot. Los tests usan los slots 1..3 con keys fake, así que cada corrida de
suite escribía ese archivo y borraba el estado real de las keys de producción
(producción creía que GEMINI_API_KEY_01..03 estaban agotadas). Los tests además
dependían del orden: fallaban si el archivo venía sucio de la corrida anterior.

Contrato: la ruta del estado se define con GEMINI_QUOTA_STATE_FILE y los tests
apuntan siempre a un archivo temporal propio.
"""
import json
import os

from utils.gemini_tts_rotator import GeminiTTSRotator

# Ruta que el rotador usa cuando nadie le dice otra cosa (la de producción).
PROD_QUOTA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "gemini_quota_state.json")


class StubCast:
    """VoiceCast stub: no lee data/voice_cast.json."""

    def resolve(self, slot, role):
        return "voice_fake", "stub"

    def voice_for(self, slot, role):
        return "voice_fake"

    def drop(self, slot, role, only_voice_id=None):
        return True

    def fallback_voice(self, role):
        return "Kore"

    def status(self):
        return {"file": "stub", "counts": {}}


def _agotar_cuota(rot, exhausted_until=9999999999.0):
    for key in rot.keys:
        rot.usage[key] = {"requests": 10, "day": "2026-12-01",
                          "exhausted_until": exhausted_until}
    rot._save_quota_state()


def test_la_ruta_de_cuota_se_define_por_env(tmp_path, monkeypatch):
    quota = tmp_path / "gemini_quota_state.json"
    monkeypatch.setenv("GEMINI_QUOTA_STATE_FILE", str(quota))

    rot = GeminiTTSRotator(env_keys=["AIzaTEST01"], cast=StubCast())
    assert rot._quota_file == str(quota)

    _agotar_cuota(rot)
    assert quota.exists(), "el estado debería haberse escrito en la ruta del env"
    data = json.loads(quota.read_text(encoding="utf-8"))
    assert data["slots"]["1"]["requests"] == 10


def test_ningun_test_toca_el_archivo_de_produccion(tmp_path, monkeypatch):
    antes = open(PROD_QUOTA, encoding="utf-8").read() if os.path.exists(PROD_QUOTA) else None

    monkeypatch.setenv("GEMINI_QUOTA_STATE_FILE", str(tmp_path / "quota.json"))
    rot = GeminiTTSRotator(env_keys=["AIzaTEST01", "AIzaTEST02", "AIzaTEST03"], cast=StubCast())
    _agotar_cuota(rot)

    ahora = open(PROD_QUOTA, encoding="utf-8").read() if os.path.exists(PROD_QUOTA) else None
    assert ahora == antes, "la suite mutó data/gemini_quota_state.json (estado de producción)"


def test_rotadores_con_archivos_distintos_no_se_contaminan(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_QUOTA_STATE_FILE", str(tmp_path / "a.json"))
    first = GeminiTTSRotator(env_keys=["AIzaTEST01", "AIzaTEST02", "AIzaTEST03"], cast=StubCast())
    _agotar_cuota(first)

    monkeypatch.setenv("GEMINI_QUOTA_STATE_FILE", str(tmp_path / "b.json"))
    second = GeminiTTSRotator(env_keys=["AIzaTEST01", "AIzaTEST02", "AIzaTEST03"], cast=StubCast())

    for key in second.keys:
        assert second.usage.get(key, {}).get("requests", 0) == 0
        assert second.usage.get(key, {}).get("exhausted_until", 0) == 0


def test_sin_archivo_previo_la_cuota_arranca_limpia(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_QUOTA_STATE_FILE", str(tmp_path / "no_existe.json"))
    rot = GeminiTTSRotator(env_keys=["AIzaTEST01"], cast=StubCast())
    assert rot.usage.get("AIzaTEST01", {}).get("requests", 0) == 0
