"""Tests para el QA agent: gate pre-publicación (con verificación de tamaño)."""
import unittest
from unittest.mock import patch, Mock


class TestQAPrePublicationGate(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        """Inicializa un QAAuditor con datos de mock (sin red real)."""
        from agents.qa_agent import QAAuditor, QAConfig
        # Mock de config
        cls.config = Mock(spec=QAConfig)
        cls.config.supabase_url = "https://mock.supabase.co"
        cls.config.supabase_key = "mock-key"
        cls.auditor = QAAuditor(cls.config)

    def test_gate_passes_with_valid_fields(self):
        """Un artículo con gancho, imagen 200 grande y audio 200 grande pasa el gate."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            """Devuelve (200, 250KB) para cualquier URL válida."""
            if url:
                return (200, 250 * 1024)
            return (-1, 0)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        self.assertEqual(res.severity, 'ok', f"Expected ok, got {res.severity}: {[i for i in res.issues]}")

    def test_gate_fails_on_empty_gancho(self):
        """Un artículo sin gancho debe fallar el gate."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': '',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            if url:
                return (200, 250 * 1024)
            return (-1, 0)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        gancho_issues = [i for i in res.issues if i['field'] == 'titulo_gancho_imagen']
        self.assertTrue(gancho_issues, "No se reportó gancho vacío")
        self.assertEqual(gancho_issues[0]['severity'], 'error')

    def test_gate_fails_on_404_image(self):
        """Una imagen 404 debe fallar el gate."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/missing.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            if 'missing' in url:
                return (404, 0)
            return (200, 250 * 1024)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        img_issues = [i for i in res.issues if i['field'] == 'image_url']
        self.assertTrue(img_issues, "No se reportó imagen 404")
        self.assertEqual(img_issues[0]['severity'], 'error')

    def test_gate_fails_on_zero_byte_audio(self):
        """Un audio de 0 bytes debe fallar el gate."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            if 'audio' in url:
                return (0, 0)  # 0 bytes sentinel
            return (200, 250 * 1024)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        audio_issues = [i for i in res.issues if i['field'] == 'audio_url']
        self.assertTrue(audio_issues, "No se reportó audio de 0 bytes")
        self.assertEqual(audio_issues[0]['severity'], 'error')

    def test_gate_no_audio_url_passes(self):
        """Un artículo sin audio_url (no se generó) no debe fallar el gate."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/img.jpg',
            # No hay audio_url
        }

        def mock_detail(url, timeout=5):
            if url:
                return (200, 250 * 1024)
            return (-1, 0)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        audio_issues = [i for i in res.issues if i['field'] == 'audio_url']
        self.assertEqual(len(audio_issues), 0, f"No debe haber issues de audio: {audio_issues}")

    def test_image_too_small_triggers_warning(self):
        """Una imagen de 5KB (thumbnail) debe generar warning."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/tiny.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            if 'tiny' in url:
                return (200, 5 * 1024)  # 5KB
            return (200, 250 * 1024)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        img_issues = [i for i in res.issues if i['field'] == 'image_url']
        self.assertTrue(img_issues, "No se reportó imagen chica")
        self.assertEqual(img_issues[0]['severity'], 'warning')
        self.assertIn('thumb', img_issues[0]['message'].lower())

    def test_audio_too_short_triggers_error(self):
        """Un audio de 20KB (< 50KB mínimo) debe generar error."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            if 'audio' in url:
                return (200, 20 * 1024)  # 20KB — por debajo del mínimo de 50KB
            return (200, 250 * 1024)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        audio_issues = [i for i in res.issues if i['field'] == 'audio_url']
        self.assertTrue(audio_issues, "No se reportó audio corto")
        self.assertEqual(audio_issues[0]['severity'], 'error')
        self.assertIn('corto', audio_issues[0]['message'].lower())

    def test_check_http_legacy_still_works(self):
        """El método legacy _check_http sigue devolviendo int."""
        from agents.qa_agent import QAAuditor

        def mock_detail(url, timeout=5):
            if url and 'audio' in url:
                return (0, 0)  # 0 bytes
            return (200, 250 * 1024)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            status = self.auditor._check_http('https://example.com/img.jpg')
            self.assertEqual(status, 200)
            status = self.auditor._check_http('https://example.com/audio.mp3')
            self.assertEqual(status, 0)


    def test_advisor_flags_reported_as_warning(self):
        """Bandera roja del advisor (minors/semantic_risk) → warning, no error: publica pero se loguea."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 7,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Arranque de la obra en el barrio',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
            'pan_zoom_config': [
                {'url': 'https://cdn.test/foto.jpg', 'mode': 'static',
                 'advisor': {'intent': 'retrato con menores', 'forbidden_flags': ['minors']}},
            ],
        }

        def mock_detail(url, timeout=5):
            if url:
                return (200, 250 * 1024)
            return (-1, 0)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        adv_issues = [i for i in res.issues if i['field'] == 'reencadre_advisor']
        self.assertTrue(adv_issues, "No se reportó la bandera del advisor")
        self.assertEqual(adv_issues[0]['severity'], 'warning')
        self.assertIn('minors', adv_issues[0]['message'])
        self.assertEqual(res.severity, 'warning')

    def test_advisor_without_flags_keeps_gate_ok(self):
        """Advisor sin banderas, advisor ausente o config vieja sin advisor → gate 'ok' intacto."""
        from agents.qa_agent import QAAuditor

        def mock_detail(url, timeout=5):
            if url:
                return (200, 250 * 1024)
            return (-1, 0)

        base = {
            'id': 8,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Arranque de la obra en el barrio',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }
        for extra in (
            {},                                                             # config vieja, sin pan_zoom
            {'pan_zoom_config': [{'url': 'x', 'mode': 'zoom_in'}]},       # sin advisor
            {'pan_zoom_config': [{'url': 'x', 'mode': 'zoom_in',
                                  'advisor': {'intent': 'contexto', 'forbidden_flags': []}}]},
        ):
            article = {**base, **extra}
            with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
                res = self.auditor.audit_pre_publication(article)
            self.assertEqual(res.severity, 'ok', f"Caso {extra}: {[i for i in res.issues]}")


class TestImageUrlResolutionGate(unittest.TestCase):
    """Item 4 — gate de dimensionalidad de URL: mínimo 640 px (lado mayor)."""

    @classmethod
    def setUpClass(cls):
        from agents.qa_agent import QAAuditor, QAConfig
        cls.config = Mock(spec=QAConfig)
        cls.config.supabase_url = "https://mock.supabase.co"
        cls.config.supabase_key = "mock-key"
        cls.auditor = QAAuditor(cls.config)

    def test_rejects_small_dimension_query_variant(self):
        """?w=500 es thumbnail aunque responda 200 y pese bien en HEAD."""
        from agents.qa_agent import QAAuditor
        self.assertFalse(QAAuditor.is_valid_image_url(
            'https://example.com.ar/wp-content/uploads/foto.jpg?w=500'))

    def test_accepts_large_dimension_query_variant(self):
        from agents.qa_agent import QAAuditor
        self.assertTrue(QAAuditor.is_valid_image_url(
            'https://example.com.ar/wp-content/uploads/foto.jpg?w=1024'))

    def test_accepts_large_four_digit_suffix_not_thumbnail(self):
        """-900x600 no es thumbnail: el gate es por dimensión, no por forma."""
        from agents.qa_agent import QAAuditor
        self.assertTrue(QAAuditor.is_valid_image_url(
            'https://example.com.ar/wp-content/uploads/foto-900x600.jpg'))

    def test_rejects_small_suffix_variant(self):
        """-512x384 sigue rechazado (lado mayor < 640)."""
        from agents.qa_agent import QAAuditor
        self.assertFalse(QAAuditor.is_valid_image_url(
            'https://example.com.ar/wp-content/uploads/foto-512x384.jpg'))

    def test_pre_publication_blocks_small_dimension_image_url(self):
        """Aunque el HEAD diga 200/250KB, la dimensionalidad chica es error."""
        from agents.qa_agent import QAAuditor
        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com.ar/wp-content/uploads/foto.jpg?w=500',
            'audio_url': 'https://example.com/audio.mp3',
        }

        def mock_detail(url, timeout=5):
            return (200, 250 * 1024) if url else (-1, 0)

        with patch.object(QAAuditor, '_check_http_detail', side_effect=mock_detail):
            res = self.auditor.audit_pre_publication(article)

        self.assertEqual(res.severity, 'error',
                         f"Expected error, got {res.severity}: {[i for i in res.issues]}")
        self.assertTrue(any(i['field'] == 'image_url' and i['severity'] == 'error'
                            for i in res.issues))


if __name__ == '__main__':
    unittest.main()
