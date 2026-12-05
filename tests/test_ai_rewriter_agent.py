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

    # ------------------------------------------------------------------
    # Nuevos tests: resolución de key Gemini + fallback completo
    # ------------------------------------------------------------------

    def test_gemini_provider_has_key_from_bank(self):
        """Si GEMINI_API_KEY (singular) no existe, el provider Gemini debe
        resolver su key del banco GEMINI_API_KEY_NN. Sin esto, Gemini queda
        muerto y el rewriter siempre usa Groq como P1."""
        key = self.agent.providers['gemini'].get('key')
        self.assertIsNotNone(
            key,
            "Gemini provider no tiene key: el banco GEMINI_API_KEY_NN no fue resuelto. "
            "Sin una key, Gemini es siempre 'key=None' y se saltea."
        )

    def test_fallback_produces_gancho_imagen(self):
        """El fallback heurístico debe producir un titulo_gancho_imagen
        que pase el _gancho_gate. Sin este campo, el downstream usa
        'titulo_optimizado' que no es el mismo formato."""
        title = "Obras viales: el municipio de Saladillo inaugura el nuevo acceso a la zona industrial"
        content = "El municipio de Saladillo inauguró este viernes el nuevo acceso a la zona industrial, " \
                  "una obra de 3 kilómetros que mejora el tránsito y los accesos."
        result = self.agent.local_heuristic_fallback(title, content)
        gancho = result.get('titulo_gancho_imagen', '')
        self.assertTrue(gancho, "El fallback no produce titulo_gancho_imagen")
        ok, motivo = self.agent._gancho_gate(gancho)
        self.assertTrue(ok, f"El gancho del fallback no pasa el gate: {motivo}")

    def test_fallback_produces_radial_title(self):
        """El fallback heurístico debe producir un titulo_radial de ≤ 12
        palabras para el TTS. Sin este campo, el downstream cae al
        titulo original (que puede ser de 20+ palabras)."""
        title = "Obras viales: el municipio de Saladillo inaugura el nuevo acceso a la zona industrial"
        content = "El municipio de Saladillo inauguró el nuevo acceso a la zona industrial."
        result = self.agent.local_heuristic_fallback(title, content)
        radial = result.get('titulo_radial', '')
        self.assertTrue(radial, "El fallback no produce titulo_radial")
        self.assertLessEqual(
            len(radial.split()), 12,
            f"titulo_radial excede 12 palabras: {radial!r}"
        )

    def test_fallback_content_is_condensed(self):
        """El contenido del fallback debe estar condensado (target 105 palabras)
        y no ser el texto original completo."""
        title = "Obras en el centro"
        long_content = " ".join(
            f"Oración de prueba número {i} sobre el tema local de Saladillo."
            for i in range(60)
        )
        result = self.agent.local_heuristic_fallback(title, long_content)
        condensed = result.get('contenido_optimizado', '')
        self.assertTrue(condensed)
        self.assertLess(len(condensed.split()), 150,
                        "El contenido condensado excede 150 palabras (debería ser ≤ ~105)")


if __name__ == '__main__':
    unittest.main()
