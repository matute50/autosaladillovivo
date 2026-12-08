"""
constants/voice_directing.py — Dirección vocal de tres niveles (Gemini 3.8 TTS)
==============================================================================
Arquitectura de dirección vocal de Saladillo Vivo para saladillovivo.com.ar.

NIVEL 1 — IDENTIDAD (Voice Design, casteada UNA SOLA VEZ)
    Dos arquetipos persistentes creados vía Voice Design type="prompted" y
    guardados por su voice_id en data/voice_cast.json. En cada petición de
    audio SOLO se envía el voice_id: NUNCA se reenvían descripciones físicas,
    de edad o de acento (eso es lo que produce voice drift).

NIVEL 2 — ESTILO SOSTENIDO (speech_metadata.style por tramo)
    Directiva corta en INGLÉS de 2 a 5 palabras, enfocada sólo en actitud y
    ritmo. Prohibido género, edad, procedencia o metainstrucciones.

NIVEL 3 — PROSODIA EN EL TEXTO
    Puntuación respiratoria, MAYÚSULAS de golpe de tensión y ráfagas vocales
    no verbales inline (etiquetas en inglés, entre corchetes angulares).

Este módulo es la única fuente de verdad: lo consumen el redactor de libretos
(agents/ai_rewriter_agent.py), el normalizador (utils/tts_normalizer.py) y el
cliente TTS (utils/gemini_tts_rotator.py).
"""
import re

# ─────────────────────────────────────────────────────────────────────────────
# NIVEL 1 — CASTING PERSISTENTE
# ─────────────────────────────────────────────────────────────────────────────

ROLE_CONDUCTOR = "conductor"
ROLE_COCONDUCTOR = "coconductor"
ROLES = (ROLE_CONDUCTOR, ROLE_COCONDUCTOR)

# voice_id se guarda por key/slot en data/voice_cast.json.
# prebuilt_fallback sólo se usa si el cast todavía no fue creado (arranque).
VOICE_ARCHETYPES = {
    ROLE_CONDUCTOR: {
        "display_name": "Conductor Principal Saladillo Vivo",
        "gender": "male",
        "language_code": "es-AR",
        # Fallback inicial (prebuilt) mientras no exista el voice_id casteado
        "prebuilt_fallback": "kore",
        # Fallback de motores alternativos (Rime / Edge) manteniendo el registro
        "rime_fallback": "cielo",
        "edge_fallback": "es-AR-TomasNeural",
        "prompt": (
            "Locutor profesional de noticias, masculino, de aproximadamente 42 años, "
            "nativo de la provincia de Buenos Aires, Argentina. Voz de barítono con "
            "resonancia cálida de pecho, articulación nítida, dicción asertiva y "
            "cadencia mesurada característica de los informativos radiales y "
            "televisivos de la región pampeana. Modulación natural del español "
            "bonaerense sin modismos exagerados, transmitiendo serenidad, autoridad "
            "periodística y empatía comunitaria."
        ),
    },
    ROLE_COCONDUCTOR: {
        "display_name": "Coconductora Saladillo Vivo",
        "gender": "female",
        "language_code": "es-AR",
        "prebuilt_fallback": "algenib",
        "rime_fallback": "abril",
        "edge_fallback": "es-AR-ElenaNeural",
        "prompt": (
            "Periodista de exteriores y coconductora, femenina, de 34 años, oriunda "
            "de la provincia de Buenos Aires. Registro mezzosoprano brillante y "
            "dinámico, dicción impecable y ritmo informativo ágil. Tono despierto, "
            "directo y curioso, propio de cronistas que transmiten en vivo desde la "
            "calle o dialogan en piso sobre actualidad, cultura y comunidad."
        ),
    },
}

# Modelos TTS (configurables por env; se declaran acá como default del pipeline)
TTS_MODEL_DEFAULT = "gemini-3.8-flash-tts"          # noticias principales
TTS_LITE_MODEL_DEFAULT = "gemini-3.8-flash-lite-tts"  # cables breves / reportes automáticos

# Cuota real observada en free tier: 10 requests/día por key para el modelo full
TTS_DAILY_LIMIT_DEFAULT = 10

# ─────────────────────────────────────────────────────────────────────────────
# NIVEL 2 — ESTILOS SOSTENIDOS POR SECCIÓN / TRAMO
# ─────────────────────────────────────────────────────────────────────────────

STYLE_BOLETIN = "formal news broadcast, authoritative, clear diction"
STYLE_ALERTA = "urgent breaking news, alert, rapid pacing"
STYLE_COMUNITARIA = "warm, empathetic, conversational cadence"
STYLE_RURAL = "composed, analytical, measured pacing"
STYLE_CIERRE = "calm, reassuring civic guidance, clear cadence"
STYLE_SERVICIO = "friendly, warm vocal smile, relaxed delivery"

STYLE_PRESETS = {
    "boletin": STYLE_BOLETIN,
    "alerta": STYLE_ALERTA,
    "comunitaria": STYLE_COMUNITARIA,
    "rural": STYLE_RURAL,
    "cierre": STYLE_CIERRE,
    "servicio": STYLE_SERVICIO,
}

# Palabras disparadoras para elegir preset según la sección/tono de la noticia
SECTION_STYLE_KEYWORDS = {
    "alerta": ("último momento", "ultimo momento", "alerta", "urgente", "accidente",
               "incidente", "incendio", "tormenta", "corte", "interrupción", "interrupcion",
               "desalojo", "desapareci"),
    "comunitaria": ("comunitari", "vecin", "festejo", "festival", "cultura", "social",
                    "cumpleaños", "cumpleanos", "homenaje", "muestra", "taller", "barrio"),
    "rural": ("rural", "campo", "agro", "cosecha", "producción", "produccion", "ganader",
              "tamber", "económic", "economic", "presupuesto", "obra", "licitación", "licitacion"),
    "cierre": ("efemérid", "efemerid", "clima", "tiempo", "servicio", "turno", "farmacia",
               "reloj", "collectiv", "colectiv", "recordatorio"),
}

# Progresión emocional por defecto cuando el redactor no especifica estilos
TRAMO_STYLE_SEQUENCE = (STYLE_BOLETIN, STYLE_BOLETIN, STYLE_CIERRE)

# El estilo debe ser breve (2 a 5 palabras) y NO describir la identidad
STYLE_MIN_WORDS = 2
STYLE_MAX_WORDS = 6  # tolerancia: hasta 6 palabras compuestas
STYLE_FORBIDDEN_WORDS = (
    # género / edad / procedencia → pertenecen al casting, no al estilo
    "male", "female", "man", "woman", "masculino", "femenino", "boy", "girl",
    "years", "year", "años", "anos", "age", "edadyouth", "teen", "elderly",
    "argentine", "argentina", "bonaerense", "rioplatense", "spanish", "accent",
    "provincia", "saladillo", "native",
    # metainstrucciones de estabilidad / identidad
    "voice", "voices", "timbre", "identity", "character", "persona", "keep",
    "maintain", "estable", "stable", "consistent", "consistency", "unchanged",
    "same", "morph", "morphed",
)

# ─────────────────────────────────────────────────────────────────────────────
# NIVEL 3 — RAFAGAS VOCALES NO VERBALES (inline) y prosodia de texto
# ─────────────────────────────────────────────────────────────────────────────

# ÚNICAMENTE estas etiquetas, SIEMPRE en inglés, máximo 2 por noticia
# Nota: <medium pause> no está documentado por Google; los tests lo descartan.
# Solo <short pause> y <long pause> tienen efecto medido en el modelo 3.8.
ALLOWED_VOCAL_TAGS = (
    "short pause", "long pause",
    "breath", "gasp", "sigh", "sighs", "whispers", "laughter", "laugh", "giggle", "snicker",
    "chuckle", "cough", "throat-clearing", "argh", "groan", "yawn", "tsk",
    "heavy breath", "pant", "exhales",
)
MAX_VOCAL_TAGS_PER_NEWS = 2

# Regex para identificar markup NO vocal (SSML / Edge TTS) que SÍ debe borrarse
# de build_gemini_prompt porque viajaría leído literalmente como texto.
NON_TAG_XML_RE = re.compile(
    r"</?(?:prosody|break|emphasis|speak|voice|pitch|speed)\b[^>]*/?>"
)

# Etiquetas en español / inválidas que el normalizador descarta
VOCAL_TAG_TRANSLATIONS = {
    "pausa corta": "short pause",
    "pausa breve": "short pause",
    "pausa larga": "long pause",
    "respiración": "breath",
    "respiracion": "breath",
    "respira": "breath",
    "suspiro": "sighs",
    "suspiros": "sighs",
    "susurro": "whispers",
    "susurros": "whispers",
    "risa": "laughter",
    "risita": "giggle",
    "carcajada": "laughter",
    "asombro": "gasp",
    "carraspeo": "throat-clearing",
    "tos": "cough",
    "bostezo": "yawn",
    "queja": "groan",
    "gruñido": "argh",
    "grunido": "argh",
    "jadeo": "exhales",
}

# ============================================================
# NIVEL 3b — Notación IPA para topónimos locales (Gemini 3.8)
# ============================================================
# Gemini 3.8 admite /IPA/ dentro del texto para fijar la pronunciación
# exacta (ej.: Saladillo → /saɾaˈðiʝo/). La fonética rioplatense NUNCA
# debe tocar estos bloques: aspirar la 's' dentro de /bos'kes/ corrompe
# la notación (bohs'kehs). Se protegen con placeholder igual que las
# etiquetas vocales.
IPA_BLOCK_RE = re.compile(r"/[^/\s][^/\n]{0,28}/")

# Caracteres que delatan una transcripción fonética genuina.
IPA_MARK_CHARS = (
    "ˈˌːˑæɶɐʌəɛɘɜɤɨʉɯɪʊøœɔɑɒɕʂʐʃʒçʝxɣχħʕθðʔɸβɱɲŋʎɾɽɳʈɖɬɮ"
)


def looks_like_ipa(block: str) -> bool:
    """Decide si un bloque /.../ es IPA y no una fracción o fecha (falsos positivos)."""
    body = block.strip("/")
    if any(ch in IPA_MARK_CHARS for ch in body):
        return True
    if "'" in body and any(ch.isalpha() and ord(ch) < 128 for ch in body):
        return True  # notación fonémica con acento: /bos'kes/
    return any(ord(ch) > 127 and ch.isalpha() for ch in body)

# Límites del libretto multipart (noticia de menos de 45 s ≈ 90-115 palabras)
MIN_PARTS_PER_NEWS = 1
MAX_PARTS_PER_NEWS = 3
NEWS_MIN_WORDS = 80
NEWS_MAX_WORDS = 115
PART_MIN_WORDS = 12

# Máximo de palabras en MAYÚSCULAS sostenidas por noticia (golpes de tensión)
MAX_EMPHASIS_WORDS_PER_NEWS = 3


# ─────────────────────────────────────────────────────────────────────────────
# REGLAS PARA EL LLM REDACTOR (se inyectan literalmente en el prompt)
# ─────────────────────────────────────────────────────────────────────────────

REDACTOR_JSON_RULES = f"""
7) NARRACIÓN MULTIPARTE PARA TTS (campo "narracion_parts"):
   Además del campo "contenido", debés devolver "narracion_parts": un arreglo JSON de
   2 o 3 tramos del MISMO orador, que divisiones la noticia (~{NEWS_MIN_WORDS} a {NEWS_MAX_WORDS} palabras,
   menos de 45 segundos) según su progresión emocional:
     tramo 1 = gancho inicial, tramo 2 = desarrollo informativo, tramo 3 = servicio o cierre cívico.
   Cada elemento tiene ESTOS DOS campos y nada más:
     {{"text": "texto limpio que se lee palabra por palabra",
       "speech_metadata": {{"style": "directiva en inglés, de {STYLE_MIN_WORDS} a 5 palabras"}}}}
   REGLAS OBLIGATORIAS:
   a) "style": SIEMPRE en inglés, 2 a 5 palabras, sólo ACTITUD y RITMO. Presets válidos:
      - boletín general: "{STYLE_BOLETIN}"
      - último momento / alerta: "{STYLE_ALERTA}"
      - notas comunitarias / sociales: "{STYLE_COMUNITARIA}"
      - bloque rural / económico: "{STYLE_RURAL}"
      - cierre / efemérides / servicio: "{STYLE_CIERRE}" o "{STYLE_SERVICIO}"
      PROHIBIDO en "style": género, edad, procedencia geográfica, nombres de voces y
      metainstrucciones ("mantén la voz estable", "misma voz", "natural", "no cambia el timbre").
   b) "text": NADA de acotaciones actorales ni indicaciones de dirección (todo se lee literalmente).
      Español natural del interior bonaerense con voseo auténtico (tenés, podés, acercate, enterate),
      SIN deformaciones ortográficas ni reemplazos de letras (no "eh" por "es", no "sh" por "s").
      Puntuación prosódica: comas para desgranar datos, puntos suspensivos (...) para generar
      anticipación, doble guion (— o --) para incisos, y MAYÚSCULAS sólo en una o dos palabras
      de golpe de tensión (máximo {MAX_EMPHASIS_WORDS_PER_NEWS} por noticia).
      Nombres de calles, cifras, fechas y horarios deben venir YA listos para leerse en voz alta.
      CIERRE OBLIGATORIO POR TRAMO: cada "text" DEBE terminar con signo oracional (punto,
      signo de exclamación o de interrogación, o puntos suspensivos). El motor cierra ahí la
      entonación; un tramo sin cierre se empalma al siguiente sin respiración.
   c) La sumatoria de los "text" de narracion_parts debe coincidir con el texto de "contenido"
      (sin agregar ni quitar información).
"""
