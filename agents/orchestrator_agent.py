# -*- coding: utf-8 -*-
"""
agents/orchestrator_agent.py — Agente Maestro de Orquestación Periodística
========================================================================
Coordina de forma autónoma el ciclo completo de 7 pasos requerido para Saladillo Vivo:
  1. Scraping de noticias locales (ScraperAgent)
  2. Guardado en base de datos como borrador/raw (StorageAgent)
  3. Modificación de título y texto con IA (AiRewriterAgent)
  4. Generación y optimización de audio locutado (AudioGeneratorAgent)
  5. Generación de slides interactivos con fotos y voz rioplatense (SlideGeneratorAgent)
  6. Actualización en base de datos con IA, audio_url y url_slide (StorageAgent)
  7. Publicación oficial final en vivo (PublisherAgent)

Características:
- Programación dinámica por franjas horarias (30 min / 1 hora / 3 horas).
- Modo de ejecución inmediata única (--once) y modo continuo (daemon).
- Logging estructurado dual (consola + logs/automation.log).
- Informes de ejecución en data/cycle_summary.json.
"""

import os
import sys
import json
import re
import time
import hashlib
import logging
import threading
from datetime import datetime, timedelta

from .scraper_agent import ScraperAgent, are_articles_duplicate, es_noticia_necrologica
from .article_ledger import (
    classify_candidates,
    known_source_identities,
    load_article_state,
    retryable_source_identities,
    save_article_state,
)
from .storage_agent import StorageAgent
from .ai_rewriter_agent import AiRewriterAgent
from .audio_generator_agent import AudioGeneratorAgent
from .slide_generator_agent import SlideGeneratorAgent
from .publisher_agent import PublisherAgent
from .qa_agent import QAAuditor, QAConfig, suggest_image_repair_candidates
from .farmacia_turno_agent import FarmaciaTurnoAgent

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
LOGS_DIR = os.path.join(BASE_DIR, 'logs')

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)

logger = logging.getLogger("SaladilloVivoMultiAgent")
logger.setLevel(logging.INFO)

if not logger.handlers:
    fh = logging.FileHandler(os.path.join(LOGS_DIR, 'automation.log'), encoding='utf-8', mode='a')
    fh.setFormatter(logging.Formatter('%(asctime)s - [%(levelname)s] - %(message)s'))
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s', datefmt='%H:%M:%S'))
    logger.addHandler(sh)


# ---------------------------------------------------------------------------
# Notas de farmacia de turno: NUNCA publicarlas como noticia.
# La capa FarmaciaOverlay del reproductor ya muestra ese dato (lee la tabla
# `farmacia_turno`, que FarmaciaTurnoAgent refresca por su cuenta), así que
# la notita diaria de InfoSaladillo no debe aparecer como card ni en rotación.
# ---------------------------------------------------------------------------
def filter_notas_de_turno(articulos):
    """Devuelve (mantenidas, descartadas) excluyendo notas de farmacia de turno."""
    mantenidas, descartadas = [], []
    for art in articulos:
        if FarmaciaTurnoAgent.es_nota_de_turno((art or {}).get('title') or ''):
            descartadas.append(art)
        else:
            mantenidas.append(art)
    return mantenidas, descartadas


# ---------------------------------------------------------------------------
# Necrológicas (partes CESPAZ / esquelas): NUNCA publicarlas como noticia.
# El dato ya vive en la tabla `necrologicas` (la recarga NecrologicasAgent en
# cada runner) y se muestra en la tarjeta Velador. Si además se publican en
# `articles`, aparecen DOS veces en el sitio: una card muda (sin audio ni
# slide, porque PASO 4/5 las omite a propósito) más la tarjeta del Velador, y
# cada una genera un [QA-Final ERROR] 'Audio vacío' que el RepairLoop saltea.
# Caso auditado 2026-12-24: articles.id=1722 'Necrológica Gestal' servido en
# /noticia/necrologica-gestal. Regresión:
# tests/necrologicas/test_necrologicas_publish_gate.py
# Una NOTICIA de fallecimiento (accidente, causa, reclamos) NO es parte y se
# trata como cualquier nota: conserva audio, slide y locución.
# ---------------------------------------------------------------------------
def _url_de_articulo(art):
    """La URL está bajo claves distintas según si la fila viene del scraper o de Supabase."""
    art = art or {}
    return art.get('url') or art.get('source_url') or art.get('link') or ''


def es_parte_necrologico(art):
    """Gate único: True si esta fila es una placa fúnebre y no una noticia."""
    art = art or {}
    return es_noticia_necrologica(art.get('title') or '', art.get('text') or '', _url_de_articulo(art))


def filter_necrologicas(articulos):
    """Devuelve (mantenidas, descartadas) excluyendo partes necrológicas del feed."""
    mantenidas, descartadas = [], []
    for art in (articulos or []):
        if es_parte_necrologico(art):
            descartadas.append(art)
        else:
            mantenidas.append(art)
    return mantenidas, descartadas


# ---------------------------------------------------------------------------
# Reporte de ciclo + código de salida semántico (fuente única de verdad)
# ---------------------------------------------------------------------------
# complete_automation.py decide el exit code leyendo data/cycle_summary.json.
# Por eso TODO ciclo que termina debe escribir su propio resumen: si una rama
# temprana (ciclo vacío) sale sin escribirlo, queda el resumen del ciclo
# anterior y un ciclo sin novedades se reporta como "publicado".
CYCLE_SUMMARY_FILE = 'cycle_summary.json'


def build_cycle_report(start_time, *, execution_id=1, scraped_count=0, drafts_saved=0,
                       ai_modified=0, audios_generated=0, slides_generated=0,
                       db_updated=0, published_count=0, now=None):
    """Arma el resumen con las claves exactas que consume complete_automation.py."""
    now = now or datetime.now()
    return {
        'execution_id': execution_id,
        'start_time': start_time.isoformat(),
        'end_time': now.isoformat(),
        'duration_seconds': (now - start_time).total_seconds(),
        'scraped_count': scraped_count,
        'drafts_saved_to_db': drafts_saved,
        'ai_modified_count': ai_modified,
        'audios_generated_count': audios_generated,
        'slides_generated_count': slides_generated,
        'db_updated_with_ai_audio_slide': db_updated,
        'published_count': published_count,
        'success_rate': (published_count / ai_modified * 100) if ai_modified else 100.0,
        'timestamp': now.isoformat(),
    }


def write_cycle_report(report, data_dir=DATA_DIR):
    """Escribe el resumen SIEMPRE, inclusive en ciclos vacíos."""
    with open(os.path.join(data_dir, CYCLE_SUMMARY_FILE), 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return report


def semantic_exit_code(report, *, success=True):
    """Códigos semánticos para Hermes:
      0 = éxito con noticias publicadas
      2 = sin noticias nuevas en este ciclo (no requiere reintento)
      1 = fallo crítico
    Resumen ausente o vacío NUNCA puede leerse como éxito.
    """
    if not success:
        return 1
    if not report or report.get('scraped_count', 0) == 0 or report.get('published_count', 0) == 0:
        return 2
    return 0


class OrchestratorAgent:
    """
    Orquestador multi-agente del ciclo de noticias y streaming de audio.
    """
    def __init__(self, limit_per_source=10, immediate_publish=True, enable_audio=True, enable_slides=True):
        self.limit_per_source = limit_per_source
        self.immediate_publish = immediate_publish
        self.enable_audio = enable_audio
        self.enable_slides = enable_slides
        self.running = False
        self.thread = None
        self.last_execution = None
        self.execution_count = 0
        self._stop_event = threading.Event()

        # Instanciar agentes
        self.scraper_agent = ScraperAgent()
        self.storage_agent = StorageAgent()
        self.rewriter_agent = AiRewriterAgent()
        self.audio_agent = AudioGeneratorAgent()
        self.slide_agent = SlideGeneratorAgent()
        self.publisher_agent = PublisherAgent(self.storage_agent)
        # Agente de auditoría QA
        try:
            self.qa = QAAuditor(QAConfig.from_env())
        except Exception as e:
            logger.warning(f"[QA] Fallo al inicializar: {e}, función de auditoría desactivada")
            self.qa = None

    def get_next_execution_time(self, current_dt=None):
        """
        Calcula la próxima ejecución según la franja horaria:
        - 07:00 a 12:00: cada 30 minutos
        - 12:00 a 22:00: cada 1 hora
        - 22:00 a 07:00: cada 3 horas
        """
        now = current_dt or datetime.now()
        hour = now.hour

        if 7 <= hour < 12:
            target_min = 30 if now.minute < 30 else 0
            if target_min == 0:
                next_time = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            else:
                next_time = now.replace(minute=30, second=0, microsecond=0)
            freq_desc = "30 minutos (07:00 a 12:00)"
        elif 12 <= hour < 22:
            next_time = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            freq_desc = "1 hora (12:00 a 22:00)"
        else:
            next_time = (now + timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
            freq_desc = "3 horas (22:00 a 07:00)"

        return next_time, freq_desc

    def run_full_pipeline(self):
        """
        Ejecuta el ciclo integral de 8 pasos:
        1. Scraping (ScraperAgent)
        2. Guardar en Base de Datos como Borrador (StorageAgent)
        3. Modificar Título y Texto con IA (AiRewriterAgent)
        4. Generar y optimizar audio locutado (AudioGeneratorAgent)
        5. Guardar en Base de Datos con IA, Audio y Slides (StorageAgent)
        6. Publicar Oficialmente en Base de Datos (PublisherAgent)
        """
        start_time = datetime.now()
        logger.info("=================================================================")
        logger.info("🚀 INICIANDO CICLO MULTI-AGENTE DE NOTICIAS Y AUDIO — SALADILLO VIVO")
        logger.info(f"   Hora de inicio: {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("=================================================================")

        # Verificar conectividad con Supabase
        if not self.storage_agent.verify_connection():
            logger.error("❌ Falló la verificación de conexión con Supabase. Abortando ciclo.")
            return False

        # Estado editorial persistente: distingue publicado/procesado, duplicado y pendiente.
        article_state = load_article_state(DATA_DIR, now_iso=start_time.isoformat())
        known_identities = set(known_source_identities(article_state.values()))
        retryable_identities = set(retryable_source_identities(article_state.values()))

        # Hashes de URLs ya tratadas. Las entradas pendientes/retryables se reintentan.
        existing_hashes = set()
        for record in article_state.values():
            source_url = record.get('source_url') or ''
            source_key = record.get('source_identity') or source_url
            if source_key and source_key.rstrip('/') in retryable_identities:
                continue
            for candidate_url in (source_url, source_url.rstrip('/'), source_key):
                if candidate_url:
                    existing_hashes.add(hashlib.md5(candidate_url.encode('utf-8')).hexdigest())

        try:
            recent_published = self.storage_agent.find_recent_processed_articles(days=3, limit=150)
        except Exception as exc:
            logger.warning(f"  [Deduplicación] No pude leer recientes de Supabase: {exc}")
            recent_published = []

        # ----------------------------------------------------------------------
        # PASO 1: SCRAPING
        # ----------------------------------------------------------------------
        logger.info("📰 [PASO 1] ScraperAgent: Extrayendo noticias locales...")
        scraped_articles = self.scraper_agent.scrape_all(
            limit_per_source=self.limit_per_source,
            existing_hashes=existing_hashes
        )

        duplicate_articles = []
        processed_for_state = []

        # Las notas de farmacia de turno no se guardan ni publican: la capa
        # FarmaciaOverlay del reproductor ya muestra ese dato. Quedan registradas
        # como tratadas para que el ciclo siguiente no las re-procese.
        scraped_articles, notas_turno = filter_notas_de_turno(scraped_articles)
        if notas_turno:
            logger.info(f"🚫 [PASO 1] {len(notas_turno)} nota(s) de farmacia de turno descartada(s): cubiertas por FarmaciaOverlay.")
            duplicate_articles.extend(notas_turno)

        # Las necrológicas (partes CESPAZ, esquelas, obituarios) tampoco se guardan
        # ni publican: ya viven en la tabla `necrologicas` y se muestran en la
        # tarjeta Velador. Quedan registradas como tratadas para no re-procesarlas.
        scraped_articles, partes_necrologicas = filter_necrologicas(scraped_articles)
        if partes_necrologicas:
            titulos = ", ".join((a or {}).get('title', '') for a in partes_necrologicas)
            logger.info(f"🚫 [PASO 1] {len(partes_necrologicas)} necrológica(s) descartada(s) del ciclo de noticias "
                        f"(van al Velador, no a articles): {titulos}")
            duplicate_articles.extend(partes_necrologicas)

        if not scraped_articles:
            logger.info("ℹ️ No se detectaron noticias nuevas en las portadas.")
            # Verificar si hay borradores previos pendientes de procesar
            pending_db = self.storage_agent.find_pending_ai_articles(limit=5)
            # Un borrador necrológico guardado antes de este gate no vuelve al
            # ciclo: se lo deja purgar (mantenimiento >2 días) y el Velador ya
            # muestra ese dato desde la tabla `necrologicas`.
            pending_db, necro_pendentes = filter_necrologicas(pending_db)
            if necro_pendentes:
                logger.info(f"🚫 {len(necro_pendentes)} borrador(es) necrológico(s) excluido(s) del flujo de noticias.")
            if not pending_db:
                logger.info("✅ No hay tareas pendientes en la base de datos.")
                save_article_state(DATA_DIR, article_state, duplicate_articles=duplicate_articles)
                write_cycle_report(build_cycle_report(
                    start_time,
                    execution_id=self.execution_count + 1,
                    scraped_count=0,
                ))
                self.execution_count += 1
                self.last_execution = datetime.now()
                return True
            logger.info(f"🔁 Se encontraron {len(pending_db)} artículos en borrador para continuar el flujo.")
            articles_to_process = pending_db
        else:
            logger.info(f"✅ [PASO 1] Scraping finalizado: {len(scraped_articles)} artículos nuevos extraídos.")

            # ------------------------------------------------------------------
            # PASO 2: GUARDAR EN BASE DE DATOS (BORRADOR) O ACTUALIZAR NOTA EXISTENTE
            # ------------------------------------------------------------------
            logger.info("💾 [PASO 2] StorageAgent: Clasificando nuevas, actualizaciones y duplicados...")

            articles_to_process = []
            accepted, duplicate_articles, _ = classify_candidates(
                scraped_articles,
                processed_by_url=article_state,
                recent_published=recent_published,
            )

            for art in accepted:
                if art.get('id'):
                    logger.info(f"  [Deduplicación] Actualizando noticia existente ID {art['id']}: '{art.get('title', '')[:50]}...'")
                    articles_to_process.append(art)
                    processed_for_state.append(art)
                    continue

                draft_record = self.storage_agent.save_draft(art)
                if draft_record and draft_record.get('id'):
                    art['id'] = draft_record['id']
                    art['db_id'] = draft_record['id']
                    art['db_status'] = 'draft'
                    articles_to_process.append(art)
                    processed_for_state.append(art)
                time.sleep(0.5)

            if duplicate_articles:
                logger.info(f"🔁 [PASO 2] Descartados como duplicados/ya tratados: {len(duplicate_articles)}.")

            logger.info(f"✅ [PASO 2] Artículos listos para procesar: {len(articles_to_process)}.")

            # ── Auditoría QA Paso 2 ── Verificar calidad de imágenes capturadas
            if self.qa:
                qa_results = [self.qa.audit_scraped_article(a) for a in articles_to_process]
                qa_pass = sum(1 for r in qa_results if r.is_ok())
                qa_errors = sum(1 for r in qa_results if r.severity == 'error')
                logger.info(f"  [QA-Paso2] Aprobados: {qa_pass}/{len(articles_to_process)}，errores: {qa_errors}")
                # Reparar automáticamente URLs de imagen problemáticas
                for art, qa_res in zip(articles_to_process, qa_results):
                    if qa_res.severity == 'error' and any(i['field'] == 'image_url' for i in qa_res.issues):
                        # Item 4: candidatos provistos por QA (lea la clave real
                        # images_urls y proponga primero el original desufijado)
                        candidate_imgs = suggest_image_repair_candidates(art)
                        fixed = False
                        for cand in candidate_imgs:
                            if cand != art.get('image_url'):
                                logger.info(f"  [QA-Paso2] Reparación automática article={art.get('id')} imagen → {cand[:70]}")
                                art['image_url'] = cand
                                art['og_image_url'] = cand
                                fixed = True
                                break
                        if not fixed:
                            logger.warning(f"  [QA-Paso2] No se pudo reparar article={art.get('id')} problema de imagen: {[i['message'] for i in qa_res.issues if i['field']=='image_url']}")

        if not articles_to_process:
            # Sin notas nuevas aceptadas PUEDE quedar borrador de ciclos previos que
            # nunca llegó a PASO 4/5/6 (ej.: ciclo colgado por quota del TTS). Si no
            # se los reencola acá, el draft queda huérfano para siempre.
            pending_db = self.storage_agent.find_pending_ai_articles(limit=5)
            pending_db, necro_pendentes = filter_necrologicas(pending_db)
            if necro_pendentes:
                logger.info(f"🚫 [PASO 2] {len(necro_pendentes)} borrador(es) necrológico(s) excluido(s) de la reencola.")
            if pending_db:
                logger.info(f"🔁 [PASO 2] Sin notas nuevas aceptadas: recuperando {len(pending_db)} borrador(es) pendiente(s) de ciclos previos.")
                articles_to_process = pending_db
            else:
                save_article_state(DATA_DIR, article_state, processed_articles=processed_for_state, duplicate_articles=duplicate_articles)
                write_cycle_report(build_cycle_report(
                    start_time,
                    execution_id=self.execution_count + 1,
                    scraped_count=len(scraped_articles),
                ))
                logger.info("ℹ️ Ciclo vacío: ningún artículo nuevo para procesar.")
                self.execution_count += 1
                self.last_execution = datetime.now()
                return True

        # ----------------------------------------------------------------------
        # PASO 3: MODIFICAR TÍTULO Y TEXTO CON IA
        # ----------------------------------------------------------------------
        logger.info("🤖 [PASO 3] AiRewriterAgent: Reestructurando con IA Free-First (GLM/Gemini/OpenAI/Fallback)...")
        modified_list = []
        for art in articles_to_process:
            ai_data = self.rewriter_agent.rewrite_article(art)
            if ai_data.get('es_local_regional') is False or ai_data.get('rejected'):
                logger.info(f"  [Orchestrator] Omitiendo noticia nacional/internacional rechazada: '{art.get('title', '')[:50]}'")
                continue
            art.update(ai_data)
            modified_list.append(art)
            time.sleep(1.0)

        # ── QA-Paso3 + gate duro de idioma (Item 2, 2026-12-08) ──
        # El gate va ANTES del backup JSON: el respaldo refleja lo que sigue a
        # publicación. Issue 'idioma' → UN reintento; si persiste, no se publica.
        modified_list = self._qa_paso3_audit_and_gate(modified_list)

        # Guardar en JSON local de respaldo
        with open(os.path.join(DATA_DIR, 'modified_articles.json'), 'w', encoding='utf-8') as f:
            json.dump(modified_list, f, ensure_ascii=False, indent=2)

        logger.info(f"✅ [PASO 3] Modificación con IA completada: {len(modified_list)} artículos listos.")

        # ----------------------------------------------------------------------
        # PASO 4: GENERACIÓN Y OPTIMIZACIÓN DE AUDIO
        # ----------------------------------------------------------------------
        audios_generated = 0
        if self.enable_audio:
            logger.info("🎙️ [PASO 4] AudioGeneratorAgent: Generando locución en audio y subiendo a Storage...")
            for art in modified_list:
                art_id = art.get('id')
                # Omitir necrológicas del audio
                if art.get('es_necrologica'):
                    logger.info(f"  [Orchestrator] Omitiendo audio para necrológica ID {art_id}")
                    continue
                title = art.get('titulo_ia') or art.get('title')
                text = art.get('contenido_ia') or art.get('text')
                desc = art.get('meta_description') or art.get('description') or ''

                audio_url = self.audio_agent.process_article_audio(
                    article_id=art_id,
                    title=title,
                    text=text,
                    description=desc,
                    narration_parts=art.get('narracion_parts'),
                    tono=art.get('tono')
                )
                if audio_url:
                    art['audio_url'] = audio_url
                    # Duración real del audio final: el slide debe durar exactamente
                    # lo que dura la locución (incluye pausa de 1s + frase institucional)
                    _dur = getattr(self.audio_agent, 'last_audio_duration', None)
                    if _dur:
                        art['audio_duration'] = round(_dur, 1)
                    audios_generated += 1
                time.sleep(1.2)
            logger.info(f"✅ [PASO 4] Audios generados y alojados: {audios_generated}/{len(modified_list)} artículos.")
        else:
            logger.info("ℹ️ [PASO 4] Generación de audio omitida por configuración.")

        # ----------------------------------------------------------------------
        # PASO 5: GENERACIÓN DE SLIDES CON VOZ RIOPLATENSE
        # ----------------------------------------------------------------------
        slides_generated = 0
        if self.enable_slides:
            logger.info("🎬 [PASO 5] SlideGeneratorAgent: Generando slides dinámicos con fotos y voz rioplatense...")
            for art in modified_list:
                art_id = art.get('id')
                # Omitir necrológicas del slide
                if art.get('es_necrologica'):
                    logger.info(f"  [Orchestrator] Omitiendo slide para necrológica ID {art_id}")
                    continue
                title = art.get('titulo_ia') or art.get('title')
                text = art.get('contenido_ia') or art.get('text')
                audio_url = art.get('audio_url') or ''
                raw_gallery = art.get('images_urls')
                if isinstance(raw_gallery, list) and len(raw_gallery) > 0:
                    image_urls = [u for u in raw_gallery if u and isinstance(u, str) and u.startswith('http')]
                elif isinstance(raw_gallery, str) and raw_gallery.startswith('['):
                    try:
                        parsed_imgs = json.loads(raw_gallery)
                        image_urls = [u for u in parsed_imgs if u and isinstance(u, str) and u.startswith('http')]
                    except Exception:
                        image_urls = []
                else:
                    image_urls = []

                if not image_urls and art.get('image_url'):
                    image_urls = [art.get('image_url')]

                # Garantizar que todas las URLs de imágenes se pasen al slide en máxima resolución Full HD
                clean_hd_gallery = []
                for u in image_urls:
                    if u and isinstance(u, str):
                        norm_u = re.sub(r'-\d+x\d+(\.(?:webp|jpg|jpeg|png))(?:\?.*)?$', r'\1', u, flags=re.I)
                        if norm_u not in clean_hd_gallery:
                            clean_hd_gallery.append(norm_u)
                image_urls = clean_hd_gallery or image_urls

                slide_url = self.slide_agent.process_article_slide(
                    article_id=art_id,
                    title=title,
                    text=text,
                    audio_url=audio_url,
                    image_urls=image_urls,
                    audio_duration=art.get('audio_duration'),
                    visuals=art.get('slide_visuals'),
                    narration_parts=art.get('narracion_parts'),
                    tono=art.get('tono')
                )
                if slide_url:
                    art['url_slide'] = slide_url
                    slides_generated += 1
                time.sleep(1.5)
            logger.info(f"✅ [PASO 5] Slides generados y subidos: {slides_generated}/{len(modified_list)} artículos.")
            logger.info(f"📊 Contador de slides: {slides_generated} de {len(modified_list)} artículos procesados")
        else:
            logger.info("ℹ️ [PASO 5] Generación de slides omitida por configuración.")

        # ----------------------------------------------------------------------
        # PASO 6: GUARDAR EN BASE DE DATOS (ACTUALIZAR CON IA, AUDIO Y SLIDE)
        # ----------------------------------------------------------------------
        logger.info("🔄 [PASO 6] StorageAgent: Actualizando registros en Supabase con IA, audio y slides...")
        updated_count = 0
        for art in modified_list:
            art_id = art.get('id')
            upd = self.storage_agent.update_with_ai_audio_and_slide(
                article_id=art_id,
                ai_data=art,
                audio_url=art.get('audio_url'),
                slide_url=art.get('url_slide')
            )
            if upd:
                updated_count += 1
            time.sleep(0.5)

        logger.info(f"✅ [PASO 6/7] Base de datos actualizada: {updated_count}/{len(modified_list)} artículos.")

        # ── Gate de QA Pre-Publicación ── Verifica gancho, imagen y audio ANTES de publicar
        if self.qa and modified_list:
            gate_results = [self.qa.audit_pre_publication(a) for a in modified_list]
            gate_blocked = [a for a, r in zip(modified_list, gate_results) if r.severity == 'error']
            gate_warned = [a for a, r in zip(modified_list, gate_results) if r.severity == 'warning']
            if gate_blocked:
                logger.warning(f"  [QA-PrePub] Bloqueados por error: {len(gate_blocked)}/{len(modified_list)}")
                for a, r in zip(modified_list, gate_results):
                    if r.severity == 'error':
                        issues_str = '; '.join(f"{i['field']}:{i['message']}" for i in r.issues if i['severity'] == 'error')
                        logger.warning(f"    ✗ {a.get('title','?')[:50]} → {issues_str}")
            if gate_warned:
                logger.info(f"  [QA-PrePub] Alertas: {len(gate_warned)} artículos publican con warning")
            # Filtrar: solo publican los que no están bloqueados
            if gate_blocked:
                blocked_ids = {a.get('id') for a in gate_blocked}
                modified_list = [a for a in modified_list if a.get('id') not in blocked_ids]
                logger.info(f"  [QA-PrePub] Lista de publicación reducida a {len(modified_list)} artículos")

        # ----------------------------------------------------------------------
        # PASO 7: FINALMENTE PUBLICAR
        # ----------------------------------------------------------------------
        logger.info("📢 [PASO 7/7] PublisherAgent: Publicando oficialmente...")
        published_count = 0
        for art in modified_list:
            art_id = art.get('id')
            # Red de seguridad: si una nota de farmacia de turno llegó hasta acá
            # (p.ej. borrador viejo recuperado de la DB), no se publica.
            if FarmaciaTurnoAgent.es_nota_de_turno(art.get('title') or ''):
                logger.info(f"🚫 [PASO 7] ID {art_id}: nota de farmacia de turno NO publicada (cubre FarmaciaOverlay).")
                continue
            # Red de seguridad: necrológica → Velador, nunca card en el feed.
            if es_parte_necrologico(art):
                logger.info(f"🚫 [PASO 7] ID {art_id}: necrológica NO publicada (cubre la tarjeta Velador).")
                continue
            img = art.get('image_url')
            pub = self.publisher_agent.publish_article(art_id, image_url=img, immediate=self.immediate_publish)
            if pub:
                published_count += 1
            time.sleep(0.5)

        logger.info(f"✅ [PASO 7/7] Publicación completada: {published_count}/{len(modified_list)} noticias en vivo.")

        # ── Auditoría QA Final (Paso 7) ── Verificación post-publicación
        final_qa_report = {'total': 0, 'ok': 0, 'warnings': 0, 'errors': 0, 'error_rate_pct': 0, 'status': 'passed'}
        if self.qa and modified_list:
            try:
                from .storage_agent import StorageAgent as SA
                sa_check = SA()
                recent = sa_check.find_recent_processed_articles(days=1, limit=50)
                qa_final = self.qa.batch_audit_published(recent)
                final_qa_report = self.qa.generate_report(qa_final)
                logger.info(f"  [QA-Final] Último día publicado: total={final_qa_report['total']}, "
                            f"aprobados={final_qa_report['ok']}, alertas={final_qa_report['warnings']}, "
                            f"errores={final_qa_report['errors']}, estado={final_qa_report['status']}")
                if final_qa_report['errors'] > 0:
                    for err_art in final_qa_report.get('error_articles', []):
                        logger.error(f"  [QA-Final ERROR] ID={err_art['article_id']} título={err_art['title'][:50]}: "
                                     f"{[i['message'] for i in err_art['issues']]}")
                    # ── QA-Repair (Mejora 1, 2026-12-08) ── ver _post_qa_repair ──
                    self._post_qa_repair(final_qa_report, sa_check)

                # ── Verificación de imágenes duplicadas en TODOS los publicados ──
                try:
                    dup_report = self.qa.detect_and_fix_duplicate_images()
                    if dup_report.get('status') == 'skipped':
                        logger.info(f"  [QA-DupImg] Omiso: {dup_report.get('reason', '')}")
                    elif dup_report.get('status') == 'error':
                        logger.error(f"  [QA-DupImg] Error: {dup_report}")
                    else:
                        logger.info(f"  [QA-DupImg] Artículos: {dup_report['total_articulos']}, "
                                    f"únicas: {dup_report['imagenes_unicas']}, "
                                    f"duplicados: {dup_report['grupos_duplicados']}, "
                                    f"fijados: {dup_report['fijados']}, "
                                    f"no_fijados: {dup_report['no_fijados']}")
                except Exception as e:
                    logger.warning(f"[QA-DupImg] Excepción: {e}")

                # ── Verificación de cron health ──
                try:
                    cron_report = self.qa.check_cron_health()
                    if cron_report.get('status') == 'ok':
                        logger.info(f"  [QA-Cron] ✅ Pipeline cron OK — Último: {cron_report['last_run']}, Próximo: {cron_report['next_run']} ({cron_report['schedule']})")
                    elif cron_report.get('status') == 'warning':
                        logger.warning(f"  [QA-Cron] ⚠️ Cron con advertencias: {cron_report['issues']}")
                    elif cron_report.get('status') == 'missing':
                        logger.error(f"  [QA-Cron] ❌ CRÍTICO: {cron_report['issues']}")
                    else:
                        logger.error(f"  [QA-Cron] ❌ Error: {cron_report['issues']}")

                    # Log de issues de otros jobs
                    for issue in cron_report.get('issues', []):
                        if 'freellmapi' in issue.lower() or 'cron-health' in issue.lower():
                            logger.warning(f"  [QA-Cron] Job auxiliar con issues: {issue}")

                except Exception as e:
                    logger.warning(f"[QA-Cron] Excepción: {e}")
            except Exception as e:
                logger.warning(f"[QA-Final] Excepción en auditoría final: {e}")

        # Generar reporte de ciclo
        cycle_report = write_cycle_report(build_cycle_report(
            start_time,
            execution_id=self.execution_count + 1,
            scraped_count=len(scraped_articles),
            drafts_saved=len(articles_to_process),
            ai_modified=len(modified_list),
            audios_generated=audios_generated,
            slides_generated=slides_generated,
            db_updated=updated_count,
            published_count=published_count,
        ))

        self.execution_count += 1
        self.last_execution = datetime.now()

        logger.info(f"🎉 Ciclo completado con éxito en {cycle_report['duration_seconds']:.1f} segundos.")
        save_article_state(DATA_DIR, article_state, processed_articles=modified_list, duplicate_articles=duplicate_articles, status='published')
        return True

    def _qa_paso3_audit_and_gate(self, modified_list):
        """(Item 2+3, 2026-12-08) Auditoría QA-Paso3 + gate duro de idioma y longitud.

        Issue 'idioma' → UN reintento rewrite_article(force_espanol=True).
        Issue 'cuerpo_largo' (severity error) → UN reintento rewrite_article(force_breve=True).
        Si ambos aparecen, se hace UN ÚNICO reintento con ambas directivas combinadas.
        Si el issue persiste, o el reintento es rechazado por el filtro editorial, el
        artículo NO se publica (draft descolgado con el motivo correspondiente). Los
        demás issues conservan el trato anterior (se publican con log). Devuelve la
        lista que sigue hacia PASO 4.
        """
        if not self.qa:
            return modified_list

        def _idioma(res):
            return [i for i in res.issues if i.get('field') == 'idioma']

        def _largo(res):
            return [i for i in res.issues
                    if i.get('field') == 'cuerpo_largo' and i.get('severity') == 'error']

        kept = []
        qa_pass = qa_errors = qa_warns = qa_blocked = 0
        for art in modified_list:
            qa_res = self.qa.audit_rewritten_article(art)
            lang = _idioma(qa_res)
            largo = _largo(qa_res)
            if lang or largo:
                t = art.get('titulo_ia') or art.get('title') or '?'
                motivos = []
                if lang:
                    motivos.append('🌐 idioma')
                if largo:
                    motivos.append('✂️ cuerpo largo')
                logger.warning(f"  [QA-Paso3] {' + '.join(motivos)} en '{t[:40]}...' "
                               f"— UN reintento de reescritura")
                kwargs = {}
                if lang:
                    kwargs['force_espanol'] = True
                if largo:
                    kwargs['force_breve'] = True
                retry = self.rewriter_agent.rewrite_article(art, **kwargs) or {}
                art.update(retry)
                if retry.get('rejected') or retry.get('es_local_regional') is False:
                    qa_blocked += 1
                    logger.error(f"  [QA-Paso3] 🚫 Reintento rechazado por filtro editorial "
                                 f"(no se publica): {t[:50]}")
                    self._descolgar_draft_si_bloqueado(art, 'blocked_language')
                    continue
                qa_res = self.qa.audit_rewritten_article(art)
                if _idioma(qa_res):
                    qa_blocked += 1
                    logger.error(f"  [QA-Paso3] 🚫 BLOQUEADO por idioma (no se publica): "
                                 f"{t[:50]} — {[i['message'] for i in _idioma(qa_res)]}")
                    self._descolgar_draft_si_bloqueado(art, 'blocked_language')
                    continue
                if _largo(qa_res):
                    qa_blocked += 1
                    logger.error(f"  [QA-Paso3] 🚫 BLOQUEADO por cuerpo largo (no se publica): "
                                 f"{t[:50]} — {[i['message'] for i in _largo(qa_res)]}")
                    self._descolgar_draft_si_bloqueado(art, 'blocked_length')
                    continue
                logger.info(f"  [QA-Paso3] ✅ Reintento exitoso: "
                            f"'{(art.get('titulo_ia') or t)[:50]}'")
            kept.append(art)
            if qa_res.is_ok():
                qa_pass += 1
            elif qa_res.severity == 'error':
                qa_errors += 1
            else:
                qa_warns += 1
            if qa_res.severity in ('error', 'warning'):
                issues_str = '; '.join(f"{i['field']}:{i['message']}" for i in qa_res.issues)
                logger.warning(f"  [QA-Paso3] {art.get('titulo_ia','?')[:40]}... → {issues_str}")
        extra = f", bloqueados: {qa_blocked}" if qa_blocked else ""
        logger.info(f"  [QA-Paso3] Aprobados: {qa_pass}/{len(kept)}, alertas: {qa_warns}, "
                    f"errores: {qa_errors}{extra}")
        return kept

    def _descolgar_draft_si_bloqueado(self, art, reason='blocked_language'):
        """Si el artículo bloqueado era un draft nuevo (PASO 2), sacarlo del pool
        de reencolado (mark_draft_blocked) con el motivo del bloqueo
        ('blocked_language' | 'blocked_length'). Los UPDATE bloqueados no escriben
        DB: la publicación vieja queda intacta por diseño."""
        if art.get('db_status') == 'draft' and art.get('db_id') and self.storage_agent:
            try:
                self.storage_agent.mark_draft_blocked(art['db_id'], reason)
            except Exception as e:
                logger.warning(f"  [QA-Paso3] No se pudo descolgar draft {art.get('db_id')}: {e}")

    def _post_qa_repair(self, final_qa_report, storage):
        """(Mejora 1, 2026-12-08) Auto-reparación post-QA-Final.

        Audio -> slide (galería completa + cola de 1 s) -> gancho validado ->
        imagen vía candidatos QA. Tope por artículo (ledger) y por ciclo.
        Desactivable con QA_REPAIR_ENABLED=0. Necrológicas: excluidas (Item 6).
        Un fallo del bucle JAMÁS rompe el ciclo del pipeline.
        """
        try:
            if final_qa_report.get('errors', 0) <= 0:
                return
            from .repair_agent import RepairLoop, RepairLedger
            # Loop nuevo por llamado: el ledger lee data/repair_attempts.json
            # fresco en cada ciclo y así nunca sub-cuenta intentos.
            repair_loop = RepairLoop(
                storage=storage,
                audio=self.audio_agent,
                slide=self.slide_agent,
                rewriter=self.rewriter_agent,
                qa=self.qa,
                ledger=RepairLedger(os.path.join(DATA_DIR, 'repair_attempts.json')),
            )
            repair_summary = repair_loop.run(final_qa_report.get('error_articles', []))
            final_qa_report['repair'] = repair_summary
            logger.info(f"  [QA-Repair] intentados={repair_summary['attempted']}, "
                        f"reparados={repair_summary['repaired']}, "
                        f"sigue_error={repair_summary['still_error']}, "
                        f"omitidos_necro={repair_summary['skipped_necro']}, "
                        f"omitidos_max={repair_summary['skipped_max']}")
        except Exception as e:
            logger.warning(f"[QA-Repair] Excepción en el bucle de reparación: {e}")

    def start_scheduler(self):
        """Inicia el ciclo automático en un hilo en segundo plano."""
        self.running = True

        def loop():
            while self.running and not self._stop_event.is_set():
                self.run_full_pipeline()
                next_time, desc = self.get_next_execution_time()
                wait_sec = max(10, (next_time - datetime.now()).total_seconds())
                logger.info(f"⏰ Próximo ciclo en {wait_sec/60:.1f} minutos ({next_time.strftime('%H:%M:%S')}) — Franja: {desc}")
                self._stop_event.wait(timeout=wait_sec)

        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()
        logger.info("🟢 Agente Orquestador iniciado en modo continuo.")

    def stop_scheduler(self):
        """Detiene el orquestador de manera limpia."""
        self.running = False
        self._stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        logger.info("🔴 Agente Orquestador detenido.")
