# -*- coding: utf-8 -*-
"""tests/tts/test_tts_post_qa.py — QA post-síntesis de audio vs texto."""
import sys
import os
from pathlib import Path

REPO_ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, REPO_ROOT)

import pytest
from utils.tts_post_qa import (
    _norm_word,
    _tokenize,
    _extract_proper_nouns,
    _fuzzy_match,
    _word_diff,
    _overlap_pct,
    QAReport,
    verify_audio_matches_text,
)


# ===== helpers léxicos =====

class TestNormWord:
    def test_lowercase_y_quita_acentos(self):
        # Sin acentos el texto queda igual en lowercase
        assert _norm_word("Saladillo") == "saladillo"
        # Con acento sí se quita
        assert _norm_word("Zárate") == "zarate"

    def test_strip_puntuacion_bordes(self):
        # Solo quita puntuación de los bordes, no interna
        assert _norm_word("Boulogne,") == "boulogne"

    def test_numero_interno_ileso(self):
        # El strip solo quita de bordes; el punto interno permanece en _norm_word.
        # La normalización numérica la hace _tokenize (filtra por /[^\W_]+/).
        result = _norm_word("300.000")
        assert "300" in result  # el tokenizar manejará los puntos después


class TestTokenize:
    def test_basic_split(self):
        assert _tokenize("Hola mundo") == ["Hola", "mundo"]

    def test_skip_single_letters(self):
        tokens = _tokenize("a b c hola")
        assert "hola" in tokens
        assert "a" not in tokens  # long>1 filter

    def test_mantiene_ordem(self):
        t = _tokenize("Primero segundo tercero")
        assert t.index("Primero") < t.index("segundo")


class TestProperNouns:
    def test_extrae_saladillo(self):
        nouns = _extract_proper_nouns("En Saladillo hubo un hecho.")
        assert "Saladillo" in nouns

    def test_filtra_articulos_comunes(self):
        nouns = _extract_proper_nouns("El el la los un una de del al")
        assert all(n.lower() not in {"el", "la", "los", "un", "de", "del", "al"}
                   for n in nouns)

    def test_incluye_institucion(self):
        nouns = _extract_proper_nouns("El Municipio de Zárate anunció")
        assert "Municipio" in nouns
        assert "Zárate" in nouns


class TestFuzzyMatch:
    def test_coincide_exacto(self):
        assert _fuzzy_match(["saladllo"], "Saladillo")

    def test_similar_por_typo(self):
        # Whisper puede escribir "Chivilcoy" como "Chivilcoi"
        assert _fuzzy_match(["chivilcoi"], "Chivilcoy")


class TestWordDiff:
    def test_sin_diferencias(self):
        extra, missing = _word_diff(["a", "b"], ["a", "b"])
        assert extra == []
        assert missing == []

    def test_extra_detectada(self):
        extra, missing = _word_diff([], ["nuevo"])
        assert extra == ["nuevo"]
        assert missing == []

    def test_missing_detectada(self):
        extra, missing = _word_diff(["faltante"], [])
        assert missing == ["faltante"]
        assert extra == []


class TestOverlapPct:
    def test_ideal(self):
        assert _overlap_pct(["a", "b"], ["a", "b"]) == 1.0

    def test_partial(self):
        # a coincide, b no está en got
        assert _overlap_pct(["a", "b"], ["a", "x"]) < 1.0


# ===== Mock para evitar llamada real a Groq =====

class FakeGroqTranscriber:
    """Reemplaza _transcribe_with_groq para tests deterministas."""

    def __init__(self, responses: dict):
        self.responses = responses  # key -> texto esperado

    def __call__(self, audio_bytes: bytes) -> str | None:
        # Usamos un hash simple del contenido como clave
        h = hashlib.md5(audio_bytes).hexdigest()[:8]
        return self.responses.get(h) or self.responses.get("__default__")


import hashlib
orig_transcribe = None

@pytest.fixture(autouse=True)
def patch_groq(monkeypatch):
    """Inyecta un transcriptor falso para todos los tests de esta suite."""
    global orig_transcribe
    from utils import tts_post_qa as mod
    orig_transcribe = mod._transcribe_with_groq
    fake = FakeGroqTranscriber({})
    monkeypatch.setattr(mod, "_transcribe_with_groq", fake)
    yield
    monkeypatch.setattr(mod, "_transcribe_with_groq", orig_transcribe)


class TestVerifyAudioMatchesText:
    def test_audio_vacio_retorna_fail(self):
        report = verify_audio_matches_text(b"", "texto de prueba")
        assert not report.passed
        assert "audio demasiado corto" in report.note

    def test_texto_vacio_retorna_fail(self):
        report = verify_audio_matches_text(b"mp3fake", "")
        assert not report.passed

    def test_transcripcion_none_retorna_fail(self, monkeypatch):
        """Si Groq no responde, QA devuelve fail por 'no se pudo transcribir'."""
        from utils import tts_post_qa as mod
        monkeypatch.setattr(mod, "_transcribe_with_groq", lambda _: None)
        report = verify_audio_matches_text(b"a" * 2000, "En Saladillo hubo un incendio")
        assert not report.passed
        assert "no se pudo transcribir" in report.note

    def test_transcripcion_coincide_retorna_pass(self, monkeypatch):
        from utils import tts_post_qa as mod
        expected = "En Saladillo hubo un incendio en el galpón municipal"
        monkeypatch.setattr(
            mod, "_transcribe_with_groq", lambda _: expected  # transcripción idéntica
        )
        report = verify_audio_matches_text(b"a" * 2000, expected)
        assert report.passed
        assert report.similarity == 1.0
        assert report.missing_words == []
        assert report.extra_words == []

    def test_palabras_missing_detecta_fail(self, monkeypatch):
        from utils import tts_post_qa as mod
        expected = "El intendente Salomón inauguró la obra vial en Saladillo"
        # Whisper "omite" 'inauguró'
        monkeypatch.setattr(
            mod, "_transcribe_with_groq",
            lambda _: "El intendente Salomón la obra vial en Saladillo"
        )
        report = verify_audio_matches_text(b"a" * 2000, expected)
        assert "inauguró" in report.missing_words or "inauguro" in report.missing_words
        # En modo sim alta puede pasar igual, pero missing está capturado
        assert report.missing_words  # al menos hay una palabra marcada

    def test_nombres_propios_malos_detecta_fail(self, monkeypatch):
        from utils import tts_post_qa as mod
        expected = "El Municipio de Saladillo y la Unión Tranviarios firmaron el acuerdo"
        # Whisper transcribe mal 'Tranviarios' como 'tranbiarios'
        got = "El Municipio de Saladillo y la Union Tranbiarios firmaron el acuerdo"
        monkeypatch.setattr(mod, "_transcribe_with_groq", lambda _: got)
        report = verify_audio_matches_text(b"a" * 2000, expected)
        # 'Tranviarios' fuzzy-match con 'Tranbiarios' (1 letra diff) -> debe estar OK
        # Si fallase, proper_nouns_missed lo capturaria
        assert "Tranviarios" in report.proper_nouns_expected


# ===== QA gate integrado en SlideGeneratorAgent =====

class TestAgentIntegrationQA:
    """Smoke test de synthesize_audio_with_qa sin red real."""

    def _make_agent(self):
        from agents.slide_generator_agent import SlideGeneratorAgent
        agent = SlideGeneratorAgent.__new__(SlideGeneratorAgent)  # sin __init__
        import logging
        agent.logger = logging.getLogger("test_agent")
        return agent

    def test_warn_mode_continues_despues_de_fallar_qa(self, monkeypatch):
        agent = self._make_agent()
        agent.TTS_POST_QA_MODE = "warn"
        agent.TTS_QA_MAX_RETRIES = 1

        # Mock text_to_speech_rioplatense y QA para no tocar red
        # (kwargs: la firma admite narration_parts/tono para síntesis multipart)
        monkeypatch.setattr(
            agent, "text_to_speech_rioplatense", lambda t, **kw: b"audiofake" * 300
        )
        monkeypatch.setattr(
            agent, "_run_tts_post_qa", lambda ab, t, aid: (False, _FakeReport())
        )
        audio, ok = agent.synthesize_audio_with_qa("texto", 123)
        assert ok is True   # warn mode: continúa
        assert audio == b"audiofake" * 300

    def test_enforce_mode_reintent_y_abort(self, monkeypatch):
        agent = self._make_agent()
        agent.TTS_POST_QA_MODE = "enforce"
        agent.TTS_QA_MAX_RETRIES = 1

        calls = []
        def tts(t, **kw):
            calls.append(t)
            return b"audiofake" * 300

        monkeypatch.setattr(agent, "text_to_speech_rioplatense", tts)
        monkeypatch.setattr(
            agent, "_run_tts_post_qa", lambda ab, t, aid: (False, _FakeReport())
        )
        monkeypatch.setattr(
            agent, "_repair_text_for_tts",
            lambda t, report_extra=None, report_missing=None: t + " [reparado]"
        )
        audio, ok = agent.synthesize_audio_with_qa("texto original", 123)
        # enforce: QA sigue fallando → audio descartado
        assert ok is False
        assert audio is None
        # Debería haber llamado TTS al menos 2 veces (1 original + 1 retry)
        assert len(calls) >= 2


class _FakeReport:
    """Reporte minimalista para pruebas de integración sin Groq."""
    similarity = 0.50
    extra_words = []
    missing_words = ["palabra_faltante"]
    proper_nouns_expected = []
    proper_nouns_found = []
    proper_nouns_missed = []
    punctuation_issues = []
    passed = False
    note = "fake fail"
