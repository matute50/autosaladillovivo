"""Tests del normalizador fonético y la validación del JSON multipart.

Cubre la tabla de desgloses exigida por la escaleta de Saladillo Vivo y el
gate previo a la API (no llega texto con siglas, números o símbolos crudos).
"""
import os
import re
import sys

import pytest

import utils.tts_normalizer as norm

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from utils.tts_normalizer import (  # noqa: E402
    audit_style,
    audit_text,
    int_to_words,
    normalize_parts,
    normalize_text,
    normalize_vocal_tags,
    style_for_section,
    validate_parts,
)


# ─────────────────────────────────────────────────────────────────────────────
# Números a letras
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("n,expected", [
    (1, "uno"),
    (15, "quince"),
    (21, "veintiuno"),
    (30, "treinta"),
    (35, "treinta y cinco"),
    (100, "cien"),
    (105, "ciento cinco"),
    (205, "doscientos cinco"),
    (500, "quinientos"),
    (1000, "mil"),
    (1500, "mil quinientos"),
    (2026, "dos mil veintiséis"),
    (51, "cincuenta y uno"),
    (12_500_000, "doce millones quinientos mil"),
    (1_000_000, "un millón"),
])
def test_int_to_words(n, expected):
    assert int_to_words(n) == expected


# ─────────────────────────────────────────────────────────────────────────────
# Desgloses exigidos por la escaleta
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("RN 205", "Ruta Nacional doscientos cinco"),
    ("Ruta Nacional 205", "Ruta Nacional doscientos cinco"),
    ("RP 51", "Ruta Provincial cincuenta y uno"),
    ("Ruta 40", "Ruta Nacional 40".replace("40", "cuarenta")),
    ("Av. Frocham", "Avenida Frocham"),
    ("Av. Mariano Acosta", "Avenida Mariano Acosta"),
    ("Av Cabral", "Avenida Cabral"),
    ("Av. Saavedra", "Avenida Saavedra"),
    ("Cazon", "Cazón"),
    ("Alvarez de Toledo", "Álvarez de Toledo"),
    ("$12.500.000", "doce millones quinientos mil pesos"),
    ("19:30", "siete y media de la tarde"),
    ("08:00", "las ocho de la mañana"),
    ("12:15", "doce y cuarto de la tarde"),
    ("35%", "treinta y cinco por ciento"),
    ("12/05", "doce de mayo"),
    ("visita saladillovivo.com.ar", "visita saladillo vivo punto com punto ar"),
])
def test_desgloses(raw, expected):
    assert normalize_text(raw) == expected


def test_curs_y_cesop():
    out = normalize_text("El CURS abrió inscripciones en el CURS.")
    assert "Centro Universitario Regional Saladillo" in out
    assert "CURS" not in out
    assert "el Curs" in out          # segunda mención: forma corta pronunciable
    assert "CESOP" not in normalize_text("CESOP informó novedades")
    assert "Cesop" in normalize_text("El CESOP informó novedades")


def test_toponimia_de_parajes():
    out = normalize_text("Cortes en Cazon, Del Carril y Polvaredas.")
    assert "Cazón" in out and "Del Carril" in out and "Polvaredas" in out


# ─────────────────────────────────────────────────────────────────────────────
# Etiquetas vocales y acotaciones
# ─────────────────────────────────────────────────────────────────────────────

def test_tags_en_ingles_se_conservan():
    out = normalize_vocal_tags("Hubo un corte total <short pause> y se pide suma PRECAUCIÓN")
    assert "<short pause>" in out


def test_tags_en_espanol_se_traducen_o_descartan():
    out = normalize_vocal_tags("Hubo un siniestro <pausa larga> en la zona")
    assert "<long pause>" in out
    out2 = normalize_vocal_tags("Texto <suspense> sin tag válida")
    assert "<suspense>" not in out2
    assert "sin tag válida" in out2


def test_maximo_dos_tags_por_noticia():
    out = normalize_vocal_tags("a <breath> b <sigh> c <chuckle> d <gasp> e")
    assert out.count("<") == 2


def test_acotaciones_actorales_no_llegan_a_la_sintesis():
    out = normalize_text("Llegó a las 10 (entonado grave) el acta")
    assert "entonado grave" not in out


def test_voseo_y_ortografia_no_se_deforman():
    texto = "Enterate que podés acercarte tenés que retirar el acta"
    out = normalize_text(texto)
    assert out == texto  # sin reemplazos de letras (eso era del adaptador Edge)


# ─────────────────────────────────────────────────────────────────────────────
# Auditoría
# ─────────────────────────────────────────────────────────────────────────────

def test_texto_normalizado_pasa_la_auditoria():
    limpio = normalize_text(
        "La RN 205 quedó con corte TOTAL a la altura del km 120. "
        "El presupuesto es de $12.500.000 y la sesión es a las 19:30 "
        "en saladillovivo.com.ar <short pause>"
    )
    assert audit_text(limpio) == []
    assert "TOTAL" in limpio  # mayúsculas de énfasis sobreviven


def test_auditoria_detecta_restos_crudos():
    problemas = audit_text("Corte en RN 205 por $5000 a las 19:30")
    assert any("sigla" in p for p in problemas)
    assert any("número" in p for p in problemas)
    assert any("horario" in p for p in problemas)
    assert any("$" in p for p in problemas)


# ─────────────────────────────────────────────────────────────────────────────
# Estilos (nivel 2)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("style", [
    "formal news broadcast, authoritative, clear diction",
    "urgent breaking news, alert, rapid pacing",
    "warm, empathetic, conversational cadence",
    "composed, analytical, measured pacing",
    "calm, reassuring civic guidance, clear cadence",
    "friendly, warm vocal smile, relaxed delivery",
])
def test_estilos_preset_validos(style):
    assert audit_style(style) == []


@pytest.mark.parametrize("style", [
    "voz de hombre de 42 años",                     # identidad → prohibida
    "mantén la voz estable",                        # metainstrucción
    "formal news broadcast authoritative clear diction with warm female argentine accent",
    "grave",                                        # demasiado corto
    "cadencia cordobesa",                           # procedencia
])
def test_estilos_prohibidos(style):
    assert audit_style(style) != []


def test_style_for_section_elige_preset():
    assert style_for_section("Último momento") == "urgent breaking news, alert, rapid pacing"
    assert style_for_section("Notas comunitarias") == "warm, empathetic, conversational cadence"
    assert style_for_section("Productivo y Rural") == "composed, analytical, measured pacing"
    assert style_for_section("Boletín", index=2) == "calm, reassuring civic guidance, clear cadence"


# ─────────────────────────────────────────────────────────────────────────────
# Validación del esquema multipart
# ─────────────────────────────────────────────────────────────────────────────

PARTES_OK = [
    {"text": "Atención: <short pause> corte TOTAL en la RN 205 a la altura del kilómetro ciento veinte.",
     "speech_metadata": {"style": "urgent breaking news, alert, rapid pacing"}},
    {"text": "El desvío pasa por la RP 51 y demanda suma PRECAUCIÓN a los conductores de la zona.",
     "speech_metadata": {"style": "composed, analytical, measured pacing"}},
    {"text": "Vigencia hasta el 12/05, información en saladillovivo.com.ar.",
     "speech_metadata": {"style": "calm, reassuring civic guidance, clear cadence"}},
]


def test_partes_validas_normalizadas():
    partes, problemas = validate_parts(PARTES_OK, section="Último momento")
    assert len(partes) == 3
    assert problemas == []
    assert "Ruta Nacional doscientos cinco" in partes[0]["text"]
    assert "Ruta Provincial cincuenta y uno" in partes[1]["text"]
    assert "$" not in partes[2]["text"]
    assert "doce de mayo" in partes[2]["text"]


def test_style_invalido_se_reemplaza_por_preset():
    partes = [{"text": "Notas del barrio en la plaza central para todos los vecinos de Saladillo hoy.",
               "speech_metadata": {"style": "voz cálida de mujer"}}]
    limpias, problemas = validate_parts(partes, section="Notas comunitarias")
    assert problemas
    assert limpias == []            # estricto: no se llama a la API
    suaves, _ = validate_parts(partes, strict=False, section="Notas comunitarias")
    assert suaves[0]["speech_metadata"]["style"] == "warm, empathetic, conversational cadence"


def test_maximo_tres_tramos():
    partes = [dict(p) for p in PARTES_OK] + [
        {"text": "Cierre del informe informativo de Saladillo Vivo para la comunidad entera hoy.",
         "speech_metadata": {"style": "calm, reassuring civic guidance, clear cadence"}}]
    limpias, problemas = validate_parts(partes, strict=False)
    assert len(limpias) == 3
    assert any("máximo 3" in p for p in problemas)


def test_parte_sin_texto_se_reporta():
    limpias, problemas = validate_parts([{"text": "", "speech_metadata": {"style": "formal news broadcast"}}])
    assert limpias == []
    assert any("vacío" in p for p in problemas)


def test_normalize_parts_no_rompe_estilo():
    out = normalize_parts(PARTES_OK)
    assert out[0]["speech_metadata"]["style"] == "urgent breaking news, alert, rapid pacing"
    assert audit_text(out[0]["text"]) == []


# ─────────────────────────────────────────────────────────────────────────────
# Cierre oracional por tramo: sin punto en la costura de tramos, la locución
# sale run-on y Gemini pierde el descenso tonal (defecto visto en producción:
# "…de camiones La norma actual…", "…reclamos barriales Desde La Libertad…").
# ─────────────────────────────────────────────────────────────────────────────

class TestEnsureClosingPunctuation:
    def test_agrega_punto_que_falta(self):
        assert norm.ensure_closing_punctuation("El intendente recorrió la obra") \
            == "El intendente recorrió la obra."

    def test_no_duplica_signos_existentes(self):
        for cerrado in ("Ya está hecha.", "¡Felicitaciones!", "¿Sirve?", "Hasta el martes..."):
            assert norm.ensure_closing_punctuation(cerrado) == cerrado

    def testcoma_final_se_convierte_en_punto(self):
        assert norm.ensure_closing_punctuation("en la plaza principal,") \
            == "en la plaza principal."

    def test_punto_antes_de_etiqueta_final(self):
        out = norm.ensure_closing_punctuation("el corte será a la mañana <long pause>")
        assert out == "el corte será a la mañana.<long pause>"

    def test_etiqueta_con_oracion_cerrada_no_se_toca(self):
        out = norm.ensure_closing_punctuation("nunca funcionó.<short pause>")
        assert out == "nunca funcionó.<short pause>"

    def test_vacio_se_mantiene(self):
        assert norm.ensure_closing_punctuation("") == ""

    def test_validate_parts_cierra_cada_tramo(self):
        partes, avisos = norm.validate_parts(
            [{"text": "El intendente recorrió la obra",
              "speech_metadata": {"style": "informative, clear, warm"}},
             {"text": "La norma regirá desde el lunes",
              "speech_metadata": {"style": "informative, clear"}}],
            strict=False,
        )
        assert len(partes) == 2
        for p in partes:
            assert p["text"].endswith((".", "!", "?", "…")), p["text"]
        # con cada tramo cerrado, el join del redactor no puede producir costura run-on
        unido = " ".join(p["text"] for p in partes)
        assert "obra. La norma" in unido

    def test_build_parts_from_text_cierra_tramos(self):
        # oraciones internas cerradas (formato que el fallback recibe de verdad)
        # y última SIN punto final: el helper debe cerrar el tramo final
        texto = ("El Concejo aprobó un pedido para regular el estacionamiento de camiones. "
                 "La norma actual deja fuera al barrio y los vecinos reclaman desde hace meses "
                 "por la circulación y la visibilidad")
        partes = norm.build_parts_from_text(texto)
        assert partes
        for p in partes:
            assert p["text"].endswith((".", "!", "?", "…")), p["text"]

    def test_repair_parts_cierra_aunque_caiga_tag_final(self):
        # repair borra tags vetadas; si estaban pegadas al final, el tramo
        # quedaría abierto de nuevo: el cierre defensivo lo garantiza
        partes, avisos = norm.repair_parts(
            [{"text": "El municipio informó sobre la nueva regulación de peso y dimensión",
              "speech_metadata": {"style": "informative, clear"}}])
        assert partes
        assert partes[0]["text"].endswith((".", "!", "?", "…")), partes[0]["text"]

    def test_repair_parts_preserva_tags_whitelisted_con_angulos(self):
        # si el modelo viola el contrato e inyecta una tag whitelisted, repair la
        # mantiene CON ángulos: sin ellos "short pause" viajaría leído literal
        partes, _ = norm.repair_parts([
            {"text": "Corte TOTAL en la RN 205 <short pause> desvío por RP 51",
             "speech_metadata": {"style": "urgent breaking news, alert, rapid pacing"}},
        ])
        assert partes
        assert "<short pause>" in partes[0]["text"]
        # y las vetadas siguen borrándose
        partes2, _ = norm.repair_parts([
            {"text": "Corte TOTAL [voz susurrada] en la ruta <prosody>",
             "speech_metadata": {"style": "urgent breaking news, alert, rapid pacing"}},
        ])
        assert "<prosody>" not in partes2[0]["text"]
        assert "prosody" not in partes2[0]["text"]
