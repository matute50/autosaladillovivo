"""Tests de parsing del scraper de farmacia de turno (fixtures reales de las tres fuentes)."""
import unittest

from agents.farmacia_turno_agent import FarmaciaTurnoAgent


class ParseInfoTitleTests(unittest.TestCase):
    def test_parsea_nombre_direccion_y_telefono(self):
        r = FarmaciaTurnoAgent.parse_info_title(
            "Libertad \u2013 Av. Rivadavia 3158 \u2013 \u260e 2345-532872")
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["direccion"], "Av. Rivadavia 3158")
        self.assertEqual(r["telefono"], "2345-532872")

    def test_devuelve_none_cuando_no_es_una_nota_de_turno(self):
        self.assertIsNone(FarmaciaTurnoAgent.parse_info_title(
            "La farmacia sindical del CUEC entreg\u00f3 botiqu\u00edn"))

    def test_normaliza_nombre_sin_acentos_y_sin_prefijo_farmacia(self):
        self.assertEqual(FarmaciaTurnoAgent.normalize_nombre("  FARMACIA LIBERTAD "), "libertad")


if __name__ == "__main__":
    unittest.main()
