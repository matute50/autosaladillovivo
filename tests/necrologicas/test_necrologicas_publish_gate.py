# -*- coding: utf-8 -*-
"""
Gate de publicación de necrológicas — TDD (RED→GREEN), 2026-12-24.

AUDITORÍA QUE ORIGINA ESTE ARCHIVO (id articles 1722 "Necrológica Gestal"):
  - La necrológica CESPAZ entraba al pipeline de noticias, se reescribía con IA
    (PASO 3) y se PUBLICABA (PASO 7) sin audio ni slide (PASO 4/5 la omitían).
  - QAAuditor.audit_pre_publication() NO la bloquea: chequea el audio solo
    `if audio_url:` — un audio ausente es invisible para el gate.
  - PASO 1 y PASO 7 solo tenían red de seguridad para FARMACIA
    (filter_notas_de_turno / FarmaciaTurnoAgent.es_nota_de_turno).
  - Efecto: card muda en el feed + `/noticia/<slug>` 200 OK + duplicada con la
    tarjeta Velador (tabla `necrologicas`) + 199 errores [QA-Final ERROR] en
    logs/automation.log. 21 artículos distintos afectados, 37 ocurrencias.
  - Daño colateral: "Falleció transportista en una planta de acopio" (id 1720)
    quedó sin audio y sin slide porque `_NECROLOGY_KEYWORDS` matcheaba
    "falleció" — una noticia legítima de accidente se quedó muda.

DECISIÓN EDITORIAL DEL SOCIO HUMANO (2026-12-24): Opción A.
  Las necrológicas (partes CESPAZ) NUNCA se publican como noticia: el dato ya
  vive en la tabla `necrologicas` y se muestra en la tarjeta Velador.
  Una noticia desarrollada sobre un fallecimiento (accidente, causa, rol,
  contexto) SÍ es noticia y conserve audio y slide.

SEÑAL DE LA CLASIFICACIÓN (no la palabra "falleció"):
  título que empieza con Necrológica/Esquela/Obituario, slug/path de sección
  necrológica, o fórmula de parte ("CESPAZ informa", "sus restos son velados",
  "sepelio:", "q.e.p.d."). La palabra "falleció" sola NO clasifica.
"""
import time

import pytest

from agents.orchestrator_agent import OrchestratorAgent, filter_necrologicas
from agents.scraper_agent import es_noticia_necrologica


# --------------------------------------------------------------------------
# Fixtures reales (texts tomados de las filas y del HTML servido del sitio)
# --------------------------------------------------------------------------
PARTE_GESTAL = {
    'id': 1722,
    'title': 'Necrológica Gestal',
    'text': ('CESPAZ informa que falleció a la edad de 79 años MARTA SUSANA GESTAL. '
             'Sus restos son velados en sala de Del Carril. Sepelio: día 24/12/2026 a las 15:00 horas.'),
    'url': 'https://infosaladillo.com.ar/necrologica-gestal/',
}

PARTE_LEICIAGA = {
    'id': 1600,
    'title': 'Necrológica: Juan Rafael Leiciaga “TITO”',
    'text': ('CESPAZ informa que falleció a la edad de 68 años JUAN RAFAEL LEICIAGA. '
             'Sus restos son velados en sala “A”. Se celebrarán exequias en la iglesia parroquial.'),
    'url': 'https://infosaladillo.com.ar/necrologica-leiciaga/',
}

PARTE_ESQUELA = {
    'id': 1601,
    'title': 'Esquela - Familia Rapanelli',
    'text': 'La familia Rapanelli comunica el fallecimiento de su padre. Q.E.P.D.',
    'url': 'https://abcsaladillo.com.ar/esquela-familia-rapanelli/',
}

# Noticia desarrollada de un fallecimiento: NO es parte, es nota de seguridad.
NOTICIA_ACCIDENTE = {
    'id': 1720,
    'title': 'Falleció transportista en una planta de acopio',
    'text': ('Un transportista de 41 años murió este martes mientras trabajaba en una planta de '
             'acopio de la ruta 205. El sindicato reclamó más controles de seguridad y el Municipio '
             'pedió una investigación a la empresa. El trabajador era vecino de Del Carril.'),
    'url': 'https://infosaladillo.com.ar/fallecio-transportista-planta-de-acopio/',
}

# La palabra "fallecido" aparece solo de paso, en una nota de obras públicas.
NOTICIA_CON_MENCION_LATERAL = {
    'id': 1730,
    'title': 'El Municipio remodeló la plaza y recordó a un vecino fallecido',
    'text': ('La plaza central tendrá nuevas luminarias y veredas. Durante el acto se homenajeó a un '
             'vecino fallecido hace dos décadas, que donó los terrenos en 1968.'),
    'url': 'https://abcsaladillo.com.ar/municipio-remodelo-la-plaza/',
}

NOTICIA_NORMAL = {
    'id': 1740,
    'title': 'Bomberos de Del Carril celebró 42 años de servicio',
    'text': 'El cuartel organizó un acto, un almuerzo y una muestra de equipos para la comunidad.',
    'url': 'https://ahorasaladillo-diariodigital.com.ar/bomberos-del-carril-42-anos/',
}


# --------------------------------------------------------------------------
# 1) Clasificación estructural (la usan scraper, orchestrator y repair_agent)
# --------------------------------------------------------------------------
@pytest.mark.parametrize('art', [PARTE_GESTAL, PARTE_LEICIAGA, PARTE_ESQUELA])
def test_partes_necrologicas_se_detectan(art):
    assert es_noticia_necrologica(art['title'], art['text'], art['url']) is True


@pytest.mark.parametrize('art', [NOTICIA_ACCIDENTE, NOTICIA_CON_MENCION_LATERAL, NOTICIA_NORMAL])
def test_noticias_desarrolladas_no_se_detectan_como_necrologicas(art):
    """Hoy esto falla para NOTICIA_ACCIDENTE: la keyword 'falleció' la marcaba
    necrológica y la dejaba sin audio y sin slide."""
    assert es_noticia_necrologica(art['title'], art['text'], art['url']) is False


def test_campo_es_necrologica_del_scraper_coherente_con_el_gate():
    """NOTICIA_ACCIDENTE debe llegar a PASO 4/5 con flag False (audio y slide)."""
    for art in (NOTICIA_ACCIDENTE, NOTICIA_CON_MENCION_LATERAL, NOTICIA_NORMAL):
        flag = es_noticia_necrologica(art['title'], art['text'], art['url'])
        assert flag is False, art['title']
    for art in (PARTE_GESTAL, PARTE_LEICIAGA, PARTE_ESQUELA):
        assert es_noticia_necrologica(art['title'], art['text'], art['url']) is True


def test_titulo_o_texto_vacios_no_rompen_la_deteccion():
    assert es_noticia_necrologica('', '', '') is False
    assert es_noticia_necrologica(None, None, None) is False
    assert es_noticia_necrologica('Necrológica Gestal') is True


def test_parte_en_el_sidebar_no_convierte_una_noticia_en_necrologica():
    """Los portales pegan el parte de CESPAZ en la barra lateral: si ese texto
    cae dentro del cuerpo extraído, la noticia NO debe descartarse. La fórmula
    de placa cuenta sólo si abre el cuerpo (lead), no si aparece más abajo."""
    noticia = ('La nueva terminal de micros del microcentro quedó habilitada esta semana tras '
               'ocho meses de obra. El municipio informó que habrá doce dársenas, iluminación LED '
               'y una parada para bicicletas. Los vecinos podrán consultar el cronograma en el '
               'sitio oficial y en los carteles de la estación. La empresa a cargo adelantó que '
               'la segunda etapa, con galería cerrada, licitará en marzo y contempla una plazo de '
               'nueve meses de ejecución.')
    sidebar = (' CESPAZ informa que falleció a la edad de 79 años MARTA SUSANA GESTAL. '
               'Sus restos son velados en sala de Del Carril. Q.E.P.D.')
    assert es_noticia_necrologica(
        'Habilitaron la nueva terminal de micros del microcentro',
        noticia + sidebar,
        'https://infosaladillo.com.ar/habilitaron-terminal-microcentro/') is False

    # La misma placa, cuando abre el cuerpo, sí es necrológica.
    assert es_noticia_necrologica(
        'Falleció Marta Susana Gestal', sidebar.strip(),
        'https://infosaladillo.com.ar/fallecio-marta-susana-gestal/') is True


# --------------------------------------------------------------------------
# 2) Gate de PASO 1: las partes no se guardan ni se reescriben
# --------------------------------------------------------------------------
def test_filter_descarta_partes_y_conserva_noticias():
    mantenidas, descartadas = filter_necrologicas([PARTE_GESTAL, NOTICIA_ACCIDENTE, NOTICIA_NORMAL])
    assert [a['id'] for a in mantenidas] == [1720, 1740]
    assert [a['id'] for a in descartadas] == [1722]


def test_filter_conserva_orden_y_no_mutar_entrada():
    entrada = [NOTICIA_NORMAL, PARTE_LEICIAGA, NOTICIA_ACCIDENTE]
    snapshot = [dict(a) for a in entrada]
    mantenidas, descartadas = filter_necrologicas(entrada)
    assert [a['id'] for a in mantenidas] == [1740, 1720]
    assert [a['id'] for a in descartadas] == [1600]
    assert entrada == snapshot, 'el filtro no debe modificar la lista que recibe'


def test_filter_titulos_vacios_no_rompe():
    mantenidas, descartadas = filter_necrologicas([
        {'title': None, 'text': None, 'url': 'https://x.ar/a/'},
        {'title': '', 'text': '', 'url': ''},
    ])
    assert len(mantenidas) == 2
    assert descartadas == []


# --------------------------------------------------------------------------
# 3) Gate real en el orquestador: PASO 1 no la guarda y PASO 7 no la publica
#    (harness stub, sin red ni Supabase; oracle = la card muda de la fila 1722)
# --------------------------------------------------------------------------
class _FakeScraper:
    def __init__(self, articles):
        self._articles = articles

    def scrape_all(self, limit_per_source=10, existing_hashes=None):
        return list(self._articles)


class _FakeStorage:
    def __init__(self, pending=()):
        self._pending = list(pending)
        self.saved_drafts = []
        self.updated = []

    def verify_connection(self):
        return True

    def find_recent_processed_articles(self, days=3, limit=150):
        return []

    def find_pending_ai_articles(self, limit=5):
        return list(self._pending)

    def save_draft(self, art):
        self.saved_drafts.append(art.get('title'))
        return {'id': art.get('id') or 999}

    def update_with_ai_audio_and_slide(self, article_id=None, ai_data=None,
                                       audio_url=None, slide_url=None):
        self.updated.append(article_id)
        return True


class _FakeRewriter:
    def rewrite_article(self, art, **kwargs):
        return {'titulo_ia': art.get('title'), 'contenido_ia': art.get('text'),
                'es_local_regional': True,
                'titulo_gancho_imagen': 'Gancho de prueba valido'}


class _FakePublisher:
    def __init__(self):
        self.published = []

    def publish_article(self, article_id, image_url=None, immediate=True):
        self.published.append(article_id)
        return True


def _orchestrator_stub(monkeypatch, tmp_path, scraper, storage):
    """OrchestratorAgent sin agentes reales: same código de PASO 1..7, stubs en las bordes."""
    import agents.orchestrator_agent as orch_mod

    monkeypatch.setattr(orch_mod, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(orch_mod, 'LOGS_DIR', str(tmp_path))
    monkeypatch.setattr(time, 'sleep', lambda _s: None)

    orch = OrchestratorAgent.__new__(OrchestratorAgent)
    orch.limit_per_source = 1
    orch.immediate_publish = True
    orch.enable_audio = True
    orch.enable_slides = True
    orch.running = False
    orch.thread = None
    orch.last_execution = None
    orch.execution_count = 0
    orch.scraper_agent = scraper
    orch.storage_agent = storage
    orch.rewriter_agent = _FakeRewriter()
    orch.publisher_agent = _FakePublisher()
    # Con flag True, PASO 4/5 piden audio/slide a estos agentes; los stubbeamos
    # para que el ciclo llegue a PASO 7 sin tocar la red.
    class _NoMedia:
        def process_article_audio(self, *a, **k):
            return 'audio://stub'

        def process_article_slide(self, *a, **k):
            return 'slide://stub'

        def generate_audio_filename(self, *a, **k):
            return 'a.mp3'

        def generate_slide_filename(self, *a, **k):
            return 's.html'

        def upload_audio(self, *a, **k):
            return 'audio://stub'

        def upload_slide(self, *a, **k):
            return 'slide://stub'

    orch.audio_agent = _NoMedia()
    orch.slide_agent = _NoMedia()
    orch.qa = None
    return orch


def test_orquestador_no_guarda_ni_publica_necrologicas(monkeypatch, tmp_path):
    storage = _FakeStorage()
    orch = _orchestrator_stub(
        monkeypatch, tmp_path,
        _FakeScraper([dict(PARTE_GESTAL), dict(NOTICIA_ACCIDENTE)]), storage)

    assert orch.run_full_pipeline() is True
    assert 'Necrológica Gestal' not in storage.saved_drafts, \
        'la necrológica no debe guardarse como borrador (PASO 1)'
    assert 1722 not in orch.publisher_agent.published, \
        'la necrológica no debe publicarse (card muda en el feed)'
    assert 1720 in orch.publisher_agent.published, \
        'la noticia de accidente sí debe publicarse con audio y slide'


def test_orquestador_no_publica_necrologica_recuperada_de_borrador(monkeypatch, tmp_path):
    """Red de seguridad en PASO 7 para borradores viejos ya guardados en Supabase
    (el mismo lugar donde está la red de farmacia)."""
    storage = _FakeStorage(pending=[dict(PARTE_GESTAL), dict(NOTICIA_NORMAL)])
    orch = _orchestrator_stub(monkeypatch, tmp_path, _FakeScraper([]), storage)

    assert orch.run_full_pipeline() is True
    assert 1722 not in orch.publisher_agent.published
    assert 1740 in orch.publisher_agent.published
