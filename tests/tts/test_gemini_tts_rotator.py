"""Tests del rotador Gemini TTS (migración a la familia 3.8).

Contrato cubierto:
  1. El modelo se arma desde config/env (default 3.8), no hardcodeado en la URL.
  2. Un payload WAV con header RIFF (gemini-3.8-*) pasa intacto: manda su sample rate.
  3. Un payload PCM crudo (formato de gemini-2.5-*-preview-tts) sigue envolviéndose.
"""
import base64
import io
import os
import subprocess
import sys
import wave

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from utils.gemini_tts_rotator import GeminiTTSRotator  # noqa: E402

API_KEY = "AIzaFA...0000"  # placeholder: el rotador exige prefijo AIza, esto NUNCA es una credencial
PROMPT = "probando el rotador"


def make_wav(seconds=0.2, sample_rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x01" * int(seconds * sample_rate))
    return buf.getvalue()


class FakeResponse:
    def __init__(self, payload, mime):
        self.status_code = 200
        self._payload = payload
        self._mime = mime

    def json(self):
        return {
            "candidates": [{
                "content": {"parts": [{
                    "inlineData": {
                        "mimeType": self._mime,
                        "data": base64.b64encode(self._payload).decode("ascii"),
                    }
                }]},
                "finishReason": "STOP",
            }]
        }

    def raise_for_status(self):
        return None


class FakeAPI:
    """Registra las llamadas a requests.post y devuelve un audio falso."""

    def __init__(self, payload: bytes, mime: str):
        self.payload = payload
        self.mime = mime
        self.calls = []

    def install(self, monkeypatch):
        import requests

        def fake_post(url, json=None, timeout=None, **kwargs):
            self.calls.append({"url": url, "json": json})
            return FakeResponse(self.payload, self.mime)

        monkeypatch.setattr(requests, "post", fake_post)


@pytest.fixture
def wav_api(monkeypatch):
    """API falsa que responde un WAV completo (formato de gemini-3.8-*)."""
    api = FakeAPI(make_wav(), "audio/wav")
    api.install(monkeypatch)
    return api


@pytest.fixture
def wav_api16(monkeypatch):
    """API falsa con WAV a 16 kHz: el rotador debe respetar su header."""
    api = FakeAPI(make_wav(seconds=0.2, sample_rate=16000), "audio/wav")
    api.install(monkeypatch)
    return api


def _mp3_duration(audio_bytes: bytes) -> float:
    """Segundos reales decodificando con ffmpeg (ffprobe no reporta pipe)."""
    dec = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ar", "24000",
         "-f", "s16le", "pipe:1"],
        input=audio_bytes, capture_output=True, timeout=60,
    )
    if not dec.stdout:
        raise RuntimeError("ffmpeg no decodificó: " + dec.stderr.decode()[:200])
    return len(dec.stdout) / (2 * 24000)


def make_rotator(monkeypatch, model=None):
    if model is not None:
        monkeypatch.setenv("GEMINI_TTS_MODEL", model)
    return GeminiTTSRotator(env_keys=[API_KEY])


def test_modelo_sale_de_config_no_hardcodeado(wav_api, monkeypatch):
    rotator = make_rotator(monkeypatch, model="gemini-3.8-flash-lite-tts")
    rotator.synthesize(PROMPT)

    assert len(wav_api.calls) == 1
    assert "models/gemini-3.8-flash-lite-tts:generateContent" in wav_api.calls[0]["url"]


def test_payload_pcm_crudo_sigue_envolviendose(monkeypatch):
    """Regresión: el formato viejo (PCM crudo L16 a 24 kHz) no se rompe."""
    api = FakeAPI(b"\x00\x01" * int(0.2 * 24000), "audio/L16;codec=pcm")
    api.install(monkeypatch)
    monkeypatch.setenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")

    rotator = GeminiTTSRotator(env_keys=[API_KEY])
    audio = rotator.synthesize(PROMPT)

    assert audio is not None
    assert _mp3_duration(audio) == pytest.approx(0.264, abs=0.05)


def test_default_del_rotador_es_familia_3_8():
    from utils.gemini_tts_rotator import GEMINI_TTS_MODEL_DEFAULT
    assert GEMINI_TTS_MODEL_DEFAULT == "gemini-3.8-flash-tts"


def test_payload_wav_se_respeta_su_sample_rate_no_se_asume_24k(wav_api16, monkeypatch):
    """Un payload WAV se entrega tal cual: su header manda, no se re-envuelve a 24 kHz.

    Señal medible: re-envolver 0.2 s de 16 kHz como si fueran 24 kHz estira el
    audio a ~0.33 s. Con passthrough queda en ~0.26 s (0.2 s + padding MP3).
    """
    monkeypatch.setattr("utils.gemini_tts_rotator.GEMINI_TTS_MODEL_DEFAULT",
                        "gemini-3.8-flash-tts")
    rotator = GeminiTTSRotator(env_keys=[API_KEY])
    audio = rotator.synthesize(PROMPT)

    assert audio is not None
    assert _mp3_duration(audio) == pytest.approx(0.264, abs=0.05)


def test_default_sin_env_llega_a_la_url_y_devuelve_mp3(wav_api16, monkeypatch):
    """Camino real del cron: SIN GEMINI_TTS_MODEL, la URL usa el default 3.8 y el
    audio sale como MP3 reproducible (no WAV crudo, no recortado)."""
    monkeypatch.delenv("GEMINI_TTS_MODEL", raising=False)
    rotator = GeminiTTSRotator(env_keys=[API_KEY])
    audio = rotator.synthesize(PROMPT)

    assert audio is not None
    assert "models/gemini-3.8-flash-tts:generateContent" in wav_api16.calls[0]["url"]
    # el contrato con Supabase/audio/mpeg sigue siendo MP3
    assert audio[:3] in (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf4")
    assert _mp3_duration(audio) == pytest.approx(0.264, abs=0.05)
