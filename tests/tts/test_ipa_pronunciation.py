"""Test de preservación de notación /IPA/ de punta a punta (spec §4-2).

Cadena real del pipeline: normalize_text -> build_gemini_prompt -> wire body
del rotator Gemini. Los bloques IPA y los backchannels |...| deben llegar
intactos, mientras la fonética rioplatense sigue actuando sobre el texto
común (protección quirúrgica, no global).
"""
import json

from utils.gemini_tts_rotator import GeminiTTSRotator
from utils.ssml_builder import build_gemini_prompt
from utils.tts_normalizer import normalize_text

IPA_TEXT = "Cuidemos los /bos'kes/ del sur y /saɾaˈðiʝo/ hoy |mm-hmm| ok."


def test_ipa_sobrevive_normalizacion():
    norm = normalize_text(IPA_TEXT)
    assert "/bos'kes/" in norm
    assert "/saɾaˈðiʝo/" in norm
    assert "|mm-hmm|" in norm


def test_fonetica_sigue_actuando_fuera_de_ipa():
    prompt = build_gemini_prompt(normalize_text(IPA_TEXT))
    # El texto común se aspira igual que siempre...
    assert "Cuidemohs" in prompt
    # ...pero el interior del IPA queda intacto.
    assert "/bos'kes/" in prompt
    assert "bohs" not in prompt


def test_ipa_llega_intacto_al_wire_body():
    prompt = build_gemini_prompt(normalize_text(IPA_TEXT))
    body = GeminiTTSRotator()._interactions_body(
        "gemini-3.8-flash-tts", [{"text": prompt}], "kore"
    )
    wire = json.dumps(body, ensure_ascii=False)
    assert "/bos'kes/" in wire
    assert "/saɾaˈðiʝo/" in wire
    assert "|mm-hmm|" in wire
    # Ningún placeholder escapa al wire.
    assert "__IPA" not in wire
    assert "__VTAG" not in wire
