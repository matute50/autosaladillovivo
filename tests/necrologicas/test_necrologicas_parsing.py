"""Tests del parser de partes CESPAZ (necrológicas velador).

Fixtures: partes reales de InfoSaladillo capturados el 2026-12-09
(WP-JSON cat 10: posts 291574 Méndez, 291563 Azpeitia, 291500 Aguirre).
"""
import unittest

from agents.necrologicas_agent import parse_necrologica, strip_html

TEXTO_MENDEZ = (
    "CESPAZ informa: que falleció a la edad de 78 años LUCIA MATILDE MÉNDEZ de GRECO. "
    "Sus restos son velados en sala A de Ces Paz. Sepelio el día 09/12/2026 a las 11:15 hs "
    "previo responso en Iglesia Casa de duelo: Alem 3467"
)
TEXTO_AZPEITIA = (
    "CESPAZ informa que falleció a la edad de 77 años PEDRO JORGE AZPEITIA. "
    "Sus restos son velados en sala “A” de Cespaz. Sepelio: día 08/12/2026 a las 17.30 hs. "
    "previo responso en Iglesia. Casa de duelo: ALISAL N° 3247."
)
TEXTO_AGUIRRE = (
    "CESPAZ informa que falleció a la edad de 72 años AMALIA RAQUEL AGUIRRE DE ROLDÁN. "
    "Sus restos son velados en sala D de Ces Paz. Sepelio el día 07/12/2026 a las 11:00 hs. "
    "Casa de duelo: Saavedra 3844"
)
TEXTO_VARIANTE_A_LOS = (
    "CESPAZ informa que falleció a los 80 años JUAN CARLOS PEREZ. "
    "Sus restos son velados en sala B de Ces Paz. Sepelio el día 08/12/2026 a las 10:00 hs."
)
TEXTO_SIN_SEPELIO = (
    "CESPAZ informa que falleció a la edad de 80 años MARÍA ELENA FERNÁNDEZ. "
    "Sus restos son velados en sala B de Ces Paz."
)
TEXTO_VACIO = "CESPAZ informa."


class TestStripHtml(unittest.TestCase):
    def test_strip_html_deja_texto_plano(self):
        html = "<p>Hola <b>mundo</b></p>\n\n<p>  otra   línea </p>"
        self.assertEqual(strip_html(html), "Hola mundo otra línea")


class TestParseNecrologica(unittest.TestCase):
    def test_mendez_edad_nombre_y_sepelio(self):
        r = parse_necrologica(TEXTO_MENDEZ, "Necrológica Méndez", "2026-12-09T07:10:23")
        self.assertEqual(r["edad"], 78)
        self.assertEqual(r["nombre"], "LUCIA MATILDE MÉNDEZ de GRECO")
        self.assertEqual(r["fecha_sepelio"], "2026-12-09")
        self.assertEqual(r["fecha_fallecimiento"], "2026-12-09")

    def test_azpeitia_sepelio_con_dos_puntos(self):
        r = parse_necrologica(TEXTO_AZPEITIA, "Necrológica Azpeitia", "2026-12-08T11:46:12")
        self.assertEqual(r["edad"], 77)
        self.assertEqual(r["nombre"], "PEDRO JORGE AZPEITIA")
        self.assertEqual(r["fecha_sepelio"], "2026-12-08")

    def test_aguirre_normaliza_de_interno_minuscula(self):
        r = parse_necrologica(TEXTO_AGUIRRE, "Necrológica Aguirre", "2026-12-06T23:40:31")
        self.assertEqual(r["edad"], 72)
        self.assertEqual(r["nombre"], "AMALIA RAQUEL AGUIRRE de ROLDÁN")
        self.assertEqual(r["fecha_fallecimiento"], "2026-12-07")

    def test_variante_a_los_anios(self):
        r = parse_necrologica(TEXTO_VARIANTE_A_LOS, "Necrológica Perez", "2026-12-08T09:00:00")
        self.assertEqual(r["edad"], 80)
        self.assertEqual(r["nombre"], "JUAN CARLOS PEREZ")

    def test_titulo_con_typo_fallback_nombre_sin_edad(self):
        # Post hipotético sin edad en el cuerpo; el título tiene el typo real "Mecrológica".
        r = parse_necrologica(TEXTO_VACIO, "Mecrológica Marcó", "2026-12-05T20:40:42")
        self.assertEqual(r["nombre"], "Marcó")
        self.assertIsNone(r["edad"])
        self.assertEqual(r["fecha_fallecimiento"], "2026-12-05")

    def test_sin_señal_de_persona_devuelve_none(self):
        self.assertIsNone(parse_necrologica(TEXTO_VACIO, "InfoSaladillo", "2026-12-05T20:40:42"))

    def test_sin_sepelio_usa_fecha_de_publicacion(self):
        # Regla de honestidad del spec §3: sin sepelio declarado, proxy conservador.
        r = parse_necrologica(TEXTO_SIN_SEPELIO, "Necrológica Fernández", "2026-12-08T10:00:00")
        self.assertIsNone(r["fecha_sepelio"])
        self.assertEqual(r["fecha_fallecimiento"], "2026-12-08")


if __name__ == "__main__":
    unittest.main()
