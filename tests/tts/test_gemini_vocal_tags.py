import pytest
from constants.voice_directing import ALLOWED_VOCAL_TAGS
from utils.tts_normalizer import normalize_vocal_tags

def test_vocal_tags_whitelist():
    # Verifica que los nuevos tags oficiales estén permitidos
    new_tags = ["sighs", "whispers", "laughter", "giggle", "snicker", "cough", 
                "groan", "argh", "heavy breath", "pant", "exhales"]
    for tag in new_tags:
        assert tag in ALLOWED_VOCAL_TAGS

def test_vocal_tags_translation():
    # Verifica que el normalizador traduzca tags en español a los oficiales
    text = "Hola <suspiro> esto es una <risa>."
    normalized = normalize_vocal_tags(text)
    assert "<sighs>" in normalized
    assert "<chuckles>" in normalized or "<laughter>" in normalized
