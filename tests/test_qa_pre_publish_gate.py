"""Tests para el QA agent: gate pre-publicación."""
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
        """Un artículo con gancho, imagen 200 y audio > 0 bytes pasa el gate."""
        from agents.qa_agent import QAAuditor

        article = {
            'id': 1,
            'title': 'Prueba',
            'titulo_gancho_imagen': 'Obras en el centro de Saladillo hoy',
            'image_url': 'https://example.com/img.jpg',
            'audio_url': 'https://example.com/audio.mp3',
        }

        with patch.object(QAAuditor, '_check_http', return_value=200):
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

        with patch.object(QAAuditor, '_check_http', return_value=200):
            res = self.auditor.audit_pre_publication(article)

        gancho_issues = [i for i in res.issues if i['field'] == 'titulo_gancho_imagen']
        self.assertTrue(gancho_issues, "No se reportó gancho vacío")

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

        def mock_check_http(url, timeout=5):
            if 'missing' in url:
                return 404
            return 200

        with patch.object(QAAuditor, '_check_http', side_effect=mock_check_http):
            res = self.auditor.audit_pre_publication(article)

        img_issues = [i for i in res.issues if i['field'] == 'image_url']
        self.assertTrue(img_issues, "No se reportó imagen 404")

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

        def mock_check_http(url, timeout=5):
            if 'audio' in url:
                return 0  # 0 = content-length 0
            return 200

        with patch.object(QAAuditor, '_check_http', side_effect=mock_check_http):
            res = self.auditor.audit_pre_publication(article)

        audio_issues = [i for i in res.issues if i['field'] == 'audio_url']
        self.assertTrue(audio_issues, "No se reportó audio de 0 bytes")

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

        with patch.object(QAAuditor, '_check_http', return_value=200):
            res = self.auditor.audit_pre_publication(article)

        audio_issues = [i for i in res.issues if i['field'] == 'audio_url']
        self.assertEqual(len(audio_issues), 0, f"No debe haber issues de audio: {audio_issues}")


if __name__ == '__main__':
    unittest.main()
