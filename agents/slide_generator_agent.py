# -*- coding: utf-8 -*-
"""
agents/slide_generator_agent.py — Agente Generador de Slides con Voz Rioplatense
================================================================================
Paso 5 del ciclo: Transforma artículos periodísticos en slides dinámicos e interactivos (.html)
con diseño cinematográfico, fotografías optimizadas y locución con acento rioplatense (argentino).
Los slides generados son alojados en el bucket público 'slides' de Supabase Storage.

Características:
- Diseño responsive TV-Grade con logo de Saladillo Vivo, subtitulado en una sola línea al ritmo del audio (karaoke broadcast) y controles ARIA.
- Locución en acento rioplatense auténtico usando Gemini 2.5 Flash TTS con preprocesador fonético SOUL.md.
- Optimización y redimensionado de imágenes Full HD con Pillow (Lanczos).
- Plantilla Jinja2 interactiva con reproducción de audio automática y fallback manual.
- Subida a Supabase Storage con headers públicos y mime-type 'text/html; charset=utf-8'.
"""

import os
import io
import sys
import re
import json
import time
import hashlib
import logging
import asyncio
import math
from datetime import datetime
from pathlib import Path

from .farmacia_turno_agent import FarmaciaTurnoAgent
from typing import Dict, Optional, List, Union
import urllib.parse

try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

try:
    from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False


# --- Ken Burns seguro: rostros/textos nunca recortados (ver ken_burns_safe.py) ---
from .ken_burns_safe import build_pan_zoom_config, pad_box as kb_pad_box
from .reencadre_advisor_agent import advise_reencadre, merge_advisor_boxes

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

try:
    from gtts import gTTS
    HAS_GTTS = True
except ImportError:
    HAS_GTTS = False

try:
    import jinja2
    HAS_JINJA2 = True
except ImportError:
    HAS_JINJA2 = False

try:
    from supabase import create_client, Client
    HAS_SUPABASE = True
except ImportError:
    HAS_SUPABASE = False

from .storage_agent import load_env_credentials
from .slide_image_enhance import enhance_image as _enhance_image
from . import slide_html_builder as _html_builder
from .slide_image_analysis import (
    detect_banner_or_sign_title as _detect_banner_or_sign_title,
    extract_protected_boxes as _extract_protected_boxes,
    detect_attention_center as _detect_attention_center,
)

logger = logging.getLogger("SlideGeneratorAgent")
logger.setLevel(logging.INFO)


class SlideGeneratorAgent:
    # Constantes de retry para uploads a Supabase Storage
    MAX_UPLOAD_RETRIES: int = 3
    UPLOAD_BACKOFF_BASE: float = 2.0

    # Fórmula de estimación de duración de audio (fallback).
    # Valores canon en slide_html_builder (se aliñan para no divergir).
    WPS_SPEECH_RATE: float = _html_builder.WPS_SPEECH_RATE
    INITIAL_PAUSE: float = _html_builder.INITIAL_PAUSE
    CLOSING_BUFFER: float = _html_builder.CLOSING_BUFFER
    MIN_EST_DURATION: float = _html_builder.MIN_EST_DURATION
    MAX_EST_DURATION: float = _html_builder.MAX_EST_DURATION

    # Umbral y parámetros de la frase institucional de cierre (promo)
    PROMO_THRESHOLD: float = _html_builder.PROMO_THRESHOLD
    PROMO_PAUSE: float = _html_builder.PROMO_PAUSE
    PROMO_MIN_DUR: float = _html_builder.PROMO_MIN_DUR
    PROMO_MAX_DUR: float = _html_builder.PROMO_MAX_DUR
    PROMO_WPS: float = _html_builder.PROMO_WPS

    # ─── QA post-TTS (gate de calidad antes de generar el slide) ───
    # TTS_POST_QA_MODE en el entorno: "disabled" | "warn" (default) | "enforce"
    TTS_POST_QA_MODE: str = os.environ.get("TTS_POST_QA_MODE", "warn")
    # Máximo de reintentos de re-síntesis cuando el QA falla
    TTS_QA_MAX_RETRIES: int = 1

    def estimate_audio_duration(self, text: str) -> float:
        """
        Calcula una estimación PROVISIONAL de la duración del audio en segundos.
        Úsese SOLO como fallback cuando no se dispone de la duración real del MP3.
        La duración real debe provenir de pydub/ffprobe y pasar por audio_duration
        explícita a create_slide_html().
        """
        return _html_builder.estimate_audio_duration(text)

    def _repair_text_for_tts(self, text: str, report_extra=None, report_missing=None) -> str:
        """Repara el texto para mejorar la síntesis en un segundo intento.

        Estrategias:
        - Reemplaza guiones largos/raros por coma.
        - Normaliza números con miles mal formateados (1.234 → 1234).
        - Deduplica palabras pegadas (ej: "yte" que Whisper ve como "i te").
        - Si hay missing_words específicos, intenta insertar un espacio extra
          para que el modelo fonémico separe mejor.
        """
        repaired = text
        # 1. Guiones raros → coma
        repaired = re.sub(r"[–—]+", ", ", repaired)
        # 2. Números tipo 1.234.567 → 1234567 (Evita que TTS lea "uno punto dos")
        repaired = re.sub(r"(\d)\.(\d{3})(\.\d{3})", r"\1\2\3", repaired)
        # 3. Comas duplicadas o coma+espacio múltiples
        repaired = re.sub(r",\s*,+", ", ", repaired)
        repaired = re.sub(r"\s{3,}", " ", repaired)
        # 4. Si hay missing, agregar comas suaves donde puedan haberse fusionado
        if report_missing:
            for word in report_missing[:5]:
                # Busca fusiones tipo "yte" → "y te" etc.
                fused_pattern = re.compile(
                    r"\b(\w*?" + re.escape(word[:3]) + r")\b",
                    re.IGNORECASE
                )
                repaired = fused_pattern.sub(r"\1 ,", repaired)
        # 5. Espacios al final
        return repaired.strip()

    def _run_tts_post_qa(self, audio_bytes, expected_text, article_id):
        """Corre el QA post-TTS y aplica la política según TTS_POST_QA_MODE.

        Retorna (passed: bool, report) donde report es el objeto QAReport o None.
        """
        mode = (self.TTS_POST_QA_MODE or "warn").strip().lower()
        if mode == "disabled":
            return True, None
        try:
            from utils.tts_post_qa import verify_audio_matches_text
            report = verify_audio_matches_text(audio_bytes, expected_text)
        except ImportError as exc:
            self.logger.warning(f"tts_post_qa no disponible (import): {exc}")
            return True, None
        except Exception as exc:
            self.logger.warning(f"tts_post_qa error inesperado: {exc}")
            return True, None

        if report.passed:
            self.logger.info(
                f"tts_post_qa PASS article_id={article_id} sim={report.similarity:.1%}"
            )
            return True, report

        # Falló
        self.logger.warning(
            f"tts_post_qa FAIL article_id={article_id} "
            f"sim={report.similarity:.1%} "
            f"extra={report.extra_words} missing={report.missing_words} "
            f"proper_missed={report.proper_nouns_missed} note={report.note}"
        )
        return False, report

    def synthesize_audio_with_qa(self, text: str, article_id, narration_parts: Optional[list] = None,
                                 tono: Optional[str] = None) -> tuple:
        """Genera audio, valida con QA, y reintenta una vez si falla.

        Retorna (audio_bytes: Optional[bytes], audio_ok: bool).
        audio_ok=True si QA pasó o si estamos en warn/enforce y decidimos continuar.
        """
        audio_bytes = self.text_to_speech_rioplatense(text, narration_parts=narration_parts, tono=tono)
        if not audio_bytes:
            return None, False

        passed, report = self._run_tts_post_qa(audio_bytes, text, article_id)
        if passed:
            return audio_bytes, True

        # QA falló → aplicar política
        mode = (self.TTS_POST_QA_MODE or "warn").strip().lower()
        if mode == "warn":
            # Logueamos pero continuamos con este audio
            self.logger.warning(
                f"tts_post_qa WARN article_id={article_id}: se continúa sin reintento"
            )
            return audio_bytes, True

        # mode == "enforce": intentar re-síntesis con texto reparado
        attempts = 0
        current_text = text
        max_retries = max(1, self.TTS_QA_MAX_RETRIES)
        while attempts < max_retries:
            attempts += 1
            self.logger.info(
                f"tts_post_qa retry {attempts}/{max_retries} article_id={article_id}"
            )
            repaired = self._repair_text_for_tts(
                current_text,
                report_extra=report.extra_words if report else None,
                report_missing=report.missing_words if report else None,
            )
            if repaired == current_text:
                # Nada para reparar → abortar reintentos
                self.logger.warning(
                    f"tts_post_qa retry {attempts} sin cambios aplicables; abort"
                )
                break
            new_bytes = self.text_to_speech_rioplatense(repaired)
            if new_bytes:
                new_passed, new_report = self._run_tts_post_qa(
                    new_bytes, repaired, article_id
                )
                if new_passed:
                    return new_bytes, True
                current_text = repaired
                report = new_report
            else:
                break

        # Reintentos agotados → fallback: devolver último audio (warn) o None (enforce strict)
        if mode == "enforce":
            self.logger.error(
                f"tts_post_qa ENFORCE agotado article_id={article_id}; "
                f"audio descartado"
            )
            return None, False
        return audio_bytes, True

    def generate_default_visuals(self, title: str, text: str) -> Dict:
        """
        Genera metadatos estructurados para el kicker y elementos visuales
        en caso de que no hayan sido provistos por el modelo de IA.
        """

        return _html_builder.generate_default_visuals(title, text)
    def detect_banner_or_sign_title(self, gray, w, h):
        """Detecta el título principal dentro de un cartel, banner o fotografía de letrero."""
        return _detect_banner_or_sign_title(gray, w, h)

    def extract_protected_boxes(self, image_bytes: bytes) -> tuple:
        """Cajas protegidas en píxeles originales (rostros MediaPipe + franjas de texto)."""
        return _extract_protected_boxes(image_bytes, logger=self.logger)

    def detect_attention_center(self, image_bytes: bytes, image_url: str = ""):
        """Determina el punto de atención, encuadre y tipo de composición (personas, banners, fachadas)."""
        return _detect_attention_center(image_bytes, image_url, logger=self.logger)

    def enhance_image_ai(self, image_bytes: bytes) -> bytes:
        """Mejora brillo, contraste, denoise y upscale Full HD (pipeline de 8 pasos)."""
        return _enhance_image(image_bytes, logger=self.logger)

    def upload_image_to_supabase(self, image_bytes: bytes, filename: str) -> Optional[str]:
        """Sube una imagen optimizada al bucket 'slides' de Supabase Storage."""
        if not HAS_REQUESTS or not self.supabase_key:
            return None
        try:
            upload_url = f"{self.supabase_url}/storage/v1/object/{self.bucket_name}/{filename}"
            headers = self._get_storage_headers("image/jpeg")
            resp = requests.post(upload_url, headers=headers, data=image_bytes, timeout=25)
            if resp.status_code in (200, 201):
                return f"{self.supabase_url}/storage/v1/object/public/{self.bucket_name}/{filename}"
        except Exception as e:
            self.logger.warning(f"No se pudo subir imagen optimizada {filename}: {e}")
        return None

    """
    Agente de generación de slides interactivos con voz rioplatense para Saladillo Vivo.
    """
    def __init__(self, supabase_url: Optional[str] = None, supabase_key: Optional[str] = None, storage_path: str = "data/slides", voice: str = "gemini-3.8-flash-tts"):
        env_url, env_key = load_env_credentials()
        self.supabase_url = (supabase_url or env_url or "https://otwvfihzaznyjvjtkvvd.supabase.co").rstrip('/')
        self.supabase_key = supabase_key or env_key or ""
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.bucket_name = "slides"
        self.voice = voice  # etiqueta del modelo TTS (gemini-3.8-flash-tts); la voz rioplatense la fijan SOUL.md y el rotador
        self.logger = logger

        # Cliente Supabase SDK oficial
        self.supabase: Optional[Client] = None
        if HAS_SUPABASE and self.supabase_url and self.supabase_key:
            try:
                self.supabase = create_client(self.supabase_url, self.supabase_key)
            except Exception as e:
                self.logger.warning(f"No se pudo inicializar cliente supabase-py: {e}")

        self._ensure_storage_bucket()

    def _get_storage_headers(self, content_type: str = "text/html; charset=utf-8") -> Dict[str, str]:
        """Headers para comunicación directa con la API REST de Supabase Storage."""
        return {
            'Authorization': f'Bearer {self.supabase_key}',
            'apikey': self.supabase_key,
            'Content-Type': content_type,
            'x-upsert': 'true'
        }

    def _ensure_storage_bucket(self):
        """Verifica que el bucket 'slides' exista en Supabase Storage y sea público."""
        if not HAS_REQUESTS or not self.supabase_key:
            return

        try:
            url = f"{self.supabase_url}/storage/v1/bucket/{self.bucket_name}"
            headers = self._get_storage_headers("application/json")
            res = requests.get(url, headers=headers, timeout=10)
            if res.status_code == 404:
                create_url = f"{self.supabase_url}/storage/v1/bucket"
                payload = {
                    'id': self.bucket_name,
                    'name': self.bucket_name,
                    'public': True,
                    'file_size_limit': 10485760,  # 10MB
                    'allowed_mime_types': ['text/html', 'text/html; charset=utf-8']
                }
                requests.post(create_url, headers=headers, json=payload, timeout=15)
                self.logger.info(f"Bucket '{self.bucket_name}' creado en Supabase Storage.")
        except Exception as e:
            self.logger.warning(f"No se pudo verificar el bucket '{self.bucket_name}': {e}")

    def generate_slide_filename(self, article_id: Union[int, str], title: str) -> str:
        """Genera un nombre de archivo único para el slide.

        Incluye timestamp con segundos para garantizar un filename distinto por
        generación y forzar cache-busting en Supabase Storage/CDN (evita que se
        siga sirviendo el HTML viejo por una URL determinista repetida).
        """
        clean_title = "".join(c for c in title if c.isalnum() or c in (" ", "-", "_")).rstrip()
        hash_input = f"{article_id}_{clean_title}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        file_hash = hashlib.md5(hash_input.encode()).hexdigest()[:8]
        return f"slide_{article_id}_{file_hash}.html"

    def text_to_speech_rioplatense(self, text: str, language: str = 'es-ES',
                                   narration_parts: Optional[list] = None,
                                   tono: Optional[str] = None) -> Optional[bytes]:
        """
        Convierte texto a audio con acento rioplatense auténtico.
        MOTOR PRINCIPAL: Gemini 3.8 Flash TTS con reescritura fonética SOUL.md.
        RESPALDO: Voxtral/Saladillo-TTS preprocessor local (solo si Gemini falla o no está configurado).
        Ningún caso deja de intentar Gemini antes de bajar a Voxtral local.
        """
        if not text:
            return None

        clean_text = text.replace('\n', ' ').strip()
        # Gate editorial: deduplicado, placeholders y espaciado post-puntuación.
        # Los warnings no bloquean; solo se registran para auditoría posterior.
        try:
            from utils.text_qa import check_locution_text
            clean_text, qa_warnings = check_locution_text(clean_text)
            if qa_warnings:
                self.logger.warning(f"text_qa slide article_id={article_id}: {qa_warnings}")
        except Exception:
            pass
        if len(clean_text) > 4000:
            clean_text = clean_text[:4000].rsplit('.', 1)[0] + "."

        # ─── MOTOR PRINCIPAL: Gemini 3.8 Flash TTS ───
        gemini_rotator = None
        try:
            from utils.gemini_tts_rotator import gemini_rotator as _rot
            gemini_rotator = _rot
        except ImportError:
            pass

        if gemini_rotator:
            try:
                from utils.ssml_builder import build_gemini_prompt, build_gemini_parts
                from constants.voice_directing import STYLE_BOLETIN
                # wiring multipart por tramo: cada tramo del redactor con su estilo
                # (mismo voice_id, un solo request); si falla se reintenta el MONO
                # de Gemini antes de derivar a Voxtral local.
                wire_parts = build_gemini_parts(narration_parts) if narration_parts else []
                if wire_parts:
                    try:
                        audio_bytes = gemini_rotator.synthesize_parts(wire_parts, tono=tono)
                        if audio_bytes and len(audio_bytes) > 1000:
                            self.logger.info(f"✅ Gemini TTS MULTIPARTE en slides: {len(wire_parts)} tramos | {len(audio_bytes)} bytes | VOZ: {getattr(gemini_rotator, 'GEMINI_VOICE', '?')} | SOUL.md aplicado")
                            return audio_bytes
                        self.logger.warning("⚠️ Gemini TTS MULTIPARTE sin audio en slides → reintento mono")
                    except Exception as mp_e:
                        self.logger.warning(f"⚠️ Gemini TTS MULTIPARTE falló en slides ({type(mp_e).__name__}: {mp_e}) → reintento mono")
                prompt = build_gemini_prompt(clean_text)
                audio_bytes = gemini_rotator.synthesize(prompt, style=STYLE_BOLETIN)
                if audio_bytes and len(audio_bytes) > 1000:
                    self.logger.info(f"✅ Gemini TTS [MOTOR PRINCIPAL]: {len(audio_bytes)} bytes | VOZ: {getattr(gemini_rotator, 'GEMINI_VOICE', '?')} | SOUL.md aplicado")
                    return audio_bytes
                self.logger.warning("⚠️ Gemini TTS sin audio en slides (API/cuota/gate enforce) → respaldo Voxtral local")
            except Exception as e:
                self.logger.warning(f"⚠️ Gemini TTS falló en slides ({type(e).__name__}: {e}) → respaldo Voxtral local")

        # ─── RESPALDO VOXTRAL LOCAL ───
        try:
            from saladillo_tts_preprocessor import generate_audio
            import tempfile
            with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as tmp_file:
                temp_output = tmp_file.name
            try:
                generate_audio(clean_text, temp_output)
                if os.path.exists(temp_output) and os.path.getsize(temp_output) > 1000:
                    with open(temp_output, 'rb') as f:
                        audio_bytes = f.read()
                    self.logger.info(f"Voz rioplatense sintetizada (respaldo Voxtral): {len(audio_bytes)} bytes")
                    return audio_bytes
            finally:
                if os.path.exists(temp_output):
                    try:
                        os.unlink(temp_output)
                    except Exception:
                        pass
        except Exception as e:
            self.logger.error(f"Voxtral TTS en slides falló: {e}")
        return None

    def upload_audio_to_supabase(self, audio_bytes: bytes, filename: str) -> Optional[str]:
        """Sube un archivo de audio MP3 al bucket 'audios' de Supabase Storage.
        Reintenta hasta MAX_UPLOAD_RETRIES veces con backoff exponencial ante errores de red.
        """
        if not HAS_REQUESTS or not self.supabase_key or not audio_bytes:
            return None
        try:
            if self.supabase:
                try:
                    storage_obj = self.supabase.storage.from_("audios")
                    try:
                        storage_obj.upload(
                            path=filename,
                            file=audio_bytes,
                            file_options={"content-type": "audio/mpeg", "upsert": "true"}
                        )
                    except Exception:
                        storage_obj.upload(path=filename, file=audio_bytes)
                    public_url = storage_obj.get_public_url(filename)
                    if public_url:
                        return public_url
                except Exception as e:
                    self.logger.warning(f"Fallo upload audio vía SDK: {e}")

            upload_url = f"{self.supabase_url}/storage/v1/object/audios/{filename}"
            headers = self._get_storage_headers("audio/mpeg")
            for attempt in range(1, self.MAX_UPLOAD_RETRIES + 1):
                try:
                    resp = requests.post(upload_url, headers=headers, data=audio_bytes, timeout=25)
                    if resp.status_code in (200, 201):
                        return f"{self.supabase_url}/storage/v1/object/public/audios/{filename}"
                    # Codigos transitorios: reintentar
                    if resp.status_code in (429, 500, 502, 503, 504):
                        delay = min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0)
                        self.logger.warning(
                            f"Upload audio retornó {resp.status_code} ({resp.text[:80]}). "
                            f"Reintento {attempt}/{self.MAX_UPLOAD_RETRIES} en {delay:.1f}s."
                        )
                        time.sleep(delay)
                        continue
                    self.logger.error(f"Error subiendo audio a Supabase REST ({resp.status_code}): {resp.text[:200]}")
                    break
                except requests.exceptions.Timeout:
                    self.logger.warning(f"Timeout en subida de audio. Reintento {attempt}/{self.MAX_UPLOAD_RETRIES}")
                    time.sleep(min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0))
                except requests.exceptions.ConnectionError as e:
                    self.logger.warning(f"Error de conexión en subida de audio: {e}. "
                                       f"Reintento {attempt}/{self.MAX_UPLOAD_RETRIES}")
                    time.sleep(min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0))
                except Exception as e:
                    self.logger.error(f"Error inesperado subiendo audio a Supabase Storage: {e}")
                    break
        except Exception as e:
            self.logger.error(f"Error fatal subiendo audio a Supabase Storage: {e}")
        return None

    def process_images_for_slide(self, article_id: Union[int, str], image_urls: List[str],
                                 audio_duration: Optional[float] = None,
                                 headline: Optional[str] = None) -> List[Dict]:
        """
        Procesa, analiza y optimiza imágenes para el slide garantizando MÁXIMA RESOLUCIÓN FULL HD:
        1. Desescala URLs de WordPress a la versión original limpia sin sufijos de recorte (-80x80, etc.).
        2. Determina centro de atención con visión artificial (rostro, equidistante o saliente).
        3. Aplica reescalado inteligente Lanczos a Full HD y realce de imagen cinematográfico TV.
        4. Aloja la versión optimizada en Supabase Storage (JPEG Q95 subsampling=0).
        Retorna una lista de diccionarios con URL, coordenadas focales (focal_x, focal_y) y método.
        """
        processed_images: List[Dict] = []

        if not image_urls:
            return [{"url": "/default-og-image.png", "focal_x": 50.0, "focal_y": 45.0, "method": "default", "enable_ken_burns": True}]

        for i, image_url in enumerate(image_urls):
            if not image_url or not isinstance(image_url, str):
                continue

            # Descartar avatares, logos o banners de anunciantes
            lower_url = image_url.lower()
            if any(k in lower_url for k in [
                'gravatar', 'avatar', 'logo', 'icon', 'pixel', 'banner', 'advert',
                'publicidad', 'sponsor', 'gym', 'huracan-gym', 'farmacia', 'turno',
                'cooptex', 'climatizadores', 'maridel', 'estampadora'
            ]):
                continue

            # Descartar imágenes de uploads viejos (2020-2024) si son banners residuales
            if any(f"/uploads/{old_y}/" in image_url for old_y in ['2020', '2021', '2022', '2023', '2024']):
                continue

            if image_url.startswith("http://") or image_url.startswith("https://"):
                try:
                    # Desescalar a URL nativa Full HD sin sufijos de recorte de WordPress
                    clean_hd_url = re.sub(r'-\d+x\d+(\.(?:webp|jpg|jpeg|png))(?:\?.*)?$', r'\1', image_url, flags=re.I)
                    # Quitar params de resize en Jetpack/Photon
                    if '?' in clean_hd_url:
                        base_u, q_u = clean_hd_url.split('?', 1)
                        kept = [p for p in q_u.split('&') if not p.lower().startswith(('resize=', 'fit=', 'w=', 'h=', 'strip='))]
                        clean_hd_url = base_u + ('?' + '&'.join(kept) if kept else '')

                    # Intentar descargar la versión Full HD primero, luego fallback a la original
                    candidate_urls = [clean_hd_url] if clean_hd_url != image_url else [image_url]
                    if clean_hd_url != image_url:
                        candidate_urls.append(image_url)

                    resp = None
                    downloaded_url = image_url
                    headers = {
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
                        'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8'
                    }

                    if HAS_REQUESTS:
                        for cand in candidate_urls:
                            try:
                                r = requests.get(cand, timeout=14, headers=headers)
                                if r.status_code == 200 and len(r.content) > 1500:
                                    resp = r
                                    downloaded_url = cand
                                    break
                            except Exception:
                                pass

                    if resp and resp.status_code == 200:
                        raw_bytes = resp.content

                        # 0. Ken Burns habilitado siempre: la imagen es mejorada y reescalada a Full HD con Lanczos
                        enable_kb = True

                        # 1. Determinar centro de atención, encuadre y tipo con IA / visión por computadora
                        focal_x, focal_y, is_banner, method = self.detect_attention_center(raw_bytes, downloaded_url)

                        # 1b. Safe-Zone Solver (Reglas 1/2/3/4): cajas protegidas + scale_end seguro.
                        #     Con rostros detectados el foco REESCRIBE al punto exacto de Regla 1 y
                        #     la animación queda forzada a zoom_in sin recortar nunca ningún rostro.
                        protected_boxes, face_boxes = self.extract_protected_boxes(raw_bytes)
                        img_w, img_h = 0, 0
                        try:
                            with Image.open(io.BytesIO(raw_bytes)) as _probe:
                                img_w, img_h = _probe.size
                        except Exception:
                            pass
                        if face_boxes and img_w > 0 and img_h > 0:
                            fb_x0 = min(fb["x"] for fb in face_boxes)
                            fb_y0 = min(fb["y"] for fb in face_boxes)
                            fb_x1 = max(fb["x"] + fb["w"] for fb in face_boxes)
                            fb_y1 = max(fb["y"] + fb["h"] for fb in face_boxes)
                            if len(face_boxes) == 1:
                                _fb = face_boxes[0]
                                _fx = (_fb["x"] + _fb["w"] / 2.0) / img_w * 100.0
                                _fy = (_fb["y"] + 0.38 * _fb["h"]) / img_h * 100.0  # zona ojos/frente
                            else:
                                _fx = (fb_x0 + fb_x1) / 2.0 / img_w * 100.0  # centro geométrico del conjunto
                                _fy = (fb_y0 + fb_y1) / 2.0 / img_h * 100.0
                            focal_x = round(max(2.0, min(_fx, 98.0)), 1)
                            focal_y = round(max(2.0, min(_fy, 98.0)), 1)
                            method = "rostros_regla1_zoom_in_forzado"
                        segment_n = len([u for u in image_urls if u and isinstance(u, str)])
                        seg_div = (segment_n + 1) if segment_n > 1 else 1
                        duration_ms = int((audio_duration * 1000) / seg_div) if audio_duration else None
                        # 1c. Reencadre Advisor (teoría §3-§6, references/reencadre-fotos.md):
                        #     criterio editorial fotoperiodístico JUSTO ANTES de generar el slide.
                        #     Flag off o cualquier falla → advice=None → config idéntica a hoy.
                        advice = None
                        try:
                            advice = advise_reencadre(raw_bytes, headline or "", img_w, img_h,
                                                      existing_boxes=protected_boxes, env=dict(os.environ))
                        except Exception as e_adv:
                            self.logger.warning(f"Reencadre Advisor degradado (no rompe el slide): {e_adv}")
                            advice = None
                        if advice:
                            protected_boxes = merge_advisor_boxes(
                                protected_boxes, advice, img_w or 1280, img_h or 720)
                            # focus_hint (regla de tercios) solo si no mandan los rostros (Regla 1)
                            if advice.get("focus_hint") and not face_boxes:
                                focal_x = round(max(2.0, min(advice["focus_hint"][0], 98.0)), 1)
                                focal_y = round(max(2.0, min(advice["focus_hint"][1], 98.0)), 1)
                                method = f"{method}+advisor_tercios"
                        pan_zoom_cfg = build_pan_zoom_config(
                            img_w or 1280, img_h or 720, protected_boxes,
                            is_banner=is_banner, focus_hint=(focal_x, focal_y),
                            duration_ms=duration_ms,
                            advisor_advice=advice,
                            # El índice de la foto define el sentido alternado:
                            # slot par -> zoom in, slot impar -> zoom out.
                            kb_slot=len(processed_images),
                        )
                        if pan_zoom_cfg.get("mode") in ("zoom_in", "zoom_out") or \
                                str(pan_zoom_cfg.get("mode", "")).startswith("banner_"):
                            # el solver puede ajustar el foco para garantizar contención total
                            focal_x, focal_y = pan_zoom_cfg["focus_x"], pan_zoom_cfg["focus_y"]
                        enable_kb = pan_zoom_cfg.get("mode") != "static"
                        self.logger.info(
                            f"Ken Burns seguro [{method}]: mode={pan_zoom_cfg['mode']} "
                            f"direccion={pan_zoom_cfg.get('kb_direction')} "
                            f"scale={pan_zoom_cfg['scale_start']}->{pan_zoom_cfg['scale_end']} "
                            f"foco=({pan_zoom_cfg['focus_x']}%, "
                            f"{pan_zoom_cfg['focus_y']}%) cajas={len(protected_boxes)} "
                            f"max_safe={pan_zoom_cfg['max_safe_scale']}"
                            + (f" advisor={advice.get('intent') if advice else 'off'}" if advice else "")
                        )

                        # 2. Mejorar brillo, contraste e intensidad en resolución Full HD
                        enhanced_bytes = self.enhance_image_ai(raw_bytes)

                        # 3. Subir imagen Full HD optimizada a Supabase Storage
                        img_hash = hashlib.md5(f"{article_id}_{i}_{focal_x}_{is_banner}".encode()).hexdigest()[:8]
                        filename = f"img_opt_{article_id}_{i}_{img_hash}.jpg"
                        uploaded_url = self.upload_image_to_supabase(enhanced_bytes, filename)
                        final_url = uploaded_url or downloaded_url

                        processed_images.append({
                            "url": final_url,
                            "focal_x": focal_x,
                            "focal_y": focal_y,
                            "is_banner": is_banner,
                            "method": method,
                            "enable_ken_burns": enable_kb,
                            "pan_zoom": pan_zoom_cfg
                        })
                        continue

                except Exception as e:
                    self.logger.warning(f"Error procesando imagen {i} para artículo {article_id}: {e}")

            # Slot de alternancia Ken Burns: cuenta SOLO las fotos que realmente
            # entran al slide (el filtro de arriba puede descartar URLs), así el
            # sentido se alternar entre fotos consecutivas como se ve en pantalla.
            kb_slot = len(processed_images)

            # Fallback seguro con desescalado a Full HD
            fallback_url = re.sub(r'-\d+x\d+(\.(?:webp|jpg|jpeg|png))(?:\?.*)?$', r'\1', image_url, flags=re.I)
            is_fallback_banner = any(k in image_url.lower() for k in ['banner', 'flyer', 'afiche', 'sorteo', 'promo'])
            processed_images.append({
                "url": fallback_url,
                "focal_x": 50.0,
                "focal_y": 48.0,
                "is_banner": is_fallback_banner,
                "method": "fallback",
                "enable_ken_burns": True,
                "pan_zoom": build_pan_zoom_config(1280, 720, [], is_banner=is_fallback_banner,
                                                  focus_hint=(50.0, 48.0),
                                                  kb_slot=kb_slot,
                                                  duration_ms=int(audio_duration * 1000) if audio_duration else None)
            })

        return processed_images if processed_images else [{"url": "/default-og-image.png", "focal_x": 50.0, "focal_y": 45.0, "is_banner": False, "method": "default", "enable_ken_burns": True}]

    def generate_timed_subtitles(self, text: str, total_duration: float, promo_phrase: str = "En Saladillo Vivo. Dale play a la noticia.") -> List[Dict]:
        """
        Segmenta el texto de la noticia en líneas horizontales de una sola línea
        adaptadas al ancho de pantalla (16:9 broadcast).
        Alinea la lectura del cuerpo de la noticia y garantiza que la frase de promoción
        inicie EXACTAMENTE un segundo después del final de la lectura del cuerpo.

        CORRECCIÓN DE DESFASE: Los timestamps se calculan con pesos estimados de palabras,
        pero la duración real del TTS varía. Para evitar desfase audio-karaoke, se aplica
        un factor de corrección proporcional que iguala el final del body con la duración
        real disponible, y se recalcula la promo para que ocupe exactamente el tiempo
        restante (total_duration - body_end - 1s de pausa).
        """

        return _html_builder.generate_timed_subtitles(text, total_duration, promo_phrase)
    def create_slide_html(self, article_id: Union[int, str], title: str, text: str,
                          audio_url: str, images: List[str], audio_duration: Optional[float] = None,
                          visuals: Optional[Dict] = None) -> str:
        """
        Genera el documento HTML del slide interactivo con diseño profesional TV-Grade.
        La fotografía ocupa el 100% de la pantalla con animación Ken Burns continua y nítida.
        El texto de la noticia se subtitula en una sola línea horizontal en la franja inferior,
        llenando el ancho de la pantalla y cambiando de color las palabras de forma sincronizada
        al ritmo exacto del audio (karaoke teleprompter broadcast).
        
        Nota: NO genera etiqueta <audio> interna; la reproducción es centralizada por
        VideoSection.tsx que envía eventos postMessage (START_NEWS_PLAYBACK, AUDIO_TIME_UPDATE,
        SET_AUDIO_DURATION) para sincronizar subtítulos y fotogramas sin riesgo de eco/doble audio.
        """

        return _html_builder.build_slide_html(
            article_id, title, text, audio_url, images,
            audio_duration, visuals
        )
    def upload_slide_to_supabase(self, html_content: str, filename: str) -> Optional[str]:
        """
        Sube el slide HTML generado a Supabase Storage (bucket 'slides') y retorna la URL pública.
        Reintenta hasta MAX_UPLOAD_RETRIES veces con backoff exponencial ante errores de red.
        """
        # 1. Guardar copia local de respaldo
        local_path = self.storage_path / filename
        try:
            with open(local_path, 'w', encoding='utf-8') as f:
                f.write(html_content)
        except Exception as e:
            self.logger.warning(f"No se pudo guardar copia local de {filename}: {e}")

        # 2. Subida vía cliente oficial Supabase (SDK) si está configurado
        if self.supabase:
            for attempt in range(1, self.MAX_UPLOAD_RETRIES + 1):
                try:
                    storage_obj = self.supabase.storage.from_(self.bucket_name)
                    # Intentar upload con upsert
                    html_bytes = html_content.encode('utf-8')
                    try:
                        storage_obj.upload(
                            path=filename,
                            file=html_bytes,
                            file_options={"content-type": "text/html; charset=utf-8", "upsert": "true"}
                        )
                    except Exception:
                        # En versiones de supabase-py que no admiten file_options como dict
                        storage_obj.upload(path=filename, file=html_bytes)

                    public_url = storage_obj.get_public_url(filename)
                    if public_url:
                        self.logger.info(f"Slide subido exitosamente vía SDK: {public_url}")
                        return public_url
                    break
                except Exception as e:
                    self.logger.warning(f"Fallo upload vía SDK (intent {attempt}/{self.MAX_UPLOAD_RETRIES}): {e}")
                    if attempt < self.MAX_UPLOAD_RETRIES:
                        time.sleep(min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0))
                        continue
                    self.logger.error(f"Agotados reintentos SDK para slide {filename}")

        # 3. Fallback directo a REST API de Supabase Storage
        if HAS_REQUESTS and self.supabase_key:
            for attempt in range(1, self.MAX_UPLOAD_RETRIES + 1):
                try:
                    upload_url = f"{self.supabase_url}/storage/v1/object/{self.bucket_name}/{filename}"
                    headers = self._get_storage_headers("text/html; charset=utf-8")
                    resp = requests.post(upload_url, headers=headers, data=html_content.encode('utf-8'), timeout=25)
                    if resp.status_code in (200, 201):
                        public_url = f"{self.supabase_url}/storage/v1/object/public/{self.bucket_name}/{filename}"
                        self.logger.info(f"Slide subido exitosamente vía REST: {public_url}")
                        return public_url
                    # Codigos transitorios: reintentar
                    if resp.status_code in (429, 500, 502, 503, 504):
                        delay = min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0)
                        self.logger.warning(
                            f"REST upload slide retornó {resp.status_code}. "
                            f"Reintento {attempt}/{self.MAX_UPLOAD_RETRIES} en {delay:.1f}s."
                        )
                        time.sleep(delay)
                        continue
                    self.logger.error(f"Error subiendo slide a Supabase REST ({resp.status_code}): {resp.text[:200]}")
                    break
                except requests.exceptions.Timeout:
                    self.logger.warning(f"Timeout en subida de slide. Reintento {attempt}/{self.MAX_UPLOAD_RETRIES}")
                    time.sleep(min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0))
                except requests.exceptions.ConnectionError as e:
                    self.logger.warning(f"Error de conexión en subida de slide: {e}. "
                                       f"Reintento {attempt}/{self.MAX_UPLOAD_RETRIES}")
                    time.sleep(min(self.UPLOAD_BACKOFF_BASE ** attempt, 30.0))
                except Exception as e:
                    self.logger.error(f"Error inesperado subiendo slide a Supabase Storage: {e}")
                    break

        return None

    def save_pan_zoom_config(self, article_id: Union[int, str], configs: List[Dict]) -> bool:
        """
        Persiste el bloque pan_zoom_config (jsonb) del artículo en Supabase.
        Fail-soft: si la columna aún no existe (migración pendiente) avisa y sigue.
        Requiere: ALTER TABLE articles ADD COLUMN IF NOT EXISTS pan_zoom_config jsonb;
        """
        if not configs:
            return False
        payload = {"pan_zoom_config": configs}
        try:
            if self.supabase:
                self.supabase.table('articles').update(payload).eq('id', article_id).execute()
                self.logger.info(f"pan_zoom_config guardado para artículo {article_id} ({len(configs)} fotos)")
                return True
        except Exception as e:
            if 'pan_zoom_config' in str(e) and ('42703' in str(e) or 'does not exist' in str(e).lower()):
                self.logger.warning(
                    "Columna articles.pan_zoom_config no existe aún: ejecutar "
                    "migrations/2026-12-01-pan-zoom-config.sql en Supabase.")
            else:
                self.logger.warning(f"No se pudo guardar pan_zoom_config para {article_id}: {e}")
        if HAS_REQUESTS:
            try:
                resp = requests.patch(
                    f"{self.supabase_url}/rest/v1/articles",
                    params={"id": f"eq.{article_id}"},
                    json=payload,
                    headers={
                        "apikey": self.supabase_key,
                        "Authorization": f"Bearer {self.supabase_key}",
                        "Content-Type": "application/json",
                        "Prefer": "return=minimal",
                    },
                    timeout=15,
                )
                if resp.status_code in (200, 204):
                    self.logger.info(f"pan_zoom_config (REST) guardado para artículo {article_id}")
                    return True
            except Exception as e:
                self.logger.warning(f"Fallo REST al guardar pan_zoom_config para {article_id}: {e}")
        return False

    def process_article_slide(self, article_id: Union[int, str], title: str, text: str,
                              audio_url: str = "", image_urls: Optional[List[str]] = None,
                              audio_duration: Optional[float] = None,
                              visuals: Optional[Dict] = None,
                              narration_parts: Optional[list] = None,
                              tono: Optional[str] = None) -> Optional[str]:
        """
        Procesa el ciclo completo para un artículo:
        1. Verificación o generación de audio rioplatense (si falta audio_url)
        2. Optimización y análisis visual de imágenes (Ken Burns + IA focal point)
        3. Renderizado del template HTML con voz y diseño TV-Grade (subtitulado en una sola línea, karaoke broadcast)
        4. Generación de nombre único de archivo
        5. Subida al bucket 'slides' de Supabase Storage
        6. Retorna la URL pública del slide
        """
        # Nota de farmacia de turno: la capa FarmaciaOverlay del reproductor ya
        # muestra ese dato. NUNCA generar slide para estos artículos.
        if FarmaciaTurnoAgent.es_nota_de_turno(title):
            getattr(self, "logger", logging.getLogger(__name__)).info(
                f"Omitiendo slide para artículo {article_id} por ser nota de "
                f"farmacia de turno: \"{(title or '')[:40]}...\""
            )
            return None
        # Validación temprana de inputs
        if not article_id:
            self.logger.error("process_article_slide: article_id vacío")
            return None
        cleaned_text = (text or "").strip()
        if not cleaned_text:
            self.logger.error(f"process_article_slide: texto vacío para artículo {article_id}")
            return None
        if len(cleaned_text) < 10:
            self.logger.warning(
                f"process_article_slide: texto muy corto ({len(cleaned_text)} chars) "
                f"para artículo {article_id}. El slide podría quedar incompleto."
            )

        self.logger.info(f"Generando slide para artículo {article_id}: \"{title[:40]}...\"")

        try:
            # Si no viene audio_url, sintetizar + QA gate (reintentos según modo)
            if not audio_url:
                self.logger.info(
                    f"Slide sin audio_url para artículo {article_id}. "
                    f"Generando voz rioplatense con QA post-TTS..."
                )
                audio_bytes, audio_ok = self.synthesize_audio_with_qa(text, article_id,
                                                                      narration_parts=narration_parts,
                                                                      tono=tono)
                if not audio_ok:
                    self.logger.error(
                        f"QA post-TTS en modo ENFORCE falló para artículo {article_id}; "
                        f"se omite slide (audio no confiable)."
                    )
                    return None
                if audio_bytes:
                    audio_fn = (
                        f"audio_{article_id}_"
                        f"{hashlib.md5(text.encode()).hexdigest()[:8]}.mp3"
                    )
                    uploaded_audio = self.upload_audio_to_supabase(audio_bytes, audio_fn)
                    if uploaded_audio:
                        audio_url = uploaded_audio
                        self.logger.info(
                            f"Audio generado, validado y alojado para slide "
                            f"{article_id}: {audio_url}"
                        )

            if not audio_duration or audio_duration <= 0:
                audio_duration = self.estimate_audio_duration(text)

            images = self.process_images_for_slide(article_id, image_urls or [], audio_duration=audio_duration, headline=title)

            # Config Ken Burns segura por foto: el orquestador la guarda en Supabase (pan_zoom_config)
            self.last_pan_zoom = [
                {"url": im.get("url"), **(im.get("pan_zoom") or {})}
                for im in images if isinstance(im, dict) and im.get("pan_zoom")
            ]
            if self.last_pan_zoom:
                self.save_pan_zoom_config(article_id, self.last_pan_zoom)

            html_content = self.create_slide_html(
                article_id=article_id,
                title=title,
                text=text,
                audio_url=audio_url or "",
                images=images,
                audio_duration=audio_duration,
                visuals=visuals
            )

            filename = self.generate_slide_filename(article_id, title)
            slide_url = self.upload_slide_to_supabase(html_content, filename)

            if slide_url:
                self.logger.info(f"Slide generado exitosamente para artículo {article_id}: {filename}")
                return slide_url
            else:
                self.logger.error(f"No se pudo subir el slide para el artículo {article_id}")
                return None

        except Exception as e:
            self.logger.error(f"Error procesando slide para artículo {article_id}: {e}")
            return None

    def process_articles_batch(self, article_ids: list) -> Dict[Union[int, str], Optional[str]]:
        """
        Procesa un lote de artículos por sus identificadores en Supabase.
        """
        results: Dict[Union[int, str], Optional[str]] = {}

        for article_id in article_ids:
            try:
                article = None
                # Obtener artículo de Supabase
                if self.supabase:
                    try:
                        resp = self.supabase.table('articles').select('*').eq('id', article_id).single().execute()
                        if resp and resp.data:
                            article = resp.data
                    except Exception as e:
                        self.logger.warning(f"Error consultando artículo {article_id} vía SDK: {e}")

                if not article and HAS_REQUESTS:
                    # Fallback REST
                    url = f"{self.supabase_url}/rest/v1/articles"
                    headers = {
                        'Authorization': f'Bearer {self.supabase_key}',
                        'apikey': self.supabase_key
                    }
                    r = requests.get(url, params={'id': f'eq.{article_id}', 'select': '*'}, headers=headers, timeout=15)
                    if r.status_code == 200 and r.json():
                        article = r.json()[0]

                if article:
                    # Recopilar todas las imágenes asociadas a la noticia
                    img_list = []
                    raw_images = article.get('images_urls')
                    if isinstance(raw_images, list):
                        for u in raw_images:
                            if u and isinstance(u, str) and u.startswith('http') and u not in img_list:
                                img_list.append(u)
                    elif isinstance(raw_images, str) and raw_images.startswith('['):
                        try:
                            import json
                            parsed = json.loads(raw_images)
                            if isinstance(parsed, list):
                                for u in parsed:
                                    if u and isinstance(u, str) and u.startswith('http') and u not in img_list:
                                        img_list.append(u)
                        except Exception:
                            pass

                    if article.get('image_url') and article['image_url'] not in img_list:
                        img_list.append(article['image_url'])
                    if article.get('og_image_url') and article['og_image_url'] not in img_list:
                        img_list.append(article['og_image_url'])

                    # Filter images to only those from the article's source domain
                    source_domain = urllib.parse.urlparse(article.get('source_url', '')).netloc.lower()
                    filtered_img_list = []
                    for img_url in img_list:
                        if urllib.parse.urlparse(img_url).netloc.lower() == source_domain:
                            filtered_img_list.append(img_url)
                    img_list = filtered_img_list

                    body_text = (article.get('text') or '') + ' ' + (article.get('description') or '')
                    if '<img' in body_text:
                        import re
                        img_srcs = re.findall(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', body_text, re.IGNORECASE)
                        for s in img_srcs:
                            if s not in img_list and not any(ext in s.lower() for ext in ['.svg', 'avatar', 'logo']):
                                img_list.append(s)

                    audio_url = article.get('audio_url') or ''
                    audio_dur = article.get('audio_duration')

                    slide_url = self.process_article_slide(
                        article_id=article_id,
                        title=article.get('title') or 'Sin título',
                        text=article.get('text') or '',
                        audio_url=audio_url,
                        image_urls=img_list,
                        audio_duration=audio_dur,
                        visuals=article.get('slide_visuals')
                    )
                    results[article_id] = slide_url
                else:
                    self.logger.warning(f"No se encontró artículo {article_id} en la base de datos.")
                    results[article_id] = None

                time.sleep(1.5)

            except Exception as e:
                self.logger.error(f"Error procesando slide en lote para artículo {article_id}: {e}")
                results[article_id] = None

        return results
