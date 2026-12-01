"""Pruebas de utils/gemini_tts_rotator.py (Gemini 3.8 TTS + casting persistente).

Cubren el contrato que depende AudioGeneratorAgent:
  - modelo desde GEMINI_TTS_MODEL (y lite configurable), api_version v1beta
  - request único con N tramos y su speech_metadata.style, mismo voice_id
  - gate de normalización ANTES de llamar a la API (cero siglas/rutas crudas)
  - nunca reenvía descripciones de identidad (causa del voice drift)
  - audio -> MP3 (WAV 3.8 passthrough, PCM 2.5 envuelto a 24 kHz mono)
  - rotación de keys con cuota diaria y descarte por cupo/voz inválida
Ninguna prueba golpea la API real.
"""
import base64
import io
import os
import sys
import wave

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from utils.gemini_tts_rotator import GeminiTTSRotator, is_wav_payload  # noqa: E402


@pytest.fixture(autouse=True)
def determinista(monkeypatch):
    """Entorno fijo: sin keys reales, gate off salvo que el test lo pida."""
    monkeypatch.setenv("GEMINI_TTS_STRICT", "0")
    monkeypatch.setenv("GEMINI_TTS_DAILY_LIMIT", "10")
    monkeypatch.delenv("GEMINI_TTS_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_TTS_LITE_MODEL", raising=False)


# ---------------------------------------------------------------- fixtures
def _wav_bytes(seconds=0.4, rate=24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x01" * int(seconds * rate))
    return buf.getvalue()


class FakeInteraction:
    def __init__(self, blocks):
        self._blocks = blocks  # list[dict] al estilo model_dump

    def model_dump(self):
        return {
            "id": "int_test",
            "status": "completed",
            "steps": [{"type": "model_output", "content": self._blocks}],
        }


class FakeAPIError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class FakeInteractions:
    def __init__(self, plan):
        # plan: lista de ("audio", bytes) | ("error", (code, mensaje))
        self.plan = list(plan)
        self.bodies = []

    def create(self, **body):
        self.bodies.append(body)
        kind, payload = self.plan.pop(0) if self.plan else ("audio", _wav_bytes())
        if kind == "error":
            raise FakeAPIError(payload[0], payload[1])
        return FakeInteraction([{
            "type": "audio",
            "data": base64.b64encode(payload).decode("ascii"),
            "mime_type": "audio/wav",
        }])


class FakeClient:
    def __init__(self, plan):
        self.interactions = FakeInteractions(plan)


class DictCast:
    """VoiceCast stub: casting por slot sin leer data/voice_cast.json."""

    def __init__(self, mapping=None):
        self.mapping = dict(mapping or {})
        self.dropped = []

    def resolve(self, slot, role):
        return self.mapping.get((slot, role)) or "voice_fake", "stub"

    def voice_for(self, slot, role):
        return self.mapping.get((slot, role))

    def drop(self, slot, role, only_voice_id=None):
        self.dropped.append((slot, role, only_voice_id))
        self.mapping.pop((slot, role), None)
        return True

    def fallback_voice(self, role):
        return "Kore"

    def status(self):
        return {"file": "stub", "counts": {}}


def _make_rotator(plans, slots=(1, 2, 3), cast=None):
    """Rotador con clients fake y casting stub (sin tocar disco ni API)."""
    keys = [f"AIzaTEST{k:02d}" for k in slots]
    rot = GeminiTTSRotator(env_keys=keys, cast=cast if cast is not None else DictCast())
    rot.clients = {}
    fakes = [FakeClient(plans.get(slot, [])) for slot in slots]
    rot._client_for = lambda idx: fakes[idx]
    return rot, fakes


VALID_PARTS = [
    {
        "text": "Atención en Saladillo. Desde mañana hay un corte TOTAL de agua "
                "en el microcentro... la reparación arranca a las siete de la mañana.",
        "speech_metadata": {"style": "urgent breaking news, alert, rapid pacing"},
    },
    {
        "text": "El municipio avisa que los tanques siguen disponibles en Avenida "
                "Frocham y San Martín, con prioridad para los vecinos más solos del barrio.",
        "speech_metadata": {"style": "calm, reassuring civic guidance, clear cadence"},
    },
]


def _parts_fixture():
    """Copia profunda: el gate normaliza los dicts y no debe mutar el fixture."""
    return [{"text": p["text"], "speech_metadata": dict(p["speech_metadata"])}
            for p in VALID_PARTS]


# ----------------------------------------------------------------- tests
def test_inicializa_con_keys_validas():
    rot, _ = _make_rotator({})
    assert len(rot.keys) == 3
    assert rot.slots == [1, 2, 3]


def test_default_del_modelo_es_familia_38():
    from utils.gemini_tts_rotator import GEMINI_TTS_MODEL_DEFAULT
    assert GEMINI_TTS_MODEL_DEFAULT == "gemini-3.8-flash-tts"


def test_usa_el_modelo_de_configuracion(monkeypatch):
    monkeypatch.setenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
    rot, fakes = _make_rotator({1: []})
    audio = rot.synthesize("Buenas tardes, Saladillo. Esto es Saladillo Vivo.",
                           style="formal news broadcast, authoritative, clear diction")
    assert audio
    body = fakes[0].interactions.bodies[0]
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["response_format"] == {"type": "audio"}


def test_api_version_v1beta_obligatoria():
    """Interactions sólo existe en v1beta: sin eso, 3.8 TTS no funciona."""
    rot, _ = _make_rotator({})
    assert rot.api_version() == "v1beta"
    body = rot._interactions_body(rot.model(), _parts_fixture(), "voice_x")
    assert body["generation_config"]["speech_config"] == [{"voice": "voice_x"}]


def test_no_reenvia_descripciones_de_identidad():
    """El casting es persistente: el request jamas lleva edad/físico/acento."""
    rot, fakes = _make_rotator({1: []})
    rot.synthesize("Saladillo Vivo, la información local de siempre.")
    body = fakes[0].interactions.bodies[0]
    spoken = body["input"][0]["content"][0]["text"]
    forbidden = ["42 años", "34 años", "barítono", "bonaerense", "mezzosoprano",
                 "native", "masculino", "femenina", "keep the voice", "madurez"]
    assert not any(f.lower() in spoken.lower() for f in forbidden)
    # La identidad viaja únicamente como voice_id
    assert body["generation_config"]["speech_config"] == [{"voice": "voice_fake"}]


def test_json_multipar_con_estilo_por_tramo_y_mismo_voice():
    rot, fakes = _make_rotator({1: []})
    audio = rot.synthesize_parts(_parts_fixture(), role="conductor")
    assert audio
    body = fakes[0].interactions.bodies[0]
    content = body["input"][0]["content"]
    assert len(content) == 2
    styles = [c["annotations"][0]["style"] for c in content]
    assert styles[0] == "urgent breaking news, alert, rapid pacing"
    assert styles[1] == "calm, reassuring civic guidance, clear cadence"
    assert all(c["annotations"][0]["type"] == "speech_metadata" for c in content)
    # mismo voice_id en todos los tramos -> transición tonal sin recasting
    assert body["generation_config"]["speech_config"] == [{"voice": "voice_fake"}]


def test_modelo_lite_para_cables_breves(monkeypatch):
    monkeypatch.setenv("GEMINI_TTS_LITE_MODEL", "gemini-3.8-flash-lite-tts")
    rot, fakes = _make_rotator({1: []})
    rot.synthesize("Cable breve de tránsito en Ruta Nacional doscientos cinco.",
                   style="formal news broadcast, authoritative, clear diction",
                   use_lite=True)
    assert fakes[0].interactions.bodies[0]["model"] == "gemini-3.8-flash-lite-tts"


def test_wav_de_38_no_se_reenvuelve():
    """3.8 entrega WAV con header: se conserva antes de transcodificar a MP3."""
    from utils.gemini_tts_rotator import _ensure_wav
    wav = _wav_bytes(seconds=0.5, rate=24000)
    assert is_wav_payload(wav)
    assert _ensure_wav(wav) == wav  # passthrough exacto, no re-envuelve
    out = GeminiTTSRotator._blocks_to_mp3([wav])
    assert out[:3] == b"ID3" or out[:2] == b"\xff\xfb"  # MP3 entregado al pipeline


def test_pcm_crudo_se_envuelve_en_wav_24kh_mono():
    """PCM crudo (formato 2.5 preview) se envuelve a 24 kHz mono, sin degradar."""
    from utils.gemini_tts_rotator import _ensure_wav
    pcm = b"\x00\x01" * 2400  # 0.1 s
    wrapped = _ensure_wav(pcm)
    assert is_wav_payload(wrapped)
    with wave.open(io.BytesIO(wrapped), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 24000
        assert wf.getsampwidth() == 2


def test_bloques_multiples_se_concatenan_con_el_mismo_sample_rate():
    from utils.gemini_tts_rotator import _join_wav_blocks
    a = _wav_bytes(seconds=0.3, rate=24000)
    b = _wav_bytes(seconds=0.2, rate=24000)
    joined = _join_wav_blocks([a, b])
    with wave.open(io.BytesIO(joined), "rb") as wf:
        assert wf.getframerate() == 24000
        dur = wf.getnframes() / wf.getframerate()
    assert 0.45 < dur < 0.55


def test_synthesize_devuelve_mp3():
    rot, _ = _make_rotator({1: []})
    audio = rot.synthesize("Prueba del contrato de formato de salida del rotador.")
    assert audio[:3] == b"ID3" or audio[:2] == b"\xff\xfb"


def test_429_agota_la_key_y_rota_a_la_siguiente():
    rot, fakes = _make_rotator({
        1: [("error", (429, "RESOURCE_EXHAUSTED: daily quota exceeded"))],
        2: [("audio", _wav_bytes())],
    })
    audio = rot.synthesize("Buenas tardes, Saladillo.", style="formal news broadcast")
    assert audio
    assert len(fakes[0].interactions.bodies) == 1   # la key 1 falló una sola vez
    assert len(fakes[1].interactions.bodies) == 1   # la key 2 tomó el relevo
    status = rot.get_status()
    assert status["keys"][0]["requests"] == status["keys"][0]["limit"]


def test_voice_de_otro_proyecto_baja_el_cast_y_usa_el_fallback():
    """Voice Design es por proyecto: 404 -> descarta el entry y usa el prebuilt."""
    cast = DictCast(mapping={(1, "conductor"): "voice_ajeno"})
    rot, fakes = _make_rotator({1: [("error", (404, "Requested voice voice_ajeno is not found in project"))]},
                              slots=(1,), cast=cast)
    audio = rot.synthesize("Buenas tardes, Saladillo.", style="formal news broadcast")
    assert audio
    assert cast.dropped == [(1, "conductor", "voice_ajeno")]
    bodies = fakes[0].interactions.bodies
    assert len(bodies) == 2
    assert bodies[0]["generation_config"]["speech_config"] == [{"voice": "voice_ajeno"}]
    assert bodies[1]["generation_config"]["speech_config"] == [{"voice": "Kore"}]


def test_gate_rechaza_estilo_con_identidad_antes_de_llamar(monkeypatch):
    """Style que describe identidad/geografía -> blocking: no se gasta cuota."""
    monkeypatch.setenv("GEMINI_TTS_STRICT", "1")
    rot, fakes = _make_rotator({1: [], 2: [], 3: []})
    parts = [
        {"text": "Corte programado de agua en el microcentro de Saladillo desde mañana mismo.",
         "speech_metadata": {"style": "voz masculina bonaerense de 42 años"}},
        {"text": "Los tanques municipales quedan disponibles en Avenida Frocham para los vecinos.",
         "speech_metadata": {"style": "calm, reassuring civic guidance, clear cadence"}},
    ]
    audio = rot.synthesize_parts(parts)
    assert audio is None
    assert all(len(f.interactions.bodies) == 0 for f in fakes)  # ninguna key llamada


def test_gate_rechaza_acotaciones_actorales_antes_de_llamar(monkeypatch):
    """Todo lo que va en 'text' se lee literal: una acotación bloquea el request."""
    monkeypatch.setenv("GEMINI_TTS_STRICT", "1")
    rot, fakes = _make_rotator({1: [], 2: [], 3: []})
    parts = [{"text": "El funcionario (con voz quebrada) habló con los vecinos del barrio hoy.",
              "speech_metadata": {"style": "formal news broadcast, authoritative, clear diction"}}]
    audio = rot.synthesize_parts(parts)
    assert audio is None
    assert all(len(f.interactions.bodies) == 0 for f in fakes)


def test_gate_autodesglosa_y_deja_pasar(monkeypatch):
    """El desglose determinista salva los borradores del LLM sin gastar cuota."""
    monkeypatch.setenv("GEMINI_TTS_STRICT", "1")
    rot, fakes = _make_rotator({1: [("audio", _wav_bytes())]})
    parts = [
        {"text": "El municipio cortó RN 205 desde las 19:30 por trabajos en Avenida Cabral.",
         "speech_metadata": {"style": "urgent breaking news, alert, rapid pacing"}},
        {"text": "La reparación suma PRECAUCIÓN... el desvío es por Del Carril y Polvaredas.",
         "speech_metadata": {"style": "calm, reassuring civic guidance, clear cadence"}},
    ]
    audio = rot.synthesize_parts(parts)
    assert audio
    body = fakes[0].interactions.bodies[0]
    spoken = " ".join(c["text"] for c in body["input"][0]["content"])
    assert "Ruta Nacional doscientos cinco" in spoken
    assert "siete y media de la tarde" in spoken
    assert "RN 205" not in spoken


def test_excede_cuota_diaria_y_devuelve_none_sin_llamar_mas():
    rot, fakes = _make_rotator({1: [], 2: [], 3: []})
    capacity = 3 * GeminiTTSRotator.daily_limit()
    for _ in range(capacity):
        assert rot.synthesize("Cable corto.", style="formal news broadcast")
    assert rot.synthesize("Cable corto otra vez.", style="formal news broadcast") is None
    total_llamadas = sum(len(f.interactions.bodies) for f in fakes)
    assert total_llamadas == capacity
