import json
import requests
from typing import Dict
import pytest
from agents.reencadre_advisor_agent import advisor_enabled, parse_advice

def test_advisor_enabled_flag_semantics():
    # Flag ausente o 0 = deshabilitado
    assert advisor_enabled({}) == False
    assert advisor_enabled({"REENCADRE_ADVISOR_ENABLED": "0"}) == False
    # Flag 1 = habilitado
    assert advisor_enabled({"REENCADRE_ADVISOR_ENABLED": "1"}) == True

def test_parse_advice_valid():
    raw_json = """
    {
      "intent": "Retrato editorial",
      "probatory_boxes": [{"x": 10, "y": 10, "w": 50, "h": 50, "label": "cartel"}],
      "focus_hint": [30.0, 40.0],
      "scale_cap": 1.1,
      "forbidden_flags": ["minors"],
      "rationale": "El sujeto está mirando a la cámara."
    }
    """
    advice = parse_advice(raw_json, 1000, 1000)
    assert advice is not None
    assert advice["intent"] == "Retrato editorial"
    assert advice["probatory_boxes"][0]["label"] == "cartel"
    assert advice["focus_hint"] == (30.0, 40.0)
    assert advice["scale_cap"] == 1.1

def test_parse_advice_clamps_scale_cap():
    # > 1.18 -> 1.18; < 1.0 -> 1.0
    raw_high = '{"intent": "i", "probatory_boxes": [], "scale_cap": 5.0, "forbidden_flags": []}'
    raw_low = '{"intent": "i", "probatory_boxes": [], "scale_cap": 0.5, "forbidden_flags": []}'
    assert parse_advice(raw_high, 100, 100)["scale_cap"] == 1.18
    assert parse_advice(raw_low, 100, 100)["scale_cap"] == 1.0

def test_parse_advice_clamps_focus_hint():
    # Porcentajes clampados a [2.0, 98.0]
    raw = '{"intent": "i", "probatory_boxes": [], "focus_hint": [300.0, -5.0], "forbidden_flags": []}'
    advice = parse_advice(raw, 100, 100)
    assert advice["focus_hint"] == (98.0, 2.0)

def test_parse_advice_discards_impossible_boxes():
    # Caja que sale del bitmap
    raw = '{"intent": "i", "probatory_boxes": [{"x": 900, "y": 900, "w": 200, "h": 200, "label": "bad"}], "forbidden_flags": []}'
    advice = parse_advice(raw, 1000, 1000)
    assert len(advice["probatory_boxes"]) == 0

def test_parse_advice_invalid_json_returns_none():
    assert parse_advice("not json", 100, 100) is None


# ── Task 2: visión Gemini + advise_reencadre ────────────────────────────────

VALID_ADVICE_JSON = json.dumps({
    "intent": "contexto",
    "probatory_boxes": [{"x": 50, "y": 50, "w": 200, "h": 100, "label": "cartel"}],
    "focus_hint": [40.0, 45.0],
    "scale_cap": 1.05,
    "forbidden_flags": [],
    "rationale": "multitud: mantener evidencia de escala",
})


def _gemini_body(text: str) -> Dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_resolve_gemini_key_from_env_and_bank():
    from agents.reencadre_advisor_agent import resolve_gemini_key
    assert resolve_gemini_key({"GEMINI_API_KEY": "k-single"}) == "k-single"
    assert resolve_gemini_key({"GEMINI_API_KEY_03": "k-3", "GEMINI_API_KEY_07": "k-7"}) == "k-3"
    assert resolve_gemini_key({}) is None
    # banco sin cero (formato GEMINI_API_KEY_1)
    assert resolve_gemini_key({"GEMINI_API_KEY_1": "k-1"}) == "k-1"


def test_advise_reencadre_skips_when_flag_off(monkeypatch):
    import agents.reencadre_advisor_agent as ra
    called = []
    monkeypatch.setattr(ra, "_post_json", lambda *a, **k: called.append(1) or (200, VALID_ADVICE_JSON))
    assert ra.advise_reencadre(b"img", "Noticia local", 100, 100, env={}) is None
    assert called == []


def test_advise_reencadre_skips_when_headline_empty(monkeypatch):
    import agents.reencadre_advisor_agent as ra
    called = []
    monkeypatch.setattr(ra, "_post_json", lambda *a, **k: called.append(1) or (200, VALID_ADVICE_JSON))
    assert ra.advise_reencadre(b"img", "", 100, 100, env={"REENCADRE_ADVISOR_ENABLED": "1"}) is None
    assert called == []


def test_advise_reencadre_success(monkeypatch):
    import agents.reencadre_advisor_agent as ra
    monkeypatch.setattr(ra, "resolve_gemini_key", lambda env: "k-test")
    monkeypatch.setattr(ra, "_post_json", lambda *a, **k: (200, json.dumps(_gemini_body(VALID_ADVICE_JSON))))
    advice = ra.advise_reencadre(b"img", "Noticia local", 800, 600, env={"REENCADRE_ADVISOR_ENABLED": "1"})
    assert advice["intent"] == "contexto"
    assert advice["scale_cap"] == 1.05


def test_advise_reencadre_429_returns_none(monkeypatch):
    import agents.reencadre_advisor_agent as ra
    monkeypatch.setattr(ra, "resolve_gemini_key", lambda env: "k-test")
    monkeypatch.setattr(ra, "_post_json", lambda *a, **k: (429, "{}"))
    assert ra.advise_reencadre(b"img", "Noticia local", 100, 100, env={"REENCADRE_ADVISOR_ENABLED": "1"}) is None


def test_advise_reencadre_fallback_model_on_500(monkeypatch):
    import agents.reencadre_advisor_agent as ra
    monkeypatch.setattr(ra, "resolve_gemini_key", lambda env: "k-test")
    calls = []

    def fake_post(url, payload, timeout):
        calls.append(url)
        if "2.5-flash" in url:
            return (500, "boom")
        return (200, json.dumps(_gemini_body(VALID_ADVICE_JSON)))

    monkeypatch.setattr(ra, "_post_json", fake_post)
    advice = ra.advise_reencadre(b"img", "Noticia local", 100, 100, env={"REENCADRE_ADVISOR_ENABLED": "1"})
    assert advice is not None and "2.0-flash" in calls[1]


def test_call_vision_timeout_returns_none(monkeypatch):
    import agents.reencadre_advisor_agent as ra

    def fake_post(url, payload, timeout):
        raise requests.Timeout

    monkeypatch.setattr(ra, "_post_json", fake_post)
    assert ra.call_vision_gemini(b"img", "p", "k-test") is None


# ── Task 3: merge de cajas probatorias ───────────────────────────────────────

def test_merge_preserves_existing_and_adds_evidence():
    from agents.reencadre_advisor_agent import merge_advisor_boxes
    existing = [
        {"type": "face", "x": 100, "y": 100, "w": 200, "h": 200, "label": "cara"},
        {"type": "face", "x": 400, "y": 100, "w": 200, "h": 200, "label": "cara"},
    ]
    advice = {"probatory_boxes": [
        {"x": 700, "y": 300, "w": 100, "h": 80, "label": "pancarta"}
    ], "forbidden_flags": []}
    merged = merge_advisor_boxes(existing, advice, 1000, 1000)
    assert len(merged) == 3
    assert all(b["type"] == "face" for b in merged if b.get("label") == "cara")
    assert any(b.get("type") == "evidence" and b.get("label") == "pancarta" for b in merged)

def test_merge_dedupes_overlapping_evidence():
    from agents.reencadre_advisor_agent import merge_advisor_boxes
    existing = [
        {"type": "face", "x": 100, "y": 100, "w": 200, "h": 200, "label": "cara"},
    ]
    advice = {"probatory_boxes": [
        {"x": 110, "y": 110, "w": 180, "h": 180, "label": "pancarta"}
    ], "forbidden_flags": []}
    merged = merge_advisor_boxes(existing, advice, 1000, 1000)
    assert len(merged) == 1

def test_merge_advice_none_noop():
    from agents.reencadre_advisor_agent import merge_advisor_boxes
    existing = [
        {"type": "face", "x": 100, "y": 100, "w": 200, "h": 200, "label": "cara"},
    ]
    merged = merge_advisor_boxes(existing, None, 1000, 1000)
    assert merged == existing
