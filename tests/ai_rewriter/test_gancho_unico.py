"""Contrato del GANCHO ÚNICO (decisión editorial 2026-12-01).

Antes el prompt pedía 5 opciones y un scorer heurístico (_pick_best_gancho) elegía una.
Eso transfería el criterio periodístico a un scorer frágil (ej: el bonus de "tiene verbo"
matcheaba la palabra suelta "en", así que casi cualquier gancho con "en" ganaba por accidente).

Nuevo contrato: la LLM entrega UN solo gancho. La calidad la sostiene un gate
(largo 3-14, cierre válido, no etiqueta suelta) con UN reintento enfocado, y si sigue mal
se clampa el titular radial. No existe más la columna de opciones.
"""
import unittest
from unittest.mock import patch

from agents.ai_rewriter_agent import AiRewriterAgent


def _solo_openrouter(agent):
    """Deja OpenRouter como único proveedor con clave (como en producción)."""
    agent.env = {"OPENROUTER_API_KEY": "clave-ficticia-para-test"}
    agent.providers = {
        "gemini": {"name": "Google Gemini", "url": "u", "key": None, "priority": 1},
        "groq": {"name": "Groq", "url": "u", "key": None, "model": "m", "priority": 2},
        "glm": {"name": "GLM", "url": "u", "key": None, "model": "m", "priority": 3},
        "openrouter": {"name": "OpenRouter", "url": "u", "key": "clave-ficticia-para-test",
                       "model": "nvidia/nemotron-3-ultra-550b-a55b:free", "priority": 4},
        "openai": {"name": "OpenAI", "url": "u", "key": None, "model": "m", "priority": 5},
    }


class PromptDeUnSoloGanchoTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()

    def test_el_prompt_pide_un_solo_gancho(self):
        prompt = self.agent.create_prompt("Título original", "Cuerpo de la noticia")
        self.assertIn("titulo_gancho_imagen", prompt)
        self.assertNotIn("titulo_gancho_imagen_opciones", prompt,
                         "el prompt no debe pedir un array de opciones")
        self.assertNotIn("exactamente 5 opciones", prompt,
                         "la entrega de 5 opciones fue eliminada del prompt")

    def test_el_resultado_no_devuelve_coleccion_de_opciones(self):
        _solo_openrouter(self.agent)
        fake = {
            "es_local_regional": True,
            "titulo_radial": "Ciclistas saladillenses llegan a Luján",
            "titulo_gancho_imagen": "Pedalean hasta Luján con el alma puesta",
            "contenido_optimizado": "Cuerpo reescrito por la IA para locución.",
            "narracion_parts": ["Cuerpo reescrito por la IA para locución."],
        }
        with patch.object(self.agent, "_call_openrouter", return_value=fake):
            res = self.agent.rewrite_article({"title": "Título original largo de prueba",
                                             "text": "Texto original", "image_url": None})
        self.assertNotIn("titulo_gancho_imagen_opciones", res,
                         "el pipeline ya no propaga opciones al storage")
        self.assertEqual(res.get("titulo_gancho_imagen"),
                         "Pedalean hasta Luján con el alma puesta")


class GanchoGateTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()

    def test_acepta_ganchos_breves_y_completos(self):
        for bueno in ("Chofer volcó en la ruta 226",
                      "Robótica: estudiantes saladillenses campeones",
                      "El municipio inauguró el nuevo polideportivo"):
            ok, motivo = self.agent._gancho_gate(bueno)
            self.assertTrue(ok, f"'{bueno}' debería pasar el gate (motivo: {motivo})")

    def test_rechaza_cierre_colgante(self):
        ok, motivo = self.agent._gancho_gate(
            "El municipio anunció la puesta en marcha del nuevo sistema de")
        self.assertFalse(ok, "cerrar con 'de' es frase incompleta")
        self.assertIn("de", motivo)

    def test_rechaza_etiqueta_suelta(self):
        ok, _ = self.agent._gancho_gate("Saladillo")
        self.assertFalse(ok, "una sola palabra es etiqueta temática, no gancho")

    def test_rechaza_puntos_suspensivos_y_exceso_de_largo(self):
        self.assertFalse(self.agent._gancho_gate("Intendentes acordaron sobre una nueva…")[0])
        largo = " ".join(["palabra"] * 15)
        self.assertFalse(self.agent._gancho_gate(largo)[0], "máximo 14 palabras")

    def test_rechaza_gancho_vacio(self):
        ok, _ = self.agent._gancho_gate("")
        self.assertFalse(ok)


class ReintentoDelGanchoTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()
        _solo_openrouter(self.agent)

    def _articulo(self):
        return {"title": "Con mucha emoción, ciclistas saladillenses completaron la peregrinación",
                "text": "Cientos de vecinos pedalearon hasta la Basílica de Luján.",
                "image_url": None}

    def test_gancho_malo_dispara_un_reintento_enfocado(self):
        primer_resultado = {
            "es_local_regional": True,
            "titulo_radial": "Ciclistas saladillenses completaron la peregrinación a Luján",
            "titulo_gancho_imagen": "La emoción de los ciclistas saladillenses que llegaron hasta la",
            "contenido_optimizado": "Cuerpo reescrito por la IA para locución.",
            "narracion_parts": ["Cuerpo reescrito por la IA para locución."],
        }
        reintento = {"titulo_gancho_imagen": "Saladillo pedaleó hasta Luján"}
        prompts = []

        def fake_call(prompt, prov):
            prompts.append(prompt)
            return primer_resultado if len(prompts) == 1 else reintento

        with patch.object(self.agent, "_call_openrouter", side_effect=fake_call):
            res = self.agent.rewrite_article(self._articulo())

        self.assertEqual(len(prompts), 2, "debió hacerse un segundo llamado enfocado en el gancho")
        self.assertEqual(res.get("titulo_gancho_imagen"), "Saladillo pedaleó hasta Luján")
        self.assertIn("PROBLEMA", prompts[1], "el reintento debe decirle al modelo por qué falló el primero")

    def test_si_el_reintento_sigue_mal_se_clampa_el_radial_sin_cortar_palabra(self):
        primer_resultado = {
            "es_local_regional": True,
            "titulo_radial": "Saladillo repavimenta doce cuadras del centro",
            "titulo_gancho_imagen": "Obras",
            "contenido_optimizado": "Cuerpo reescrito por la IA para locución.",
            "narracion_parts": ["Cuerpo reescrito por la IA para locución."],
        }
        with patch.object(self.agent, "_call_openrouter",
                          side_effect=[primer_resultado, {"titulo_gancho_imagen": "Obras"}]) as m:
            res = self.agent.rewrite_article(self._articulo())
        self.assertEqual(m.call_count, 2, "el reintento igual debió intentarse")
        gancho = res.get("titulo_gancho_imagen")
        palabras = gancho.split()
        self.assertGreaterEqual(len(palabras), 3)
        self.assertLessEqual(len(palabras), 14)
        self.assertNotIn(palabras[-1].lower().strip(",.¡!¿?;:"), {"de", "en", "la", "con", "y"})


if __name__ == "__main__":
    unittest.main()
