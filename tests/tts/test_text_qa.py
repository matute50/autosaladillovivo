# -*- coding: utf-8 -*-
"""Tests TDD para el módulo de validación de texto radial (text_qa).

Objetivo editorial (validado por el usuario 2026-12-01): antes de confirmar un
texto para locución, verificar que no contenga palabras repetidas dos veces
consecutivas (ej: «venir a las las 9 horas» → «venir a las 9 horas») y lanzar
advertencias si quedan placeholders / anomalías gramaticales leves.
"""
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, REPO_ROOT)

from utils.text_qa import (
    check_locution_text,
    deduplicate_consecutive_words,
    detect_placeholders,
    fix_spacing_after_punctuation,
)


class TestDeduplicateConsecutiveWords:
    """La regla central: eliminar repeticiones consecutivas exactas."""

    def test_ejemplo_del_usuario(self):
        assert deduplicate_consecutive_words("venir a las las 9 horas") == "venir a las 9 horas"

    def test_triplicada(self):
        assert deduplicate_consecutive_words("el el el presidente") == "el presidente"

    def test_sin_repeticion(self):
        assert deduplicate_consecutive_words("texto normal aquí") == "texto normal aquí"

    def test_mayuscula_y_minuscula_distintas(self):
        # Case-sensitive: no fusiona «A» con «a»
        assert deduplicate_consecutive_words("A a") == "A a"

    def test_dupliplica_solo_si_igualdad_exacta(self):
        # Puntuación pegada hace que el token sea distinto; NO se funde
        assert deduplicate_consecutive_words("casa, casa") == "casa, casa"
        assert deduplicate_consecutive_words("casa,casa") == "casa,casa"

    def test_duplicacion_de_palabra_larga_con_acento(self):
        assert deduplicate_consecutive_words("canción canción bonita") == "canción bonita"

    def test_vocal_y_conjuncion_respetadas(self):
        # La conjunción «y» copulativa es válida y debe conservarse (no confundir con yeísmo)
        assert deduplicate_consecutive_words("voy y vengo") == "voy y vengo"


class TestFixSpacingAfterPunctuation:
    """Los chequeos gramaticales básicos de espaciado."""

    def test_falta_espacio_despues_de_punto(self):
        assert fix_spacing_after_punctuation("hola.mundo") == "hola. mundo"

    def test_demasiados_espacios(self):
        assert fix_spacing_after_punctuation("hola.   mundo") == "hola. mundo"

    def test_comillas_no_tocadas(self):
        text = '«hola.» dijo'
        assert fix_spacing_after_punctuation(text) == text

    def test_multiples_signos_separados(self):
        text = "¿Qué? ¡Sí! Ok."
        assert fix_spacing_after_punctuation(text) == "¿Qué? ¡Sí! Ok."


class TestDetectPlaceholders:
    """Placeholder remnants deben detectarse como warnings, no errores fatales."""

    @pytest.mark.parametrize("pattern,text", [
        ("[pendiente]", "[pendiente]"),
        ("[por confirmar]", "[por confirmar]"),
        ("(PENDIENTE)", "(PENDIENTE)"),
        ("(texto pendiente)", "(texto pendiente)"),
        ("[...]","[...]"),
    ])
    def test_detecta_placeholder_patterns(self, pattern, text):
        hits = detect_placeholders(text)
        assert len(hits) >= 1

    def test_texto_sano_no_genera_hits(self):
        assert detect_placeholders("la reunión fue a las 9 horas") == []


class TestCheckLocutionText:
    """Integración end-to-end: limpia, fusiona repeticiones, levanta warnings."""

    def test_elimina_duplicado_y_retorna_warnings(self):
        text, warns = check_locution_text("venir a las las 9 horas")
        assert "las las" not in text
        assert any("repetición" in w.lower() for w in warns)

    def test_placeholder_contra_indicador(self):
        text, warns = check_locution_text("Noticia sobre X [pendiente]")
        assert any("placeholder" in w.lower() or "[pendiente]" in w for w in warns)

    def test_texto_ideal_sin_warnings(self):
        text, warns = check_locution_text("El municipio confirma horario de atención.")
        assert "El municipio confirma horario de atención." == text
        assert warns == []
