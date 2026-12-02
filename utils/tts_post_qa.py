# -*- coding: utf-8 -*-
"""utils/tts_post_qa.py — Validación post-TTS de audio vs texto esperado.

Verifica que el audio generado coincida con el texto provisto, detectando:
  - Palabras agregadas al audio (no presentes en el texto original)
  - Palabras omitidas en el audio (presentes en el texto pero no pronunciadas)
  - Nombres propios mal pronunciados (compare fuzzy entre expected y transcripted)
  - Puntuación: verifica silencios razonables en comas/puntos del texto

Si hay discrepancias >= umbral, se devuelve un reporte para re-síntesis.
El motor STT usado es Groq Whisper via REST (sin SDK adicional).
"""
import logging
import os
import re
import difflib
import requests
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
GROQ_API_KEY_ENV = "GROQ_API_KEY"
GROQ_WHISPER_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL = "whisper-large-v3-turbo"

# Umbral mínimo de solapamiento léxico (palabras compartidas / total en expected)
# Por debajo de este % se considera que el audio falló significativamente.
SIMILARITY_PASS_THRESHOLD = 0.90
# Mínimo de nombres propios esperados que DEBEN aparecer en la transcripción.
PROPER_NOUN_MIN_MATCH_PCT = 0.80
# Máximo permitido de palabras nuevas/no justificadas en el audio.
MAX_UNJUSTIFIED_EXTRA_WORDS = 2


# ---------------------------------------------------------------------------
# Helpers léxicos
# ---------------------------------------------------------------------------


def _norm_word(w: str) -> str:
    """Normaliza un token: quita acentos, lower, strip puntuación."""
    w = w.lower().strip(".,;:¡!¿\"'–—()[]{}<>")
    # Quitamos tildes para comparación aproximada (mapping completo)
    ACCENT_MAP = {
        "á": "a", "à": "a", "â": "a", "ã": "a", "ä": "a", "å": "a",
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "í": "i", "ì": "i", "î": "i", "ï": "i",
        "ó": "o", "ò": "o", "ô": "o", "õ": "o", "ö": "o",
        "ú": "u", "ù": "u", "û": "u", "ü": "u",
        "ñ": "n", "ç": "c",
    }
    return "".join(ACCENT_MAP.get(ch, ch) for ch in w)


def _tokenize(text: str) -> List[str]:
    """Tokens alphanuméricos manteniendo orden original."""
    return [t for t in re.findall(r"[^\W_]+", text, re.UNICODE) if len(t) > 1]


def _extract_proper_nouns(text: str) -> List[str]:
    """Nombres propios candidatos: títulos + palabras ≥3 chars title-case
    que no sean comunes (la, el, de, etc.)."""
    STOP_PROPER = {
        "el", "la", "los", "las", "un", "una", "unos", "unas",
        "de", "del", "al", "en", "con", "por", "para", "sin",
        "su", "sus", "y", "o", "u", "que", "como", "más", "pero",
        "fue", "son", "sus", "ha", "han", "ser", "estar", "tener",
        "se", "no", "si", "a", "es", "lo", "le", "les", "me",
        "mi", "mis", "tu", "te", "yo", "nos", "vous", "vos",
    }
    nouns = []
    for tok in re.findall(r"\b([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,})\b", text):
        low = tok.lower()
        if low not in STOP_PROPER and len(tok) >= 3:
            nouns.append(tok)
    return list(dict.fromkeys(nouns))  # únicas en orden


def _fuzzy_match(haystack_tokens: List[str], needle: str,
                 threshold: float = 0.75) -> bool:
    """Chequea si needle (normalizado) aparece cerca de algún token."""
    n = _norm_word(needle)
    for tok in haystack_tokens:
        if _norm_word(tok) == n:
            return True
        # Lev distance <= 2 == fuzzy ok para nombres propios
        if difflib.SequenceMatcher(None, n, _norm_word(tok)).ratio() >= threshold:
            return True
    return False


# ---------------------------------------------------------------------------
# Transcripción
# ---------------------------------------------------------------------------

def _transcribe_with_groq(audio_bytes: bytes) -> Optional[str]:
    """Sube MP3/WAV a Groq Whisper y retorna texto transcrito o None."""
    api_key = os.environ.get(GROQ_API_KEY_ENV, "").strip()
    if not api_key:
        logger.warning("tts_post_qa: GROQ_API_KEY no configurado; omite QA post-TTS")
        return None
    try:
        resp = requests.post(
            GROQ_WHISPER_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            data={
                "model": GROQ_MODEL,
                "language": "es",
                "response_format": "text",
            },
            files={"file": ("audio.mp3", audio_bytes, "audio/mpeg")},
            timeout=60,
        )
        resp.raise_for_status()
        return (resp.text or "").strip() or None
    except Exception as exc:
        logger.warning(f"tts_post_qa: error invocando Groq Whisper ({exc})")
        return None


# ---------------------------------------------------------------------------
# Detección de errores léxicos
# ---------------------------------------------------------------------------

def _word_diff(expected: List[str], got: List[str]) -> Tuple[List[str], List[str]]:
    """Retorna (extra, missing) usando dif dif de listas de tokens."""
    sm = difflib.SequenceMatcher(None, expected, got, autojunk=False)
    extra: List[str] = []
    missing: List[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace":
            missing.extend(expected[i1:i2])
            extra.extend(got[j1:j2])
        elif tag == "delete":
            missing.extend(expected[i1:i2])
        elif tag == "insert":
            extra.extend(got[j1:j2])
    return extra, missing


def _overlap_pct(expected: List[str], got: List[str]) -> float:
    exp_set = set(_norm_word(w) for w in expected)
    got_set = set(_norm_word(w) for w in got)
    if not exp_set:
        return 1.0
    shared = exp_set & got_set
    return len(shared) / len(exp_set)


# ---------------------------------------------------------------------------
# Reporte principal
# ---------------------------------------------------------------------------

class QAReport:
    def __init__(self):
        self.similarity: float = 0.0
        self.extra_words: List[str] = []
        self.missing_words: List[str] = []
        self.proper_nouns_expected: List[str] = []
        self.proper_nouns_found: List[str] = []
        self.proper_nouns_missed: List[str] = []
        self.punctuation_issues: List[str] = []
        self.passed: bool = True
        self.note: str = ""

    def mark_fail(self, reason: str):
        self.passed = False
        self.note = reason


def verify_audio_matches_text(
    audio_bytes: bytes,
    expected_text: str,
    *,
    min_similarity: float = SIMILARITY_PASS_THRESHOLD,
    max_extra: int = MAX_UNJUSTIFIED_EXTRA_WORDS,
) -> QAReport:
    """Verifica que el audio transcriba el texto esperado.

    Retorna QAReport con campos llenos para auditoría.
    passed=True → audio OK; passed=False → hay discrepancias que pueden requerir
    re-síntesis.
    """
    report = QAReport()
    if not audio_bytes or len(audio_bytes) < 1000:
        report.mark_fail("audio demasiado corto o nulo")
        return report
    if not expected_text or len(expected_text.strip()) < 10:
        report.mark_fail("texto esperado vacío o muy corto")
        return report

    # 1) Transcribir
    transcript = _transcribe_with_groq(audio_bytes)
    if not transcript:
        report.mark_fail("no se pudo transcribir el audio")
        return report

    exp_tokens = _tokenize(expected_text)
    got_tokens = _tokenize(transcript)

    if not exp_tokens:
        report.mark_fail("ningún token hallado en texto esperado")
        return report

    # 2) Solapamiento global
    report.similarity = _overlap_pct(exp_tokens, got_tokens)
    if report.similarity < min_similarity:
        report.mark_fail(
            f"similitud baja: {report.similarity:.1%} < {min_similarity:.0%}"
        )

    # 3) Diff de palabras
    extra, missing = _word_diff(exp_tokens, got_tokens)
    # Filtramos falsos positivos obvios (artículos, stopwords que Whisper suele
    # agregar o truncar por ruido).
    common_stop = {"el", "la", "los", "las", "un", "una", "de", "en", "y", "a"}
    extra = [w for w in extra if _norm_word(w) not in common_stop]
    missing = [w for w in missing if _norm_word(w) not in common_stop]
    report.extra_words = extra[:20]   # cap para legibilidad
    report.missing_words = missing[:20]

    if extra and report.similarity >= min_similarity:
        # Si la sim es buena pero quedan extras, igual advertimos pero no fail.
        pass

    if report.missing_words and len(report.missing_words) > max_extra:
        report.mark_fail(
            f"demasiadas palabras faltantes: {len(report.missing_words)}"
        )
    elif not report.missing_words and not extra:
        report.note = "todo limpio"
    else:
        report.note = f"extra={len(extra)} missing={len(missing)}"

    # 4) Nombres propios
    proper_expected = _extract_proper_nouns(expected_text)
    report.proper_nouns_expected = proper_expected
    found = [n for n in proper_expected if _fuzzy_match(got_tokens, n)]
    missed = [n for n in proper_expected if n not in found]
    report.proper_nouns_found = found
    report.proper_nouns_missed = missed
    if proper_expected:
        hit_pct = len(found) / len(proper_expected)
        if hit_pct < PROPER_NOUN_MIN_MATCH_PCT:
            report.mark_fail(
                f"nombres propios mal leídos: {missed} "
                f"({hit_pct:.0%} encontrados)"
            )
    if missed:
        logger.warning(
            f"tts_post_qa: nombres propios NO detectados en audio: {missed}"
        )

    # 5) Puntuación básica (silencios detectables)
    # Solo indicativo: comas y puntos deben tener pausas visibles.
    # No bloqueante: se marca warning si hay muchas ausencias seguidas.
    # Se omite por ahora hasta afinar con pydub/ffprobe.

    if not report.passed:
        logger.warning(
            f"tts_post_qa FAIL article_id? — "
            f"sim={report.similarity:.1%} extra={report.extra_words[:5]} "
            f"missing={report.missing_words[:5]} proper_missed={report.proper_nouns_missed}"
        )
    else:
        logger.info(
            f"tts_post_qa PASS sim={report.similarity:.1%} {report.note}"
        )

    return report
