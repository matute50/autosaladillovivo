"""Item 4 — extractor end-to-end: og thumbnail + full del cuerpo → queda la full.

Fixture basado en el artículo real 1376 (camiones1-80x80.webp en og:image y
camiones1.webp en el body). Red parchada a nivel requests (única frontera).
"""
import unittest
from unittest.mock import patch, Mock

ARTICLE_URL = ("https://ahorasaladillo-diariodigital.com.ar/"
               "what-the-ticket-desk-can-say-to-everyone-standing-nearby/")
UPLOADS = "https://ahorasaladillo-diariodigital.com.ar/wp-content/uploads/2026/12"

FIXTURE_HTML = f"""
<head>
  <meta property="og:image" content="{UPLOADS}/camiones1-80x80.webp"/>
</head>
<body>
  <div class="blog-content">
    <p>Parrafo inicial de la noticia con longitud suficiente para el parser.</p>
    <img class="aligncenter size-full" src="{UPLOADS}/camiones1.webp" alt="camiones"/>
  </div>
</body>
"""


class TestExtractorPrefersFullImage(unittest.TestCase):

    def test_og_thumbnail_and_body_full_yields_single_full_url(self):
        import agents.image_extractor_agent as ia

        fake_resp = Mock()
        fake_resp.status_code = 200
        fake_resp.text = FIXTURE_HTML

        with patch.object(ia.requests, "get", return_value=fake_resp):
            result = ia.extract_images_from_article(ARTICLE_URL)

        self.assertEqual(result, [f"{UPLOADS}/camiones1.webp"])

    def test_body_only_thumbnail_variant_also_canonicalizes(self):
        """Si hasta el body usa la variante recortada, igual se canonicaliza."""
        import agents.image_extractor_agent as ia

        html = FIXTURE_HTML.replace("/camiones1.webp", "/camiones1-768x432.webp")
        fake_resp = Mock()
        fake_resp.status_code = 200
        fake_resp.text = html

        with patch.object(ia.requests, "get", return_value=fake_resp):
            result = ia.extract_images_from_article(ARTICLE_URL)

        self.assertEqual(result, [f"{UPLOADS}/camiones1.webp"])


if __name__ == "__main__":
    unittest.main()
