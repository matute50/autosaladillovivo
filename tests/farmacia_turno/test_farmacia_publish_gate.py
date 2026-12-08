# -*- coding: utf-8 -*-
"""Gate de publicación: las notas de farmacia de turno NUNCA entran al feed.

La capa FarmaciaOverlay del reproductor ya muestra la farmacia de turno (tabla
`farmacia_turno`); si una nota de InfoSaladillo de ese tipo se filtra, no debe
guardarse ni publicarse como noticia (ni como card en el feed).
"""

from agents.orchestrator_agent import filter_notas_de_turno


def test_filter_excluye_notas_de_turno():
    """Títulos con la firma ☎ / 'farmacia de turno' se descartan."""
    articulos = [
        {"title": "Farmacia de Turno – Orianda – ☎ 02344 430381"},
        {"title": "Orianda – Av Belgrano N° 3498 – ☎ 02344 430381"},
    ]
    mantenidas, descartadas = filter_notas_de_turno(articulos)
    assert mantenidas == []
    assert len(descartadas) == 2


def test_filter_conserva_notas_comunes():
    """Noticias normales que mencionan farmacias NO se descartan."""
    articulos = [
        {"title": "Robo en el centro comercial"},
        {"title": "La farmacia del barrio inauguró un delivery"},
        {"title": "Vecinos reclaman más seguridad en Belgrano 3400"},
    ]
    mantenidas, descartadas = filter_notas_de_turno(articulos)
    assert len(mantenidas) == 3
    assert descartadas == []


def test_filter_mantiene_orden_y_no_mutar():
    """El filtro mezcla ambos casos sin reordenar ni modificar las listas."""
    articulos = [
        {"title": "Nota común uno"},
        {"title": "FARMACIA DE TURNO – Manzano – ☎ 02344 432175"},
        {"title": "Nota común dos"},
    ]
    mantenidas, descartadas = filter_notas_de_turno(articulos)
    assert [a["title"] for a in mantenidas] == ["Nota común uno", "Nota común dos"]
    assert len(descartadas) == 1
    assert len(articulos) == 3  # la lista original no se toca


def test_filter_titulos_vacios_no_rompen():
    """Artículos sin título (o con título None) sobreviven al filtro."""
    mantenidas, descartadas = filter_notas_de_turno([{"title": None}, {}])
    assert len(mantenidas) == 2
    assert descartadas == []
