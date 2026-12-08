"""
Constructor de SSML semántico con reglas SOUL.md integradas.
Convierte texto plano → SSML optimizado para Google TTS Neural2.
"""
import re
import random
from typing import List

from constants.tts_tags import RIOP_LATENT_TAG
from constants.voice_directing import STYLE_BOLETIN
from utils.tts_normalizer import ensure_closing_punctuation

INSTITUTIONAL_CLOSINGS = [
    "En Saladillo Vivo. Dale play a la noticia.",
    "No lo leas, escuchálo, en Saladillo Vivo.",
    "Saladillo Vivo le pone voz a las noticias.",
    "Escuchá más, en Saladillo Vivo.",
    "Seguí escuchando, en Saladillo Vivo.",
    "La ciudad se escucha, en Saladillo Vivo.",
    "Enteráte escuchando, en Saladillo Vivo.",
    "Más info, en voz alta, en Saladillo Vivo.",
    "Saladillo Vivo. Menos textos, más audios.",
    "Cerrá los ojos, y escuchá Saladillo Vivo.",
]

# Alias por compatibilidad con código existente que referencie STYLE_TAG
STYLE_TAG = RIOP_LATENT_TAG


def apply_rioplatense_phonetics(text: str) -> str:
    """Aplica reglas fonéticas SOUL.md."""
    if not text:
        return ""
    
    text = re.sub(
        r'([aeiouáéíóúAEIOUÁÉÍÓÚ])s([aeiouáéíóúAEIOUÁÉÍÓÚ])',
        r'\1§S_INTERVOCALICA§\2',
        text,
        flags=re.IGNORECASE
    )
    
    text = re.sub(
        r's(?=[bcdfghjklmnñpqrstvwxyzBCDFGHJKLMNÑPQRSTVWXYZ])',
        'hs',
        text
    )

    text = re.sub(r's\b', 'hs', text)
    text = text.replace('§S_INTERVOCALICA§', 's')
    
    text = re.sub(r'\by\b', 'i', text, flags=re.IGNORECASE)
    text = re.sub(r'\by(?=[aeiouáéíóúAEIOUÁÉÍÓÚ])', 'sh', text, flags=re.IGNORECASE)
    text = re.sub(r'll', 'sh', text, flags=re.IGNORECASE)
    
    return text


def split_sentences(text: str) -> List[str]:
    """Divide texto en oraciones preservando puntuación."""
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    return [s for s in sentences if s]


def build_speech_text(article: dict) -> str:
    parts = []
    
    title = article.get("titulo_ia") or article.get("title") or ""
    if title:
        parts.append(title.strip())
    
    content = article.get("contenido_ia") or article.get("text") or ""
    if content:
        content = re.sub(r'<[^>]+>', ' ', content)
        content = re.sub(r'http\S+', '', content)
        content = re.sub(r'\s+', ' ', content).strip()
        if content:
            parts.append(content)
    
    closing = random.choice(INSTITUTIONAL_CLOSINGS)
    parts.append(closing)
    
    return ". ".join(parts)


def build_ssml(text: str, voice: str = "es-AR-Neural2-A") -> str:
    """Convierte texto procesado → SSML semántico para Google TTS Neural2.
    OJO: solo para motores que interpretan SSML (Edge / Google Neural2).
    Gemini 3.8 Flash TTS NO interpreta SSML: usa build_gemini_prompt()."""
    processed = apply_rioplatense_phonetics(text)
    sentences = split_sentences(processed)
    
    ssml = f'<speak><voice name="{voice}">'
    ssml += '<prosody rate="0.85" pitch="-2st" volume="medium">'
    ssml += f'<emphasis level="none">{STYLE_TAG}</emphasis>'
    ssml += '<break time="200ms"/>'
    
    for i, sentence in enumerate(sentences):
        words = sentence.split()
        
        if len(words) > 5:
            base = ' '.join(words[:-3])
            emphasis = ' '.join(words[-3:])
            ssml += base + ' '
            ssml += f'<emphasis level="moderate">{emphasis}</emphasis>'
        else:
            ssml += sentence
        
        if i < len(sentences) - 1:
            if sentence.rstrip().endswith('.'):
                ssml += '<break time="500ms"/>'
            else:
                ssml += '<break time="300ms"/>'
    
    ssml += '</prosody></voice></speak>'
    return ssml


def build_gemini_prompt(text: str) -> str:
    """Prompt para Gemini 3.8 Flash TTS (MOTOR PRINCIPAL de Saladillo Vivo).

    Gemini 3.8 NO interpreta SSML: si le mandás <prosody>/<break>, la marca viaja
    como texto. Acá va el tag tonal de SOUL.md + la reescritura fonética rioplatense,
    sin ninguna etiqueta angular. La dirección de ritmo/actitud se envía aparte en
    speech_metadata.style (constants/voice_directing.py).

    Nota (2026-12-02): los tags vocales del whitelist (short/long pause, breath, etc.)
    se PRESERVAN porque Gemini 3.8 sí los entiende; solo se borra el markup Edge/SSML
    que no sería interpretado y viajaría leído literalmente.

    Orden crítico:
      1. borrar SSML conocido antes de la fonética (NON_TAG_XML_RE)
      2. proteger tags whitelisted con placeholders antes de apply_rioplatense_phonetics
         (phonetics convierte 's'→'hs' y rompería <short pause>→<hshort pause>)
      3. aplicar fonética
      4. restaurar tags whitelisted
      5. limpiar cualquier <...> residual (SSML ya deformado por phonetics previas,
         <hspeak>, <emphasihs>, etc.)
    """
    from constants.voice_directing import (  # noqa: local import
        ALLOWED_VOCAL_TAGS, NON_TAG_XML_RE, IPA_BLOCK_RE, looks_like_ipa,
    )
    processed = text or ""
    # 1. borrar markup SSML / Edge conocido ANTES de la fonética
    processed = NON_TAG_XML_RE.sub(" ", processed)
    # 2. proteger tags whitelisted antes de la fonética
    placeholders: dict = {}
    def _protect(m: re.Match) -> str:
        key = f"__VTAG{len(placeholders)}__"
        placeholders[key] = m.group(0)
        return key
    _vocal_re = re.compile(
        r"<(?:" + "|".join(ALLOWED_VOCAL_TAGS) + r")>",
        flags=re.IGNORECASE,
    )
    processed = _vocal_re.sub(_protect, processed)
    # 2b. proteger bloques /IPA/ de topónimos: la fonética aspiraría la 's'
    # interna (/bos'kes/ → /bohs'kehs/) y corrompería la notación
    def _protect_ipa(m: re.Match) -> str:
        if not looks_like_ipa(m.group(0)):
            return m.group(0)  # fracción, fecha u otro slash: intacto
        key = f"__IPA{len(placeholders)}__"
        placeholders[key] = m.group(0)
        return key
    processed = IPA_BLOCK_RE.sub(_protect_ipa, processed)
    # 3. aplicar fonética rioplatense sobre el texto sin tags angulares protegidos
    processed = apply_rioplatense_phonetics(processed)
    # 4. restaurar tags whitelisted en su forma original
    for key, tag in placeholders.items():
        processed = processed.replace(key, tag)
    # 5. limpiar cualquier <...> residual NO whitelisted (SSML ya deformado por fonética previa)
    _strip_non_vocal = re.compile(
        r"<(?!" + "|".join(re.escape(t) for t in ALLOWED_VOCAL_TAGS) + r")[^>]*>"
    )
    processed = _strip_non_vocal.sub(" ", processed)
    processed = re.sub(r"\s+", " ", processed).strip()
    if not processed:
        return ""
    # cierre oracional en el alambre: si el caller no normalizó por tramos,
    # al menos el texto locutado cierra con descenso tonal garantizado
    processed = ensure_closing_punctuation(processed)
    return f"{RIOP_LATENT_TAG} {processed}"


def build_gemini_parts(narracion_parts: List[dict], default_style: str = "") -> List[dict]:
    """Arma el wire multipart: cada tramo del redactor con su estilo propio.

    Equivalente a build_gemini_prompt por tramo (tag SOUL + fonética + cierre
    oracional), listo para gemini_tts_rotator.synthesize_parts: un único
    request, el MISMO voice_id, N tramos con su actitud/ritmo. Sin estilo
    → preset de boletín general.
    """
    out: List[dict] = []
    for part in narracion_parts or []:
        if not isinstance(part, dict):
            continue
        text = str(part.get("text", "")).strip()
        if not text:
            continue
        meta = part.get("speech_metadata") or {}
        style = str(meta.get("style", "")).strip() if isinstance(meta, dict) else ""
        wire = build_gemini_prompt(text)
        if not wire:
            continue
        out.append({"text": wire, "speech_metadata": {"style": style or default_style or STYLE_BOLETIN}})
    return out
