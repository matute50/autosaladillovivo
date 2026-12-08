import pytest
from utils.voice_cast import VoiceCast
from utils.gemini_tts_rotator import GeminiTTSRotator

def test_voice_cast_resolution(tmp_path):
    # Testea que un voice_id personalizado se devuelva en resolve()
    cast_file = tmp_path / "voice_cast.json"
    cast = VoiceCast(path=str(cast_file))
    
    # Registra una voz personalizada para el slot 1, rol conductor
    cast.record(1, "conductor", "custom_voice_id_123", "gemini-3.8-flash-tts")
    
    voice_id, origen = cast.resolve(1, "conductor")
    assert voice_id == "custom_voice_id_123"
    assert origen == "cast"

def test_conversational_body_formatting():
    # Testea que la estructura multipart acepte marcadores conversacionales/backchannels
    rotator = GeminiTTSRotator()
    parts = [
        {"text": "Estamos en vivo |mm-hmm| desde Saladillo.", "speech_metadata": {"style": "conversational"}}
    ]
    body = rotator._interactions_body("gemini-3.8-flash-tts", parts, "kore")
    
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["generation_config"]["speech_config"][0]["voice"] == "kore"
    assert "Estamos en vivo |mm-hmm| desde Saladillo." in body["input"][0]["content"][0]["text"]
