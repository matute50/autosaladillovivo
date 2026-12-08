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

def test_ipa_con_s_en_coda_no_aspirada():
    # El caso real: la 's' final de /bos'kes/ se aspiraba (bohs'kehs).
    # Con placeholder __IPA__ debe quedar intacta dentro de las barras.
    prompt = build_gemini_prompt("Cuidemos /bos'kes/ nativos.")
    assert "/bos'kes/" in prompt
    assert "bohs" not in prompt

def test_ipa_con_caracteres_foneticos():
    prompt = build_gemini_prompt("Bienvenidos a /saɾaˈðiʝo/, la ciudad.")
    assert "/saɾaˈðiʝo/" in prompt

def test_fraciones_no_protegidas_como_ipa():
    # "20/30" no es IPA: no debe tragarse el placeholder (falso positivo).
    prompt = build_gemini_prompt("El partido terminó 20/30 rápido.")
    assert "20/30" in prompt
    assert "__IPA" not in prompt
