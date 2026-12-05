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
import random
import hashlib
import logging
import asyncio
import math
from datetime import datetime
from pathlib import Path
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
from .constants import INSTITUTIONAL_CLOSING_PHRASES
from .slide_image_enhance import enhance_image as _enhance_image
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

    # Fórmula de estimación de duración de audio (fallback)
    WPS_SPEECH_RATE: float = 2.08   # palabras por segundo (voz rioplatense TTS)
    INITIAL_PAUSE: float = 1.0      # pausa inicial antes de empezar a leer
    CLOSING_BUFFER: float = 3.0     # buffer de cierre/promo
    MIN_EST_DURATION: float = 4.0
    MAX_EST_DURATION: float = 120.0

    # Umbral y parámetros de la frase institucional de cierre (promo)
    PROMO_THRESHOLD: float = 5.0    # duración mínima total para incluir promo
    PROMO_PAUSE: float = 1.0        # pausa de 1s entre cuerpo y promo
    PROMO_MIN_DUR: float = 2.5      # duración mínima estimada de la promo
    PROMO_MAX_DUR: float = 4.0      # duración máxima estimada de la promo
    PROMO_WPS: float = 0.45         # palabras por segundo para la promo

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
        words = len(text.strip().split()) if text else 0
        duration = (words / self.WPS_SPEECH_RATE) + self.INITIAL_PAUSE + self.CLOSING_BUFFER
        return max(self.MIN_EST_DURATION, min(round(duration, 1), self.MAX_EST_DURATION))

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

    def synthesize_audio_with_qa(self, text: str, article_id) -> tuple:
        """Genera audio, valida con QA, y reintenta una vez si falla.

        Retorna (audio_bytes: Optional[bytes], audio_ok: bool).
        audio_ok=True si QA pasó o si estamos en warn/enforce y decidimos continuar.
        """
        audio_bytes = self.text_to_speech_rioplatense(text)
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
        t_lower = f"{title} {text}".lower()

        # Determinar Kicker / Categoría según temática local
        if any(k in t_lower for k in ['obras', 'paviment', 'asfalto', 'cordón', 'vial', 'iluminaci', 'bacheo']):
            kicker = "OBRAS PÚBLICAS"
        elif any(k in t_lower for k in ['polic', 'comisar', 'detuv', 'rob', 'aprehend', 'allanamiento', 'delit']):
            kicker = "POLICIALES"
        elif any(k in t_lower for k in ['salud', 'hospital', 'médic', 'caps', 'enferm', 'vacun']):
            kicker = "SALUD"
        elif any(k in t_lower for k in ['deport', 'fútbol', 'básquet', 'campeón', 'ciclism', 'automovilism']):
            kicker = "DEPORTES"
        elif any(k in t_lower for k in ['cultur', 'teatro', 'músic', 'cine', 'taller', 'fiesta']):
            kicker = "CULTURA"
        elif any(k in t_lower for k in ['educac', 'escuel', 'alumn', 'docent', 'jardín']):
            kicker = "EDUCACIÓN"
        elif any(k in t_lower for k in ['agro', 'rural', 'camp', 'cosech', 'ganad']):
            kicker = "AGRO Y PRODUCCIÓN"
        elif any(k in t_lower for k in ['municip', 'intendente', 'concej', 'salomón']):
            kicker = "MUNICIPIO"
        else:
            kicker = "SALADILLO VIVO"

        clean_title = re.sub(r'[\r\n]+', ' ', title).strip()
        words = clean_title.split()
        titular_apertura = " ".join(words[:10]).rstrip(' ,.:;')
        full_context = f"{clean_title}. {text}"

        quote_match = re.search(r'["“]([^"”]{12,140})["”]', full_context)
        stat_match = re.search(r'(\$\s*\d+[\d\.,]*\s*(?:millones?|mil|pesos|dólares)?|\b\d+[\d\.,]*\s*(?:millones?|cuadras?|viviendas?|hectáreas?|alumnos?|casos|efectivos|%|km)\b)', full_context, re.IGNORECASE)

        if quote_match:
            tipo_placa = "CITA"
            author = "DECLARACIÓN EN SALADILLO VIVO"
            if re.search(r'salom[oó]n|intendente', full_context, re.I):
                author = "JOSÉ LUIS SALOMÓN | INTENDENTE"
            elif re.search(r'comisar|polic', full_context, re.I):
                author = "AUTORIDADES POLICIALES"
            elif re.search(r'hospital|salud|director|m[eé]dic', full_context, re.I):
                author = "AUTORIDADES DE SALUD"

            placa = {
                "titulo": "DECLARACIÓN DESTACADA",
                "destacado": f'"{quote_match.group(1).strip()}"',
                "bajada": author
            }
        elif stat_match:
            tipo_placa = "DATO_NUMERICO"
            bajada_stat = clean_title
            if len(bajada_stat) > 75:
                bajada_stat = bajada_stat[:72].rsplit(' ', 1)[0] + '...'

            placa = {
                "titulo": "CIFRA DESTACADA",
                "destacado": stat_match.group(1).upper().strip(),
                "bajada": bajada_stat
            }
        else:
            tipo_placa = "RESUMEN"
            sentences = [s.strip() for s in re.split(r'[\.\n]+', text) if len(s.strip()) > 25]
            summary_text = sentences[0] if sentences else clean_title
            if len(summary_text) > 85:
                summary_text = summary_text[:82].rsplit(' ', 1)[0] + '...'
            placa = {
                "titulo": "SÍNTESIS DE LA NOTICIA",
                "destacado": clean_title,
                "bajada": summary_text
            }

        remate = "Más detalles en saladillovivo.com.ar"
        sentences = [s.strip() for s in re.split(r'[\.\n]+', text) if len(s.strip()) > 20]
        if len(sentences) >= 2:
            last_s = sentences[-1]
            last_words = last_s.split()
            if 3 <= len(last_words) <= 12:
                remate = " ".join(last_words).rstrip(' ,.:;')

        return {
            "kicker": kicker,
            "titular_apertura": titular_apertura,
            "tipo_placa": tipo_placa,
            "placa": placa,
            "remate": remate
        }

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

    def text_to_speech_rioplatense(self, text: str, language: str = 'es-ES') -> Optional[bytes]:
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
                from utils.ssml_builder import build_gemini_prompt
                from constants.voice_directing import STYLE_BOLETIN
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
                                 audio_duration: Optional[float] = None) -> List[Dict]:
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
                        pan_zoom_cfg = build_pan_zoom_config(
                            img_w or 1280, img_h or 720, protected_boxes,
                            is_banner=is_banner, focus_hint=(focal_x, focal_y),
                            duration_ms=duration_ms,
                        )
                        if pan_zoom_cfg.get("mode") in ("zoom_in", "banner_pulse"):
                            # el solver puede ajustar el foco para garantizar contención total
                            focal_x, focal_y = pan_zoom_cfg["focus_x"], pan_zoom_cfg["focus_y"]
                        enable_kb = pan_zoom_cfg.get("mode") != "static"
                        self.logger.info(
                            f"Ken Burns seguro [{method}]: mode={pan_zoom_cfg['mode']} "
                            f"scale_end={pan_zoom_cfg['scale_end']} foco=({pan_zoom_cfg['focus_x']}%, "
                            f"{pan_zoom_cfg['focus_y']}%) cajas={len(protected_boxes)} "
                            f"max_safe={pan_zoom_cfg['max_safe_scale']}"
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
        clean_text = re.sub(r'\s+', ' ', text.strip()) if text else ""
        words = clean_text.split()
        if not words:
            return []

        # Siempre incluir frase promocional institucional tras pausa de 1s
        # (siempre que la duración permita un cierre viable de >= 2.5s)
        has_promo = total_duration >= self.PROMO_THRESHOLD
        if has_promo:
            promo_words = promo_phrase.split()
            promo_dur_est = max(self.PROMO_MIN_DUR, min(self.PROMO_MAX_DUR, len(promo_words) * self.PROMO_WPS))
            pause_dur = self.PROMO_PAUSE
            body_dur = max(4.0, total_duration - pause_dur - promo_dur_est)
        else:
            promo_words = []
            promo_dur_est = 0.0
            pause_dur = 0.0
            body_dur = total_duration

        weights = []
        for w in words:
            p = len(w)
            if w.endswith(('.', '!', '?')):
                p += 6
            elif w.endswith((',', ';', ':')):
                p += 3
            weights.append(max(2, p))

        total_w = sum(weights)
        speech_start = 0.4
        speech_end = body_dur
        avail_time = speech_end - speech_start

        timed_words = []
        cur_t = speech_start
        for i, w in enumerate(words):
            dur = (weights[i] / total_w) * avail_time
            start_t = round(cur_t, 2)
            end_t = round(cur_t + dur, 2)
            timed_words.append({"w": w, "s": start_t, "e": end_t})
            cur_t = end_t

        # Agrupar en segmentos de hasta 2 líneas horizontales (max ~105 caracteres / ~16 palabras)
        lines = []
        cur_line = []
        cur_len = 0
        for tw in timed_words:
            w_str = tw["w"]
            if cur_line and (
                cur_len + len(w_str) + 1 > 105
                or len(cur_line) >= 16
                or (cur_line[-1]["w"].endswith(('.', '!', '?')) and len(cur_line) >= 6)
            ):
                lines.append(cur_line)
                cur_line = [tw]
                cur_len = len(w_str)
            else:
                cur_line.append(tw)
                cur_len += len(w_str) + 1
        if cur_line:
            lines.append(cur_line)

        # Balancear última línea si quedó descolgada (< 6 palabras)
        if len(lines) > 1 and len(lines[-1]) < 6:
            prev = lines[-2]
            last = lines[-1]
            needed = 6 - len(last)
            if len(prev) - needed >= 6:
                moved = prev[-needed:]
                lines[-2] = prev[:-needed]
                lines[-1] = moved + last

        formatted_lines = []
        for idx, l in enumerate(lines):
            formatted_lines.append({
                "index": idx,
                "start": l[0]["s"],
                "end": l[-1]["e"],
                "words": l,
                "is_promo": False
            })

        # === CORRECCIÓN DE DESFASE PROPORCIONAL ===
        # Si el body estimado termina antes o después de body_dur, escalar todos los
        # timestamps para que el último coincida exactamente con body_dur. Esto corrige
        # el desfase causado por variaciones naturales de velocidad del TTS.
        last_body_end = formatted_lines[-1]["end"] if formatted_lines else speech_start
        if last_body_end > speech_start and abs(last_body_end - body_dur) > 0.05:
            scale = body_dur / last_body_end
            for line in formatted_lines:
                line["start"] = round(line["start"] * scale, 2)
                line["end"] = round(line["end"] * scale, 2)
                for word in line["words"]:
                    word["s"] = round(word["s"] * scale, 2)
                    word["e"] = round(word["e"] * scale, 2)

        # Línea de la frase de promoción: inicia exactamente 1 segundo después
        # del FINAL DEL CUERPO (ya escalado), termina exactamente en total_duration.
        if has_promo and promo_words:
            actual_body_end = formatted_lines[-1]["end"] if formatted_lines else body_dur
            promo_start = round(actual_body_end + pause_dur, 2)
            promo_end = round(total_duration, 2)
            p_avail = max(1.0, promo_end - promo_start)
            p_timed = []
            p_cur = promo_start
            p_weights = [max(2, len(pw)) for pw in promo_words]
            p_total_w = sum(p_weights)
            for i, pw in enumerate(promo_words):
                dur = (p_weights[i] / p_total_w) * p_avail
                p_timed.append({"w": pw, "s": round(p_cur, 2), "e": round(p_cur + dur, 2)})
                p_cur += dur

            formatted_lines.append({
                "index": len(formatted_lines),
                "start": promo_start,
                "end": promo_end,
                "words": p_timed,
                "is_promo": True
            })

        return formatted_lines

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
        if not audio_duration or audio_duration <= 0:
            audio_duration = self.estimate_audio_duration(text)

        default_v = self.generate_default_visuals(title, text)
        if not visuals or not isinstance(visuals, dict):
            visuals = default_v
        else:
            for k, v in default_v.items():
                if k not in visuals or not visuals[k]:
                    visuals[k] = v

        # Selección determinística de la frase promocional (misma semilla que el audio)
        # para que el subtítulo dorado coincida EXACTAMENTE con la locución del cierre.
        _rng = random.Random(f"saladillo-{article_id}")
        promo_phrase = _rng.choice(INSTITUTIONAL_CLOSING_PHRASES)

        timed_lines = self.generate_timed_subtitles(text, audio_duration, promo_phrase)
        if not timed_lines:
            timed_lines = [{
                "index": 0,
                "start": 0.4,
                "end": audio_duration,
                "words": [{"w": w, "s": 0.4, "e": audio_duration} for w in title.split()]
            }]

        total_photos = len(images) if images else 1
        # SegmentCount = N fotos + 1 segmento extra para el retorno final a la imagen principal.
        # La rotación es [principal, foto2, ..., fotoN, principal], así el slide empieza y
        # termina siempre en la imagen principal. duration por segmento = audio / (N+1).
        segment_count = total_photos + 1
        photo_duration = round(audio_duration / segment_count, 1) if total_photos > 1 else audio_duration

        template_str = """<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ title }}</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Montserrat:ital,wght@0,500;0,700;0,800;0,900;1,600&display=swap" rel="stylesheet">
    <style>
        :root {
            --slide-audio-duration: {{ (audio_duration | round(1)) if audio_duration else 36 }}s;
            --slide-photo-duration: {{ (photo_duration | round(1)) if photo_duration else 15 }}s;
            /* Paleta Saladillo Vivo: azul, celeste, rojo, blanco */
            --sv-blue:  #003399;
            --sv-sky:   #38bdf8;
            --sv-red:   #ff0000;
            --sv-white: #ffffff;
            /* Factor de velocidad del efecto Ken Burns: 0.7 = ciclo suave por foto */
            --kb-speed: 0.7;
        }

        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        html, body {
            width: 100%;
            height: 100%;
            overflow: hidden;
            background-color: #000000;
            font-family: 'Century Gothic', 'Montserrat', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            -webkit-font-smoothing: antialiased;
        }

        .fullscreen-container {
            position: absolute;
            top: 0;
            left: 0;
            width: 100vw;
            height: 100vh;
            overflow: hidden;
            background: #000000;
        }

        /* Capas de fotos con transición suave de opacidad (Crossfade) */
        .photo-slide {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            opacity: 0;
            transition: opacity 1.5s ease-in-out;
            pointer-events: none;
            overflow: hidden;
        }

        .photo-slide.active {
            opacity: 1;
            pointer-events: auto;
        }

        /* Fondo borroso ambiental para evitar letterboxing y llenar 100% */
        .photo-backdrop {
            position: absolute;
            top: -10%;
            left: -10%;
            width: 120%;
            height: 120%;
            background-size: cover;
            background-position: center;
            filter: blur(28px) brightness(0.4);
            transform: scale(1.15);
        }

        /* Foto principal nítida con animación Ken Burns continua */
        .photo-main {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: cover;
            image-rendering: high-quality;
            image-rendering: -webkit-optimize-contrast;
            backface-visibility: hidden;
            transform: translateZ(0);
            will-change: transform;
        }

        /* Animaciones Ken Burns unidireccionales. Se aplican de forma INLINE vía JS
           (activatePhoto) sólo a la foto ACTIVA, en el instante de activarse, para que
           el movimiento arranque cuando la foto es visible y no se agote antes (lo que
           dejaría imágenes fijas). Los keyframes están abajo. */

        /* BANNERS / AFICHES */
        .photo-slide.is-banner .photo-main {
            object-fit: contain !important;
            -webkit-animation: kenBurnsBanner {% if images and images | length > 1 %}calc(var(--slide-photo-duration, 15s) * var(--kb-speed, 0.7)){% else %}var(--slide-audio-duration, 36s){% endif %} ease-in-out infinite alternate !important;
            animation: kenBurnsBanner {% if images and images | length > 1 %}calc(var(--slide-photo-duration, 15s) * var(--kb-speed, 0.7)){% else %}var(--slide-audio-duration, 36s){% endif %} ease-in-out infinite alternate !important;
        }

        @-webkit-keyframes kenBurnsBanner {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.0)); transform: scale(var(--kb-scale-start, 1.0)); }
            50% { -webkit-transform: scale(var(--kb-scale-end, 1.06)); transform: scale(var(--kb-scale-end, 1.06)); }
            100% { -webkit-transform: scale(var(--kb-scale-start, 1.0)); transform: scale(var(--kb-scale-start, 1.0)); }
        }
        @keyframes kenBurnsBanner {
            0% { -webkit-transform: scale(var(--kb-scale-start, 1.0)); transform: scale(var(--kb-scale-start, 1.0)); }
            50% { -webkit-transform: scale(var(--kb-scale-end, 1.06)); transform: scale(var(--kb-scale-end, 1.06)); }
            100% { -webkit-transform: scale(var(--kb-scale-start, 1.0)); transform: scale(var(--kb-scale-start, 1.0)); }
        }

        /* Ken Burns unidireccional con escala máxima SAFE (Safe-Zone Solver):
           --kb-scale-end nunca supera la escala que mantiene rostros/textos 100% dentro. */
        @-webkit-keyframes kenBurnsZoomIn {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
        }
        @keyframes kenBurnsZoomIn {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            100% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
        }
        @-webkit-keyframes kenBurnsZoomOut {
            0% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }
        @keyframes kenBurnsZoomOut {
            0% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }

        /* FOTO ÚNICA: ciclo completo zoom in → pausa 2s → zoom out. Los porcentajes de parada
           se recalculan en JS según la duración real del audio (applySinglePhotoKenBurns). */
        @-webkit-keyframes kenBurnsSinglePhoto {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            40% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            55% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }
        @keyframes kenBurnsSinglePhoto {
            0% { -webkit-transform: scale(1.0); transform: scale(1.0); }
            40% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            55% { -webkit-transform: scale(var(--kb-scale-end, 1.18)); transform: scale(var(--kb-scale-end, 1.18)); }
            100% { -webkit-transform: scale(1.0); transform: scale(1.0); }
        }

        /* Gradiente cinemático inferior para lectura perfecta sin tapar la foto */
        .bottom-gradient-scrim {
            position: absolute;
            bottom: 0;
            left: 0;
            width: 100%;
            height: 42%;
            background: linear-gradient(to top, rgba(0, 0, 0, 0.92) 0%, rgba(0, 0, 0, 0.58) 50%, rgba(0, 0, 0, 0) 100%);
            pointer-events: none;
            z-index: 10;
        }

        /* ==========================================================================
           SUBTITULADO EN UNA SOLA LÍNEA AL RITMO DEL AUDIO (Karaoke Broadcast)
           ========================================================================== */
        .subtitle-stage {
            position: absolute;
            bottom: 3.0%;
            left: 0;
            width: 100%;
            z-index: 20;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 0 3.5vw;
            pointer-events: none;
        }

        .subtitle-single-line {
            display: inline-flex;
            flex-wrap: wrap;
            justify-content: center;
            align-items: baseline;
            width: 100%;
            max-width: 95vw;
            font-family: 'Century Gothic', 'Montserrat', -apple-system, sans-serif;
            font-size: clamp(1.1rem, 2.8vw, 2.3rem);
            font-weight: 700;
            line-height: 1.35;
            letter-spacing: -0.01em;
            text-align: center;
        }

        .word-token {
            display: inline-block;
            margin: 0 0.22em;
            color: rgba(255, 255, 255, 0.38); /* Palabras futuras: atenuadas */
            text-shadow: 0 2px 10px rgba(0, 0, 0, 0.95);
            transition: color 0.12s ease, transform 0.12s ease, text-shadow 0.12s ease;
            -webkit-transition: color 0.12s ease, -webkit-transform 0.12s ease, text-shadow 0.12s ease;
            will-change: color, transform;
        }

        /* Palabra activa en el instante de locución — celeste (palette marca) */
        .word-token.active-speaking {
            color: var(--sv-sky) !important;
            font-weight: 900 !important;
            transform: scale(1.09) translateY(-1px);
            text-shadow: 0 0 16px rgba(56, 189, 248, 1), 0 2px 10px rgba(0, 0, 0, 1) !important;
        }

        /* Palabra ya pronunciada */
        .word-token.spoken {
            color: #ffffff !important;
            font-weight: 700;
            opacity: 0.95;
            text-shadow: 0 2px 8px rgba(0, 0, 0, 0.9);
        }

        /* LÍNEA INSTITUCIONAL DE PROMO — misma paleta: activa celeste, futuras azules */
        .subtitle-single-line.is-promo-line .word-token.active-speaking {
            color: var(--sv-sky) !important;
            font-weight: 900 !important;
            transform: scale(1.09) translateY(-1px);
            text-shadow: 0 0 16px rgba(56, 189, 248, 1), 0 2px 10px rgba(0, 0, 0, 1) !important;
        }
        .subtitle-single-line.is-promo-line .word-token.spoken {
            color: rgba(56, 189, 248, 0.85) !important;
            font-weight: 700;
            opacity: 0.9;
        }
        .subtitle-single-line.is-promo-line .word-token {
            color: rgba(56, 189, 248, 0.35);
        }

        /* Barra de progreso global sutil */
        .progress-line-track {
            position: absolute;
            bottom: 0;
            left: 0;
            width: 100%;
            height: 3px;
            background: rgba(255, 255, 255, 0.14);
            z-index: 30;
            overflow: hidden;
        }

        .progress-line-fill {
            width: 0%;
            height: 100%;
            background: linear-gradient(90deg, #003399, #38bdf8, #ff0000);
            box-shadow: 0 0 8px rgba(255, 0, 0, 0.5);
            transition: width 0.1s linear;
        }
    </style>
</head>
<body>
    <div class="fullscreen-container" id="slideshowContainer">
        {% for img in images %}
        <div class="photo-slide {% if loop.first %}active{% endif %} {% if img.is_banner %}is-banner{% endif %}">
            <div class="photo-backdrop" style="background-image: url('{{ img.url if img.url is defined else img }}');"></div>
            <img src="{{ img.url if img.url is defined else img }}" alt="" class="photo-main"
                 style="transform-origin: {{ img.pan_zoom.focus_x if img.pan_zoom is defined and img.pan_zoom.focus_x is defined else (img.focal_x if img.focal_x is defined else 50) }}% {{ img.pan_zoom.focus_y if img.pan_zoom is defined and img.pan_zoom.focus_y is defined else (img.focal_y if img.focal_y is defined else 45) }}%; object-position: {{ img.pan_zoom.focus_x if img.pan_zoom is defined and img.pan_zoom.focus_x is defined else (img.focal_x if img.focal_x is defined else 50) }}% {{ img.pan_zoom.focus_y if img.pan_zoom is defined and img.pan_zoom.focus_y is defined else (img.focal_y if img.focal_y is defined else 45) }}%;{% if img.pan_zoom is defined %} --kb-scale-end: {{ img.pan_zoom.scale_end }}; --kb-scale-start: {{ img.pan_zoom.scale_start }}; --kb-easing: {{ img.pan_zoom.easing }}; --kb-mode: {{ img.pan_zoom.mode }};{% endif %}"
                 onerror="this.src='/default-og-image.png'">
        </div>
        {% endfor %}
    </div>

    <!-- GRADIENTE CINEMÁTICO INFERIOR -->
    <div class="bottom-gradient-scrim"></div>

    <!-- SUBTITULADO DEL TEXTO EN UNA SOLA LÍNEA AL RITMO DEL AUDIO -->
    <div class="subtitle-stage" id="subtitleStage">
        <div class="subtitle-single-line" id="subtitleLine">
            <!-- Palabras inyectadas dinámicamente -->
        </div>
    </div>

    <!-- BARRA ULTRA FINA DE PROGRESO GLOBAL -->
    <div class="progress-line-track">
        <div class="progress-line-fill" id="progressLineFill"></div>
    </div>

    <script>
        (function() {
            var slides = document.querySelectorAll('.photo-slide');
            var lineEl = document.getElementById('subtitleLine');
            var progressFill = document.getElementById('progressLineFill');

            var timedLines = {{ timed_lines | tojson }};
            var baseDuration = {{ (audio_duration | round(1)) if audio_duration else 36 }};
            var activeDuration = baseDuration;
            var currentLineIndex = -1;
            var currentWordsEls = [];
            var slideInterval = null;
            var hasParentUpdates = false;
            var startTime = performance.now();

            // Estado de rotación de la galería de fotos.
            // Se mantienen FUERA de applyDuration para que los mensajes AUDIO_TIME_UPDATE
            // del padre (frecuentes, ~cada 250ms) NO reinicien el contador ni congelen la
            // rotación. photoDurMs se actualiza en applyDuration sin recrear el timer.
            // Orden: [principal, ...fotos intermedias, principal] → el slide empieza y termina
            // siempre con la imagen principal (índice 0). duration = total / (N+1).
            var currentPhotoIndex = 0;
            var rotationOrder = [];
            for (var _ri = 0; _ri < slides.length; _ri++) { rotationOrder.push(_ri); }
            rotationOrder.push(0); // volver a la imagen principal al final
            var nextRotationIndex = 1; // ya estamos en el índice 0, siguiente avance = 1
            var segmentCount = slides.length + 1;
            // Con varias fotos el tiempo por segmento = total / (N+1). Con UNA sola foto el
            // ciclo de Ken Burns (zoom in → pausa → zoom out) usa la duración completa del audio.
            var photoDurMs = Math.round(((slides.length > 1 ? baseDuration / segmentCount : baseDuration)) * 1000);
            var lastPhotoTick = performance.now();
            var singlePhotoTimer = null; // timer de la segunda fase (zoom out) en foto única

            // Si corre dentro del iframe de VideoSection, espera a que termine la animación NOTICIAS.
            // Si corre en pestaña directa o standalone, arranca de inmediato con autoplay.
            var isEmbedded = (window.self !== window.top);
            var playbackStarted = !isEmbedded;

            function renderLine(lineIdx) {
                if (lineIdx < 0 || lineIdx >= timedLines.length) {
                    if (lineEl) lineEl.innerHTML = '';
                    currentWordsEls = [];
                    currentLineIndex = lineIdx;
                    return;
                }
                currentLineIndex = lineIdx;
                var lineData = timedLines[lineIdx];
                if (!lineEl) return;

                lineEl.innerHTML = '';
                currentWordsEls = [];

                if (lineData.is_promo) {
                    lineEl.classList.add('is-promo-line');
                } else {
                    lineEl.classList.remove('is-promo-line');
                }

                for (var i = 0; i < lineData.words.length; i++) {
                    var wData = lineData.words[i];
                    var span = document.createElement('span');
                    span.className = 'word-token';
                    span.textContent = wData.w;
                    span.dataset.s = wData.s;
                    span.dataset.e = wData.e;
                    lineEl.appendChild(span);
                    currentWordsEls.push({
                        el: span,
                        s: wData.s,
                        e: wData.e
                    });
                }
            }

            function updateSubtitles(currentTime, totalDuration) {
                if (!totalDuration || totalDuration <= 0) return;
                var ratio = Math.max(0, Math.min(1.0, currentTime / totalDuration));
                if (progressFill) {
                    progressFill.style.width = (ratio * 100).toFixed(1) + '%';
                }

                // Escalar tiempo relativo a la duración base calculada
                var timeScale = (baseDuration > 0) ? (totalDuration / baseDuration) : 1.0;
                var effectiveTime = (timeScale > 0) ? (currentTime / timeScale) : currentTime;

                // Buscar la línea correspondiente al instante de audio
                var foundLineIdx = -1;
                for (var i = 0; i < timedLines.length; i++) {
                    var l = timedLines[i];
                    if (effectiveTime >= l.start && effectiveTime <= l.end) {
                        foundLineIdx = i;
                        break;
                    } else if (effectiveTime < l.start) {
                        if (i === 0) foundLineIdx = 0;
                        else foundLineIdx = i - 1;
                        break;
                    }
                }
                if (foundLineIdx === -1 && timedLines.length > 0) {
                    foundLineIdx = timedLines.length - 1;
                }

                if (foundLineIdx !== currentLineIndex) {
                    renderLine(foundLineIdx);
                }

                // Resaltar palabras en la línea activa según el ritmo del audio
                for (var j = 0; j < currentWordsEls.length; j++) {
                    var item = currentWordsEls[j];
                    if (effectiveTime > item.e) {
                        item.el.className = 'word-token spoken';
                    } else if (effectiveTime >= item.s && effectiveTime <= item.e) {
                        item.el.className = 'word-token active-speaking';
                    } else {
                        item.el.className = 'word-token';
                    }
                }
            }

            function applyDuration(durSec) {
                if (!durSec || !isFinite(durSec) || durSec <= 0) return;
                activeDuration = Math.round(durSec * 10) / 10;
                document.documentElement.style.setProperty('--slide-audio-duration', activeDuration + 's');

                var prevPhotoDurMs = photoDurMs;
                if (slides && slides.length > 1) {
                    // SegmentCount = N fotos + 1 segmento extra para volver a la principal al final
                    var perSegment = Math.round((activeDuration / segmentCount) * 10) / 10;
                    document.documentElement.style.setProperty('--slide-photo-duration', perSegment + 's');
                    // Sin --kb-speed: cada foto tiene un solo movimiento (zoom in o zoom out)
                    // durante todo su segmento, calibrado por duración real.
                    photoDurMs = Math.round(perSegment * 1000);
                    if (photoDurMs < 500) photoDurMs = 500;

                    // Si la duración por segmento cambió de verdad (llega la duración real del
                    // padre), re-aplicar la animación Ken Burns de la foto activa con el nuevo
                    // timing. Se compara contra el valor previo para NO reiniciar la animación
                    // en cada AUDIO_TIME_UPDATE (~250ms) con la misma duración.
                    if (typeof activatePhoto === 'function' && prevPhotoDurMs !== photoDurMs) {
                        activatePhoto(currentPhotoIndex);
                    }
                } else {
                    document.documentElement.style.setProperty('--slide-photo-duration', activeDuration + 's');
                    // Foto única: la animación usa la duración completa del audio.
                    photoDurMs = Math.round(activeDuration * 1000);
                    if (typeof activatePhoto === 'function' && prevPhotoDurMs !== photoDurMs) {
                        activatePhoto(currentPhotoIndex);
                    }
                }
            }

            // Inicializar con la primera línea
            if (timedLines.length > 0) {
                renderLine(0);
            }

            // Aplica la clase 'active' y la animación Ken Burns INLINE únicamente a la foto
            // indicada. Es clave reiniciar vía reflow (animation:none + offsetHeight) para que
            // el movimiento arranque en el momento de activarse y no se agote antes: si la
            // animación estuviera en CSS estática, todas las fotos la arrancarían al cargar
            // el documento y, al llegar la rotación, ya estarían sin movimiento (imágenes fijas).
            function activatePhoto(idx) {
                for (var _a = 0; _a < slides.length; _a++) {
                    if (_a !== idx) slides[_a].classList.remove('active');
                }
                slides[idx].classList.add('active');
                var mainImg = slides[idx].querySelector('.photo-main');
                if (mainImg) {
                    if (slides.length === 1) {
                        applySinglePhotoKenBurns(mainImg);
                        return;
                    }
                    var csPhoto = getComputedStyle(mainImg);
                    var kbMode = (csPhoto.getPropertyValue('--kb-mode') || '').trim();
                    var kbEasing = (csPhoto.getPropertyValue('--kb-easing') || 'cubic-bezier(0.25, 0.1, 0.25, 1.0)').trim();
                    if (kbMode === 'static') {
                        // Regla 4 / protección imposible: imagen completamente fija
                        mainImg.style.animation = 'none';
                        mainImg.style.webkitAnimation = 'none';
                        return;
                    }
                    // Regla 1: con rostros el solver fija mode=zoom_in (nunca zoom_out).
                    // Sin cajas protegidas se conserva la alternancia estética par/impar.
                    var kbName;
                    if (kbMode === 'zoom_in' || kbMode === 'banner_pulse') {
                        kbName = 'kenBurnsZoomIn';
                    } else {
                        kbName = (idx % 2 === 0) ? 'kenBurnsZoomIn' : 'kenBurnsZoomOut';
                    }
                    var kbDur = (photoDurMs / 1000) + 's';
                    mainImg.style.animation = 'none';
                    mainImg.style.webkitAnimation = 'none';
                    void mainImg.offsetHeight; // forzar reflow para reiniciar la animación
                    mainImg.style.animation = kbName + ' ' + kbDur + ' ' + kbEasing + ' forwards';
                    mainImg.style.webkitAnimation = kbName + ' ' + kbDur + ' ' + kbEasing + ' forwards';
                }
            }

            // FOTO ÚNICA: zoom in hacia el centro de atención → pausa de 2s → zoom out hasta
            // la posición original. Los porcentajes de parada del keyframe kenBurnsSinglePhoto
            // se recalculan según la duración real (photoDurMs) para que la pausa dure SIEMPRE
            // 2000ms y el zoom in/out se repartan el tiempo restante a partes iguales.
            function applySinglePhotoKenBurns(mainImg) {
                // --kb-mode/--kb-scale-end vienen del Safe-Zone Solver (pan_zoom_config).
                // static = imagen fija (baja resolución o protección imposible).
                var csImg = getComputedStyle(mainImg);
                var kbMode = (csImg.getPropertyValue('--kb-mode') || 'zoom_in').trim();
                if (kbMode === 'static') {
                    mainImg.style.animation = 'none';
                    mainImg.style.webkitAnimation = 'none';
                    return;
                }
                var sEnd = parseFloat(csImg.getPropertyValue('--kb-scale-end'));
                if (!sEnd || sEnd <= 1.0) sEnd = 1.18;
                var kbEasing = (csImg.getPropertyValue('--kb-easing') || 'cubic-bezier(0.25, 0.1, 0.25, 1.0)').trim();
                var totalMs = Math.max(photoDurMs, 3000); // piso para no romper con audios cortos
                var pauseMs = 2000;
                var moveMs = (totalMs - pauseMs) / 2;
                if (moveMs < 300) moveMs = 300;
                var pctPause = (pauseMs / totalMs) * 100;
                var pctMove = (100 - pctPause) / 2;
                var st = document.getElementById('kbSingleStyle');
                if (!st) {
                    st = document.createElement('style');
                    st.id = 'kbSingleStyle';
                    document.head.appendChild(st);
                }
                st.textContent = '@-webkit-keyframes kenBurnsSinglePhoto {'
                    + '0%{-webkit-transform:scale(1.0);transform:scale(1.0);}'
                    + pctMove + '%{-webkit-transform:scale(' + sEnd + ');transform:scale(' + sEnd + ');}'
                    + (pctMove + pctPause) + '%{-webkit-transform:scale(' + sEnd + ');transform:scale(' + sEnd + ');}'
                    + '100%{-webkit-transform:scale(1.0);transform:scale(1.0);}'
                    + '}'
                    + '@keyframes kenBurnsSinglePhoto {'
                    + '0%{-webkit-transform:scale(1.0);transform:scale(1.0);}'
                    + pctMove + '%{-webkit-transform:scale(' + sEnd + ');transform:scale(' + sEnd + ');}'
                    + (pctMove + pctPause) + '%{-webkit-transform:scale(' + sEnd + ');transform:scale(' + sEnd + ');}'
                    + '100%{-webkit-transform:scale(1.0);transform:scale(1.0);}'
                    + '}';
                mainImg.style.animation = 'none';
                mainImg.style.webkitAnimation = 'none';
                void mainImg.offsetHeight;
                mainImg.style.animation = 'kenBurnsSinglePhoto ' + (totalMs / 1000) + 's ' + kbEasing + ' forwards';
                mainImg.style.webkitAnimation = 'kenBurnsSinglePhoto ' + (totalMs / 1000) + 's ' + kbEasing + ' forwards';
            }

            // Auto-iniciar rotación de fotos: tick persistente de 100ms que recorre el orden
            // [principal, foto2, foto3, ..., principal]. El timer NO puede ser reiniciado por
            // AUDIO_TIME_UPDATE del padre (~cada 250ms), así que la galería avanza siempre.
            // Al finalizar el último segmento (volver a la principal) el timer se detiene.
            // Con >= 1 se asegura que incluso UNA sola foto tenga animación Ken Burns inline
            // (activatePhoto aplica la dirección según par/impar sin depender de galería).
            if (slides && slides.length >= 1) {
                applyDuration(baseDuration);
                // Activar la primera foto (principal) con su animación Ken Burns ya aplicada
                activatePhoto(0);
            }
            // Solo hay rotación cuando hay más de una foto
            if (slides && slides.length > 1) {
                slideInterval = setInterval(function() {
                    var now = performance.now();
                    if (now - lastPhotoTick >= photoDurMs) {
                        if (nextRotationIndex < rotationOrder.length) {
                            // Activar la siguiente según rotationOrder (aplica active + animación)
                            currentPhotoIndex = rotationOrder[nextRotationIndex];
                            activatePhoto(currentPhotoIndex);
                            nextRotationIndex++;
                            lastPhotoTick = now;
                        } else {
                            // Orden completado: detener el timer. La última foto activa será la
                            // imagen principal (rotationOrder[rotationOrder.length-1] === 0).
                            clearInterval(slideInterval);
                        }
                    }
                }, 100);
            }

            // CLEANUP: Cuando el iframe se desmonta o cambia la página, limpiar timers
            // para evitar que sigan corriendo en segundo plano y mezclando fotos.
            function destroySlide() {
                if (slideInterval) { clearInterval(slideInterval); slideInterval = null; }
                if (singlePhotoTimer) { clearTimeout(singlePhotoTimer); singlePhotoTimer = null; }
                document.removeEventListener('visibilitychange', onVisibilityChange);
                window.removeEventListener('pagehide', destroySlide);
                window.removeEventListener('beforeunload', destroySlide);
            }
            function onVisibilityChange() {
                if (document.hidden) destroySlide();
            }
            document.addEventListener('visibilitychange', onVisibilityChange);
            window.addEventListener('pagehide', destroySlide);
            window.addEventListener('beforeunload', destroySlide);

            // Sincronización centralizada: solo escucha eventos del reproductor padre (VideoSection)
            // El audio se reproduce en el elemento <audio> centralizado de VideoSection.tsx;
            // este iframe NO genera su propio <audio> para evitar doble reproducción/eco.
            window.addEventListener('message', function(e) {
                if (!e.data) return;
                if (e.data.type === 'START_NEWS_PLAYBACK') {
                    playbackStarted = true;
                }
                if ((e.data.type === 'SET_AUDIO_DURATION' || e.data.action === 'SET_AUDIO_DURATION') && e.data.duration) {
                    applyDuration(e.data.duration);
                }
                if (e.data.type === 'AUDIO_TIME_UPDATE') {
                    hasParentUpdates = true;
                    if (e.data.duration && isFinite(e.data.duration) && e.data.duration > 0) {
                        applyDuration(e.data.duration);
                    }
                    var cur = (typeof e.data.currentTime === 'number') ? e.data.currentTime : 0;
                    updateSubtitles(cur, activeDuration);
                }
            });

            // Reloj autónomo de respaldo (solo activa si no hay actualizaciones del padre)
            function autonomousLoop(now) {
                if (playbackStarted && !hasParentUpdates) {
                    var elapsed = (now - startTime) / 1000;
                    updateSubtitles(elapsed % (activeDuration + 0.1), activeDuration);
                }
                requestAnimationFrame(autonomousLoop);
            }
            requestAnimationFrame(autonomousLoop);
        })();
    </script>
</body>
</html>"""

        if HAS_JINJA2:
            template = jinja2.Template(template_str)
            return template.render(
                title=title,
                text=text,
                audio_url=audio_url or "",
                images=images or [],
                audio_duration=audio_duration,
                photo_duration=photo_duration,
                visuals=visuals,
                timed_lines=timed_lines
            )
        else:
            first_img = images[0] if images else {"url": "/default-og-image.png", "focal_x": 50, "focal_y": 45}
            img_url = first_img.get("url", first_img) if isinstance(first_img, dict) else first_img
            fx = first_img.get("focal_x", 50) if isinstance(first_img, dict) else 50
            fy = first_img.get("focal_y", 45) if isinstance(first_img, dict) else 45
            dur_str = str(round(audio_duration, 1) if audio_duration else 36)
            photo_dur_str = str(round(photo_duration, 1) if photo_duration else 15)
            html = template_str.replace("{{ title }}", title).replace("{{ text }}", text).replace("{{ audio_url }}", audio_url or "")
            html = html.replace("{{ (audio_duration | round(1)) if audio_duration else 36 }}", dur_str)
            html = html.replace("{{ (photo_duration | round(1)) if photo_duration else 15 }}", photo_dur_str)
            html = html.replace("{{ img.url if img.url is defined else img }}", img_url).replace("{{ img.focal_x if img.focal_x is defined else 50 }}", str(fx)).replace("{{ img.focal_y if img.focal_y is defined else 45 }}", str(fy))
            html = html.replace("{{ visuals.kicker }}", visuals.get("kicker", "SALADILLO VIVO"))
            html = html.replace("{{ timed_lines | tojson }}", json.dumps(timed_lines))
            return html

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
                              visuals: Optional[Dict] = None) -> Optional[str]:
        """
        Procesa el ciclo completo para un artículo:
        1. Verificación o generación de audio rioplatense (si falta audio_url)
        2. Optimización y análisis visual de imágenes (Ken Burns + IA focal point)
        3. Renderizado del template HTML con voz y diseño TV-Grade (subtitulado en una sola línea, karaoke broadcast)
        4. Generación de nombre único de archivo
        5. Subida al bucket 'slides' de Supabase Storage
        6. Retorna la URL pública del slide
        """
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
                audio_bytes, audio_ok = self.synthesize_audio_with_qa(text, article_id)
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

            images = self.process_images_for_slide(article_id, image_urls or [], audio_duration=audio_duration)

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
