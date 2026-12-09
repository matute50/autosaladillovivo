"""Gate duro de longitud del cuerpo (Item 3, 2026-12-08).

Un cuerpo por encima del límite de locución NO debe publicarse: QA emite un
issue 'cuerpo_largo' con severity 'error', el orquestador dispara UN reintento
de reescritura con la directiva reforzada (force_breve) y, si persiste, bloquea
(el draft se descuelga con motivo 'blocked_length'). Las categorías long-form
registradas en LONG_BODY_EXEMPT_CATEGORIES bajan el issue a 'warning' (se
publica con log, no bloquea).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.qa_agent import (  # noqa: E402
    HARD_BODY_WORD_LIMIT,
    LONG_BODY_EXEMPT_CATEGORIES,
    QAAuditor,
    QAConfig,
    body_length_issue,
    body_word_count,
)


# ─── bodies deterministas en español neutro (no disparan el gate de idioma) ──
_BASE = ['obra', 'barrio', 'vecino', 'ruta', 'escuela', 'plaza', 'club',
         'cosecha', 'municipio', 'centro']


def body(n: int) -> str:
    """Cuerpo de exactamente n palabras, todas española-inocuas."""
    return ' '.join(_BASE[i % len(_BASE)] for i in range(n))


@pytest.fixture()
def qa():
    return QAAuditor(QAConfig('https://example.supabase.co', 'k'))


# ─────────────────────────────────────────────────────────── detector unit ──
class TestBodyWordCount:
    def test_cuenta_palabras_acentuadas_como_una(self):
        assert body_word_count('reunión estación administración') == 3

    def test_cuenta_exacta_del_body_generado(self):
        assert body_word_count(body(150)) == 150
        assert body_word_count(body(151)) == 151

    def test_vacio_es_cero(self):
        assert body_word_count('') == 0
        assert body_word_count(None) == 0


class TestBodyLengthIssue:
    def test_por_encima_del_limite_es_error(self):
        sev, msg = body_length_issue(body(HARD_BODY_WORD_LIMIT + 1))
        assert sev == 'error'
        assert str(HARD_BODY_WORD_LIMIT + 1) in msg

    def test_limite_exacto_no_es_issue(self):
        assert body_length_issue(body(HARD_BODY_WORD_LIMIT)) is None

    def test_por_debajo_no_es_issue(self):
        assert body_length_issue(body(110)) is None

    def test_categoria_exenta_baja_a_warning(self, monkeypatch):
        monkeypatch.setattr('agents.qa_agent.LONG_BODY_EXEMPT_CATEGORIES',
                            frozenset({'Entrevistas'}))
        sev, _ = body_length_issue(body(400), categoria='Entrevistas')
        assert sev == 'warning'

    def test_categoria_no_exenta_sigue_error(self):
        assert 'Local' not in LONG_BODY_EXEMPT_CATEGORIES
        sev, _ = body_length_issue(body(400), categoria='Local')
        assert sev == 'error'


# ────────────────────────────────── audit_rewritten_article (gate duro) ──────
def _art(contenido, categoria=None, **over):
    a = {
        'id': 1,
        'titulo_ia': 'Obras en el centro de Saladillo',
        'contenido_ia': contenido,
        'image_url': 'https://x.test/img.jpg',
        'meta_description': 'meta valida corta',
        'es_local_regional': True,
    }
    if categoria:
        a['categoria'] = categoria
    a.update(over)
    return a


def _issues(res, field):
    return [i for i in res.issues if i.get('field') == field]


class TestAuditRewrittenLength:
    def test_cuerpo_largo_es_error_bloqueante(self, qa):
        res = qa.audit_rewritten_article(_art(body(160)))
        largo = _issues(res, 'cuerpo_largo')
        assert largo and largo[0]['severity'] == 'error'
        assert res.severity == 'error'

    def test_cuerpo_dentro_del_limite_no_bloquea(self, qa):
        res = qa.audit_rewritten_article(_art(body(110)))
        assert _issues(res, 'cuerpo_largo') == []

    def test_limite_exacto_no_bloquea(self, qa):
        res = qa.audit_rewritten_article(_art(body(HARD_BODY_WORD_LIMIT)))
        assert _issues(res, 'cuerpo_largo') == []

    def test_una_palabra_over_el_limite_bloquea(self, qa):
        res = qa.audit_rewritten_article(_art(body(HARD_BODY_WORD_LIMIT + 1)))
        assert _issues(res, 'cuerpo_largo')[0]['severity'] == 'error'

    def test_categoria_exenta_baja_a_warning_no_bloquea(self, qa, monkeypatch):
        monkeypatch.setattr('agents.qa_agent.LONG_BODY_EXEMPT_CATEGORIES',
                            frozenset({'Entrevistas'}))
        res = qa.audit_rewritten_article(_art(body(400), categoria='Entrevistas'))
        largo = _issues(res, 'cuerpo_largo')
        assert largo and largo[0]['severity'] == 'warning'
        # sin otros errores → no queda bloqueante
        assert res.severity == 'warning'

    def test_no_duplica_la_señal_en_contenido_ia(self, qa):
        # la longitud vive SOLO en 'cuerpo_largo'; contenido_ia no re-emite
        # "demasiado largo" para no mandar dos señales de un mismo defecto.
        res = qa.audit_rewritten_article(_art(body(400)))
        contenido = _issues(res, 'contenido_ia')
        assert all('largo' not in i['message'].lower() for i in contenido)


# ─────────────────────────────────── audit_published_article (visibilidad) ───
def _row(text, **over):
    r = {
        'id': 5,
        'title': 'Obras viales en Saladillo',
        'text': text,
        'audio_url': 'https://x.test/a.mp3',
        'url_slide': 'https://x.test/s.png',
        'image_url': 'https://x.test/img.jpg',
    }
    r.update(over)
    return r


class TestAuditPublishedLength:
    def test_publicado_largo_queda_error_cuerpo_largo(self, qa):
        res = qa.audit_published_article(_row(body(220)))
        largo = _issues(res, 'cuerpo_largo')
        assert largo and largo[0]['severity'] == 'error'

    def test_publicado_ok_no_emite_cuerpo_largo(self, qa):
        res = qa.audit_published_article(_row(body(100)))
        assert _issues(res, 'cuerpo_largo') == []


# ──────────────────────────────────── rewriter: directiva force_breve ────────
def _rewriter():
    from agents.ai_rewriter_agent import AiRewriterAgent
    try:
        return AiRewriterAgent()
    except Exception:
        return AiRewriterAgent.__new__(AiRewriterAgent)


class TestRewriterForceBreve:
    def test_force_breve_inyecta_directiva(self):
        p = _rewriter().create_prompt('Título', 'contenido', force_breve=True)
        assert 'REINTENTO OBLIGATORIO DE LONGITUD' in p

    def test_sin_force_breve_no_inyecta(self):
        p = _rewriter().create_prompt('Título', 'contenido')
        assert 'REINTENTO OBLIGATORIO DE LONGITUD' not in p

    def test_force_breve_no_borra_directiva_normal_de_extencion(self):
        # la regla base "80 y 110 palabras" sigue presente en ambos casos
        assert '80 y 110' in _rewriter().create_prompt('T', 'c', force_breve=True)
        assert '80 y 110' in _rewriter().create_prompt('T', 'c')


# ───────────────────────────────── QA-Paso3 gate (orquestador) ───────────────
class _QAResStub:
    def __init__(self, issues):
        self.issues = issues
        self.severity = 'ok'
        for i in issues:
            if i['severity'] == 'error':
                self.severity = 'error'
            elif i['severity'] == 'warning' and self.severity != 'error':
                self.severity = 'warning'

    def is_ok(self):
        return self.severity == 'ok'


class _QAStub:
    def audit_rewritten_article(self, art):
        issues = []
        if art.get('_lang_bad'):
            issues.append({'field': 'idioma', 'severity': 'error',
                           'message': 'idioma no español'})
        if art.get('_len_bad'):
            issues.append({'field': 'cuerpo_largo', 'severity': 'error',
                           'message': 'cuerpo demasiado largo'})
        return _QAResStub(issues)


class _LenRewriterStub:
    """Registra (force_espanol, force_breve) de cada reintento."""
    def __init__(self, fix_len=True, fix_lang=True):
        self.calls = []
        self.fix_len = fix_len
        self.fix_lang = fix_lang

    def rewrite_article(self, art, force_espanol=False, force_breve=False):
        self.calls.append((force_espanol, force_breve))
        out = {}
        if force_espanol and self.fix_lang:
            out['_lang_bad'] = False
        if force_breve and self.fix_len:
            out['_len_bad'] = False
        return out


class _OrchStub:
    from agents.orchestrator_agent import OrchestratorAgent as _OA
    _qa_paso3_audit_and_gate = _OA._qa_paso3_audit_and_gate
    _descolgar_draft_si_bloqueado = _OA._descolgar_draft_si_bloqueado

    def __init__(self, qa, rewriter):
        self.qa = qa
        self.rewriter_agent = rewriter
        self.storage_agent = None

    class _StorageStub:
        def __init__(self):
            self.calls = []

        def mark_draft_blocked(self, db_id, reason='blocked_language'):
            self.calls.append((db_id, reason))

    def with_storage(self):
        self.storage_agent = self._StorageStub()
        return self


def _draft(**over):
    a = {'id': 10, 'db_id': 10, 'db_status': 'draft',
         'titulo_ia': 'Obras en el centro', 'contenido_ia': 'cuerpo'}
    a.update(over)
    return a


class TestPaso3LengthGate:
    def test_cuerpo_largo_reintenta_una_vez_y_conserva_si_mejora(self):
        rw = _LenRewriterStub()
        arts = [_draft(_len_bad=True)]
        kept = _OrchStub(_QAStub(), rw)._qa_paso3_audit_and_gate(arts)
        assert len(kept) == 1
        assert rw.calls == [(False, True)]  # UN reintento, con force_breve

    def test_cuerpo_largo_persistente_bloquea_y_descuelga_con_motivo(self):
        orch = _OrchStub(_QAStub(), _LenRewriterStub(fix_len=False)).with_storage()
        art = _draft(id=501, db_id=501, _len_bad=True)
        kept = orch._qa_paso3_audit_and_gate([art, _draft(id=2, db_id=2)])
        assert [a['id'] for a in kept] == [2]
        assert orch.storage_agent.calls == [(501, 'blocked_length')]

    def test_idioma_y_cuerpo_largo_disparan_UN_reintento_combinado(self):
        rw = _LenRewriterStub()
        art = _draft(_lang_bad=True, _len_bad=True)
        kept = _OrchStub(_QAStub(), rw)._qa_paso3_audit_and_gate([art])
        assert len(kept) == 1
        # un único rewrite con ambas banderas levantadas
        assert rw.calls == [(True, True)]

    def test_reintento_rejected_por_editorial_se_bloquea(self):
        class _RejRewriter(_LenRewriterStub):
            def rewrite_article(self, art, force_espanol=False, force_breve=False):
                self.calls.append((force_espanol, force_breve))
                return {'rejected': True, 'es_local_regional': False}
        orch = _OrchStub(_QAStub(), _RejRewriter()).with_storage()
        art = _draft(id=602, db_id=602, _len_bad=True)
        kept = orch._qa_paso3_audit_and_gate([art])
        assert kept == []
        assert orch.storage_agent.calls == [(602, 'blocked_language')]

    def test_otros_errores_no_disparan_reintento_de_longitud(self):
        class _OnlyImageErrQA(_QAStub):
            def audit_rewritten_article(self, art):
                return _QAResStub([{'field': 'image_url', 'severity': 'error',
                                    'message': 'URL inválida'}])
        rw = _LenRewriterStub()
        kept = _OrchStub(_OnlyImageErrQA(), rw)._qa_paso3_audit_and_gate([_draft()])
        assert len(kept) == 1 and rw.calls == []

    def test_update_bloqueado_no_toca_la_publicacion_existente(self):
        orch = _OrchStub(_QAStub(), _LenRewriterStub(fix_len=False)).with_storage()
        # sin db_status='draft' → update: no se escribe en DB
        art = {'id': 703, 'db_id': 703, 'titulo_ia': 'Obras', '_len_bad': True}
        kept = orch._qa_paso3_audit_and_gate([art])
        assert kept == []
        assert orch.storage_agent.calls == []
