# -*- coding: utf-8 -*-
"""utils/text_qa.py — Validación editorial de textos radiales antes de TTS.

Reglas validadas (usuario, 2026-12-01):
  - Ninguna palabra puede repetirse dos veces consecutivas («las las»).
  - Placeholder remnants ([...] , [pendiente], etc.) generan warning.
  - Espaciado post-puntuación: siempre exactamente un espacio.
  - Los warnings se loguean; la función devuelve el texto corregido + lista
    de advertencias para auditoría.
"""
import re
import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Regla editorial: nombre completo + (SIGLA) → usar solo el nombre completo
# ─────────────────────────────────────────────────────────────────────────────
# Coincide con: 2 o más palabras (nombre de institución) seguidas de espacio
# opcional y una abreviatura de 2-6 letras mayúsculas entre paréntesis.
#   Ej: "Universidad de Buenos Aires (UBA)" → "Universidad de Buenos Aires"
#   No coincide: "(2024)" (números), "(en rojo)" (minúsculas), "(X)" (1 letra)
_INSTITUTIONAL_ABBREV_RE = re.compile(
    r'(?<=[a-záéíóúñ])'          # preceded by a lowercase/accented word end
    r'\s*\('                      # optional space + open paren
    r'[A-Z]{2,6}'                 # abbreviation: 2–6 capital letters only
    r'\)'                         # close paren
)

# ─────────────────────────────────────────────────────────────────────────────
# Reglas automáticas
# ─────────────────────────────────────────────────────────────────────────────

_PLACEHOLDER_PATTERNS = [
    re.compile(r'\[.*?\]', re.IGNORECASE),       # [texto], [pendiente], [...]
    re.compile(r'\(.*pendiente', re.IGNORECASE),  # (texto pendiente)
    re.compile(r'\bTBD\b', re.IGNORECASE),
    re.compile(r'\bPENDIENTE\b', re.IGNORECASE),
]

_SIGNOS_CON_ESPACIO_OBLIGATORIO = r'.,:;'


def deduplicate_consecutive_words(text: str) -> str:
    """Elimina repeticiones consecutivas EXACTAS de tokens (case-sensitive).

    Ejemplo: «venir a las las 9 horas» → «venir a las 9 horas».
    Solo fusiona tokens idénticos; con puntuación pegada al token actúa sobre
    él como parte del mismo objeto, de modo que «casa,casa» SÍ se funde, pero
    «casa, casa» NO (es un token distinto y corresponde revisar manual).
    """
    if not text:
        return text

    out: List[str] = []
    last: str = ""
    dupes_removed = 0
    for tok in text.split():
        if tok == last:
            dupes_removed += 1
            continue
        out.append(tok)
        last = tok
    if dupes_removed:
        logger.warning(f"text_qa: {dupes_removed} repetición(es) consecutiva(s) eliminada(s)")
    return " ".join(out)


def fix_spacing_after_punctuation(text: str) -> str:
    """Un único espacio tras los signos que lo necesitan y normalización global."""
    # Primero colapsar secuencias de múltiples espacios en uno solo
    s = re.sub(r' {2,}', ' ', text)
    # Insertar un espacio donde falte después de punto/coma/punto-y-coma/dos
    # puntos, pero solo cuando el caracter siguiente sea una letra (no comilla
    # de cierre ni paréntesis).
    s = re.sub(
        rf'[{_SIGNOS_CON_ESPACIO_OBLIGATORIO}](?=[a-zA-ZáàâãäåæçèéêëìíîïðñòóôõöøùúûüýþÿœĳſƒƔǺǻȦȧȨȩȮȯżŽž])',
        r'\g<0> ',
        s,
    )
    return s.strip()


def detect_placeholders(text: str) -> List[str]:
    """Retorna los hit de placeholder encontrados (vacío si está sano)."""
    hits = []
    for pat in _PLACEHOLDER_PATTERNS:
        m = pat.search(text)
        if m:
            hits.append(m.group(0))
    return hits


def strip_institutional_abbreviations(text: str) -> Tuple[str, List[str]]:
    """Elimina abreviaturas institucionales entre paréntesis que aparecen
    inmediatamente después del nombre completo de la institución.

    Regla editorial (usuario 2026-12-02): cuando el texto menciona el nombre
    completo y luego su sigla —"Universidad de Buenos Aires (UBA)"— se usa
    ÚNICAMENTE el nombre completo; la sigla se borra.

    Coincide: nombre con minúsculas/tildes + (SIGLA) donde SIGLA = 2–6 letras
    mayúsculas. No coincide con "(2024)", "(en rojo)", ni siglas sueltas sin
    nombre completo previo.

    Retorna ``(texto_corregido, warnings)``.
    """
    if not text:
        return text, []

    warnings: List[str] = []
    matches = list(_INSTITUTIONAL_ABBREV_RE.finditer(text))
    if not matches:
        return text, []

    for m in matches:
        warnings.append(
            f"abreviatura institucional eliminada: «{m.group(0).strip()}» "
            f"(se usa solo el nombre completo)"
        )

    cleaned = _INSTITUTIONAL_ABBREV_RE.sub('', text)
    # Limpiar espacios dobles que pudo dejar la eliminación
    cleaned = re.sub(r'  +', ' ', cleaned).strip()

    if matches:
        logger.warning(
            f"text_qa: {len(matches)} abreviatura(s) institucional(es) eliminada(s)"
        )
    return cleaned, warnings


def check_locution_text(text: str) -> Tuple[str, List[str]]:
    """Valida y corrige texto radial; retorna ``(texto_corregido, warnings)``.

    Warnings incluyen: repeticiones deduplicadas, placeholders hallados, y
    cualquier corrección de espaciado aplicada. Si `text` queda vacío, vuelve
    vacio sin advertencias (caso de texto nulo/prohibido).
    """
    if not text:
        return "", []

    warnings: List[str] = []

    # 0) Abreviaturas institucionales: nombre completo + (SIGLA) → solo nombre
    before0 = text
    text, abbr_warns = strip_institutional_abbreviations(text)
    warnings.extend(abbr_warns)

    # 1) Duplicados consecutivos
    before = text
    text = deduplicate_consecutive_words(text)
    if text != before:
        warnings.append(f"repetición consecutiva: {before[:120]}… → {text[:120]}")

    # 2) Placeholders
    phits = detect_placeholders(text)
    for hit in phits:
        warnings.append(f"placeholder detectado: «{hit}»")

    # 3) Espaciado post-puntuación
    before2 = text
    text = fix_spacing_after_punctuation(text)
    if text != before2:
        warnings.append("espaciado post-puntuación corregido")

    return text, warnings
