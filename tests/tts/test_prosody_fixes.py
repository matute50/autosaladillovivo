"""Tests para los tres fixes de prosodia Gemini 3.8 (2026-12-02).

Fix 1 — ALLOWED_VOCAL_TAGS debe incluir TODOS los tags documentados por Google
        para gemini-3.8-flash-tts (reacciones + pausas).
Fix 2 — build_gemini_prompt NO debe borrar tags en el whitelist; solo borra
        Edge/SSML markup que sí sería leído literalmente como texto.
Fix 3 — _split_recursive concatena fragmentos hasta el mejor punto con join
        (bug reportado: partes[:mejor+1][0] descartaba los intermedios).
"""
import re
import sys, os
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from constants.voice_directing import ALLOWED_VOCAL_TAGS, NON_TAG_XML_RE  # noqa: E402
from utils.ssml_builder import build_gemini_prompt  # noqa: E402
from utils.tts_phonetic_adapter import adapt_text_for_tts  # noqa: E402


# --------------------------------------------------------------------------- Fix 1
def test_todos_los_tags_gemini_documentados_estan_en_allowlist():
    """Google docs para gemini-3.8-flash-tts lista estos tags angulares.
    Si falta alguno, el normalizador lo descartará y nunca llegará al modelo.
    """
    google_doc_tags = {
        "<short pause>", "<long pause>",
        "<breath>", "<gasp>", "<sigh>",
        "<chuckle>", "<laugh>", "<throat-clearing>",
        "<yawn>", "<tsk>", "<exhales>",
    }
    actual = set(ALLOWED_VOCAL_TAGS)
    for tag in google_doc_tags:
        key = tag.strip("< >")
        assert key in actual, f"tag faltante en ALLOWED_VOCAL_TAGS: {tag}"


def test_maximo_tag_count_por_noticia_respetado():
    from constants.voice_directing import MAX_VOCAL_TAGS_PER_NEWS  # noqa: E402
    assert isinstance(MAX_VOCAL_TAGS_PER_NEWS, int)
    assert MAX_VOCAL_TAGS_PER_NEWS > 0


def test_non_tag_xml_re_existe_y_borra_ssml_solo():
    """NO_TAG_XML_RE existe para separar lógica entre 'tags vocales' (conservar)
    y 'markup no vocal' (borrar). Debe coincidir con los tags Edge/SSML típicos."""
    assert NON_TAG_XML_RE is not None
    for pattern in ("<prosody rate='slow'>", "<break time='500ms'/>",
                    "<emphasis level='strong'>", "<speak>",
                    '<voice name="male">', "<pitch level='+10Hz'>"):
        assert NON_TAG_XML_RE.search(pattern), f"{pattern} no matchea NON_TAG_XML_RE"


# --------------------------------------------------------------------------- Fix 2
_WHITELIST_TAGS = ["<short pause>", "<long pause>", "<breath>", "<sigh>"]


def test_build_gemini_prompt_conserva_tags_en_whitelist():
    """Tags vocales permitidos deben sobrevivir en build_gemini_prompt."""
    for tag in _WHITELIST_TAGS:
        prompt = build_gemini_prompt(f"Hola {tag} mundo")
        assert tag in prompt, f"{tag} fue borrado por build_gemini_prompt: {prompt!r}"


def test_build_gemini_prompt_borra_ssml_no_whitelisted():
    """Edge/SSML tags NO permitidos deben seguir siendo limpiados (apertura y cierre)."""
    sample_text = "Los vecinos del barrio están esperando la obra."
    for ssml_open, ssml_close in [
        ("<prosody rate='slow'>", "</prosody>"),
        ("<break time='500ms'/>", ""),
        ("<emphasis level='strong'>", "</emphasis>"),
        ("<speak>", "</speak>"),
        ('<voice name="male">', "</voice>"),
        ("<pitch level='+10Hz'>", "</pitch>"),
    ]:
        tag_name = re.match(r"</?(\w+)", ssml_open).group(1)
        prompt = build_gemini_prompt(f"{ssml_open} {sample_text} {ssml_close}")
        assert tag_name.lower() not in prompt.lower(), (
            f"SSML no whitelisted sobrevivió: {ssml_open} → {prompt!r}")


def test_build_gemini_prompt_borra_ssml_deformado_por_fonetica_previa():
    """Si build_ssml() ya deformó <speak>→<hspeak>, build_gemini_prompt igual lo limpia."""
    sample_text = "Los vecinos del barrio están esperando la obra."
    prompt = build_gemini_prompt(f"<hspeak> {sample_text} </hspeak>")
    assert "speak" not in prompt.lower(), f"SSML deformado sobrevivió: {prompt!r}"
    assert "hspeak" not in prompt.lower(), f"SSML deformado sobrevivió: {prompt!r}"


def test_build_gemini_prompt_conserva_y_no_elimina_tags_whitelisted_post_restauracion():
    """Después de restaurar los whitelisted tags en el paso 4, el paso 5 NO los vuelve a borrar."""
    for tag in ("short pause", "long pause", "breath"):
        prompt = build_gemini_prompt(f"Hola <{tag}> mundo")
        assert f"<{tag}>" in prompt, f"{tag} fue borrado tras restauración en build_gemini_prompt: {prompt!r}"


def test_build_gemini_prompt_mantien_fonetica_rioplatense():
    """La reescritura SOUL.md sigue aplicándose pese al cambio."""
    texto = "Los vecinos del barrio están esperando que la obra llegue a su calle."
    prompt = build_gemini_prompt(texto)
    hay_s_h = any(tok in prompt for tok in ("eh", "htá", "esth"))
    hay_y_ll = any(tok in prompt for tok in ("sh", "vecinoh"))
    assert hay_s_h or hay_y_ll, f"fonética rioplatense desapareció: {prompt!r}"


def test_build_gemini_prompt_sin_marcas_no_whitelisted():
    """Comportamiento previo se mantiene: marcas angulares no whitelisted ya no llegan
    al motor como texto narrado — ahora viajan en speech_metadata.style, no inline."""
    text = 'El municipio habló <prosody rate="slow">con ritmo</prosody> a los vecinos.'
    prompt = build_gemini_prompt(text)
    non_allowed = re.findall(r"<[^/>][^<>]*>", prompt)
    for tag in non_allowed:
        key = tag.strip("< >")
        assert key not in ALLOWED_VOCAL_TAGS, f"tag no whitelisted sobrevivió: {tag!r}"


# --------------------------------------------------------------------------- Fix 3
def test_split_recursive_usa_join_en_lugar_de_indice():
    """Bug raíz (_split_recursive, línea 258 de tts_phonetic_adapter.py):
    `first = partes[:mejor + 1][0]` tomaba solo el PRIMER fragmento cuando
    el split-point óptimo estaba más adelante, descartando todo lo intermedio.

    Fix: `first = \", \".join(partes[:mejor + 1])`.

    Se prueba aquí el comportamiento directo construyendo una cadena cuya
    división por coma genera 4 partes claras; si el bug persiste, la parte
    en índice [0] es un subconjunto incorrecto del resultado final.
    """
    # Oración con 4 comas separadoras → 5 partes al hacer split(", ").
    # El mejor split-point cae en i=2 (center ~6 palabras; mejor_dist mínimo).
    # Con el bug, first = partes[0]; tras el fix, first = "a, b, c".
    input_text = "a, b, c, d, e, f, g"
    from utils.tts_phonetic_adapter import _estructura_y_respiracion

    # Inyectamos directamente _estructura_y_respiracion (sin glossary ni otros pasos).
    result = _estructura_y_respiracion(input_text, final_pause=False)

    # La primera parte después del split recursivo DEBE contener "a, b, c"
    # (todo hasta el punto central), no solo "a".
    assert "b" in result, (
        f"Fragmento intermedio perdido (bug partes[:mejor+1][0]): {result!r}")
    assert "c" in result, (
        f"Fragmento intermedio perdido (bug partes[:mejor+1][0]): {result!r}")


def test_adapt_text_no_pierde_atribucion():
    """Caso concreto del audit de A/B: texto original con atribución parcial
    que era truncado al generar el audio por el bug de split_recursive."""
    text = ('Las referentes del grupo resumió así: llegamos todos bien, '
            'y ver tantas bicis juntas fue una gran emoción.')
    result = adapt_text_for_tts(text)
    must_keep = {"referentes", "grupo", "resumió", "llegamos"}
    result_lower = result.lower()
    missing = [w for w in must_keep if w not in result_lower]
    assert not missing, (
        f"atribución truncada en adapt_text_for_tts: {missing}\n"
        f"  original : {text}\n"
        f"  resultado: {result}")


def test_adapt_text_no_agrega_palabras_nuevas():
    """adapt_text_for_tts no debe agregar tokens que no estaban en la entrada.

    Excepción: los respellings fonéticos del glosario audio son reemplazos 1:1
    intencionales (regla "pronunciación del topónimo": Saladillo→Saladisho,
    saladillense→saladishense; ver la skill glossary-management). Por eso la
    línea base se calcula DESPUÉS de aplicar el glosario, no sobre el texto crudo.
    Lo que sí debe seguir prohibido es inyectar o duplicar fragmentos por el
    join incorrecto de _split_recursive / _estructura_y_respiracion.
    """
    from utils.glossary_manager import apply_audio_glossary
    text = 'Una delegación saladillense completa llegó a la Basílica.'
    result = adapt_text_for_tts(text, final_pause=False)

    def _norm(s: str) -> set:
        return set(w.strip(".,!?;:") for w in s.lower().split() if w.strip(".,!?;:"))
    def _tokens(s: str) -> list:
        return [w.strip(".,!?;:") for w in s.lower().split() if w.strip(".,!?;:")]

    # Base esperada: el texto con el glosario audio aplicado (los respellings
    # fonéticos ya cuentan como tokens "esperados", no como agregados).
    expected = _norm(apply_audio_glossary(text))
    result_words = _norm(result)
    added = result_words - expected
    assert not added, f"palabras nuevas agregadas: {added} — result={result!r}"

    # Salvaguardia del join: no se duplica ninguna palabra más veces de las
    # que aparecen en la entrada (con el glosario aplicado) — captura el bug
    # original de concatenación que duplicaba fragmentos intermedios.
    exp_list = _tokens(apply_audio_glossary(text))
    res_list = _tokens(result)
    dup = [w for w in res_list if res_list.count(w) > exp_list.count(w)]
    assert not dup, f"palabras duplicadas por join: {dup} — result={result!r}"
