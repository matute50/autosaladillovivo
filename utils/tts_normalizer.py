"""
utils/tts_normalizer.py — Normalización fonética + validación previa a la síntesis
=================================================================================
Piso determinista del pipeline de Saladillo Vivo: garantiza que el texto que
llega a Gemini 3.8 TTS esté listo para leerse literalmente, sin siglas, sin
números crudos y sin símbolos, y que el JSON multipart cumpla el esquema.

NO hace deformaciones ortográficas (eso era del adaptador Edge/rioplatense):
el español bonaerense se escribe natural y el motor lo pronuncia.

Reglas aplicadas (en orden):
  1. Rutas y accesos: RN / RP / Ruta → "Ruta Nacional doscientos cinco"
  2. Instituciones locales: CURS, CESOP, etc.
  3. Abreviaturas de vía: Av. → Avenida
  4. Días y meses: Lun→Lunes, Ene→Enero, etc. (con desambiguación de "Mar")
  5. Toponimia con tilde: Cazon → Cazón, Alvarez de Toledo → Álvarez de Toledo
  6. URLs → "saladillo vivo punto com punto ar"
  6. Importes: $12.500.000 → "doce millones quinientos mil pesos"
  7. Porcentajes: 35% → "treinta y cinco por ciento"
  8. Fechas: 12/05 → "doce de mayo"
  9. Horarios: 19:30 → "siete y media de la tarde"
 10. Números sueltos → letras
 11. Etiquetas vocales: sólo las del whitelist, en inglés, máximo 2 por noticia

`validate_parts()` además chequea el esquema JSON del redactor (1 a 3 tramos,
style en inglés de 2 a 6 palabras, sin género/edad/procedencia).
"""
import os
import re
import json
import logging
from typing import Dict, List, Optional, Tuple

from constants.voice_directing import (
    ALLOWED_VOCAL_TAGS,
    MAX_VOCAL_TAGS_PER_NEWS,
    MAX_PARTS_PER_NEWS,
    MIN_PARTS_PER_NEWS,
    PART_MIN_WORDS,
    STYLE_FORBIDDEN_WORDS,
    STYLE_MAX_WORDS,
    STYLE_MIN_WORDS,
    STYLE_BOLETIN,
    STYLE_PRESETS,
    TRAMO_STYLE_SEQUENCE,
    SECTION_STYLE_KEYWORDS,
    VOCAL_TAG_TRANSLATIONS,
)

logger = logging.getLogger("TTSNormalizer")

# ─────────────────────────────────────────────────────────────────────────────
# Números a letras (español rioplatense)
# ─────────────────────────────────────────────────────────────────────────────

_UNITS = [
    "", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez",
    "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho",
    "diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro",
    "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve",
]
_TENS = ["", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
_HUNDREDS = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos",
             "seiscientos", "setecientos", "ochocientos", "novecientos"]
_MONTHS = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
           "septiembre", "octubre", "noviembre", "diciembre"]


def int_to_words(n: int) -> Optional[str]:
    """12500000 -> 'doce millones quinientos mil'. None si está fuera de rango."""
    if n < 0:
        w = int_to_words(-n)
        return f"menos {w}" if w else None
    if n < 30:
        return _UNITS[n]
    if n < 100:
        t, u = divmod(n, 10)
        return _TENS[t] + (f" y {_UNITS[u]}" if u else "")
    if n == 100:
        return "cien"
    if n < 1000:
        return " ".join(_hundreds_parts(n))
    if n < 1_000_000:
        mil, rest = divmod(n, 1000)
        parts = ["mil" if mil == 1 else f"{int_to_words(mil)} mil"]
        if rest:
            tail = int_to_words(rest)
            if not tail:
                return None
            parts.append(tail)
        return " ".join(parts)
    if n < 1_000_000_000:
        mill, rest = divmod(n, 1_000_000)
        parts = ["un millón" if mill == 1 else f"{int_to_words(mill)} millones"]
        if rest:
            tail = int_to_words(rest)
            if not tail:
                return None
            parts.append(tail)
        return " ".join(parts)
    return None


def _hundreds_parts(n: int) -> List[str]:
    h, r = divmod(n, 100)
    parts = []
    if h == 1:
        parts.append("ciento")
    elif h > 1:
        parts.append(_HUNDREDS[h])
    if r:
        if r < 30:
            parts.append(_UNITS[r])
        else:
            parts.append(int_to_words(r))
    return parts


# ─────────────────────────────────────────────────────────────────────────────
# Tablas locales
# ─────────────────────────────────────────────────────────────────────────────

# Toponimia de Saladillo: siempre con tilde y nombre completo
TOPONYMS = {
    "cazon": "Cazón",
    "cazón": "Cazón",
    "alvarez de toledo": "Álvarez de Toledo",
    "álvarez de toledo": "Álvarez de Toledo",
    "del carril": "Del Carril",
    "polvaredas": "Polvaredas",
    "ordoqui": "Ordoqui",
    "los cristo": "Los Cristos",
}

# Instituciones: (expansión al primer mention, forma corta para el resto)
INSTITUTIONS = {
    "curs": ("el Centro Universitario Regional Saladillo", "el Curs"),
    "cesop": ("el Cesop", "Cesop"),
    "ces": ("la Cooperativa Eléctrica de Saladillo", "la CES"),
    "frs": ("el Frigorífico Regional Saladillo", "el FRS"),
    "lfs": ("la Liga de Fútbol de Saladillo", "la Liga"),
    "uba": ("la Universidad de Buenos Aires", "la UBA"),
}

# URLs → forma hablada
SPOKEN_URLS = {
    "saladillovivo.com.ar": "saladillo vivo punto com punto ar",
    "www.saladillovivo.com.ar": "saladillo vivo punto com punto ar",
    "saladillovivo.com": "saladillo vivo punto com",
}

# Siglas que NUNCA deben quedar crudas en el audio
SIGLAS_OBLIGATORIAS = {"RN", "RP", "CURS", "CESOP", "AV", "DNI", "TEL"}

# Abreviaturas de días de la semana (sin tilde para matching) → nombre completo
_DAYS_ABBR = {
    "lun": "Lunes",
    "mar": "Martes",
    "mie": "Miércoles",
    "mier": "Miércoles",
    "jue": "Jueves",
    "vie": "Viernes",
    "sab": "Sábado",
    "dom": "Domingo",
}
# Mapeo inverso para detectar contexto de fecha (Mar→Marzo en fechas)
_DAYS_FOR_ABBR = {v.lower(): k for k, v in _DAYS_ABBR.items()}

# Abreviaturas de meses → nombre completo
_MONTHS_ABBR = {
    "ene": "Enero",
    "feb": "Febrero",
    "marzo": "Marzo",  # forma extendida por si ya viene completa
    "abr": "Abril",
    "may": "Mayo",
    "jun": "Junio",
    "jul": "Julio",
    "ago": "Agosto",
    "set": "Septiembre",
    "oct": "Octubre",
    "nov": "Noviembre",
    "dic": "Diciembre",
}

# Siglas aceptables tal cual (no se auditan)
SIGLAS_PERMITIDAS = {"IPA"}

# Prefijos geográficos prohibidos en speech_metadata.style
GEO_PREFIXES = ("argentin", "bonaerens", "rioplatens", "cordob", "portenh", "porten",
                "uruguaya", "chilen", "brasile", "paraguaya", "mexican", "latinomerica")

def _expand_days(text: str) -> str:
    """Lun → Lunes, Mar → Martes (salvo contexto de fecha), etc."""
    def _day_repl(m):
        raw = m.group(0).lower()
        return _DAYS_ABBR.get(raw, m.group(0))
    return re.sub(r"\b(Lun|Mar|Mié|mier|Jue|Vie|Sáb|Dom)\b", _day_repl, text, flags=re.I)


def _expand_months(text: str) -> str:
    """Ene → Enero, Feb → Febrero, Mar → Marzo (en contextos de fecha), etc."""

    # Casos tipo "del Ene" / "Enero/Ene" con posible artículo previo
    def _month_repl(m):
        raw = (m.group(2) or "").lower()
        full = _MONTHS_ABBR.get(raw)
        if not full:
            return m.group(0)
        prefix = m.group(1) or ""
        return f"{prefix} {full}".strip()

    out = re.sub(r"\b(del|de|en|al)?\s*(Ene|Feb|Mar|Abr|May|Jun|Jul|Ago|Set|Oct|Nov|Dic)\b",
                 _month_repl, text, flags=re.I)

    # "Mar" ambiguo: si va seguido de año o en lista de meses → Marzo; si va solo después de número/día → Martes
    def _mar_disambig(m):
        prefix = m.group(1) or ""
        suffix = m.group(3) or ""
        # Si sigue un dígito o año, es marzo
        if re.search(r"\d", suffix):
            return f"{prefix}Marzo{suffix}".rstrip()
        # Si viene antes de una coma y después hay otro mes o año, es marzo
        if "," in suffix or "20" in suffix or "19" in suffix:
            return f"{prefix}Marzo{suffix}".rstrip()
        return m.group(0)

    out = re.sub(r"\b(del|de|en|al)?\s*(Mar)\s*(\S*)", _mar_disambig, out, flags=re.I)
    return out

_ROUTE_PREFIX_RE = re.compile(r"\b(?:R\.?\s*N\.?|RN)\s*(?P<num>\d{1,4})\b", re.IGNORECASE)
_ROUTE_PROV_RE = re.compile(r"\b(?:R\.?\s*P\.?|RP)\s*(?P<num>\d{1,4})\b", re.IGNORECASE)
_RUTA_NUM_RE = re.compile(r"\bRuta\s+(Nacional|Provincial)?\s*(?P<num>\d{1,4})\b", re.IGNORECASE)
_AV_RE = re.compile(r"\bAv(?:da\.?|\.?)\s+(?=[A-ZÁÉÍÓÚÑ])")
_URL_RE = re.compile(r"https?://\S+|www\.[^\s,;)]+", re.IGNORECASE)
_BARE_DOMAIN_RE = re.compile(
    r"\b[a-z0-9][a-z0-9-]*(?:\.(?:com|net|org|ar|gov|info|edu)(?:\.ar)?)\b", re.IGNORECASE)
_KM_RE = re.compile(r"\bkm\.?\s*(?P<num>\d{1,4})\b", re.IGNORECASE)
_MONEY_RE = re.compile(r"\$\s*(?P<num>\d{1,3}(?:\.\d{3})+|\d+)(?:\s*(?P<moneda>pesos|pesos\s?ur|ARS|u\s?\$))?", re.IGNORECASE)
_PERCENT_RE = re.compile(r"(?P<num>\d{1,4}(?:\.\d{1,2})?)\s*%")
_DATE_RE = re.compile(r"\b(?P<d>\d{1,2})[/](?P<m>\d{1,2})(?:[/](?P<y>\d{2,4}))?\b")
_TIME_RE = re.compile(r"\b(?P<h>\d{1,2}):(?P<min>\d{2})\b(?P<suffix>\s*(?:a\.?m\.?|p\.?m\.?|hs\.?|horas))?", re.IGNORECASE)
_NUMBER_RE = re.compile(r"(?<![\d/:\$])(?P<num>\d{1,3}(?:\.\d{3})+|\d{1,6})(?![\d/:\$.])")
_TAG_RE = re.compile(r"<\s*([A-Za-zÁ-Úá-úñÑ ]{2,24})\s*>")
_STAGE_DIR_RE = re.compile(r"\((?P<t>[^()]{1,60})\)")

_WORDS_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]+")


def _strip_accents(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _num_group(match: str) -> Optional[int]:
    """'12.500.000' -> 12500000 ; '35' -> 35 ; '1,5' -> None (decimales se auditan)."""
    cleaned = match.replace(".", "")
    if not cleaned.isdigit():
        return None
    return int(cleaned)


def _time_to_words(hour: int, minute: int, explicit_pm: bool = False) -> str:
    """19:30 -> 'siete y media de la tarde'."""
    if hour > 23 or minute > 59:
        return f"{int_to_words(hour) or hour} {int_to_words(minute) or minute}"
    if explicit_pm and hour <= 12:
        hour += 12
    h_word = int_to_words(hour % 12 if hour % 12 else 12)
    if minute == 0:
        if hour == 0:
            return "la medianoche"
        if hour == 12:
            return "el mediodía"
        base = "la una" if h_word == "una" else f"las {h_word}"
    elif minute == 30:
        base = f"{h_word} y media"
    elif minute == 15:
        base = f"{h_word} y cuarto"
    elif minute == 45:
        nxt = int_to_words((hour % 12) + 1 if (hour % 12) + 1 != 13 else 1)
        return f"menos cuarto {nxt}"
    else:
        hw = int_to_words(hour)
        mw = int_to_words(minute)
        return f"las {hw} con {mw} minutos" if hw else f"{hour} {minute}"

    if 5 <= hour < 12:
        moment = "de la mañana"
    elif 12 <= hour < 13:
        moment = "de mediodía" if minute == 0 else "de la tarde"
    elif 13 <= hour < 20:
        moment = "de la tarde"
    elif 20 <= hour < 24:
        moment = "de la noche"
    else:
        moment = "de la madrugada"
    return f"{base} {moment}"


def normalize_text(text: str, expand_first_mention: bool = True) -> str:
    """Texto 100 % listo para leer en voz alta (idempotente)."""
    if not text:
        return ""
    out = text

    # 1) Rutas
    def _ruta(kind: str, num: int) -> str:
        w = int_to_words(num)
        return f"Ruta {kind} {w}" if w else f"Ruta {kind} {num}"

    def _ruta_repl(m, kind):
        n = int(m.group("num"))
        return _ruta(kind, n)

    out = _RUTA_NUM_RE.sub(lambda m: _ruta_repl(m, (m.group(1) or "Nacional").title()), out)
    out = _ROUTE_PREFIX_RE.sub(lambda m: _ruta_repl(m, "Nacional"), out)
    out = _ROUTE_PROV_RE.sub(lambda m: _ruta_repl(m, "Provincial"), out)

    # 2) Instituciones locales
    for key, (full, short) in INSTITUTIONS.items():
        pattern = re.compile(r"\b" + re.escape(key).upper() + r"\b")
        if not pattern.search(out):
            continue
        state = {"first": True}

        def _inst_repl(m, full=full, short=short, state=state):
            before = out[:m.start()].rstrip()
            replacement = full if (state["first"] and expand_first_mention) else short
            # si ya viene con artículo delante, no duplicar "el"
            if replacement.startswith("el ") and re.search(r"\b(el|la|un|una|en|del|desde|al)$",
                                                           before, re.IGNORECASE):
                replacement = replacement[3:]
            state["first"] = False
            return replacement

        out = pattern.sub(_inst_repl, out)

    # 3) Abreviaturas de vía
    out = _AV_RE.sub("Avenida ", out)

    # 4) Abreviaturas de días y meses
    out = _expand_days(out)
    out = _expand_months(out)

    # 5) Toponimia
    def _top_repl(m):
        key = _strip_accents(m.group(0).lower())
        return TOPONYMS.get(key, m.group(0))

    for topon in TOPONYMS:
        pattern = re.compile(
            r"\b" + r"\s+".join(re.escape(w) for w in _strip_accents(topon).lower().split()) + r"\b",
            re.IGNORECASE,
        )
        out = pattern.sub(_top_repl, out)

    # 5) URLs y dominios (forma hablada)
    def _url_repl(m):
        raw = m.group(0).rstrip(".,;:)")
        low = _strip_accents(raw.lower())
        for known, spoken in SPOKEN_URLS.items():
            if known in low:
                return spoken
        body = re.sub(r"^https?://", "", low)
        body = re.sub(r"^www\.", "", body)
        body = re.sub(r"[/?#].*$", "", body)
        return body.replace(".", " punto ").replace("-", " ").strip()

    out = _URL_RE.sub(_url_repl, out)
    out = _BARE_DOMAIN_RE.sub(_url_repl, out)

    # 5b) Kilómetros de ruta
    def _km_repl(m):
        w = int_to_words(int(m.group("num")))
        return f"kilómetro {w}" if w else m.group(0)

    out = _KM_RE.sub(_km_repl, out)

    # 6) Importes
    def _money_repl(m):
        n = _num_group(m.group("num"))
        if n is None:
            return m.group(0)
        w = int_to_words(n)
        if not w:
            return m.group(0)
        tail = (m.group(0)[m.end(0) - m.start(0):] or "")
        following = out[m.end():m.end() + 12].lower()
        if "peso" in following or "ARS" in (m.group("moneda") or "").upper():
            return w
        return f"{w} pesos"

    out = _MONEY_RE.sub(_money_repl, out)

    # 7) Porcentajes
    def _pct_repl(m):
        raw = m.group("num")
        if "." in raw:
            entero, dec = raw.split(".")
            we, wd = int_to_words(int(entero)), int_to_words(int(dec))
            if not we or not wd:
                return m.group(0)
            return f"{we} con {wd} por ciento"
        w = int_to_words(int(raw))
        return f"{w} por ciento" if w else m.group(0)

    out = _PERCENT_RE.sub(_pct_repl, out)

    # 8) Fechas
    def _date_repl(m):
        d, mo = int(m.group("d")), int(m.group("m"))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            return m.group(0)
        parts = [f"{int_to_words(d)} de {_MONTHS[mo]}"]
        if m.group("y"):
            y = int(m.group("y"))
            yw = int_to_words(y)
            if yw:
                parts.append(f"de {yw}")
        return " ".join(parts)

    out = _DATE_RE.sub(_date_repl, out)

    # 9) Horarios
    def _time_repl(m):
        suffix = (m.group("suffix") or "").lower()
        explicit_pm = "p.m" in suffix or "pm" in suffix
        return _time_to_words(int(m.group("h")), int(m.group("min")), explicit_pm)

    out = _TIME_RE.sub(_time_repl, out)

    # 10) Números sueltos restantes
    def _number_repl(m):
        n = _num_group(m.group("num"))
        if n is None:
            return m.group(0)
        w = int_to_words(n)
        return w if w else m.group(0)

    out = _NUMBER_RE.sub(_number_repl, out)

    # 11) Etiquetas vocales
    out = normalize_vocal_tags(out)

    # Limpieza final de espacios
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    return out.strip()


def normalize_vocal_tags(text: str, max_tags: int = MAX_VOCAL_TAGS_PER_NEWS) -> str:
    """Sólo etiquetas del whitelist, en inglés, máximo 2 por noticia."""
    used: List[str] = []

    def _tag_repl(m):
        raw = _strip_accents(m.group(1).strip().lower())
        if raw in ALLOWED_VOCAL_TAGS:
            if len(used) < max_tags:
                used.append(raw)
                return f"<{raw}>"
            return ""  # exceso: se descarta
        translated = VOCAL_TAG_TRANSLATIONS.get(raw)
        if translated and translated in ALLOWED_VOCAL_TAGS:
            if len(used) < max_tags:
                used.append(translated)
                return f"<{translated}>"
            return ""
        logger.debug(f"Tag no permitida descartada: {m.group(0)!r}")
        return ""

    out = _TAG_RE.sub(_tag_repl, text)

    # Acotaciones actorales "(...)" → se eliminan (todo texto se lee literal)
    def _stage_repl(m):
        inner = _strip_accents(m.group("t").strip().lower())
        if inner in VOCAL_TAG_TRANSLATIONS:
            tag = VOCAL_TAG_TRANSLATIONS[inner]
            if tag in ALLOWED_VOCAL_TAGS and len(used) < max_tags:
                used.append(tag)
                return f"<{tag}>"
        if any(k in inner for k in ("pausa", "risa", "rie", "sonrie", "respir", "suspir",
                                    "enfasis", "énfasis", "subraya", "enfatiza", "tono",
                                    "entonad", "volumen", "suave", "fuerte", "dramat",
                                    "ironic", "sonrisa", "llanto", "llora", "musical",
                                    "aside", "whisper", "masculla", "exclama", "aplaude",
                                    "laughing", "gravemente", "calma", "efecto sonoro")):
            return ""
        return m.group(0)

    out = _STAGE_DIR_RE.sub(_stage_repl, out)
    out = re.sub(r"\s{2,}", " ", out)
    return out.strip()


_TRAILING_TAGS_RE = re.compile(r"(?:(?:\[[^\]\n]{1,20}\]|<[^>\n]{1,40}>)\s*)+$")


def ensure_closing_punctuation(text: str) -> str:
    """Cierra cada tramo con signo oracional (. ! ? …), insertándolo antes de
    cualquier etiqueta vocal final.

    Por qué: el redactor suele dejar el final de cada narracion_part sin punto
    y el join de tramos produce costuras run-on ("…de camiones La norma
    actual…"). Gemini 3.8 infiere cadencia y descenso tonal de la puntuación:
    sin punto final no hay cierre de entonación ni respiración entre tramos.
    """
    s = text.rstrip()
    if not s:
        return s
    tail = ""
    m = _TRAILING_TAGS_RE.search(s)
    if m:
        tail = s[m.start():].strip()
        s = s[:m.start()].rstrip()
    if not s:
        return text.strip()
    if not s.endswith((".", "!", "?", "…")):
        cerrado = re.sub(r"[,;:]+$", ".", s)
        s = cerrado if cerrado != s else s + "."
    return f"{s}{tail}"


# ─────────────────────────────────────────────────────────────────────────────
# Auditoría y validación de esquema
# ─────────────────────────────────────────────────────────────────────────────

def audit_text(text: str) -> List[str]:
    """Problemas que NO deberían llegar a la API. Vacío = texto limpio."""
    problemas: List[str] = []
    if not text:
        return ["texto vacío"]

    for m in _TAG_RE.finditer(text):
        raw = _strip_accents(m.group(1).strip().lower())
        if raw not in ALLOWED_VOCAL_TAGS:
            problemas.append(f"tag vocal no permitida: {m.group(0)}")

    if re.search(r"https?://|www\.", text, re.IGNORECASE):
        problemas.append("URL sin normalizar")
    if "$" in text:
        problemas.append("símbolo $ sin normalizar")
    if re.search(r"\d\s*%", text):
        problemas.append("porcentaje sin normalizar")
    if _TIME_RE.search(text):
        problemas.append("horario sin normalizar")
    for m in _NUMBER_RE.finditer(text):
        problemas.append(f"número sin normalizar: {m.group('num')}")
        break
    for token in re.findall(r"\b[A-Z]{2,}\b", text):
        if token in SIGLAS_PERMITIDAS:
            continue
        if token in SIGLAS_OBLIGATORIAS:
            problemas.append(f"sigla sin desglosar: {token}")
    residual = _TAG_RE.sub(
        lambda m: "" if _strip_accents(m.group(1).strip().lower()) in ALLOWED_VOCAL_TAGS else m.group(0),
        text,
    )
    if "<" in residual or ">" in residual:
        problemas.append("corchetes angulares desbalanceados")
    if _STAGE_DIR_RE.search(text):
        problemas.append("acotación actoral en el texto")
    return problemas


def audit_style(style: str) -> List[str]:
    """El style debe ser inglés breve (2 a 6 palabras), sólo actitud y ritmo."""
    problemas: List[str] = []
    if not style or not isinstance(style, str):
        return ["speech_metadata.style ausente"]
    words = re.findall(r"[A-Za-z]+", style)
    if len(words) < STYLE_MIN_WORDS:
        problemas.append(f"style muy corto ({len(words)} palabras): {style!r}")
    if len(words) > STYLE_MAX_WORDS:
        problemas.append(f"style extenso ({len(words)} palabras): {style!r}")
    low = [w.lower() for w in words]
    hit = [w for w in low if w in STYLE_FORBIDDEN_WORDS]
    hit += [w for w in low if w.startswith(GEO_PREFIXES)]
    if hit:
        problemas.append(f"style describe identidad/metainstrucción ({', '.join(sorted(set(hit)))}): {style!r}")
    acentuada = re.search(r"[áéíóúñÁÉÍÓÚÑ]", style)
    if acentuada:
        problemas.append(f"style no está en inglés: {style!r}")
    return problemas


def style_for_section(section: str, tono: str = "", index: int = 0) -> str:
    """Preset de estilo según sección/tono y tramo (fallback determinista)."""
    key = _strip_accents(f"{section} {tono}".lower())
    chosen = None
    for preset_name, keywords in SECTION_STYLE_KEYWORDS.items():
        if any(_strip_accents(k) in key for k in keywords):
            chosen = STYLE_PRESETS[preset_name]
            break
    base = chosen or TRAMO_STYLE_SEQUENCE[min(index, len(TRAMO_STYLE_SEQUENCE) - 1)]
    return base


def validate_parts(parts: List[Dict], *, strict: bool = True,
                   section: str = "", tono: str = "") -> Tuple[List[Dict], List[str]]:
    """Valida y sanea el arreglo multipart del redactor.

    Devuelve (partes_limpias, problemas). Si strict=True y quedan problemas
    bloqueantes, partes_limpias viene vacío: el caller no debe llamar a la API.
    """
    problemas: List[str] = []
    limpia: List[Dict] = []

    if not isinstance(parts, list) or not parts:
        return [], ["narration_parts no es un arreglo no vacío"]

    if len(parts) > MAX_PARTS_PER_NEWS:
        problemas.append(f"{len(parts)} tramos (máximo {MAX_PARTS_PER_NEWS}): se recorta")
        parts = parts[:MAX_PARTS_PER_NEWS]

    total_tags = 0
    for i, part in enumerate(parts):
        if not isinstance(part, dict):
            problemas.append(f"tramo {i + 1}: no es un objeto JSON")
            continue
        text = str(part.get("text", "")).strip()
        if not text:
            problemas.append(f"tramo {i + 1}: text vacío")
            continue

        meta = part.get("speech_metadata") or {}
        if not isinstance(meta, dict):
            problemas.append(f"tramo {i + 1}: speech_metadata no es un objeto")
            meta = {}
        style = str(meta.get("style", "")).strip()
        style_problemas = audit_style(style)
        for p in style_problemas:
            problemas.append(f"tramo {i + 1}: {p}")
        if style_problemas:
            style = style_for_section(section, tono, index=i)

        norm = ensure_closing_punctuation(normalize_text(text))
        tag_count = len(_TAG_RE.findall(norm))
        total_tags += tag_count
        text_problemas = audit_text(norm)
        for p in text_problemas:
            problemas.append(f"tramo {i + 1}: {p}")

        words = len(_WORDS_RE.findall(norm))
        if words < PART_MIN_WORDS and len(parts) > 1:
            problemas.append(f"tramo {i + 1}: {words} palabras (mínimo {PART_MIN_WORDS})")

        limpia.append({
            "text": norm,
            "speech_metadata": {"style": style},
        })

    if total_tags > MAX_VOCAL_TAGS_PER_NEWS:
        problemas.append(f"{total_tags} etiquetas vocales en la noticia (máximo {MAX_VOCAL_TAGS_PER_NEWS})")

    bloqueantes = [p for p in problemas if "mínimo" not in p and "etiquetas vocales" not in p]
    if strict and bloqueantes:
        return [], problemas
    return limpia, problemas


def repair_parts(parts: List[Dict], *, section: str = "", tono: str = "") -> Tuple[List[Dict], List[str]]:
    """Sanea la carga útil SIN rechazarla: el gate de QA no puede cambiar el motor de voz.

    Diferencia con validate_parts(strict=True): acá ningún problema vetoa la síntesis.
    - style ausente o inválido -> preset determinista de sección (style_for_section).
    - acotaciones actorales / tags no permitidas -> se borran del texto hablado.
    - se devuelve [] únicamente cuando no queda NADA que leer en voz alta.

    Devuelve (partes_limpias, avisos): los avisos se loguean para QA, no bloquean.
    """
    limpia, avisos = validate_parts(parts, strict=False, section=section, tono=tono)
    out: List[Dict] = []

    for idx, part in enumerate(limpia):
        text = str(part.get("text", ""))
        # tags vocales no permitidas y acotaciones que normalize_text no traduce:
        # van en "style", nunca en "text" (todo lo que llega a "text" se lee literal).
        # Las whitelisted se PROTEGEN con placeholders porque el strip de [<>] de
        # abajo les sacaría los ángulos y "short pause" viajaría leído literal.
        kept_tags: List[str] = []
        def _keep_allowed_tag(m: re.Match) -> str:
            if _strip_accents(m.group(1).strip().lower()) in ALLOWED_VOCAL_TAGS:
                kept_tags.append(m.group(0))
                return f"__VKEEP{len(kept_tags) - 1}__"
            return ""
        text = _TAG_RE.sub(_keep_allowed_tag, text)
        text = _STAGE_DIR_RE.sub("", text)
        text = re.sub(r"[<>]", "", text)
        for _i, _tag in enumerate(kept_tags):
            text = text.replace(f"__VKEEP{_i}__", _tag)
        text = re.sub(r"\s{2,}", " ", text).strip()
        if not text:
            avisos.append(f"tramo {idx + 1}: descartado en repair (sin texto sintetizable)")
            continue

        meta = part.get("speech_metadata") or {}
        style = str(meta.get("style", "")).strip() if isinstance(meta, dict) else ""
        style_problemas = audit_style(style)
        if style_problemas:
            style = style_for_section(section, tono, index=len(out))
        # el sub de tags pudo dejar el tramo sin cierre si la etiqueta vetada
        # estaba pegada al final: garantizar punto antes de sintetizar
        out.append({"text": ensure_closing_punctuation(text), "speech_metadata": {"style": style}})

    return out, avisos


def resolve_article_parts(article: Dict) -> Optional[List[Dict]]:
    """Lee los tramos narrativos de un artículo (dict del orquestrador o fila DB).

    Prioridad:
      1) 'narracion_parts' — flujo en vivo del orquestrador (ya validados por el rewriter).
      2) 'body_voice_tuning' — tramos persistidos por storage_agent como string JSON
         [{"text": "...", "style": "..."}] (columna existente de la tabla articles).
    Devuelve None si no hay tramos válidos: el caller mantiene la síntesis mono.
    """
    if not isinstance(article, dict):
        return None

    raw = article.get("narracion_parts")
    if isinstance(raw, list):
        parts = [p for p in raw if isinstance(p, dict) and str(p.get("text", "")).strip()]
        if parts:
            return parts

    raw = article.get("body_voice_tuning")
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return None
    if isinstance(raw, list):
        out: List[Dict] = []
        for p in raw:
            if not isinstance(p, dict):
                continue
            text = str(p.get("text", "")).strip()
            if not text:
                continue
            style = str(p.get("style") or (p.get("speech_metadata") or {}).get("style") or "")
            out.append({"text": text, "speech_metadata": {"style": style}})
        if out:
            return out
    return None


def normalize_parts(parts: List[Dict]) -> List[Dict]:
    """Normaliza el texto de cada tramo sin validar el esquema (uso interno del TTS)."""
    out: List[Dict] = []
    for part in parts or []:
        if not isinstance(part, dict):
            continue
        text = str(part.get("text", "")).strip()
        if not text:
            continue
        meta = part.get("speech_metadata") or {}
        style = str(meta.get("style", "")).strip() if isinstance(meta, dict) else ""
        out.append({
            "text": ensure_closing_punctuation(normalize_text(text)),
            "speech_metadata": {"style": style or STYLE_BOLETIN},
        })
    return out


def build_parts_from_text(text: str, section: str = "", tono: str = "") -> List[Dict]:
    """Fallback: arma el arreglo multipart a partir de texto plano del redactor.

    Parte el texto por oraciones en 2 o 3 tramos equilibrados (cada tramo cuidando
    el mínimo de palabras) y asigna el estilo de sección según la progresión
    gancho -> desarrollo -> cierre. Se usa cuando el LLM devuelve sólo "contenido"
    o cuando narracion_parts viene sucio.
    """
    limpio = normalize_text((text or "").strip())
    if not limpio:
        return []

    oraciones = [o.strip() for o in re.split(r"(?<=[.!?])\s+", limpio) if o.strip()]
    if len(oraciones) <= 1:
        return [{
            "text": ensure_closing_punctuation(limpio),
            "speech_metadata": {"style": style_for_section(section, tono, 0)},
        }]

    n_objetivo = 3 if len(oraciones) >= 5 else 2
    palabras = [len(_WORDS_RE.findall(o)) or 1 for o in oraciones]
    total = sum(palabras)
    target = max(PART_MIN_WORDS, total // n_objetivo)

    bloques: List[List[str]] = []
    actual: List[str] = []
    acum = 0
    for oracion, pw in zip(oraciones, palabras):
        actual.append(oracion)
        acum += pw
        if acum >= target and len(bloques) < n_objetivo - 1:
            bloques.append(actual)
            actual, acum = [], 0
    if actual:
        bloques.append(actual)

    # Tramos muy cortos se absorben en el anterior (un corte a mitad de frase suena mal)
    merged: List[List[str]] = []
    for bloque in bloques:
        cuenta = sum(len(_WORDS_RE.findall(o)) or 1 for o in bloque)
        if merged and cuenta < PART_MIN_WORDS:
            merged[-1].extend(bloque)
        else:
            merged.append(bloque)
    if len(merged) > MAX_PARTS_PER_NEWS:  # fusionar el sobrante en el último
        merged[MAX_PARTS_PER_NEWS - 1] = [
            o for grupo in merged[MAX_PARTS_PER_NEWS - 1:] for o in grupo
        ]

    return [
        {
            "text": ensure_closing_punctuation(" ".join(bloque).strip()),
            "speech_metadata": {"style": style_for_section(section, tono, i)},
        }
        for i, bloque in enumerate(merged)
    ]
