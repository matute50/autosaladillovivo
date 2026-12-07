import pytest
import os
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
