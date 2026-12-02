"""Agente de farmacia de turno de Saladillo.

Lee las fuentes locales, valida cual cubre el dia de hoy y publica una fila por dia
en la tabla Supabase `farmacia_turno`.
"""
import re
import unicodedata
from typing import Optional


class FarmaciaTurnoAgent:
    # Separador de campos en el titulo de la nota diaria: guion medio/largo rodeado de espacios.
    _SEPARADOR = re.compile(r"\s+[-\u2013\u2014|]\s+")
    # Un numero de telefono: empiezo y termino en digito, admito espacios, puntos y guiones.
    _TELEFONO = re.compile(r"\d[\d\s().-]{4,}\d")
    _TIENE_DIGITO = re.compile(r"\d")

    @staticmethod
    def normalize_nombre(nombre: str) -> str:
        """'  FARMACIA LIBERTAD ' -> 'libertad'. Clave comun para cruzar fuentes."""
        desacentuado = unicodedata.normalize("NFKD", nombre or "")
        sin_diacriticos = "".join(c for c in desacentuado if not unicodedata.combining(c))
        limpio = re.sub(r"\s+", " ", sin_diacriticos).strip().lower()
        return re.sub(r"^farmacia\s+", "", limpio)

    @staticmethod
    def parse_info_title(title: str) -> Optional[dict]:
        """Titulo de la nota diaria de InfoSaladillo -> {'nombre','direccion','telefono'}.

        'Libertad - Av. Rivadavia 3158 - <telefono> 2345-532872' -> Libertad / 3158 / 2345-532872
        Devuelve None cuando el titulo no es una nota de turno (no trae direccion).
        """
        partes = [p.strip() for p in FarmaciaTurnoAgent._SEPARADOR.split((title or "").strip()) if p.strip()]
        if len(partes) < 2:
            return None

        telefono = None
        campos = []
        for campo in partes[1:]:
            digitos = re.findall(r"\d", campo)
            letras = re.findall(r"[a-zA-Z\u00e1-\u00fa]", campo)
            if len(digitos) >= 6 and not letras:
                match = FarmaciaTurnoAgent._TELEFONO.search(campo)
                if match:
                    telefono = match.group(0).strip()
            else:
                campos.append(campo)

        if not campos:
            return None
        direccion = campos[0]
        if not FarmaciaTurnoAgent._TIENE_DIGITO.search(direccion):
            return None

        return {"nombre": partes[0], "direccion": direccion, "telefono": telefono}
