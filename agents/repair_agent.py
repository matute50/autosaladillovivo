"""
repair_agent.py — Bucle de reparación post-QA-Final (Item 1, 2026-12-08).

QA-Final detectaba errores (audio vacío, slide vacío, imagen inválida) y solo
los logueaba; los regeneradores (regenerate_recent_audio.py, regenerar_slides.py,
backfill_gancho.py) existían pero nadie los llamaba. Este módulo:

  1. plan_repairs: traduce los issue-fields de QA-Final a acciones concretas.
  2. RepairLedger: tope de reintentos por artículo (evita re-generar lo
     irreparable cada 30 minutos).
  3. RepairLoop: ejecuta la receta ya probada por los scripts ad-hoc
     (audio → slide con galería completa → gancho validado → imagen),
     parchea Supabase y re-audita.

Ruling editorial (decidida 2026-12-24, Opción A): las necrológicas se EXCLUYEN
del bucle porque no son noticias: la placa la muestra la tarjeta Velador desde
la tabla `necrologicas`. El gate duro está en OrchestratorAgent (PASO 1 y
PASO 7); acá queda la última barrera por si una placa ya estaba guardada en
Supabase. Una NOTICIA de fallecimiento (accidente, causa, reclamos) no es
placa y sí se repara. Los errores de 'title'/'text' tampoco se reparan acá
(Items 2/3: idioma y cuerpo).
"""

from __future__ import annotations

import logging
import os

import requests

from .qa_agent import suggest_image_repair_candidates
from .scraper_agent import es_noticia_necrologica
from utils.tts_normalizer import resolve_article_parts

logger = logging.getLogger(__name__)

# issue-field de QA-Final -> acción de reparación
_FIELD_ACTIONS = {
    'audio_url': 'audio',
    'url_slide': 'slide',
    'image_url': 'image',
}

# Orden canonical: el slide necesita el audio nuevo y su duración real.
_ACTION_ORDER = ['audio', 'slide', 'image']

# Tope de artículos reparados por ciclo (cada ciclo corre cada 30 min;
# proteger la cuota de claves Gemini/TTS ante rachas de errores).
MAX_PER_CYCLE = 5

# Columnas mínimas que necesita el bucle para regenerar (verificada contra
# la tabla articles; 'tono' NO existe — no seleccionar).
_FETCH_FIELDS = ('id,title,text,meta_description,image_url,og_image_url,'
                 'images_urls,audio_url,url_slide,titulo_gancho_imagen,'
                 'body_voice_tuning')


def looks_like_title_copy(gancho: str, title: str) -> bool:
    """True si el gancho es solo el título recortado (mismo gate que backfill_gancho.py)."""
    g = (gancho or '').strip().lower().rstrip('.…')
    t = (title or '').strip().lower()
    return bool(g) and (g == t or t.startswith(g))


class RepairLedger:
    """Contador persistente de intentos de reparación por artículo.

    Evita que el bucle re-genere lo irreparable cada 30 minutos: después de
    `max_attempts` intentos el artículo queda excluido hasta una decisión
    manual. Tolerante a archivo corrupto (empieza limpio y sobrescribe).
    """

    def __init__(self, path, max_attempts: int = 3):
        from pathlib import Path
        self.path = Path(path)
        self.max_attempts = max_attempts
        self._counts = self._load()

    def _load(self) -> dict:
        try:
            import json
            with open(self.path, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                return {str(k): int(v) for k, v in raw.items()}
        except (FileNotFoundError, ValueError, OSError):
            pass
        return {}

    def _save(self):
        import json
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump(self._counts, f, ensure_ascii=False, indent=2)

    def attempts(self, article_id) -> int:
        return int(self._counts.get(str(article_id), 0))

    def can_attempt(self, article_id) -> bool:
        return self.attempts(article_id) < self.max_attempts

    def register(self, article_id):
        self._counts[str(article_id)] = self.attempts(article_id) + 1
        self._save()


def plan_repairs(error_articles):
    """Mapea artículos con severity 'error' a {article_id: [acciones]}.

    Solo issues de severidad 'error' disparan acción. 'title'/'text' quedan
    fuera (reparación editorial: Items 2/3). Artículos solo-warning no entran.
    """
    plan = {}
    for art in error_articles or []:
        if art.get('severity') != 'error':
            continue
        actions = {
            _FIELD_ACTIONS[i['field']]
            for i in art.get('issues', [])
            if i.get('severity') == 'error' and i.get('field') in _FIELD_ACTIONS
        }
        ordered = [a for a in _ACTION_ORDER if a in actions]
        if ordered:
            plan[art['article_id']] = ordered
    return plan


class RepairLoop:
    """Repara post-QA-Final las filas publicadas con errores reparables.

    Receta probada (scripts/regenerate_recent_audio.py + backfill_gancho.py):
      audio nuevo → slide con galería completa y animation_duration = dur + 1
      → gancho validado (gate de copia) → imagen vía candidatos de QA.
    Después re-audita la fila actualizada y devuelve un summary para loguear.
    """

    def __init__(self, storage, audio, slide, rewriter, qa, ledger,
                 max_per_cycle: int = MAX_PER_CYCLE):
        self.storage = storage
        self.audio = audio
        self.slide = slide
        self.rewriter = rewriter
        self.qa = qa
        self.ledger = ledger
        self.max_per_cycle = max_per_cycle

    # ------------------------------------------------------------------ fetch/persist
    def _fetch(self, article_id):
        try:
            r = requests.get(
                self.storage.base_rest_url,
                params={'select': _FETCH_FIELDS, 'id': f'eq.{article_id}', 'limit': '1'},
                headers=self.storage.get_headers(False),
                timeout=25,
            )
            rows = r.json() or []
            return rows[0] if rows else None
        except Exception as e:
            logger.warning(f"[QA-Repair] fetch artículo {article_id} falló: {e}")
            return None

    def _persist(self, article_id, patch):
        try:
            r = requests.patch(
                self.storage.base_rest_url,
                params={'id': f'eq.{article_id}'},
                json=patch,
                headers=self.storage.get_headers(False),
                timeout=25,
            )
            return r.status_code in (200, 204)
        except Exception as e:
            logger.warning(f"[QA-Repair] PATCH artículo {article_id} falló: {e}")
            return False

    # ------------------------------------------------------------------ acciones
    def _repair_audio(self, row):
        parts = resolve_article_parts(row)
        audio_url = self.audio.process_article_audio(
            article_id=row['id'],
            title=row.get('title') or '',
            text=row.get('text') or '',
            description=row.get('meta_description') or '',
            narration_parts=parts,
            tono=row.get('tono'),
        )
        return audio_url

    def _repair_slide(self, row, new_audio_url, duration):
        images_urls = list(row.get('images_urls') or [])
        if not images_urls and row.get('image_url'):
            images_urls = [row['image_url']]
        return self.slide.process_article_slide(
            article_id=row['id'],
            title=row.get('title') or '',
            text=row.get('text') or '',
            audio_url=new_audio_url or row.get('audio_url') or '',
            image_urls=images_urls,
            audio_duration=duration,
            narration_parts=resolve_article_parts(row),
            tono=row.get('tono'),
        )

    def _repair_gancho(self, row):
        """Solo reescribe el gancho si está vacío o es copia del título (gate igual al backfill)."""
        ai = self.rewriter.rewrite_article({
            'original_title': row.get('title') or '',
            'original_text': row.get('text') or '',
            'image_url': row.get('image_url'),
        })
        if not ai or ai.get('rejected'):
            return None
        gancho = (ai.get('titulo_gancho_imagen') or '').strip()
        if not gancho or looks_like_title_copy(gancho, row.get('title') or ''):
            return None
        return gancho

    def _repair_image(self, row):
        current = row.get('image_url')
        for cand in suggest_image_repair_candidates(row):
            if cand != current and self.qa.auto_fix_image(row['id'], cand):
                return cand
        return None

    # ------------------------------------------------------------------ run
    def run(self, error_articles):
        summary = {
            'enabled': True,
            'attempted': 0, 'repaired': 0, 'still_error': 0,
            'skipped_necro': 0, 'skipped_max': 0, 'skipped_unreparable': 0,
            'details': [],
        }
        if os.environ.get('QA_REPAIR_ENABLED', '1') == '0':
            summary['enabled'] = False
            logger.info('[QA-Repair] Bucle desactivado (QA_REPAIR_ENABLED=0).')
            return summary

        plan = plan_repairs(error_articles or [])
        # (Item 2 §C, 2026-12-08) Las filas severity error NO reparables por el
        # loop ('idioma', 'text', etc.) no pueden desaparecer del radar: se
        # cuentan y se loguean para decisión editorial. Decisión del Advisor:
        # NO se auto-traducen filas publicadas (audio/slide/gancho acoplados).
        for art in error_articles or []:
            if art.get('severity') == 'error' and art.get('article_id') not in plan:
                summary['skipped_unreparable'] += 1
                msgs = [f"{i.get('field')}: {i.get('message')}"
                        for i in art.get('issues', [])
                        if i.get('severity') == 'error']
                logger.info(f"[QA-Repair] ID {art.get('article_id')}: error NO reparable "
                            f"por el loop (requiere decisión editorial, no auto-traducción)"
                            f" — {msgs}")
        if not plan:
            return summary

        meta_by_id = {a.get('article_id'): a for a in error_articles or []}
        candidates = []
        for aid, actions in plan.items():
            meta = meta_by_id.get(aid) or {}
            if es_noticia_necrologica(title=meta.get('title') or ''):
                summary['skipped_necro'] += 1
                logger.info(f"[QA-Repair] ID {aid}: necrológica — no se repara ni se le "
                            f"genera audio/slide (la placa la muestra la tarjeta Velador).")
                continue
            if not self.ledger.can_attempt(aid):
                summary['skipped_max'] += 1
                logger.info(f"[QA-Repair] ID {aid}: {self.ledger.attempts(aid)} intentos "
                            f"alcanzados — requiere decisión manual.")
                continue
            candidates.append((aid, actions))

        if len(candidates) > self.max_per_cycle:
            logger.info(f"[QA-Repair] Cap por ciclo: {len(candidates)} -> {self.max_per_cycle}")
            candidates = candidates[:self.max_per_cycle]

        for aid, actions in candidates:
            row = self._fetch(aid)
            if not row:
                logger.warning(f"[QA-Repair] ID {aid}: fila no encontrada, omito.")
                continue
            self.ledger.register(aid)
            summary['attempted'] += 1

            patch = {}
            merged = dict(row)
            new_audio_url = None
            duration = None

            if 'audio' in actions:
                new_audio_url = self._repair_audio(row)
                if new_audio_url:
                    patch['audio_url'] = new_audio_url
                    merged['audio_url'] = new_audio_url
                    duration = getattr(self.audio, 'last_audio_duration', None)
                    if duration:
                        # 1 s exacto de cola para el fade (misma convención del pipeline).
                        patch['animation_duration'] = round(duration + 1, 1)
                        merged['animation_duration'] = patch['animation_duration']

            if 'slide' in actions:
                try:
                    slide_url = self._repair_slide(row, new_audio_url, duration)
                except Exception as e:
                    slide_url = None
                    logger.warning(f"[QA-Repair] ID {aid}: slide falló: {type(e).__name__}: {e}")
                if slide_url:
                    patch['url_slide'] = slide_url
                    merged['url_slide'] = slide_url

            if 'image' in actions:
                fixed = self._repair_image(row)
                if fixed:
                    # auto_fix_image ya parcheó Supabase; acá solo se refleja para el re-QA.
                    merged['image_url'] = fixed

            gancho_actual = (row.get('titulo_gancho_imagen') or '').strip()
            if not gancho_actual or looks_like_title_copy(gancho_actual, row.get('title') or ''):
                gancho = self._repair_gancho(row)
                if gancho:
                    patch['titulo_gancho_imagen'] = gancho
                    merged['titulo_gancho_imagen'] = gancho

            if patch:
                if not self._persist(aid, patch):
                    logger.warning(f"[QA-Repair] ID {aid}: persist falló, registro intacto.")

            # Re-auditar la fila ya reparada.
            re_audit = self.qa.audit_published_article(merged)
            if re_audit.severity == 'ok':
                summary['repaired'] += 1
                logger.info(f"[QA-Repair] ID {aid} ✅ reparado ({'+'.join(actions)}) "
                            f"y re-QA aprobado.")
            else:
                summary['still_error'] += 1
                remaining = [i for i in re_audit.issues if i['severity'] == 'error']
                summary['details'].append({
                    'article_id': aid, 'actions': actions,
                    'remaining_issues': remaining,
                })
                logger.warning(f"[QA-Repair] ID {aid} ⚠️ sigue con error tras "
                               f"{'+'.join(actions)}: {[i['message'] for i in remaining]}")

        return summary
