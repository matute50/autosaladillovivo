"""Item 4 — canonicalización de URLs de imagen: strip de sufijos de tamaño WP.

El extractor debe devolver SIEMPRE la versión original (sin -WxH), para que
una miniatura og (-80x80) no termine como image_url del artículo.
"""
import unittest

from agents.image_extractor_agent import canonicalize_image_url

ARTICLE_URL = "https://ahorasaladillo-diariodigital.com.ar/algun-article/"


class TestCanonicalizeImageStripsWpSuffix(unittest.TestCase):

    def test_strips_80x80_webp_suffix_camiones_case(self):
        """El caso real del artículo 1376: -80x80.webp → .webp (original)."""
        raw = ("https://ahorasaladillo-diariodigital.com.ar/wp-content/uploads/"
               "2026/12/camiones1-80x80.webp")
        out = canonicalize_image_url(raw, ARTICLE_URL)
        self.assertEqual(
            out,
            "https://ahorasaladillo-diariodigital.com.ar/wp-content/uploads/"
            "2026/12/camiones1.webp",
        )

    def test_strips_300x200_jpg_suffix(self):
        raw = "https://example.com.ar/wp-content/uploads/2026/12/foto-300x200.jpg"
        out = canonicalize_image_url(raw, ARTICLE_URL)
        self.assertEqual(out, "https://example.com.ar/wp-content/uploads/2026/12/foto.jpg")

    def test_strips_suffix_preserving_query_string(self):
        raw = "https://example.com.ar/wp-content/uploads/a-1024x576.png?sslz=FS"
        out = canonicalize_image_url(raw, ARTICLE_URL)
        self.assertEqual(out, "https://example.com.ar/wp-content/uploads/a.png?sslz=FS")

    def test_url_without_dimension_suffix_is_untouched(self):
        raw = "https://example.com.ar/wp-content/uploads/original.webp"
        out = canonicalize_image_url(raw, ARTICLE_URL)
        self.assertEqual(out, raw)

    def test_noise_urls_still_rejected_after_change(self):
        """Los filtros de ruido (logos) no se relajan con el strip."""
        raw = "https://example.com.ar/wp-content/themes/jnews/assets/img/logo-300x200.png"
        self.assertIsNone(canonicalize_image_url(raw, ARTICLE_URL))


if __name__ == "__main__":
    unittest.main()
