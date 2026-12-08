"""Item 4 — sugeridor de reparación de imagen para QA-Paso2.

Caso real: artículo con image_url thumbnail y galería igual de pobre
(1376). La reparación debe proponer la variante desufijada de la URL actual.
Helper puro: sin red.
"""
import unittest

from agents.qa_agent import suggest_image_repair_candidates

UPLOADS = "https://ahorasaladillo-diariodigital.com.ar/wp-content/uploads/2026/12"


class TestSuggestImageRepairCandidates(unittest.TestCase):

    def test_thumbnail_only_article_suggests_desuffixed_original(self):
        """Replica del 1376: galería solo con el thumbnail → propone full."""
        article = {
            'image_url': f"{UPLOADS}/camiones1-80x80.webp",
            'images_urls': [f"{UPLOADS}/camiones1-80x80.webp"],
        }
        candidates = suggest_image_repair_candidates(article)
        self.assertTrue(candidates, "debe proponer al menos una variante")
        self.assertEqual(candidates[0], f"{UPLOADS}/camiones1.webp")

    def test_uses_images_urls_key_not_only_images(self):
        """El scraper guarda la galería en images_urls; hay que leerla."""
        article = {
            'image_url': f"{UPLOADS}/nota-150x150.png",
            'images_urls': [f"{UPLOADS}/nota-150x150.png", f"{UPLOADS}/foto-cancha.jpg"],
        }
        candidates = suggest_image_repair_candidates(article)
        self.assertIn(f"{UPLOADS}/foto-cancha.jpg", candidates)

    def test_invalid_gallery_entries_are_filtered(self):
        article = {
            'image_url': "https://example.com.ar/nota-100x100.jpg",
            'images_urls': ["https://example.com.ar/avatar-40x40.png",
                            "https://example.com.ar/logo-900x600.png"],
        }
        candidates = suggest_image_repair_candidates(article)
        for c in candidates:
            self.assertNotIn("avatar", c)
            self.assertNotIn("logo", c)

    def test_empty_article_returns_empty_list(self):
        self.assertEqual(suggest_image_repair_candidates({}), [])

    def test_deduplicates_repeated_candidates(self):
        article = {
            'image_url': f"{UPLOADS}/nota-200x200.jpg",
            'images_urls': [f"{UPLOADS}/nota-200x200.jpg", f"{UPLOADS}/nota.jpg"],
        }
        candidates = suggest_image_repair_candidates(article)
        self.assertEqual(candidates, [f"{UPLOADS}/nota.jpg"])


if __name__ == "__main__":
    unittest.main()
