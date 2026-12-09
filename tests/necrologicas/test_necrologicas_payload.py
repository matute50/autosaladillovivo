"""Tests de payload WP-JSON -> fila Supabase y ventana de scrapeo (Task 3)."""
import json
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path

from agents.necrologicas_agent import build_row, ventana_after_utc

FIXTURE_POST = json.loads(
    (Path(__file__).parent / "fixtures" / "post_mendez.json").read_text(encoding="utf-8")
)


class TestVentanaAfter(unittest.TestCase):
    def test_ventana_48h(self):
        now = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(ventana_after_utc(now), "2026-12-07T15:00:00")

    def test_ventana_parametricable(self):
        now = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(ventana_after_utc(now, horas=168), "2026-12-02T15:00:00")


class TestBuildRow(unittest.TestCase):
    def test_payload_con_claves_de_columna(self):
        row = build_row(FIXTURE_POST)
        self.assertEqual(
            set(row),
            {
                "wp_id", "slug", "title", "nombre", "edad",
                "fecha_sepelio", "fecha_fallecimiento", "url", "publicado_at",
            },
        )
        self.assertEqual(row["wp_id"], 291574)
        self.assertEqual(row["slug"], "necrologica-mendez-5")
        self.assertEqual(row["nombre"], "LUCIA MATILDE MÉNDEZ de GRECO")
        self.assertEqual(row["edad"], 78)
        self.assertEqual(row["fecha_fallecimiento"], "2026-12-09")
        # publicado_at viaja con offset explícito (TIMESTAMPTZ sin ambigüedad)
        self.assertTrue(row["publicado_at"].endswith("Z") or "+00:00" in row["publicado_at"]
                        or re.match(r".*[+-]\d{2}:\d{2}$", row["publicado_at"]))

    def test_post_sin_persona_devuelve_none(self):
        post = dict(FIXTURE_POST)
        post["content"] = {"rendered": "<p>CESPAZ informa.</p>"}
        post["title"] = {"rendered": "Aviso"}
        self.assertIsNone(build_row(post))


if __name__ == "__main__":
    unittest.main()
