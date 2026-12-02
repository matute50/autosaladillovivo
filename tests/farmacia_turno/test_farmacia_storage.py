"""Tests del guardado en Supabase (sin red real: se stubbea _request)."""
import unittest

from agents.farmacia_turno_agent import FarmaciaTurnoAgent


class SavePayloadTests(unittest.TestCase):
    def test_upsert_usa_fecha_como_clave_de_conflicto(self):
        agente = FarmaciaTurnoAgent()
        capturado = {}

        def fake_request(method, url, payload, params):
            capturado.update({"method": method, "url": url, "payload": payload, "params": params})
            return 201, {}

        agente._request = fake_request
        ok = agente.save({"fecha": "2026-12-02", "nombre": "Libertad",
                          "direccion": "Av. Rivadavia 3158", "telefono": "2345-532872",
                          "fuente": "infosaladillo", "fuentes": ["infosaladillo", "ahora"],
                          "discrepancia": None, "stale": False})
        self.assertTrue(ok)
        self.assertEqual(capturado["method"], "POST")
        self.assertIn("farmacia_turno", capturado["url"])
        self.assertEqual(capturado["params"].get("on_conflict"), "fecha")
        self.assertEqual(capturado["payload"]["fecha"], "2026-12-02")


if __name__ == "__main__":
    unittest.main()
