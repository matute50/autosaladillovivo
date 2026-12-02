"""Tests de parsing del scraper de farmacia de turno (fixtures reales de las tres fuentes)."""
import html
import json
import unittest
from pathlib import Path

from agents.farmacia_turno_agent import FarmaciaTurnoAgent

FIXTURES = Path(__file__).parent / "fixtures"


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


class ParseAhoraCalendarTests(unittest.TestCase):
    def setUp(self):
        posts = json.load(open(FIXTURES / "ahora_post.json", encoding="utf-8"))
        self.content = html.unescape(posts[0]["content"]["rendered"])

    def test_detecta_el_mes_declarado_en_el_contenido(self):
        cal = FarmaciaTurnoAgent.parse_ahora_calendar(self.content)
        self.assertEqual(cal["mes"], 12)
        self.assertEqual(cal["anio"], 2026)

    def test_indexa_los_items_por_dia_del_mes(self):
        cal = FarmaciaTurnoAgent.parse_ahora_calendar(self.content)
        dia2 = next(i for i in cal["items"] if i["dia"] == 2)
        self.assertEqual(dia2["nombre"], "Libertad")
        self.assertEqual(dia2["direccion"], "RIVADAVIA 3158")

    def test_sin_calendario_devuelve_items_vacios(self):
        cal = FarmaciaTurnoAgent.parse_ahora_calendar("<p>nota suelta</p>")
        self.assertEqual(cal["items"], [])
        self.assertIsNone(cal["mes"])


class ParseAbcDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.directory_html = open(FIXTURES / "abc_directory.html", encoding="utf-8").read()

    def test_indexa_las_nueve_farmacias_por_nombre_normalizado(self):
        d = FarmaciaTurnoAgent.parse_abc_directory(self.directory_html)
        self.assertEqual(len(d), 9)
        self.assertIn("libertad", d)
        self.assertIn("3158", d["libertad"]["direccion"])
        self.assertRegex(d["libertad"]["telefono"], r"\d{4,8}")

    def test_no_confunde_el_directorio_con_un_calendario(self):
        d = FarmaciaTurnoAgent.parse_abc_directory(self.directory_html)
        self.assertEqual(sorted(d), sorted(
            ["abelenda", "cartelle", "demaria", "fuillerat", "juan martin",
             "libertad", "manzano", "marcos", "orianda"]))


if __name__ == "__main__":
    unittest.main()
