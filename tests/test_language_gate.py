"""Item 2 (2026-12-08) — gate de idioma: detector determinista + auditorías.

TDD: T1 detector puro, T2 auditorías QA con issue 'idioma'.
"""
import pytest
from unittest.mock import Mock

from agents.qa_agent import (
    _count_en_function_words,
    _is_non_spanish,
    QAAuditor,
    QAConfig,
)


def _qa_mock():
    """QAAuditor con config mockeada (mismo patrón que test_qa_pre_publish_gate)."""
    cfg = Mock(spec=QAConfig)
    cfg.supabase_url = "https://mock.supabase.co"
    cfg.supabase_key = "mock-key"
    return QAAuditor(cfg)


# ----------------------------------------------------------------- detector
class TestDetector:
    def test_titulo_forenses_1376_es_detectado(self):
        # El caso real publicado: ID 1376
        title = "What the Ticket Desk Can Say to Everyone Standing"
        assert _is_non_spanish(title, kind='title') is True

    def test_titulo_rioplatense_limpio(self):
        assert _is_non_spanish(
            "El municipio pondrá en marcha el nuevo centro de salud barrial",
            kind='title') is False

    def test_nombres_propios_en_ingles_no_disparan(self):
        # Function words only: 'Plate' no está en la lista; sin hits no hay flag.
        assert _is_non_spanish("River Plate empató en el Monumental", kind='title') is False

    def test_anglicismos_tecnicos_no_disparan(self):
        assert _is_non_spanish(
            "Saladillo sumará conectividad streaming y wifi en plazas municipales",
            kind='title') is False

    def test_cuerpo_ingles_denso_detectado(self):
        body = ("The city council will decide on the new water tariff next "
                "Tuesday after the public hearing. They said the proposal has "
                "been under review for months and everyone is waiting for the "
                "final answer from the department.")
        assert _is_non_spanish(body, kind='body') is True

    def test_cuerpo_espanol_largo_limpio(self):
        body = ("El intendente recorrió junto a los vecinos las nuevas obras de "
                "pavimento en el barrio Norte. La inversión municipal supera los "
                "cuatro millones de pesos y contempla also luminarias led en "
                "todas las cuadras comprendidas en el plan anual de obras. Los "
                "vecinos agradecieron la presencia de las autoridades y "
                "preguntaron por las fechas de finalización de cada tramo.")
        # 'also' es un solo token; densidad muy por debajo del umbral.
        assert _is_non_spanish(body, kind='body') is False

    def test_titulo_muy_corto_espanol_no_dispara(self):
        assert _is_non_spanish("Obras en la ruta 6", kind='title') is False

    def test_contador_devuelve_hits_y_tokens(self):
        hits, total = _count_en_function_words("The desk will say it to everyone")
        assert hits >= 4 and total >= 7


# ------------------------------------------------- auditoría post-reescritura
class TestAuditRewritten:
    @pytest.fixture()
    def qa(self):
        return _qa_mock()

    def _art(self, **over):
        base = {
            'id': 1,
            'titulo_ia': "El municipio inauguró la nueva sala de espera del hospital",
            'titulo_gancho_imagen': "Nueva sala de espera para el hospital local",
            'contenido_ia': ("La nueva sala de espera del hospital municipal fue "
                            "inaugurada esta mañana con la presencia del intendente "
                            "y autoridades locales. Los pacientes ya pueden usar "
                            "el espacio renovado con climatización y más cómodos "
                            "asientos para las consultas diarias de atención "
                            "primaria en Saladillo."),
            'image_url': "https://example.com/img.jpg",
            'meta_description': "Nueva sala de espera en el hospital de Saladillo.",
            'es_local_regional': True,
        }
        base.update(over)
        return base

    def test_articulo_en_espanol_sin_issue_idioma(self, qa):
        res = qa.audit_rewritten_article(self._art())
        assert not [i for i in res.issues if i['field'] == 'idioma']

    def test_titulo_en_ingles_dispara_issue_idioma_error(self, qa):
        res = qa.audit_rewritten_article(self._art(
            titulo_ia="What the Ticket Desk Can Say to Everyone Standing"))
        idioma = [i for i in res.issues if i['field'] == 'idioma']
        assert len(idioma) == 1
        assert idioma[0]['severity'] == 'error'

    def test_cuerpo_en_ingles_dispara_issue_idioma(self, qa):
        res = qa.audit_rewritten_article(self._art(
            contenido_ia=("The city council will decide on the new water tariff "
                          "next Tuesday after the public hearing. They said the "
                          "proposal has been under review for months and everyone "
                          "is waiting for the answer from the department of "
                          "public works in the province.")))
        idioma = [i for i in res.issues if i['field'] == 'idioma']
        assert len(idioma) == 1
        assert idioma[0]['severity'] == 'error'


# ------------------------------------------------------ auditoría publicada
class TestAuditPublished:
    @pytest.fixture()
    def qa(self):
        return _qa_mock()

    def _row(self, **over):
        base = {
            'id': 1376,
            'title': "El club organizó la fiesta de fin de año en el salón social",
            'text': ("El club Saladillo organizó la fiesta de fin de año con "
                     "más de doscientos socios en el salón social. Hubo cena, "
                     "baile y reconocimientos para los deportistas del año en "
                     "todas las disciplinas actividades recreativas de la "
                     "institución durante la temporada completa."),
            'audio_url': "https://example.com/a.mp3",
            'url_slide': "https://example.com/s.html",
            'image_url': "https://example.com/img.jpg",
        }
        base.update(over)
        return base

    def test_fila_publicada_en_espanol_sin_issue_idioma(self, qa):
        res = qa.audit_published_article(self._row())
        assert not [i for i in res.issues if i['field'] == 'idioma']

    def test_fila_publicada_con_titulo_ingles(self, qa):
        # Reconstrucción del forense 1376: título inglés publicado.
        res = qa.audit_published_article(self._row(
            title="What the Ticket Desk Can Say to Everyone Standing"))
        idioma = [i for i in res.issues if i['field'] == 'idioma']
        assert len(idioma) == 1 and idioma[0]['severity'] == 'error'

    def test_issue_idioma_no_reemplaza_otros_checks(self, qa):
        # Audio vacío sigue siendo error aparte del idioma.
        res = qa.audit_published_article(self._row(
            title="What the Ticket Desk Can Say to Everyone Standing",
            audio_url=""))
        fields = {i['field'] for i in res.issues if i['severity'] == 'error'}
        assert 'idioma' in fields and 'audio_url' in fields


# ------------------------------------------------- prompt del rewriter (T3)
class TestRewriterPrompt:
    @pytest.fixture()
    def rw(self):
        from agents.ai_rewriter_agent import AiRewriterAgent
        return AiRewriterAgent()

    def test_create_prompt_incluye_regla_de_idioma(self, rw):
        prompt = rw.create_prompt("Título", "Cuerpo de prueba")
        assert "IDIOMA (innegociable)" in prompt
        # La regla 5 (anti-medios) sigue numerada igual: dependencias documentadas.
        assert "5." in prompt

    def test_force_espanol_agrega_directiva_de_reintento(self, rw):
        normal = rw.create_prompt("Título", "Cuerpo")
        retry = rw.create_prompt("Título", "Cuerpo", force_espanol=True)
        assert "REINTENTO OBLIGATORIO DE IDIOMA" in retry
        assert "REINTENTO OBLIGATORIO DE IDIOMA" not in normal

    def test_rewrite_article_propaga_force_espanol_al_prompt(self, rw, monkeypatch):
        # Se capture el prompt que llega al proveedor sin tocar la red.
        prompts = []

        def fake_call(prov_key, prompt, prov):
            prompts.append(prompt)
            return {
                'es_local_regional': True,
                'titulo_radial': "El municipio avanza con las obras del centro",
                'titulo_gancho_imagen': "Obras del centro: el municipio avanza con todo",
                'contenido_optimizado': "El municipio avanza con las obras del centro.",
                'meta_description': "Obras en el centro.",
            }

        monkeypatch.setattr(rw, '_call_provider', fake_call)
        rw.rewrite_article({'title': "What the desk says", 'text': "The city council..."})
        assert all("IDIOMA (innegociable)" in p for p in prompts)

        prompts.clear()
        rw.rewrite_article({'title': "What the desk says", 'text': "The city council..."},
                           force_espanol=True)
        assert any("REINTENTO OBLIGATORIO DE IDIOMA" in p for p in prompts)


# -------------------------------------- gate PASO 3 del orquestador (T4) ----
class _QAResStub:
    def __init__(self, issues):
        self.issues = issues
        self.severity = ('error' if any(i['severity'] == 'error' for i in issues)
                         else 'warning' if issues else 'ok')

    def is_ok(self):
        return self.severity == 'ok'


class _QAStub:
    """Articles con '_lang_bad': True disparan issue 'idioma' en cada auditoría."""
    def audit_rewritten_article(self, art):
        if art.get('_lang_bad'):
            return _QAResStub([{'field': 'idioma', 'severity': 'error',
                                'message': 'titulo_ia en idioma no español'}])
        return _QAResStub([])


class _RewriterStub:
    def __init__(self, retry_ok=True):
        self.calls = []
        self.retry_ok = retry_ok

    def rewrite_article(self, art, force_espanol=False):
        self.calls.append(force_espanol)
        if force_espanol and self.retry_ok:
            return {'_lang_bad': False, 'titulo_ia': 'El municipio avanza con las obras'}
        return {}


class _OrchStub:
    from agents.orchestrator_agent import OrchestratorAgent as _OA
    _qa_paso3_audit_and_gate = _OA._qa_paso3_audit_and_gate
    _descolgar_draft_si_bloqueado = _OA._descolgar_draft_si_bloqueado

    def __init__(self, qa, rewriter):
        self.qa = qa
        self.rewriter_agent = rewriter
        self.storage_agent = None  # los tests que lo prueban lo pisan


class TestPaso3LanguageGate:
    def _art(self, **over):
        base = {'id': 1, 'titulo_ia': 'Obras en el centro', 'contenido_ia': 'cuerpo'}
        base.update(over)
        return base

    def test_sin_problemas_no_intenta_nada_y_conserva_todo(self):
        rw = _RewriterStub()
        arts = [self._art(), self._art(id=2)]
        kept = _OrchStub(_QAStub(), rw)._qa_paso3_audit_and_gate(arts)
        assert len(kept) == 2 and rw.calls == []

    def test_idioma_detectado_reintenta_una_vez_y_conserva_si_mejora(self):
        rw = _RewriterStub(retry_ok=True)
        arts = [self._art(titulo_ia='What the desk says', _lang_bad=True)]
        kept = _OrchStub(_QAStub(), rw)._qa_paso3_audit_and_gate(arts)
        assert len(kept) == 1
        assert rw.calls == [True]  # exactamente UN reintento, con force_espanol
        assert kept[0]['titulo_ia'] == 'El municipio avanza con las obras'

    def test_idioma_persistente_bloquea_la_publicacion(self):
        rw = _RewriterStub(retry_ok=False)
        arts = [self._art(id=1376, titulo_ia='What the desk says', _lang_bad=True),
                self._art(id=2)]
        kept = _OrchStub(_QAStub(), rw)._qa_paso3_audit_and_gate(arts)
        assert [a['id'] for a in kept] == [2]
        assert rw.calls == [True]

    def test_otros_errores_no_disparan_reintento_ni_bloqueo(self):
        class _OnlyImageErrQA(_QAStub):
            def audit_rewritten_article(self, art):
                return _QAResStub([{'field': 'image_url', 'severity': 'error',
                                    'message': 'URL inválida'}])
        rw = _RewriterStub()
        kept = _OrchStub(_OnlyImageErrQA(), rw)._qa_paso3_audit_and_gate([self._art()])
        assert len(kept) == 1 and rw.calls == []

    def test_reintento_rejected_por_editorial_tambien_se_bloquea(self):
        class _RejRewriter(_RewriterStub):
            def rewrite_article(self, art, force_espanol=False):
                self.calls.append(force_espanol)
                return {'rejected': True, 'es_local_regional': False}
        rw = _RejRewriter()
        kept = _OrchStub(_QAStub(), rw)._qa_paso3_audit_and_gate(
            [self._art(_lang_bad=True)])
        assert kept == []


# ------------------------------------------------------- backfill (T5) -------
class TestBackfillPlanRow:
    @pytest.fixture()
    def blg(self):
        import importlib.util, os
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         'scripts', 'backfill_language_gate.py')
        spec = importlib.util.spec_from_file_location('backfill_language_gate', p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def _row(self, **over):
        base = {'id': 1, 'title': 'Obras en el centro de Saladillo',
                'text': 'El municipio avanza con las obras. ' * 4,
                'created_at': '2026-12-08T10:00:00+00:00',
                'updatedAt': '2026-12-08T10:00:00+00:00'}
        base.update(over)
        return base

    def test_ingles_nuevo_bloqueable_por_pipeline(self, blg):
        plan = blg.plan_row(self._row(title='What the desk will say to everyone'),
                            now='2026-12-08T12:00:00+00:00')
        assert plan['action'] == 'block_new'

    def test_update_sobre_base_inglesa_no_se_repara(self, blg):
        plan = blg.plan_row(self._row(title='What the desk will say to everyone',
                                      updatedAt='2026-12-08T11:30:00+00:00'),
                            now='2026-12-08T12:00:00+00:00')
        assert plan['action'] == 'block_updated'
        assert 'no se repara' in plan['reason']

    def test_ingles_viejo_va_a_revision_editorial(self, blg):
        plan = blg.plan_row(self._row(title='What the desk will say to everyone',
                                      created_at='2026-12-01T10:00:00+00:00',
                                      updatedAt='2026-12-01T10:00:00+00:00'),
                            now='2026-12-08T12:00:00+00:00')
        assert plan['action'] == 'block_stale'

    def test_espanol_ok(self, blg):
        plan = blg.plan_row(self._row(), now='2026-12-08T12:00:00+00:00')
        assert plan['action'] == 'ok'


# --------------- draft bloqueado no debe reencolarse cada ciclo (T6) --------
class TestDraftBlockedNoRequeue:
    class _StorageStub:
        def __init__(self):
            self.calls = []

        def mark_draft_blocked(self, db_id, reason='blocked_language'):
            self.calls.append((db_id, reason))

    def _stub(self, retry_ok):
        orch = _OrchStub(_QAStub(), _RewriterStub(retry_ok=retry_ok))
        orch.storage_agent = self._StorageStub()
        return orch

    def test_draft_bloqueado_se_fuera_del_pool_de_reencolado(self):
        orch = self._stub(retry_ok=False)
        art = {'id': 77, 'db_id': 77, 'db_status': 'draft',
               'titulo_ia': 'What the desk says', '_lang_bad': True}
        kept = orch._qa_paso3_audit_and_gate([art])
        assert kept == []
        assert orch.storage_agent.calls == [(77, 'blocked_language')]

    def test_update_bloqueado_no_toca_la_publicacion_existente(self):
        orch = self._stub(retry_ok=False)
        art = {'id': 88, 'titulo_ia': 'What the desk says', '_lang_bad': True}
        kept = orch._qa_paso3_audit_and_gate([art])
        assert kept == []
        assert orch.storage_agent.calls == []  # update: no se escribe nada en DB

    def test_draft_no_bloqueado_no_se_marca(self):
        orch = self._stub(retry_ok=True)
        art = {'id': 99, 'db_id': 99, 'db_status': 'draft',
               'titulo_ia': 'What the desk says', '_lang_bad': True}
        kept = orch._qa_paso3_audit_and_gate([art])
        assert len(kept) == 1
        assert orch.storage_agent.calls == []


class TestWhitelistCompleteness:
    def test_function_words_del_spec_incluidos(self):
        # Spec §A enumera explícitamente estos; el whitelist debe cubrirlos.
        for w in ('over', 'under', 'without', 'everyone', 'between', 'during',
                  'their', 'would', 'could', 'should', 'said'):
            assert _count_en_function_words(f"the {w} cat") == (2, 3), w

    def test_ambiguedades_con_espanol_siguen_fuera(self):
        # as, it, may, no, si, me, te, se: nunca cuentan.
        assert _count_en_function_words("as it may no si me te se") == (0, 8)
