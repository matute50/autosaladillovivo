"""Barrera editorial de apodos de clubes y gentilicios (feedback del usuario 2026-12-09).

Hecho que motivó el test: el artículo 1406 (Jacobo Urso / Martín Salí) salió con el
gancho "Salí regresa al banco del Xeneize saladillense". Club Jacobo Urso no tiene
ninguna relación con Boca Juniors, y el gentilicio correcto es "saladillense",
nunca "saladillero".

Contrato:
  1. El prompt declara la regla (soft).
  2. apply_editorial_guardrails() la fuerza (hard) sobre títulos, gancho y cuerpo.
  3. _gancho_gate() rechaza un gancho con apodo ajeno, igual que un cierre colgante.
"""
import unittest
from unittest.mock import patch

from agents.ai_rewriter_agent import AiRewriterAgent, apply_editorial_guardrails


def _solo_openrouter(agent):
    agent.env = {"OPENROUTER_API_KEY": "clave-ficticia-para-test"}
    agent.providers = {
        "gemini": {"name": "Google Gemini", "url": "u", "key": None, "priority": 1},
        "groq": {"name": "Groq", "url": "u", "key": None, "model": "m", "priority": 2},
        "glm": {"name": "GLM", "url": "u", "key": None, "model": "m", "priority": 3},
        "openrouter": {"name": "OpenRouter", "url": "u", "key": "clave-ficticia-para-test",
                       "model": "nvidia/nemotron-3-ultra-550b-a55b:free", "priority": 4},
        "openai": {"name": "OpenAI", "url": "u", "key": None, "model": "m", "priority": 5},
    }


class PromptConLaReglaEditorialTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()

    def test_el_prompt_declara_apodos_ajenos_y_demonimos(self):
        prompt = self.agent.create_prompt("Fútbol: nuevo DT en Jacobo Urso", "Cuerpo")
        self.assertIn("APODOS Y GENTILICIOS", prompt,
                      "el prompt debe declarar la regla de apodos ajenos y gentilicios")
        self.assertIn("Xeneize", prompt,
                      "el ejemplo concreto (Xeneize = Boca Juniors) debe estar en el prompt")
        self.assertIn("saladillense", prompt.lower(),
                      "el gentilicio correcto debe estar nombrado en el prompt")


class ApplyEditorialGuardrailsTests(unittest.TestCase):
    def test_reemplaza_apodo_ajeno_por_el_nombre_del_club(self):
        out = apply_editorial_guardrails("Salí regresa al banco del Xeneize saladillense")
        self.assertNotIn("Xeneize", out)
        self.assertIn("Jacobo Urso", out)

    def test_reemplaza_el_gentilicio_incorrecto(self):
        out = apply_editorial_guardrails("Los hinchas saladilleros llenaron la platea")
        self.assertNotIn("saladillero", out.lower())
        self.assertIn("saladillenses", out)

    def test_no_toca_otros_apodos_y_otros_gentilicios(self):
        mismo = "Huracán de Saladillo recibe a Deportivo Cazón en el Federal"
        self.assertEqual(apply_editorial_guardrails(mismo), mismo)

    def test_texto_vacio_es_seguro(self):
        self.assertEqual(apply_editorial_guardrails(""), "")
        self.assertEqual(apply_editorial_guardrails(None), "")


class GanchoGateRechazaApodoAjenoTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()

    def test_el_gate_rechaza_el_gancho_xeneize_saladillense(self):
        ok, motivo = self.agent._gancho_gate("Salí regresa al banco del Xeneize saladillense")
        self.assertFalse(ok, "un gancho con apodo ajeno no puede pasar el gate")
        self.assertIn("apodo", motivo.lower())

    def test_el_gate_acepta_el_nombre_del_club(self):
        ok, _ = self.agent._gancho_gate("Salí vuelve a dirigir en Jacobo Urso")
        self.assertTrue(ok)


class BarreraDuraEnElPipelineTests(unittest.TestCase):
    def test_el_flujo_endereza_gancho_y_cuerpo_con_apodo_ajeno(self):
        agent = AiRewriterAgent()
        _solo_openrouter(agent)
        fake = {
            "es_local_regional": True,
            "titulo_radial": "Martín Salí vuelve al Xeneize saladillense",
            "titulo_gancho_imagen": "Salí regresa al banco del Xeneize saladillense",
            "contenido_optimizado": (
                "Martin Salf asume en Jacobo Urso. El Xeneize saladillense busca "
                "recuperar identidad y los saladilleros acompañan desde la platea."
            ),
            "narracion_parts": ["Martin Salf asume en Jacobo Urso."],
        }
        with patch.object(agent, "_call_openrouter", return_value=fake):
            res = agent.rewrite_article({"title": "Martín Salí es el nuevo DT de Jacobo Urso",
                                         "text": "Texto original", "image_url": None})
        for field in ("titulo_radial", "titulo_gancho_imagen", "contenido_optimizado"):
            self.assertNotIn("Xeneize", res.get(field) or "",
                             f"{field} no puede quedar con apodo ajeno")
            self.assertNotIn("saladillero", (res.get(field) or "").lower(),
                             f"{field} no puede quedar con gentilicio incorrecto")


if __name__ == "__main__":
    unittest.main()
