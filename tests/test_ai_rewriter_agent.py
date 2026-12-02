import unittest
from agents.ai_rewriter_agent import AiRewriterAgent

# Palabras que un titular NUNCA debe dejar sueltas al final (contrato editorial del clamp).
DANGLING = {
    'y', 'o', 'u', 'e', 'de', 'del', 'al', 'a', 'con', 'en', 'para', 'por',
    'que', 'se', 'sus', 'su', 'un', 'una', 'el', 'la', 'los', 'las', 'lo',
    'sobre', 'desde', 'hasta', 'entre', 'tras', 'sin', 'según', 'como',
    'donde', 'cuando', 'mientras', 'aunque', 'pero', 'durante', 'mediante',
    'hacia', 'ante', 'pese', 'salvo', 'cabe',
}


class AiRewriterAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = AiRewriterAgent()

    def assertCoherentClamp(self, result, max_words, original):
        """El recorte debe: caber en max_words, cerrar con palabra propia y ser prefijo del original."""
        words = result.split()
        self.assertLessEqual(len(words), max_words)
        self.assertGreaterEqual(len(words), 3)
        last = words[-1].lower().strip(',.¡!¿?;:')
        self.assertNotIn(last, DANGLING, f"el titular cierra con '{last}': {result!r}")
        # Continuidad: se corta, no se reordena ni se parafrasea.
        self.assertTrue(original.startswith(result))

    def test_local_heuristic_fallback_title_within_gancho_limit(self):
        # Titulo de 19 palabras: el fallback debe recortarlo al limite del gancho (14).
        title = ("Esta es una noticia con un titulo ridículamente largo que "
                 "supera ampliamente el limite para el gancho de imagen")
        content = ("El municipio de Saladillo anunció obras importantes en el centro "
                   "de la ciudad para mejorar el tránsito y los accesos.")

        result = self.agent.local_heuristic_fallback(title, content)
        titulo = result['titulo_optimizado']

        self.assertTrue(titulo.startswith("Esta es una noticia"))
        self.assertCoherentClamp(titulo, 14, title)

    def test_local_heuristic_fallback_keeps_short_title_intact(self):
        # Un titulo por debajo del limite no debe tocarse: el clamp no acorta por capricho.
        title = "Obras en el centro de Saladillo"
        content = ("El municipio de Saladillo anunció obras importantes en el centro "
                   "de la ciudad para mejorar el tránsito y los accesos.")

        result = self.agent.local_heuristic_fallback(title, content)

        self.assertEqual(title, result['titulo_optimizado'])

    def test_enforce_max_words_on_title(self):
        title_7_words = "Gran festejo por el aniversario de Saladillo"
        title_5_words = "Gran aniversario en Saladillo Norte"

        self.assertEqual(7, len(title_7_words.split()))
        self.assertEqual(5, len(title_5_words.split()))

        trimmed_7 = self.agent._clamp_title_to_max_words(title_7_words, max_words=6)
        trimmed_5 = self.agent._clamp_title_to_max_words(title_5_words, max_words=6)

        # Con max 6 el corte caía en "de": retrocede una palabra y queda en 5.
        self.assertEqual("Gran festejo por el aniversario", trimmed_7)
        self.assertCoherentClamp(trimmed_7, 6, title_7_words)
        # Por debajo del limite no se recorta.
        self.assertEqual(title_5_words, trimmed_5)

    def test_clamp_avoids_dangling_word_at_gancho_limit(self):
        # Caso real: 15 palabras, el corte exacto en 14 cerraba con "a".
        title = "El municipio habilitó el nuevo paseo costero y invita a las familias de la zona"
        trimmed = self.agent._clamp_title_to_max_words(title, max_words=14)
        self.assertCoherentClamp(trimmed, 14, title)


if __name__ == '__main__':
    unittest.main()
