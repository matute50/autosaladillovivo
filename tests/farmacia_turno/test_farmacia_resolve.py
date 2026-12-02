"""Tests de la resolucion multi-fuente (vigencia, prioridad, discrepancia)."""
import json
import unittest
from datetime import datetime
from pathlib import Path

from agents.farmacia_turno_agent import FarmaciaTurnoAgent

FIXTURES = Path(__file__).parent / "fixtures"

# Variante construida a proposito: el calendario de ABC esta congelado en marzo/2026.
ABC_CALENDARIO_MARZO = (
    "<h2>FARMACIAS DE TURNO MES MARZO 2026</h2>"
    "<ol class=\"wp-block-list\"><li>MARCOS – MITRE 2798</li><li>DEMARIA – RIVADAVIA 3188</li></ol>"
)

# Variante: el dia 2 del calendario de Ahora dice otra farmacia que la nota diaria de Info.
# (En el HTML crudo el guion viene como entidad &#8211;, por eso se reemplaza la entidad.)
AHORA_CON_DIA2_DISTINTO = json.loads(
    (FIXTURES / "ahora_post.json").read_text(encoding="utf-8")
)[0]["content"]["rendered"].replace(
    "LIBERTAD &#8211; RIVADAVIA 3158", "MANZANO &#8211; RIVADAVIA 2103")


def resolve_with_fixtures(hoy, info_posts=None, ahora_content=None, abc_html=None):
    if info_posts is None:
        info_posts = json.loads((FIXTURES / "info_posts.json").read_text(encoding="utf-8"))
    if ahora_content is None:
        ahora_posts = json.loads((FIXTURES / "ahora_post.json").read_text(encoding="utf-8"))
        ahora_content = ahora_posts[0]["content"]["rendered"]
        ahora_date = ahora_posts[0]["date"]
    else:
        ahora_date = "2026-07-17T17:32:38"
    if abc_html is None:
        abc_html = (FIXTURES / "abc_directory.html").read_text(encoding="utf-8")
    return FarmaciaTurnoAgent.resolve(info_posts, ahora_content, abc_html, ahora_date, hoy)


class ResolveTests(unittest.TestCase):
    HOY = datetime(2026, 12, 2, 9, 30)   # hora local de Saladillo

    def test_resuelve_el_dia_actual_con_la_fuente_diaria(self):
        r = resolve_with_fixtures(self.HOY)
        self.assertEqual(r["fecha"], "2026-12-02")
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["stale"], False)
        self.assertIn("infosaladillo", r["fuentes"])
        self.assertIn("ahora", r["fuentes"])

    def test_descarta_el_calendario_de_abc_aunque_tenga_formato_valido(self):
        # ABC declara Marzo 2026: nunca puede ganar para el dia de hoy
        r = resolve_with_fixtures(self.HOY, info_posts=[], ahora_content=ABC_CALENDARIO_MARZO)
        self.assertEqual(r["stale"], True)

    def test_registra_discrepancia_pero_se_queda_con_la_primaria(self):
        r = resolve_with_fixtures(self.HOY, ahora_content=AHORA_CON_DIA2_DISTINTO)
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["discrepancia"]["ahora"], "Manzano")
        self.assertEqual(r["stale"], False)

    def test_enriquece_telefono_y_direccion_desde_el_directorio_cuando_falta_la_diaria(self):
        r = resolve_with_fixtures(self.HOY, info_posts=[])
        self.assertEqual(r["nombre"], "Libertad")
        self.assertEqual(r["fuente"], "ahora")
        self.assertEqual(r["telefono"], "02344-459019")
        self.assertEqual(r["direccion"], "Av. Rivadavia 3158")

    def test_a_los_minutos_de_la_medianoche_pide_el_dia_nuevo(self):
        r = resolve_with_fixtures(datetime(2026, 12, 2, 0, 5))
        self.assertEqual(r["fecha"], "2026-12-02")

    def test_sin_fuente_valida_marca_stale_y_no_inventa_nombre(self):
        r = FarmaciaTurnoAgent.resolve([], "<p>vacio</p>", "", "2026-07-17T17:32:38", self.HOY)
        self.assertTrue(r["stale"])
        self.assertIsNone(r["nombre"])


if __name__ == "__main__":
    unittest.main()
