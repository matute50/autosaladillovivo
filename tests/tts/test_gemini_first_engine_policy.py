"""Política del motor de voz: gemini-3.8-flash-tts SIEMPRE primero, sin excepción.

Regla que protegen estas pruebas (pedido explícito del usuario, 2026-12-01):
  - El motor principal de las voces de Saladillo Vivo es gemini-3.8-flash-tts.
  - El gate de QA del normalizador NUNCA puede cambiar el motor: repara la carga
    útil (style ausente/inválido, acotaciones actorales) y llama a la API igual.
  - Rime Coda jamás recibe identificadores de Edge ("es-AR-TomasNeural" → 400).
  - Un fallback solo entra tras un intento real de Gemini y se rotula "respaldo".
  - Los slides intentan Gemini antes que Voxtral local.
Usa los fakes de test_gemini_tts_rotator (cero API real).
"""
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_gemini_tts_rotator import _make_rotator, _wav_bytes  # noqa: E402
from utils import tts_normalizer  # noqa: E402
from utils.gemini_tts_rotator import GeminiTTSRotator  # noqa: E402

TRAMO = ("El municipio comunicó que el corte de agua afecta a diez barrios del norte "
         "y que los tanques quedan disponibles desde mañana mismo.")
NO_STYLE = [{"text": TRAMO, "speech_metadata": {}}]


@pytest.fixture(autouse=True)
def entorno_sin_config(monkeypatch):
    """Default de producción: ninguna variable GEMINI_TTS_* fijada."""
    for var in ("GEMINI_TTS_STRICT", "GEMINI_TTS_GATE", "GEMINI_TTS_MODEL",
                "GEMINI_TTS_LITE_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GEMINI_TTS_DAILY_LIMIT", "10")


# --------------------------------------------------------------- repair_parts
def test_repair_rellena_style_ausente_con_preset_valido():
    limpias, avisos = tts_normalizer.repair_parts(NO_STYLE, section="Último momento")
    assert limpias, "repair no puede devolver vacío si hay texto sintetizable"
    style = limpias[0]["speech_metadata"]["style"]
    assert style and style in tts_normalizer.STYLE_PRESETS.values()
    assert not tts_normalizer.audit_style(style), "el preset fijado debe ser válido"
    assert any("style ausente" in a for a in avisos), "el arreglo debe quedar reportado"


def test_repair_sustituye_style_de_identidad_por_preset():
    partes = [{"text": TRAMO, "speech_metadata": {"style": "voz masculina bonaerense de 42 años"}}]
    limpias, avisos = tts_normalizer.repair_parts(partes, section="Notas comunitarias")
    assert limpias
    style = limpias[0]["speech_metadata"]["style"]
    assert style != "voz masculina bonaerense de 42 años"
    assert not tts_normalizer.audit_style(style)
    assert any("identidad" in a for a in avisos)


def test_repair_borra_acotaciones_actorales_residuales():
    partes = [{"text": "El funcionario (con voz quebrada) habló con los vecinos hoy.",
               "speech_metadata": {"style": "formal news broadcast, authoritative, clear diction"}}]
    limpias, avisos = tts_normalizer.repair_parts(partes)
    assert limpias
    texto = limpias[0]["text"]
    assert "(" not in texto and "voz quebrada" not in texto
    assert not tts_normalizer.audit_text(texto), f"texto reparado sigue sucio: {texto}"


def test_repair_solo_rechaza_si_no_hay_nada_que_leer():
    limpias, avisos = tts_normalizer.repair_parts([{"text": "   ", "speech_metadata": {}}])
    assert limpias == []
    assert avisos


# ------------------------------------------------- gate del rotador: repair
def test_default_del_gate_no_silencia_a_gemini(monkeypatch):
    """Con style ausente se llama a la API de todos modos (antes devolvía None)."""
    rot, fakes = _make_rotator({1: [("audio", _wav_bytes())]})
    audio = rot.synthesize_parts(NO_STYLE, section="Último momento")
    assert audio, "Gemini no puede ser saltado por un style ausente"
    assert len(fakes[0].interactions.bodies) == 1


def test_default_del_synthetize_sin_style_llama_la_api():
    rot, fakes = _make_rotator({1: [("audio", _wav_bytes())]})
    audio = rot.synthesize(TRAMO)
    assert audio
    body = fakes[0].interactions.bodies[0]
    styles = [c["annotations"][0]["style"] for c in body["input"][0]["content"]]
    assert styles and all(not tts_normalizer.audit_style(s) for s in styles)


def test_el_style_reparado_nunca_reenvia_la_descripcion_de_identidad():
    partes = [{"text": TRAMO, "speech_metadata": {"style": "voz masculina bonaerense de 42 años"}}]
    rot, fakes = _make_rotator({1: [("audio", _wav_bytes())]})
    assert rot.synthesize_parts(partes)
    spoken = [c["annotations"][0]["style"] for c in fakes[0].interactions.bodies[0]["input"][0]["content"]]
    assert "bonaerense" not in " ".join(spoken)


def test_modo_enforce_conserva_el_rechazo_estricto(monkeypatch):
    """GEMINI_TTS_GATE=enforce (o STRICT=1 explícito) = behavior viejo, sin gastar cuota."""
    monkeypatch.setenv("GEMINI_TTS_GATE", "enforce")
    monkeypatch.setenv("GEMINI_TTS_STRICT", "1")
    rot, fakes = _make_rotator({1: [], 2: [], 3: []})
    assert rot.synthesize_parts(NO_STYLE) is None
    assert all(len(f.interactions.bodies) == 0 for f in fakes)


def test_cuota_agotada_si_deja_usar_respaldo_pero_gemini_fue_intentado():
    rot, fakes = _make_rotator({1: [], 2: [], 3: []})
    capacity = 3 * GeminiTTSRotator.daily_limit()
    for _ in range(capacity):
        assert rot.synthesize(TRAMO)
    assert rot.synthesize(TRAMO) is None
    assert sum(len(f.interactions.bodies) for f in fakes) == capacity


# -------------------------------------- orden de motores en AudioGeneratorAgent
def _agente(monkeypatch, gemini_ok=True):
    from agents import audio_generator_agent as ag
    llamadas = {"gemini": [], "rime": []}

    class FakeRotador:
        def synthesize(self, prompt, **kwargs):
            llamadas["gemini"].append(kwargs)
            return _wav_bytes(seconds=1.2) if gemini_ok else None

        def synthesize_parts(self, parts, **kwargs):
            llamadas["gemini"].append(kwargs)
            return _wav_bytes(seconds=1.2) if gemini_ok else None

    monkeypatch.setattr(ag, "gemini_rotator", FakeRotador())
    monkeypatch.setattr(ag, "HAS_EDGE_TTS", False)
    monkeypatch.setattr(ag, "HAS_GTTS", False)
    monkeypatch.setattr(ag, "HAS_REQUESTS", False)
    agent = ag.AudioGeneratorAgent(supabase_url="http://localhost", supabase_key="k",
                                   storage_path="/tmp/saladillo_tests_audios")
    monkeypatch.setattr(agent, "_ensure_storage_bucket", lambda: None)
    return ag, agent, llamadas


def test_gemini_es_el_motor_elegido_y_nadie_mas_se_llama(monkeypatch):
    ag, agent, llamadas = _agente(monkeypatch, gemini_ok=True)

    def _boom(*a, **k):
        raise AssertionError("ningún respaldo puede invocarse si Gemini responde")

    monkeypatch.setattr(agent, "text_to_speech_rime", _boom)
    audio = agent.text_to_speech(TRAMO, voice="es-AR-TomasNeural")
    assert audio and len(audio) > 1000
    assert agent._last_engine == "gemini"
    assert llamadas["gemini"], "Gemini debe haber sido llamado"


def test_rime_nunca_recibe_identificadores_de_edge(monkeypatch):
    """Rime Coda solo acepta cielo/abril/solsticio; un id de Edge da 400."""
    ag, agent, llamadas = _agente(monkeypatch, gemini_ok=False)
    agent.rime_api_key = "k-rime-test"
    captured = {}

    class FakeResp:
        status_code = 200
        content = _wav_bytes(seconds=1.0)
        text = ""

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["payload"] = json or {}
        return FakeResp()

    monkeypatch.setattr(ag, "HAS_REQUESTS", True)
    monkeypatch.setattr(ag, "requests", type("R", (), {"post": staticmethod(fake_post)}))
    monkeypatch.setattr(agent, "_wav_to_mp3", lambda wav, bitrate="128k": wav)
    audio = agent.text_to_speech(TRAMO, voice="es-AR-TomasNeural")
    assert audio and agent._last_engine == "rime", f"esperado engine=rime, got={agent._last_engine}"
    assert captured.get("url") == "https://coda.api.rime.ai/"
    assert captured["payload"]["speaker"] in ("cielo", "abril", "solsticio"), \
        f"Rime recibió una voz inválida: {captured['payload'].get('speaker')}"
    assert llamadas["gemini"], "Gemini siempre se intenta primero, incluso si después cae a Rime"


def test_fallback_se_rotula_respaldo_y_gemini_queda_intentado(monkeypatch, caplog):
    import logging
    ag, agent, llamadas = _agente(monkeypatch, gemini_ok=False)
    agent.rime_api_key = None  # sin Rime -> cae directo al siguiente respaldo

    class FakeCommunicate:
        def __init__(self, text, voice, **kwargs):
            self.voice = voice

        async def stream(self):
            yield {"type": "audio", "data": _wav_bytes(seconds=1.0)}

    monkeypatch.setattr(ag, "HAS_EDGE_TTS", True)
    monkeypatch.setattr(ag, "edge_tts", type("E", (), {"Communicate": FakeCommunicate}))
    with caplog.at_level(logging.INFO):
        audio = agent.text_to_speech(TRAMO, voice="es-AR-TomasNeural")
    assert audio and agent._last_engine == "edge"
    assert llamadas["gemini"], "Gemini debe intentarse antes que cualquier respaldo"
    mensajes = " ".join(r.getMessage() for r in caplog.records)
    assert "principal" not in mensajes.split("Edge")[0][-200:] or "Gemini" in mensajes
    assert "respaldo" in mensajes.lower(), "el fallback debe rotularse como respaldo, no 'principal'"


# ------------------------------------------------------------- camino de slides
def test_slides_intentan_gemini_antes_que_voxtral(monkeypatch):
    from agents import slide_generator_agent as sg
    orden = []

    class FakeRotador:
        def synthesize(self, prompt, **kwargs):
            orden.append("gemini")
            return _wav_bytes(seconds=1.0)

    monkeypatch.setattr("utils.gemini_tts_rotator.gemini_rotator", FakeRotador())

    def voxtral_prohibido(*a, **k):
        raise AssertionError("Voxtral solo es último recurso; Gemini respondió")

    monkeypatch.setattr("saladillo_tts_preprocessor.generate_audio", voxtral_prohibido)

    slide = sg.SlideGeneratorAgent(supabase_url="http://localhost", supabase_key="k",
                                   storage_path="/tmp/saladillo_tests_slides")
    monkeypatch.setattr(slide, "_ensure_storage_bucket", lambda: None, raising=False)
    audio = slide.text_to_speech_rioplatense(TRAMO)
    assert audio and len(audio) > 1000
    assert orden == ["gemini"]


# --------------------------- el texto que lee Gemini no debe ser SSML de Edge
PROHIBIDAS_EN_TEXTO_NARRADO = ("speak", "prosody", "emphasis", "break time", "voice name")


def _sin_marcas_de_markup(texto: str) -> str:
    assert texto and texto.strip(), "no puede llegar texto vacío al motor"
    assert "<" not in texto and ">" not in texto, f"markup en el texto narrado: {texto[:160]}"
    for marca in PROHIBIDAS_EN_TEXTO_NARRADO:
        assert marca not in texto.lower(), f"'{marca}' viajaría leído en voz alta: {texto[:160]}"
    return texto


def test_gemini_del_agente_no_recibe_ssml_de_edge(monkeypatch):
    """build_ssml() es para Edge/Neural2; Gemini 3.8 recibe solo texto narrado."""
    from agents import audio_generator_agent as ag
    prompts = []

    class FakeRotador:
        def synthesize(self, prompt, **kwargs):
            prompts.append(prompt)
            return _wav_bytes(seconds=1.2)

    monkeypatch.setattr(ag, "gemini_rotator", FakeRotador())
    monkeypatch.setattr(ag, "HAS_EDGE_TTS", False)
    monkeypatch.setattr(ag, "HAS_GTTS", False)
    agent = ag.AudioGeneratorAgent(supabase_url="http://localhost", supabase_key="k",
                                   storage_path="/tmp/saladillo_tests_audios")
    monkeypatch.setattr(agent, "_ensure_storage_bucket", lambda: None)
    assert agent.text_to_speech(TRAMO, voice="es-AR-TomasNeural")
    assert len(prompts) == 1
    _sin_marcas_de_markup(prompts[0])
    assert "municipio" in prompts[0]


def test_gemini_de_slides_no_recibe_ssml_de_edge(monkeypatch):
    from agents import slide_generator_agent as sg

    prompts = []

    class FakeRotador:
        def synthesize(self, prompt, **kwargs):
            prompts.append(prompt)
            return _wav_bytes(seconds=1.0)

    monkeypatch.setattr("utils.gemini_tts_rotator.gemini_rotator", FakeRotador())
    slide = sg.SlideGeneratorAgent(supabase_url="http://localhost", supabase_key="k",
                                   storage_path="/tmp/saladillo_tests_slides")
    monkeypatch.setattr(slide, "_ensure_storage_bucket", lambda: None, raising=False)
    assert slide.text_to_speech_rioplatense(TRAMO)
    assert len(prompts) == 1
    _sin_marcas_de_markup(prompts[0])


def test_build_gemini_prompt_conserva_la_fonetica_sin_marcas():
    from utils.ssml_builder import build_gemini_prompt, build_ssml
    texto = "Los vecinos del barrio están esperando que la obra llegue a su calle."
    prompt = build_gemini_prompt(texto)
    _sin_marcas_de_markup(prompt)
    # la reescritura SOUL.md sigue aplicándose (s en coda -> h, ll/y -> sh)
    assert "vecinohs" in prompt or "vecinos" in prompt
    assert "eh" in prompt or "htá" in prompt or "esth" in prompt, \
        f"la fonética rioplatense se perdió: {prompt}"
    # y si alguien le pasa SSML por error, lo limpia
    _sin_marcas_de_markup(build_gemini_prompt(build_ssml(texto)))


def test_slides_usan_voxtral_si_gemini_no_da_audio(monkeypatch):
    from agents import slide_generator_agent as sg
    import wave as _wave

    class FakeRotador:
        def synthesize(self, prompt, **kwargs):
            return None

    monkeypatch.setattr("utils.gemini_tts_rotator.gemini_rotator", FakeRotador())

    def voxtral(texto, salida):
        with _wave.open(salida, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x00\x01" * 24000)

    monkeypatch.setattr("saladillo_tts_preprocessor.generate_audio", voxtral)
    slide = sg.SlideGeneratorAgent(supabase_url="http://localhost", supabase_key="k",
                                   storage_path="/tmp/saladillo_tests_slides")
    monkeypatch.setattr(slide, "_ensure_storage_bucket", lambda: None, raising=False)
    audio = slide.text_to_speech_rioplatense(TRAMO)
    assert audio and len(audio) > 1000
