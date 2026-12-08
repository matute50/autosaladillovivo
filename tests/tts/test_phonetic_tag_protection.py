import re
from utils.ssml_builder import build_gemini_prompt

def test_vocal_tag_protection_no_debuccalization():
    # El tag <whispers> tiene 's' que se aspira normalmente.
    # Con protección de placeholder, debe salir idéntico.
    text = "Hola <whispers> que tal"
    prompt = build_gemini_prompt(text)
    
    # Debe contener el tag protegido y no la versión fonética deformada
    assert "<whispers>" in prompt
    assert "<whihperh>" not in prompt
    
def test_ipa_tag_preservation():
    # Notación IPA /sala'ðiʝo/ debe salir idéntica.
    text = "Vamos a /sala'ðiʝo/ hoy."
    prompt = build_gemini_prompt(text)
    
    assert "/sala'ðiʝo/" in prompt
