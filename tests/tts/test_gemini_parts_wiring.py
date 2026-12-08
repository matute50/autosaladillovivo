"""Tests RED→GREEN del wiring multipart por tramo (estilo del redactor → wire Gemini).

Plan: docs/superpowers/plans/2026-12-08-multipart-per-tramo-wiring-plan.md
"""
import agents.audio_generator_agent as aga
import agents.slide_generator_agent as sga
import utils.ssml_builder as sb
from utils.tts_normalizer import resolve_article_parts

from constants.voice_directing import STYLE_BOLETIN

TAG_PREFIX = "[relaxed"  # el wire Gemini arranca con el tag tonal de SOUL.md

PARTS_REWRITER = [
    {"text": "El Concejo aprobó por unanimidad la nueva norma",
     "speech_metadata": {"style": "formal news broadcast, authoritative"}},
    {"text": "Los vecinos de Barrio Popular reclamaban desde hace meses"},
    {"text": "El municipio ahora deberá reglamentar la ordenanza",
     "speech_metadata": {"style": "calm civic guidance"}},
]


# ─── 1. helper de wire por tramo ────────────────────────────────────────────

def test_build_gemini_parts_estiliza_y_cierra_cada_tramo():
    wire = sb.build_gemini_parts(PARTS_REWRITER)
    assert len(wire) == 3
    styles = [p["speech_metadata"]["style"] for p in wire]
    assert styles[0] == "formal news broadcast, authoritative"
    assert styles[1] == STYLE_BOLETIN          # tramo sin estilo → preset boletín
    assert styles[2] == "calm civic guidance"
    for p in wire:
        assert p["text"].startswith(TAG_PREFIX)
        assert p["text"].rstrip().endswith((".", "!", "?", "…"))


def test_build_gemini_parts_ignora_tramos_vacios():
    wire = sb.build_gemini_parts([{"text": "   "}, {"text": "Una idea cerrada."}])
    assert len(wire) == 1


# ─── 2. resolve_article_parts (read-back de persistencia) ───────────────────

def test_resolve_parts_prefiere_narracion_parts():
    art = {"narracion_parts": [{"text": "Un tramo cerrado.", "speech_metadata": {"style": "x"}}]}
    parts = resolve_article_parts(art)
    assert parts and parts[0]["speech_metadata"]["style"] == "x"


def test_resolve_parts_lee_body_voice_tuning_json_string():
    art = {"body_voice_tuning": '[{"text": "Otro tramo persistido.", "style": "measured pacing"}]'}
    parts = resolve_article_parts(art)
    assert parts and parts[0]["speech_metadata"]["style"] == "measured pacing"
    assert parts[0]["text"].endswith(".")


def test_resolve_parts_sin_datos_devuelve_none():
    assert resolve_article_parts({"text": "solo texto"}) is None


# ─── 3. audio_generator_agent: multipart en el motor principal ──────────────

def _install_fake_rotator(monkeypatch, captured):
    rot = aga.gemini_rotator

    def fake_synthesize(prompt, style=None, **kw):
        captured["mono"] = {"prompt": prompt, "style": style}
        return b"\x00" * 2000

    def fake_synthesize_parts(parts, **kw):
        captured["parts"] = parts
        captured["kw"] = kw
        return b"\x00" * 2000

    monkeypatch.setattr(rot, "synthesize", fake_synthesize)
    monkeypatch.setattr(rot, "synthesize_parts", fake_synthesize_parts)
    return rot


def test_audio_multiparte_cuando_hay_tramos(monkeypatch):
    captured = {}
    _install_fake_rotator(monkeypatch, captured)
    agent = aga.AudioGeneratorAgent()
    audio = agent.text_to_speech(
        "Texto unido de respaldo",
        narration_parts=[
            {"text": "Gancho inicial con impacto", "speech_metadata": {"style": "punchy news open"}},
            {"text": "Cierre cívico pausado", "speech_metadata": {"style": "calm civic guidance"}},
        ],
        tono="NEUTRAL",
    )
    assert audio
    assert "parts" in captured and "mono" not in captured
    assert len(captured["parts"]) == 2
    assert captured["parts"][0]["speech_metadata"]["style"] == "punchy news open"
    assert captured["parts"][1]["speech_metadata"]["style"] == "calm civic guidance"
    for p in captured["parts"]:
        assert p["text"].startswith(TAG_PREFIX)
        assert p["text"].rstrip().endswith((".", "!", "?", "…"))


def test_audio_mono_sin_tramos_queda_intacto(monkeypatch):
    captured = {}
    _install_fake_rotator(monkeypatch, captured)
    agent = aga.AudioGeneratorAgent()
    audio = agent.text_to_speech("Solo texto plano, sin tramos.")
    assert audio
    assert "mono" in captured and "parts" not in captured


# ─── 4. slide_generator_agent: misma política en su síntesis propia ─────────

def test_slide_multiparte_cuando_hay_tramos(monkeypatch):
    captured = {}
    rot = _install_fake_rotator(monkeypatch, captured)
    # slide importa el singleton dentro del método: parchear el objeto compartido
    import utils.gemini_tts_rotator as gr
    monkeypatch.setattr(gr.gemini_rotator, "synthesize", captured.get("fake") or rot.synthesize)
    monkeypatch.setattr(gr.gemini_rotator, "synthesize_parts", rot.synthesize_parts)
    agent = sga.SlideGeneratorAgent()
    audio = agent.text_to_speech_rioplatense(
        "Texto unido de respaldo",
        narration_parts=[
            {"text": "Arranque de alerta informativa", "speech_metadata": {"style": "urgent breaking news open"}},
            {"text": "Servicio a la comunidad", "speech_metadata": {"style": "warm civic service tone"}},
        ],
        tono="ALEGRE",
    )
    assert audio
    assert "parts" in captured and len(captured["parts"]) == 2
    assert captured["kw"].get("tono") == "ALEGRE"
