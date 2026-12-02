"""Tests del paso OpenRouter del AiRewriterAgent (Paso 3: reescritura + gancho).

Por qué existen:
  El modelo free que usa el agente (nvidia/nemotron-3-ultra...) es un modelo de
  razonamiento. Con el payload viejo (max_tokens=1500, sin desactivar razonamiento)
  el modelo se quedaba con los tokens en su cadena de pensamiento y devolvía
  finish_reason='length' con message.content=None. Eso tiraba
  TypeError: expected string or bytes-like object en _extract_json(None) y el
  pipeline caía al fallback heurístico, que copia el título original en
  titulo_gancho_imagen y nunca genera las 5 opciones.
"""
import unittest
from unittest.mock import patch, MagicMock

from agents.ai_rewriter_agent import AiRewriterAgent


def _resp(payload, status=200):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    return r


class OpenRouterCallTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()
        self.provider = {
            "name": "OpenRouter",
            "url": "https://openrouter.ai/api/v1/chat/completions",
            "key": "clave-ficticia-para-test",
            "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
        }

    def test_payload_desactiva_razonamiento_y_da_presupuesto_suficiente(self):
        """El payload debe desactivar el razonamiento y reservar tokens para la respuesta."""
        captured = {}

        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            captured["url"] = url
            captured["json"] = json
            captured["timeout"] = timeout
            return _resp({"choices": [{"message": {"content": '{"titulo_radial": "T"}'}}]})

        with patch("agents.ai_rewriter_agent.requests.post", side_effect=fake_post):
            out = self.agent._call_openrouter("prompt de prueba", self.provider)

        body = captured["json"]
        self.assertFalse(body.get("reasoning", {}).get("enabled", True),
                         "reasoning.enabled debe ir en False para que el modelo devuelva content")
        self.assertGreaterEqual(body.get("max_tokens", 0), 4000,
                                "max_tokens=1500 se consume en razonamiento y deja content=None")
        self.assertGreaterEqual(captured.get("timeout", 0), 120,
                                "con razonamiento off el modelo tarda ~12s; 35s es muy ajustado")
        self.assertEqual(out, {"titulo_radial": "T"})

    def test_content_none_no_rompe_y_devuelve_none(self):
        """Si el modelo devuelve content=None debe retornar None, no explotar."""
        payload = {"choices": [{"finish_reason": "length", "message": {"content": None}}]}
        with patch("agents.ai_rewriter_agent.requests.post", return_value=_resp(payload)):
            out = self.agent._call_openrouter("prompt de prueba", self.provider)
        self.assertIsNone(out)

    def test_extract_json_tolera_entradas_no_string(self):
        for bad in (None, 123, "", "   "):
            self.assertIsNone(self.agent._extract_json(bad))


class ProviderSelectionTests(unittest.TestCase):
    def test_openrouter_se_usa_cuando_tiene_clave_y_los_demas_no(self):
        agent = AiRewriterAgent()
        agent.env = {"OPENROUTER_API_KEY": "clave-ficticia-para-test"}
        agent.providers = {
            "gemini": {"name": "Google Gemini", "url": "u", "key": None, "priority": 1},
            "groq": {"name": "Groq", "url": "u", "key": None, "model": "m", "priority": 2},
            "glm": {"name": "GLM", "url": "u", "key": None, "model": "m", "priority": 3},
            "openrouter": {"name": "OpenRouter", "url": "u", "key": "clave-ficticia-para-test",
                           "model": "nvidia/nemotron-3-ultra-550b-a55b:free", "priority": 4},
            "openai": {"name": "OpenAI", "url": "u", "key": None, "model": "m", "priority": 5},
        }
        fake_result = {
            "es_local_regional": True,
            "titulo_radial": "Ciclistas saladillenses llegan a Luján",
            "titulo_gancho_imagen": "Fe y pedales: saladillenses llegan a Luján",
            "titulo_gancho_imagen_opciones": [
                "Cuatro mil ruedas, una sola fe compartida",
                "Pedalean la fe hasta la Basílica",
                "¿Qué los mueve a pedalear tanto?",
                "Llegaron a Luján tras horas de ruta",
                "Saladillo dijo presente en Luján",
            ],
            "contenido_optimizado": "Cuerpo reescrito por la IA para locución.",
            "narracion_parts": ["Cuerpo reescrito por la IA para locución."],
            "titulo_original_con_texto": "noticia",
        }
        with patch.object(agent, "_call_openrouter", return_value=fake_result) as m, \
             patch.object(agent, "local_heuristic_fallback") as fallback:
            res = agent.rewrite_article({"title": "Título original largo de prueba",
                                         "text": "Texto original", "image_url": None})
        self.assertTrue(m.called, "debería haber llamado a OpenRouter")
        self.assertFalse(fallback.called, "no debería caer al heurístico")
        self.assertEqual(res.get("ai_provider"), "OpenRouter")
        self.assertEqual(len(res.get("titulo_gancho_imagen_opciones") or []), 5)


if __name__ == "__main__":
    unittest.main()
