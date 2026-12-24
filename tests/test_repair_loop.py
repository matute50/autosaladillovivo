"""Item 1 — bucle de reparación post-QA-Final.

T1: plan_repairs (puro): issue-fields de QA-Final -> acciones de reparación.
    T2: RepairLedger (tope de reintentos persistente).
    T3: RepairLoop.run (receta audio->slide->gancho->image + re-QA).
"""
import json

import pytest

from agents.repair_agent import plan_repairs, RepairLedger


def _err(article_id, *fields, **over):
    e = {
        'article_id': article_id,
        'title': f'Nota {article_id}',
        'severity': 'error',
        'issues': [{'field': f, 'severity': 'error', 'message': f'{f} mal'} for f in fields],
    }
    e.update(over)
    return e


class TestPlanRepairs:
    def test_audio_error_maps_to_audio_action(self):
        plan = plan_repairs([_err(1378, 'audio_url')])
        assert plan == {1378: ['audio']}

    def test_audio_and_slide_orders_audio_first(self):
        # El slide necesita el audio nuevo y su duración: orden canonical.
        plan = plan_repairs([_err(1378, 'url_slide', 'audio_url')])
        assert plan == {1378: ['audio', 'slide']}

    def test_slide_only_maps_to_slide(self):
        plan = plan_repairs([_err(11, 'url_slide')])
        assert plan == {11: ['slide']}

    def test_image_error_maps_to_image_action(self):
        plan = plan_repairs([_err(1376, 'image_url')])
        assert plan == {1376: ['image']}

    def test_title_and_text_errors_are_not_auto_repairable(self):
        # Items 2/3 (idioma / cuerpo): este bucle no toca contenido.
        plan = plan_repairs([_err(1376, 'title', 'text')])
        assert plan == {}

    def test_warning_only_articles_are_skipped(self):
        row = {
            'article_id': 5,
            'title': 'x',
            'severity': 'warning',
            'issues': [{'field': 'audio_url', 'severity': 'warning', 'message': 'lento'}],
        }
        assert plan_repairs([row]) == {}

    def test_mixed_repairable_and_pending(self):
        # 1378 real: audio vacío + slide vacío + cuerpo corto (warning).
        row = {
            'article_id': 1378,
            'title': 'Necrológica... no, esta es normal',
            'severity': 'error',
            'issues': [
                {'field': 'audio_url', 'severity': 'error', 'message': 'Audio vacío'},
                {'field': 'url_slide', 'severity': 'error', 'message': 'Diapositiva vacío'},
                {'field': 'text', 'severity': 'warning', 'message': 'Cuerpo demasiado corto'},
            ],
        }
        assert plan_repairs([row]) == {1378: ['audio', 'slide']}

    def test_empty_input(self):
        assert plan_repairs([]) == {}

    def test_dedupe_and_order_stable(self):
        plan = plan_repairs([_err(2, 'image_url', 'audio_url', 'image_url')])
        assert plan == {2: ['audio', 'image']}


class TestRepairLedger:
    def test_fresh_ledger_allows_first_attempts(self, tmp_path):
        ledger = RepairLedger(tmp_path / 'repair_attempts.json')
        assert ledger.can_attempt(1378) is True
        assert ledger.attempts(1378) == 0

    def test_register_increments_and_persists(self, tmp_path):
        path = tmp_path / 'repair_attempts.json'
        ledger = RepairLedger(path)
        ledger.register(1378)
        ledger.register(1378)
        # Reapertura: el tope debe sobrevivir entre ciclos del pipeline.
        again = RepairLedger(path)
        assert again.attempts(1378) == 2
        assert again.can_attempt(1378) is True

    def test_max_attempts_blocks_fourth_try(self, tmp_path):
        path = tmp_path / 'repair_attempts.json'
        ledger = RepairLedger(path, max_attempts=3)
        for _ in range(3):
            ledger.register(11)
        assert RepairLedger(path, max_attempts=3).can_attempt(11) is False

    def test_corrupt_file_restarts_clean_without_crashing(self, tmp_path):
        path = tmp_path / 'repair_attempts.json'
        path.write_text('no es json {{{', encoding='utf-8')
        ledger = RepairLedger(path)
        assert ledger.attempts(1) == 0
        ledger.register(1)
        assert json.loads(path.read_text(encoding='utf-8')) == {'1': 1}

    def test_missing_file_created_on_first_register(self, tmp_path):
        path = tmp_path / 'sub' / 'repair_attempts.json'
        ledger = RepairLedger(path)
        ledger.register(7)
        assert path.exists()


# ---------------- T3: RepairLoop.run con agentes fake (sin red real) --------

class FakeResp:
    def __init__(self, payload=None, status_code=200):
        self._payload = payload if payload is not None else []
        self.status_code = status_code
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeRequests:
    def __init__(self, rows_by_id=None):
        self.rows_by_id = {str(k): v for k, v in (rows_by_id or {}).items()}
        self.gets = []
        self.patches = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append((url, dict(params or {})))
        key = str((params or {}).get('id', '')).replace('eq.', '')
        row = self.rows_by_id.get(key)
        return FakeResp([row] if row else [])

    def patch(self, url, params=None, json=None, headers=None, timeout=None):
        self.patches.append({'params': dict(params or {}), 'json': dict(json or {})})
        return FakeResp(status_code=200)


class FakeAudio:
    def __init__(self, audio_url='https://mock/audio.mp3', dur=12.3):
        self.audio_url = audio_url
        self.last_audio_duration = dur
        self.calls = []

    def process_article_audio(self, **kw):
        self.calls.append(kw)
        return self.audio_url


class FakeSlide:
    def __init__(self, url='https://mock/slide.html'):
        self.url = url
        self.calls = []

    def process_article_slide(self, **kw):
        self.calls.append(kw)
        return self.url


class FakeRewriter:
    def __init__(self, result=None):
        self.result = result if result is not None else {
            'titulo_gancho_imagen': 'Camiones nuevos para la recolección'}
        self.calls = []

    def rewrite_article(self, payload):
        self.calls.append(payload)
        return self.result


class FakeQA:
    def __init__(self, severity='ok'):
        self.severity = severity
        self.audited_rows = []
        self.fixed_images = []

    def audit_published_article(self, row):
        self.audited_rows.append(dict(row))
        from agents.qa_agent import QAResult
        r = QAResult(article_id=row.get('id'), title=row.get('title', ''))
        if self.severity == 'error':
            r.add_issue('text', 'error', 'Cuerpo corto')
        return r

    def auto_fix_image(self, article_id, cand):
        self.fixed_images.append((article_id, cand))
        return True


def _row(aid=1378, **over):
    row = {
        'id': aid,
        'title': 'Nuevos camiones para la recolección de residuos',
        'text': 'palabra ' * 80,
        'meta_description': 'desc',
        'image_url': 'https://x.example/img.jpg',
        'images_urls': ['https://x.example/img.jpg'],
        'audio_url': None,
        'url_slide': None,
        'titulo_gancho_imagen': 'Los camiones que cambian el servicio',
    }
    row.update(over)
    return row


def _make_loop(tmp_path, monkeypatch, rows_by_id=None, **agent_over):
    from agents import repair_agent
    fake_http = FakeRequests(rows_by_id)
    monkeypatch.setattr(repair_agent, 'requests', fake_http)
    storage = type('S', (), {
        'base_rest_url': 'https://mock.supabase.co/rest/v1/articles',
        'get_headers': lambda self, masked: {'apikey': 'test'},
    })()
    audio = agent_over.get('audio') or FakeAudio()
    slide = agent_over.get('slide') or FakeSlide()
    rewriter = agent_over.get('rewriter') or FakeRewriter()
    qa = agent_over.get('qa') or FakeQA()
    ledger = agent_over.get('ledger') or RepairLedger(tmp_path / 'repair_attempts.json')
    loop = repair_agent.RepairLoop(
        storage=storage, audio=audio, slide=slide,
        rewriter=rewriter, qa=qa, ledger=ledger,
    )
    return loop, fake_http, audio, slide, rewriter, qa, ledger


class TestRepairLoopRun:
    def test_audio_and_slide_repair_patches_with_duration_tail(self, tmp_path, monkeypatch):
        loop, http, audio, slide, rewriter, qa, ledger = _make_loop(
            tmp_path, monkeypatch, {1378: _row()})
        summary = loop.run([_err(1378, 'audio_url', 'url_slide')])
        patch = http.patches[-1]['json']
        assert patch['audio_url'] == 'https://mock/audio.mp3'
        # Cola de 1 s exacta para el fade (animation_duration = audio + 1).
        assert patch['animation_duration'] == 13.3
        assert patch['url_slide'] == 'https://mock/slide.html'
        # El slide se genera CON el audio nuevo y su duración real.
        assert slide.calls[-1]['audio_url'] == 'https://mock/audio.mp3'
        assert slide.calls[-1]['audio_duration'] == 12.3
        # Gancho sano: no se re-writea contenido que está bien.
        assert rewriter.calls == []
        assert summary['repaired'] == 1
        assert ledger.attempts(1378) == 1

    def test_necrologica_es_salteada_no_reparada(self, tmp_path, monkeypatch):
        # Firma real de placa CESPAZ (parte de PEDRO JORGE AZPEITIA, 2026-12-08).
        # Desde 2026-12-24 la necrológica ni siquiera llega acá (gate de PASO 1
        # y PASO 7); este test sostiene la última barrera: si una placa ya está
        # en Supabase y QA-Final la reporta, el RepairLoop no gasta audio/slide.
        row = _row(title='Necrológica Azpeitia', audio_url=None, url_slide=None)
        loop, http, audio, slide, *_ = _make_loop(tmp_path, monkeypatch, {1378: row})
        # QA-Final ya entrega el title real en el dict de error_articles:
        # la necrológica se filtra antes de gastar fetch ni generación.
        summary = loop.run([_err(1378, 'audio_url', 'url_slide',
                                 title='Necrológica Azpeitia')])
        assert summary['skipped_necro'] == 1
        assert http.gets == []
        assert audio.calls == []
        assert slide.calls == []

    def test_noticia_de_fallecimiento_desarrollada_si_se_repara(self, tmp_path, monkeypatch):
        """Regresión auditada 2026-12-24: articles.id=1720 'Falleció transportista
        en una planta de acopio' quedó muda y sin slide porque la keyword
        'falleció' la marcaba necrológica. Una noticia con hecho, contexto y
        reclamos NO es placa: entra al bucle y se le repara audio y slide."""
        titulo = 'Falleció transportista en una planta de acopio'
        row = _row(title=titulo, audio_url=None, url_slide=None)
        loop, http, audio, slide, *_ = _make_loop(tmp_path, monkeypatch, {1378: row})
        summary = loop.run([_err(1378, 'audio_url', 'url_slide', title=titulo)])
        assert summary['skipped_necro'] == 0
        assert summary['repaired'] == 1
        assert audio.calls != []
        assert slide.calls != []

    def test_ledger_cap_blocks_fourth_cycle(self, tmp_path, monkeypatch):
        ledger = RepairLedger(tmp_path / 'repair_attempts.json', max_attempts=3)
        for _ in range(3):
            ledger.register(11)
        loop, http, audio, *_ = _make_loop(
            tmp_path, monkeypatch, {11: _row(11)}, ledger=ledger)
        summary = loop.run([_err(11, 'audio_url')])
        assert summary['skipped_max'] == 1
        assert audio.calls == []
        assert ledger.attempts(11) == 3

    def test_gancho_copy_of_title_is_regenerated(self, tmp_path, monkeypatch):
        title = 'Nuevos camiones para la recolección de residuos'
        row = _row(titulo_gancho_imagen=title)  # el bug del gancho copiado
        loop, http, *_ , rewriter, qa, ledger = _make_loop(
            tmp_path, monkeypatch, {1378: row})
        loop.run([_err(1378, 'audio_url')])
        assert len(rewriter.calls) == 1
        patch = http.patches[-1]['json']
        assert patch['titulo_gancho_imagen'] == 'Camiones nuevos para la recolección'

    def test_gancho_rejected_by_rewriter_is_not_patched(self, tmp_path, monkeypatch):
        row = _row(titulo_gancho_imagen='')
        rewriter = FakeRewriter(result={'rejected': True})
        loop, http, *_ = _make_loop(
            tmp_path, monkeypatch, {1378: row}, rewriter=rewriter)
        loop.run([_err(1378, 'audio_url')])
        patch = http.patches[-1]['json']
        assert 'titulo_gancho_imagen' not in patch

    def test_max_per_cycle_caps_workload(self, tmp_path, monkeypatch):
        rows = {i: _row(i) for i in range(1, 8)}
        loop, http, audio, *_ = _make_loop(tmp_path, monkeypatch, rows)
        summary = loop.run([_err(i, 'audio_url') for i in range(1, 8)])
        assert summary['attempted'] == 5

    def test_kill_switch_disables_entire_loop(self, tmp_path, monkeypatch):
        monkeypatch.setenv('QA_REPAIR_ENABLED', '0')
        loop, http, audio, *_ = _make_loop(tmp_path, monkeypatch, {1378: _row()})
        summary = loop.run([_err(1378, 'audio_url')])
        assert summary['enabled'] is False
        assert http.gets == []

    def test_reqa_still_error_is_reported(self, tmp_path, monkeypatch):
        qa = FakeQA(severity='error')
        loop, http, *_ = _make_loop(tmp_path, monkeypatch, {1378: _row()}, qa=qa)
        summary = loop.run([_err(1378, 'audio_url')])
        assert summary['still_error'] == 1
        assert summary['details'][0]['article_id'] == 1378

    def test_image_action_uses_candidates_and_qa_autofix(self, tmp_path, monkeypatch):
        row = _row(
            1376,
            image_url='https://x.example/camiones1-80x80.webp',
            images_urls=['https://x.example/camiones1.webp'],
            audio_url='https://mock/audio.mp3', url_slide='https://mock/s.html',
        )
        loop, http, audio, slide, rewriter, qa, ledger = _make_loop(
            tmp_path, monkeypatch, {1376: row})
        summary = loop.run([_err(1376, 'image_url')])
        # Candidato 1376-style: primero la variante desufijada de la propia image_url.
        assert qa.fixed_images == [(1376, 'https://x.example/camiones1.jpg')] or \
               qa.fixed_images == [(1376, 'https://x.example/camiones1.webp')]
        assert audio.calls == [] and slide.calls == []
        # El re-QA se hace con la imagen ya reparada.
        assert qa.audited_rows[-1]['image_url'] == qa.fixed_images[0][1]

    def test_audio_failure_still_repairs_slide_with_existing_audio(self, tmp_path, monkeypatch):
        audio = FakeAudio(audio_url=None, dur=None)
        row = _row(audio_url='https://x.example/viejo.mp3')
        loop, http, audio, slide, *_ = _make_loop(
            tmp_path, monkeypatch, {1378: row}, audio=audio)
        loop.run([_err(1378, 'audio_url', 'url_slide')])
        patch = http.patches[-1]['json']
        assert 'audio_url' not in patch
        assert 'animation_duration' not in patch
        assert patch['url_slide'] == 'https://mock/slide.html'


class TestRepairLedgerPathTypes:
    def test_accepts_plain_str_path(self, tmp_path):
        # El orchestrator pasa os.path.join(...) (str), no pathlib.
        ledger = RepairLedger(str(tmp_path / 'repair_attempts.json'))
        ledger.register(1378)
        assert RepairLedger(str(tmp_path / 'repair_attempts.json')).attempts(1378) == 1


# ---------------- T4: wiring _post_qa_repair en el orquestador --------------

class _OrchestratorStub:
    """Invoca el método real del orchestrator sin construir sus agentes."""
    from agents.orchestrator_agent import OrchestratorAgent as _OA
    _post_qa_repair = _OA._post_qa_repair

    def __init__(self):
        self.qa = object()
        self.audio_agent = object()
        self.slide_agent = object()
        self.rewriter_agent = object()


class FakeLoop:
    instances = []

    def __init__(self, **kw):
        FakeLoop.kw = kw
        self.runs = []

    def run(self, errs):
        self.runs.append(errs)
        if isinstance(self.runs[-1], int):
            raise RuntimeError('boom simulado')
        return {'enabled': True, 'attempted': 1, 'repaired': 1, 'still_error': 0,
                'skipped_necro': 0, 'skipped_max': 0, 'details': []}


@pytest.fixture
def patched_loop(monkeypatch):
    from agents import repair_agent
    monkeypatch.setattr(repair_agent, 'RepairLoop', FakeLoop)
    FakeLoop.instances = []
    return FakeLoop


class TestOrchestratorWiring:
    def _storage(self):
        return type('S', (), {'base_rest_url': 'https://mock/x',
                              'get_headers': lambda self, m: {}})()

    def test_method_exists_on_orchestrator(self):
        from agents.orchestrator_agent import OrchestratorAgent
        assert callable(getattr(OrchestratorAgent, '_post_qa_repair', None))

    def test_repair_runs_only_when_errors_present(self, patched_loop):
        stub = _OrchestratorStub()
        errs = [{'article_id': 1, 'title': 't', 'severity': 'error', 'issues': []}]
        report = {'errors': 1, 'error_articles': errs}
        stub._post_qa_repair(report, self._storage())
        assert report['repair']['repaired'] == 1

    def test_no_repair_when_zero_errors(self, patched_loop):
        stub = _OrchestratorStub()
        report = {'errors': 0, 'error_articles': []}
        stub._post_qa_repair(report, self._storage())
        assert 'repair' not in report

    def test_loop_failure_never_breaks_pipeline_cycle(self, patched_loop):
        stub = _OrchestratorStub()
        # run() lanza: el método debetragar la excepción y seguir.
        report = {'errors': 1, 'error_articles': 42}
        stub._post_qa_repair(report, self._storage())  # no debe explotar
        assert 'repair' not in report


class TestUnreparableVisibility:
    """Spec §C Item 2: fila severity error cuyo plan queda vacío (ej. 'idioma')
    no debe desaparecer del radar: skipped_unreparable + log, sin fetch."""

    def test_error_sin_accion_reparable_cuenta_como_unreparable(self, tmp_path, monkeypatch):
        loop, http, audio, *_ = _make_loop(tmp_path, monkeypatch, {})
        art = {'article_id': 1376, 'severity': 'error',
               'title': 'What the Ticket Desk Can Say',
               'issues': [{'field': 'idioma', 'severity': 'error',
                           'message': "Título detectado en inglés: 'What the ...'"}]}
        summary = loop.run([art])
        assert summary['skipped_unreparable'] == 1
        assert http.gets == []      # no gasta fetch
        assert audio.calls == []    # no genera nada
        assert summary['attempted'] == 0

    def test_error_mixto_reparable_y_unreparable_cuenta_solo_la_no_reparable(self, tmp_path, monkeypatch):
        loop, http, *_ = _make_loop(tmp_path, monkeypatch, {1378: _row()})
        art = {'article_id': 1378, 'severity': 'error', 'title': 'Title ok',
               'issues': [{'field': 'idioma', 'severity': 'error', 'message': 'm'},
                          {'field': 'audio_url', 'severity': 'error', 'message': 'm2'}]}
        summary = loop.run([art])
        # La fila entra al plan (audio reparable) => NO es unreparable.
        assert summary['skipped_unreparable'] == 0
        assert summary['attempted'] == 1
