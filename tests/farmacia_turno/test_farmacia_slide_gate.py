"""Gate de farmacia de turno: NUNCA debe generarse slide para la nota diaria de
farmacia. La capa FarmaciaOverlay del reproductor ya cubre ese dato.

Los títulos reales (InfoSaladillo, categoría 41) llevan el carácter ☎:
  "Farmacia Orianda – Av Belgrano N° 3498 – ☎ 02344 430381"  (id 1377)
  "Manzano – Av Rivadavia Nº 2103 – ☎ 02344 432175"          (id 1358)
"""
import unittest

from agents.farmacia_turno_agent import FarmaciaTurnoAgent
from agents.slide_generator_agent import SlideGeneratorAgent


TITULOS_FARMACIA = [
    "Farmacia Orianda – Av Belgrano N° 3498 – ☎ 02344 430381",
    "Orianda – Av Belgrano N° 3498 – ☎ 02344 430381",
    "Farmacia Manzano – Av Rivadavia Nº 2103 – ☎ 02344 432175",
    "Manzano – Av Rivadavia Nº 2103 – ☎ 02344 432175",
    "Farmacia Libertad - Av. Rivadavia 3158 - ☎ 2345-532872",
    "Farmacia de turno – Manzano",
    "FARMACIA DE TURNO DEL DIA",
]

TITULOS_NOTICIA = [
    "HCD | Solicitan al Municipio incluir al barrio 31 de Julio en la ordenanza",
    "120 años del hospital “Dr. Posadas” de Saladillo – Entretelones de una jornada",
    "Últimos días para inscribirse a Contador Público, Licenciatura en Administración",
    "Qué puede decir el mostrador de entradas a quienes están cerca",
    "“A 120 años de la jornada fundacional del Hospital Dr. Posadas”",
    "Noticias municipales",
    "Recolocan adoquines en la esquina de Mariano Acosta y el Pasaje Moreno",
    "Fútbol de Veteranos: Argentino nuevo puntero a 2 fechas de terminar el torneo",
    # Nota laboral que menciona farmacia y teléfono: NO es nota de turno.
    "Oportunidad laboral: Farmacia busca personal – Tel 2344 456789",
    "",
    None,
]


class FarmaciaTurnoGateTests(unittest.TestCase):
    def test_detecta_todas_las_variantes_reales(self):
        for t in TITULOS_FARMACIA:
            self.assertTrue(
                FarmaciaTurnoAgent.es_nota_de_turno(t),
                f"debería ser nota de turno: {t!r}",
            )

    def test_no_detecta_noticias_comunes(self):
        for t in TITULOS_NOTICIA:
            self.assertFalse(
                FarmaciaTurnoAgent.es_nota_de_turno(t),
                f"NO debería ser nota de turno: {t!r}",
            )

    def test_process_article_slide_devuelve_none_sin_efectos(self):
        # Agente sin __init__: si el gate funciona, no se toca nada de red/DB.
        agent = SlideGeneratorAgent.__new__(SlideGeneratorAgent)
        for t in TITULOS_FARMACIA:
            result = agent.process_article_slide(
                article_id=999,
                title=t,
                text="Farmacia de turno de Saladillo.",
                audio_url="",
                image_urls=["https://example.com/foto.jpg"],
                audio_duration=10,
            )
            self.assertIsNone(result, f"el slide de {t!r} debería omitirse")


if __name__ == "__main__":
    unittest.main()
