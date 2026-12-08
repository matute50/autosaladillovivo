# -*- coding: utf-8 -*-
"""
agents/audio_generator_agent.py — Agente de Generación y Optimización de Audio
==============================================================================
Paso 4 del ciclo: Transforma el texto periodístico enriquecido en un archivo de audio MP3
narrado con locución natural, lo optimiza y normaliza sonoramente (LUFS/dBFS),
y lo aloja en el bucket público 'audios' de Supabase Storage.

Características:
- Locución en Español con acento rioplatense auténtico (Gemini TTS + reescritura fonética SOUL.md).
- Normalización automática de volumen con Pydub y AudioSegment.
- Compresión a MP3 128 kbps optimizada para streaming web y móvil.
- Subida directa al bucket 'audios' en Supabase Storage con headers públicos.
- Fallback tolerante a fallos: Si falla la optimización o el TTS, preserva la integridad del pipeline.
"""

import os
import sys
import io
import re
import time
import random
import itertools
import hashlib
import logging
import asyncio
import base64
import wave
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, List, Union

try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False

try:
    from gtts import gTTS
    HAS_GTTS = True
except ImportError:
    HAS_GTTS = False

try:
    from pydub import AudioSegment
    HAS_PYDUB = True
except ImportError:
    HAS_PYDUB = False

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

try:
    from google import genai
    from google.genai import types
    HAS_GEMINI_TTS = True
except ImportError:
    HAS_GEMINI_TTS = False

from .storage_agent import StorageAgent, load_env_credentials
from .ai_rewriter_agent import load_env_variables
from .constants import INSTITUTIONAL_CLOSING_PHRASES
from utils.gemini_tts_rotator import (
    gemini_rotator,
    GEMINI_VOICE,
    GEMINI_TTS_MODEL_DEFAULT,
    is_wav_payload,
)
from utils.ssml_builder import build_ssml, build_gemini_prompt, build_gemini_parts, apply_rioplatense_phonetics, STYLE_TAG
from constants.voice_directing import ROLES, ROLE_CONDUCTOR, ROLE_COCONDUCTOR, STYLE_BOLETIN
try:
    from utils.tts_phonetic_adapter import adapt_text_for_tts
except ImportError:
    def adapt_text_for_tts(text: str, final_pause: bool = True) -> str:
        return text

logger = logging.getLogger("AudioGeneratorAgent")
logger.setLevel(logging.INFO)


# Frases institucionales de cierre elegidas al azar (reimportadas de constants para compatibilidad)
from .constants import INSTITUTIONAL_CLOSING_PHRASES  # noqa: F401

# Tag de estilo para Gemini TTS — se reusa el STYLE_TAG canónico de ssml_builder
# para garantizar coherencia total con SOUL.md (incluye mild s-aspiration).
GEMINI_TTS_STYLE_TAG = STYLE_TAG

def build_ssml(text: str) -> str:
    """Construye el prompt completo para Gemini TTS con tag de estilo y reescritura fonética.
    Delegado en utils.ssml_builder.build_gemini_prompt: Gemini 3.8 no interpreta SSML."""
    return build_gemini_prompt(text)


class AudioGeneratorAgent:
    """
    Agente de generación y publicación de audios para noticias de Saladillo Vivo.
    """
    def __init__(self, supabase_url: Optional[str] = None, supabase_key: Optional[str] = None, storage_path: str = "data/audios", voice: str = "Aoede"):
        self.env = load_env_variables() if 'load_env_variables' in globals() else {}
        env_url, env_key = load_env_credentials()
        self.supabase_url = (supabase_url or env_url).rstrip('/')
        self.supabase_key = supabase_key or env_key
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.bucket_name = "audios"
        self.voice = voice  # Gemini TTS voice: Aoede, Charon, Fenrir, Kore, Puck, etc.
        self.tts_api_key = self.env.get('TTS_API_KEY') or self.env.get('ELEVENLABS_API_KEY')
        self.tts_voice_id = self.env.get('TTS_VOICE_ID')
        self.tts_api_url = self.env.get('TTS_API_URL', 'https://api.elevenlabs.io/v1/text-to-speech')

        # Motor oficial: Gemini TTS (modelo de GEMINI_TTS_MODEL_DEFAULT / env GEMINI_TTS_MODEL)
        # Respaldo secundario: ciclo alternado de voces Edge TTS ante caídas de red
        self._voice_cycle = itertools.cycle(["es-AR-TomasNeural", "es-AR-ElenaNeural"])

        # Resolver API key de Gemini
        self.gemini_api_key = (
            self.env.get('GEMINI_API_KEY') or
            self.env.get('GOOGLE_API_KEY') or
            os.environ.get('GEMINI_API_KEY') or
            os.environ.get('GOOGLE_API_KEY')
        )

        # Config Rime TTS — voces argentinas Coda (prioridad 2 del pipeline)
        self.rime_api_key = (
            self.env.get('RIME_API_KEY') or
            os.environ.get('RIME_API_KEY', '').strip()
        )
        self.rime_default_voice = self.env.get('RIME_VOICE') or 'cielo'
        self.rime_model_id = self.env.get('RIME_MODEL_ID') or 'coda'
        # Ciclo round-robin de las 3 voces argentinas de Coda: cielo / abril / solsticio
        self._rime_voice_cycle = itertools.cycle(['cielo', 'abril', 'solsticio'])

        self._ensure_storage_bucket()

    def _get_storage_headers(self, content_type: str = "audio/mpeg") -> Dict[str, str]:
        return {
            'Authorization': f'Bearer {self.supabase_key}',
            'apikey': self.supabase_key,
            'Content-Type': content_type,
            'x-upsert': 'true'
        }

    def _ensure_storage_bucket(self):
        """Verifica que el bucket 'audios' exista en Supabase Storage y sea público."""
        if not HAS_REQUESTS or not self.supabase_key:
            return

        try:
            url = f"{self.supabase_url}/storage/v1/bucket/{self.bucket_name}"
            headers = self._get_storage_headers("application/json")
            res = requests.get(url, headers=headers, timeout=10)
            if res.status_code == 404:
                # Crear bucket público si no existe
                create_url = f"{self.supabase_url}/storage/v1/bucket"
                payload = {
                    'id': self.bucket_name,
                    'name': self.bucket_name,
                    'public': True,
                    'file_size_limit': 52428800,
                    'allowed_mime_types': ['audio/mpeg', 'audio/mp3']
                }
                requests.post(create_url, headers=headers, json=payload, timeout=15)
        except Exception as e:
            logger.warning(f"No se pudo verificar el bucket '{self.bucket_name}': {e}")

    def clean_text_for_speech(self, text: str) -> str:
        """Limpia el texto removiendo etiquetas HTML, URLs y símbolos que degradan la síntesis."""
        if not text:
            return ""
        # Remover HTML tags
        clean = re.sub(r'<[^>]+>', ' ', text)
        # Remover URLs
        clean = re.sub(r'http\S+', '', clean)
        # Normalizar espacios y saltos de línea
        clean = re.sub(r'[\r\n]+', '. ', clean)
        clean = re.sub(r'\s+', ' ', clean)
        # Remover caracteres no legibles (permitir acentos y ñ)
        clean = re.sub(r'[^\w\s\.,;:¡!¿?\-\'"áéíóúÁÉÍÓÚñÑ]', '', clean)
        # Aplicar Glosario Fonético de Audio (data/glossary.json)
        try:
            from utils.glossary_manager import apply_audio_glossary
            clean = apply_audio_glossary(clean)
        except Exception:
            pass
        # Validación editorial: repeticiones consecutivas, placeholders y espaciado.
        # Se acepta el texto corregido con warnings; nunca se bloquea la síntesis.
        try:
            from utils.text_qa import check_locution_text
            clean, qa_warnings = check_locution_text(clean)
            if qa_warnings:
                logger.warning(f"QA texto radial article_id={text!r}[:40]: {qa_warnings}")
        except Exception:
            pass
        return clean.strip()

    def next_voice(self) -> str:
        """Devuelve la siguiente voz alternada (Tomas/Elena) para la locución."""
        return next(self._voice_cycle)

    def get_random_closing_phrase(self, article_id: Union[int, str] = None) -> str:
        """Selecciona la frase de cierre institucional para la noticia.

        Si se pasa article_id, la selección es DETERMINÍSTICA (semilla basada en el id),
        de modo que AudioGeneratorAgent y SlideGeneratorAgent elijan SIEMPRE la misma
        frase para el mismo artículo y el subtitulado coincida con el audio.
        """
        if article_id is not None:
            rng = random.Random(f"saladillo-{article_id}")
            return rng.choice(INSTITUTIONAL_CLOSING_PHRASES)
        return random.choice(INSTITUTIONAL_CLOSING_PHRASES)

    def generate_audio_filename(self, article_id: Union[int, str], title: str) -> str:
        """Genera un nombre de archivo único y predecible para el audio.

        Incluye timestamp con segundos para forzar cache-busting en Supabase/CDN
        (un filename distinto por generación evita que se sirva el audio viejo).
        """
        clean_title = re.sub(r'[^\w\-]', '_', title)[:40].strip('_')
        hash_input = f"{article_id}_{clean_title}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        file_hash = hashlib.md5(hash_input.encode('utf-8')).hexdigest()[:8]
        return f"article_{article_id}_{file_hash}.mp3"

    def text_to_speech_gemini(self, text: str) -> Optional[bytes]:
        """Genera audio con Gemini TTS aplicando reescritura fonética rioplatense (SOUL.md)."""
        if not HAS_GEMINI_TTS:
            logger.warning("Gemini TTS no disponible: falta google-genai")
            return None

        if not self.gemini_api_key:
            logger.warning("Gemini TTS: GEMINI_API_KEY / GOOGLE_API_KEY no configurada")
            return None

        try:
            client = genai.Client(api_key=self.gemini_api_key)
            prompt = build_ssml(text)

            logger.info(f"Gemini TTS: generando audio con voz '{self.voice}' (reescritura fonética aplicada)")

            response = client.models.generate_content(
                model=GEMINI_TTS_MODEL_DEFAULT,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice)
                        )
                    )
                )
            )

            # Extraer audio PCM (puede venir base64 o binario crudo)
            for part in response.candidates[0].content.parts:
                if part.inline_data and part.inline_data.data:
                    raw = part.inline_data.data
                    # Detectar si es base64 (solo caracteres ASCII válidos) o PCM crudo
                    if isinstance(raw, str):
                        pcm_b64 = raw
                    elif isinstance(raw, bytes):
                        # Intentar decodificar como base64; si falla, es PCM crudo
                        try:
                            pcm_b64 = raw.decode('ascii')
                            # Validar que sea base64 real
                            import base64
                            base64.b64decode(pcm_b64, validate=True)
                            # Es base64 válido
                        except Exception:
                            # No es base64: puede ser WAV con header (3.8) o PCM crudo (2.5)
                            if is_wav_payload(raw):
                                logger.info("Gemini TTS: recibido WAV con header, passthrough...")
                                wav_bytes = raw
                            else:
                                logger.info("Gemini TTS: recibido PCM crudo directo, envolviendo...")
                                wav_bytes = self._pcm_to_wav(raw, sample_rate=24000)
                            mp3_bytes = self._wav_to_mp3(wav_bytes)
                            logger.info(f"Gemini TTS: audio generado exitosamente ({len(mp3_bytes)} bytes MP3)")
                            return mp3_bytes
                    else:
                        logger.error(f"Gemini TTS: tipo de datos inesperado: {type(raw)}")
                        continue

                    # Fix padding si es necesario
                    missing_padding = len(pcm_b64) % 4
                    if missing_padding:
                        pcm_b64 += '=' * (4 - missing_padding)
                    pcm_bytes = base64.b64decode(pcm_b64)

                    # WAV con header (3.8) pasa intacto; PCM crudo (2.5) se envuelve a 24kHz
                    if is_wav_payload(pcm_bytes):
                        wav_bytes = pcm_bytes
                    else:
                        wav_bytes = self._pcm_to_wav(pcm_bytes, sample_rate=24000)
                    mp3_bytes = self._wav_to_mp3(wav_bytes)

                    logger.info(f"Gemini TTS: audio generado exitosamente ({len(mp3_bytes)} bytes MP3)")
                    return mp3_bytes

            logger.error("Gemini TTS: no se recibió datos de audio en la respuesta")
            return None

        except Exception as e:
            logger.error(f"Gemini TTS error: {e}")
            return None

    def _pcm_to_wav(self, pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, sample_width: int = 2) -> bytes:
        """Envuelve PCM crudo en contenedor WAV."""
        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, 'wb') as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sample_width)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        wav_buffer.seek(0)
        return wav_buffer.read()

    def _wav_to_mp3(self, wav_bytes: bytes, bitrate: str = "128k") -> bytes:
        """Convierte WAV a MP3 usando ffmpeg."""
        try:
            import subprocess
            proc = subprocess.run(
                ['ffmpeg', '-y', '-i', 'pipe:0', '-c:a', 'libmp3lame', '-b:a', bitrate, '-f', 'mp3', 'pipe:1'],
                input=wav_bytes,
                capture_output=True,
                timeout=30
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout
            else:
                logger.warning(f"ffmpeg falló: {proc.stderr.decode()[:200]}")
                return wav_bytes  # fallback a WAV si ffmpeg falla
        except Exception as e:
            logger.warning(f"ffmpeg no disponible o error: {e}")
            return wav_bytes

    def _rime_next_voice(self) -> str:
        """Rotación round-robin de voces argentinas Coda."""
        return next(self._rime_voice_cycle)

    def text_to_speech_rime(self, text: str, voice: Optional[str] = None) -> Optional[bytes]:
        """
        TTS vía Rime Coda REST API — RESPALDO 1/3 del pipeline.
        Usa voces argentinas específicas (cielo / abril / solsticio).
        Retorna MP3 bytes o None en caso de fallo.
        Guard contra identificadores de Edge: si se recibe un id tipo es-AR-TomasNeural,
        lo reemplaza por el siguiente de su ciclo para evitar HTTP 400 "Invalid speaker".
        """
        if not self.rime_api_key or not HAS_REQUESTS:
            logger.warning("⚠️ RIME_API_KEY no configurada; omitiendo Rime TTS")
            return None

        rime_voice = voice or self.rime_default_voice
        if rime_voice and "Neural" in rime_voice:
            logger.warning(f"⚠️ Voz de Edge detectada ('{rime_voice}') para Rime Coda → eligiendo del ciclo")
            rime_voice = self._rime_next_voice()

        payload = {
            "text": text,
            "speaker": rime_voice,
            "modelId": self.rime_model_id,
            "lang": "es"
        }
        headers = {
            "Authorization": f"Bearer {self.rime_api_key}",
            "Accept": "audio/wav",
            "Content-Type": "application/json"
        }

        try:
            resp = requests.post(
                "https://coda.api.rime.ai/",
                headers=headers,
                json=payload,
                timeout=60
            )
            if resp.status_code == 200 and len(resp.content) > 1000:
                # Coda retorna WAV → convertir a MP3 para consistencia con el pipeline
                mp3_bytes = self._wav_to_mp3(resp.content, bitrate="128k")
                logger.info(
                    f"✅ Rime Coda TTS: {len(mp3_bytes)} bytes | VOZ: {rime_voice} | modelo: {self.rime_model_id}"
                )
                return mp3_bytes
            else:
                logger.warning(
                    f"⚠️ Rime TTS falló ({resp.status_code}): {resp.text[:200]}"
                )
                return None
        except Exception as e:
            logger.warning(f"⚠️ Rime TTS excepción: {type(e).__name__}: {e}")
            return None

    def text_to_speech(self, text: str, language: str = 'es', institutional_tone: bool = False, voice: Optional[str] = None,
                       prefer_engine: Optional[str] = None, narration_parts: Optional[list] = None,
                       tono: Optional[str] = None) -> Optional[bytes]:
        """
        Convierte texto a audio con máxima fidelidad rioplatense.
        Orden de motores (política de Saladillo Vivo, sin excepción):
        1. gemini-3.8-flash-tts (multi-key rotativo, SOUL.md) — MOTOR PRINCIPAL.
           Siempre se intenta primero; ningún respaldo se elige sin agotarlo de verdad.
        2. Rime Coda TTS (voces argentinas reales: cielo / abril / solsticio) — RESPALDO 1.
        3. Edge TTS (voces neurales argentinas) — RESPALDO 2.
        4. Google TTS (gTTS) con tld='com.ar' — RESPALDO 3.

        prefer_engine: si se pasa ('gemini'|'rime'|'edge'|'gtts'), ese motor se intenta
        PRIMERO. Se usa para que la frase institucional de cierre suene con la MISMA
        voz/motor que el cuerpo de la noticia cuando hay que sintetizarlos por separado.
        """
        # ─── 1° MOTOR: Gemini 3.8 Flash TTS (rotador multi-key REST) + SOUL.md ───
        # Pedido del usuario: gemini-3.8-flash-tts es la primera opción SIEMPRE. El gate
        # de calidad repara la carga útil (utils/tts_normalizer.repair_parts) en vez de
        # rechazarla, así un problema de formato nunca manda el audio a Edge TTS.
        if prefer_engine in (None, 'gemini'):
            try:
                # wiring multipart por tramo: el redactor ya particionó y asignó
                # actitud/ritmo por tramo (narracion_parts) → un solo request con
                # el MISMO voice_id y la entonación de cada tramo preservada.
                # Si el multipart falla se cae al MONO de Gemini, nunca directo a Rime.
                wire_parts = build_gemini_parts(narration_parts) if narration_parts else []
                if wire_parts:
                    try:
                        audio_bytes = gemini_rotator.synthesize_parts(wire_parts, tono=tono)
                        if audio_bytes and len(audio_bytes) > 1000:
                            self._last_engine = 'gemini'
                            logger.info(f"✅ Gemini TTS MULTIPARTE [{GEMINI_TTS_MODEL_DEFAULT}] {len(wire_parts)} tramos: {len(audio_bytes)} bytes | VOZ: {GEMINI_VOICE} | SOUL.md aplicado")
                            return audio_bytes
                        logger.warning(f"⚠️ Gemini TTS MULTIPARTE sin audio → reintento mono [{GEMINI_TTS_MODEL_DEFAULT}]")
                    except Exception as e:
                        logger.warning(f"⚠️ Gemini TTS MULTIPARTE falló ({type(e).__name__}: {e}) → reintento mono [{GEMINI_TTS_MODEL_DEFAULT}]")
                prompt = build_ssml(text)
                audio_bytes = gemini_rotator.synthesize(prompt, style=STYLE_BOLETIN)
                if audio_bytes and len(audio_bytes) > 1000:
                    self._last_engine = 'gemini'
                    logger.info(f"✅ Gemini TTS [MOTOR PRINCIPAL {GEMINI_TTS_MODEL_DEFAULT}]: {len(audio_bytes)} bytes | VOZ: {GEMINI_VOICE} | SOUL.md aplicado")
                    return audio_bytes
                logger.warning(f"⚠️ Gemini TTS [{GEMINI_TTS_MODEL_DEFAULT}] sin audio (API/cuota/gate enforce) → respaldo 1/3: Rime Coda")
            except Exception as e:
                logger.warning(f"⚠️ Gemini TTS falló ({type(e).__name__}: {e}) → respaldo 1/3: Rime Coda")

        # ─── RESPALDO 1/3: Rime Coda TTS (voces argentinas, $50/mes free tier) ───
        if prefer_engine in (None, 'rime', 'gemini'):
            # OJO: Rime Coda solo entiende sus propios speakers (cielo/abril/solsticio).
            # La voz editorial de Edge (es-AR-TomasNeural) NO es un speaker de Rime y
            # provocaba HTTP 400 "Invalid speaker" → siempre se deja elegir a Rime.
            rime_bytes = self.text_to_speech_rime(text)
            if rime_bytes and len(rime_bytes) > 1000:
                self._last_engine = 'rime'
                return rime_bytes
            if rime_bytes is not None:
                logger.warning("⚠️ Rime Coda TTS generó audio muy pequeño, intentando fallback Edge TTS...")

        # ─── RESPALDO 2/3: Edge TTS (Azure neural, voces AR alternadas) ───
        if HAS_EDGE_TTS:
            try:
                tts_voice = voice or self.next_voice()
                async def _synthesize():
                    # Parámetros de máxima expresividad soportados por el motor:
                    # rate: tempo de noticiero ágil; pitch: realce tonal (+2Hz).
                    rate_param = "-4%" if institutional_tone else "+0%"
                    comm = edge_tts.Communicate(text, tts_voice, rate=rate_param, volume="+0%", pitch="+2Hz")
                    audio_data = bytearray()
                    async for chunk in comm.stream():
                        if chunk.get("type") == "audio":
                            audio_data.extend(chunk["data"])
                    return bytes(audio_data)

                try:
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                            audio_bytes = executor.submit(asyncio.run, _synthesize()).result(timeout=60)
                    else:
                        audio_bytes = loop.run_until_complete(_synthesize())
                except RuntimeError:
                    audio_bytes = asyncio.run(_synthesize())

                if audio_bytes and len(audio_bytes) > 1000:
                    self._last_engine = 'edge'
                    logger.info(f"✅ Edge TTS [RESPALDO 2/3]: {len(audio_bytes)} bytes | VOZ: {tts_voice}")
                    return audio_bytes
                logger.warning("⚠️ Edge TTS [respaldo 2/3] generó audio muy pequeño → respaldo 3/3: gTTS")
            except Exception as e:
                logger.warning(f"⚠️ Edge TTS [respaldo 2/3] falló ({type(e).__name__}: {e}) → respaldo 3/3: gTTS")

        # ─── RESPALDO 3/3: Google TTS (gTTS) con tld='com.ar' ───
        if HAS_GTTS:
            for tld_option in ['com.ar', 'com']:
                try:
                    tts = gTTS(text=text, lang='es', tld=tld_option, slow=False)
                    fp = io.BytesIO()
                    tts.write_to_fp(fp)
                    fp.seek(0)
                    data = fp.getvalue()
                    if len(data) > 1000:
                        self._last_engine = 'gtts'
                        logger.info(f"Audio sintetizado con éxito con Google TTS (gTTS tld={tld_option} - Argentina)")
                        return data
                except Exception as e:
                    logger.warning(f"Intento Google TTS (tld={tld_option}) falló, probando alternativa: {e}")

        # 5. API Externa personalizada (si está configurada en .env)
        if self.tts_api_key and self.tts_voice_id and HAS_REQUESTS:
            try:
                headers = {
                    "xi-api-key": self.tts_api_key,
                    "Content-Type": "application/json"
                }
                url = f"{self.tts_api_url}/{self.tts_voice_id}"
                data = {
                    "text": text,
                    "model_id": "eleven_multilingual_v2",
                    "voice_settings": {
                        "stability": 0.5,
                        "similarity_boost": 0.75
                    }
                }
                resp = requests.post(url, headers=headers, json=data, timeout=30)
                if resp.status_code == 200 and len(resp.content) > 1000:
                    logger.info("Audio sintetizado con éxito con API Externa TTS")
                    return resp.content
            except Exception as e:
                logger.warning(f"Error en API Externa TTS: {e}")

        logger.error("No hay motor TTS disponible para síntesis.")
        return None

    def optimize_audio(self, audio_bytes: bytes) -> bytes:
        """Normaliza volumen, equilibra dBFS y exporta a MP3 128 kbps usando Pydub/FFmpeg."""
        if not HAS_PYDUB:
            return audio_bytes

        try:
            buf_in = io.BytesIO(audio_bytes)
            audio = AudioSegment.from_file(buf_in, format="mp3")

            # Normalizar sonoridad
            normalized = audio.normalize()

            # Filtro pasa-bajos suave para eliminar siseos si el audio supera 30 segundos
            if len(normalized) > 30000:
                try:
                    final_audio = normalized.low_pass_filter(3500)
                except Exception:
                    final_audio = normalized
            else:
                final_audio = normalized

            # Exportar a MP3 128 kbps
            buf_out = io.BytesIO()
            final_audio.export(buf_out, format="mp3", bitrate="128k")
            buf_out.seek(0)
            return buf_out.getvalue()

        except Exception as e:
            logger.warning(f"Error optimizando audio con Pydub: {e}")
            return audio_bytes

    def upload_audio(self, article_id: Union[int, str], audio_bytes: bytes, title: str) -> Optional[str]:
        """Sube el audio MP3 al bucket 'audios' de Supabase Storage y retorna la URL pública."""
        if not HAS_REQUESTS or not self.supabase_key or not audio_bytes:
            return None

        filename = self.generate_audio_filename(article_id, title)
        url = f"{self.supabase_url}/storage/v1/object/{self.bucket_name}/{filename}"
        headers = self._get_storage_headers("audio/mpeg")

        try:
            resp = requests.post(url, headers=headers, data=audio_bytes, timeout=30)
            if resp.status_code in (200, 201):
                public_url = f"{self.supabase_url}/storage/v1/object/public/{self.bucket_name}/{filename}"
                logger.info(f"Audio subido a Supabase Storage: {public_url}")
                return public_url
            else:
                logger.error(f"Error subiendo audio a Supabase: HTTP {resp.status_code} - {resp.text[:200]}")
        except Exception as e:
            logger.error(f"Excepción subiendo audio: {e}")
        return None

    def _bytes_to_segment(self, audio_bytes: bytes):
        """Decodifica bytes de audio (mp3/wav) a AudioSegment, o None."""
        for fmt in ("mp3", "wav"):
            try:
                return AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)
            except Exception:
                continue
        return None

    def _ffmpeg_concat_with_pause(self, body_bytes: bytes, closing_bytes: bytes, pause_ms: int = 1000) -> Optional[bytes]:
        """Concatena cuerpo + silencio exacto + promo usando ffmpeg (independiente de pydub/audioop).

        ffmpeg funciona en Python 3.14 (donde 'audioop' fue removido y pydub se rompe),
        por lo que este es el método MÁS fiable del pipeline para armar el MP3 final.
        """
        import subprocess
        import tempfile
        from pathlib import Path

        if not body_bytes or not closing_bytes:
            return None

        ffmpeg = 'ffmpeg'
        if not self._ffmpeg_exists(ffmpeg):
            return None

        tmpdir = None
        try:
            tmpdir = tempfile.mkdtemp(prefix="sv_audio_")
            body_path = os.path.join(tmpdir, "body.mp3")
            promo_path = os.path.join(tmpdir, "promo.mp3")
            out_path = os.path.join(tmpdir, "joined.mp3")
            with open(body_path, "wb") as f:
                f.write(body_bytes)
            with open(promo_path, "wb") as f:
                f.write(closing_bytes)

            pause_sec = pause_ms / 1000.0
            # body + pause(silencio) + promo, concatenados con exactamente pause_ms de silencio.
            cmd = [
                ffmpeg, '-y',
                '-i', body_path,
                '-i', promo_path,
                '-filter_complex',
                f"[1:a]adelay={pause_ms}|{pause_ms}[promo_delayed];[0:a][promo_delayed]concat=n=2:v=0:a=1[out]",
                '-map', '[out]',
                '-c:a', 'libmp3lame', '-b:a', '128k',
                out_path
            ]
            # Nota: usamos adelay sobre la promo (empieza a sonar tras la pausa).
            # El cuerpo ocupa los primeros pause_ms silenciosos si es más corto que la pausa,
            # pero en la práctica el cuerpo dura mucho más que 1s, así que no se solapan.
            proc = subprocess.run(cmd, capture_output=True, timeout=60)
            if proc.returncode != 0 or not os.path.exists(out_path):
                logger.warning(f"ffmpeg concat falló: {proc.stderr.decode()[:300]}")
                return None
            with open(out_path, "rb") as f:
                data = f.read()
            if len(data) > 1000:
                logger.info(
                    f"  [AudioGeneratorAgent] ffmpeg concat OK: cuerpo + {pause_ms}ms silencio + promo "
                    f"({len(data)} bytes)"
                )
                return data
            return None
        except Exception as e:
            logger.warning(f"ffmpeg concat excepción: {e}")
            return None
        finally:
            if tmpdir:
                try:
                    import shutil
                    shutil.rmtree(tmpdir, ignore_errors=True)
                except Exception:
                    pass

    @staticmethod
    def _ffmpeg_exists(ffmpeg: str = 'ffmpeg') -> bool:
        """Verifica si ffmpeg está disponible en el sistema."""
        import shutil
        if shutil.which(ffmpeg):
            return True
        for alt in ('/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg',
                    '/usr/bin/ffmpeg'):
            if os.path.exists(alt):
                return True
        return False

    def _ffprobe_duration(self, audio_bytes: bytes) -> Optional[float]:
        """Mide la duración real de un audio (en segundos) usando ffprobe (sin pydub)."""
        import subprocess
        import tempfile
        import shutil

        if not audio_bytes:
            return None
        ffprobe = shutil.which('ffprobe')
        if not ffprobe:
            for alt in ('/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffprobe',
                        '/usr/bin/ffprobe'):
                if os.path.exists(alt):
                    ffprobe = alt
                    break
        if not ffprobe:
            return None

        tmpdir = None
        try:
            tmpdir = tempfile.mkdtemp(prefix="sv_audur_")
            p = os.path.join(tmpdir, "a.mp3")
            with open(p, "wb") as f:
                f.write(audio_bytes)
            proc = subprocess.run(
                [ffprobe, '-v', 'error', '-show_entries', 'format=duration',
                 '-of', 'default=noprint_wrappers=1:nokey=1', p],
                capture_output=True, timeout=30
            )
            if proc.returncode == 0:
                return float(proc.stdout.decode().strip())
            return None
        except Exception:
            return None
        finally:
            if tmpdir:
                try:
                    import shutil as _sh
                    _sh.rmtree(tmpdir, ignore_errors=True)
                except Exception:
                    pass

    @staticmethod
    def _leading_silence_ms(seg) -> int:
        from pydub.silence import detect_leading_silence
        return detect_leading_silence(seg, silence_threshold=seg.dBFS - 16, chunk_size=10)

    @staticmethod
    def _trailing_silence_ms(seg) -> int:
        from pydub.silence import detect_leading_silence
        rev = seg.reverse()
        return detect_leading_silence(rev, silence_threshold=seg.dBFS - 16, chunk_size=10)

    def _find_seam_silence(self, seg):
        """
        Ubica el silencio que separa la noticia de la promo dentro de una síntesis CONTINUA.
        La promo institucional se ubica estrictamente al final y dura entre 1.3s y 5.0s.
        Para proteger la integridad del cuerpo de la noticia y evitar que se corte antes
        de tiempo, selecciona el ÚLTIMO silencio previo al tramo final de la promo.
        Devuelve (gap_start_ms, gap_end_ms) o None si no es fiable.
        """
        from pydub.silence import detect_nonsilent
        total = len(seg)
        try:
            blocks = detect_nonsilent(seg, min_silence_len=120,
                                      silence_thresh=seg.dBFS - 16, seek_step=10)
        except Exception:
            return None
        if len(blocks) < 2:
            return None

        # La promo institucional dura típicamente entre 1.3s y 5.0s
        prev_end = blocks[0][1]
        gaps = []
        for (a, b) in blocks[1:]:
            gap_start, gap_end = prev_end, a
            gap = gap_end - gap_start
            promo_len = total - gap_end
            if 1300 <= promo_len <= 5000 and gap >= 120:
                gaps.append((gap_start, gap_end, gap, promo_len))
            prev_end = b

        if not gaps:
            return None

        # Tomamos el último gap (el más cercano al final), asegurando que todo el cuerpo
        # anterior quede completo e intacto.
        last_gap = gaps[-1]
        return (last_gap[0], last_gap[1])

    def _splice_exact_pause(self, combined_bytes: bytes, pause_ms: int = 1000) -> Optional[bytes]:
        """
        Recorta la promo de una sintesis continua y reinserta un silencio EXACTO
        (pause_ms) entre el final de la noticia y el comienzo de la frase.
        Devuelve mp3 bytes o None si no puede localizar el empalme.
        """
        if not HAS_PYDUB:
            return None
        try:
            seg = self._bytes_to_segment(combined_bytes)
            if seg is None:
                return None
            seam = self._find_seam_silence(seg)
            if seam is None:
                logger.warning("  [AudioGeneratorAgent] No localice el empalme noticia/promo; descarto el splice continuo.")
                return None
            g_start, g_end = seam
            news = seg[:g_start]
            promo = seg[g_end:]
            # quitar silencios sobrantes a cada lado para que la pausa sea exactamente pause_ms
            lead = self._leading_silence_ms(promo)
            if lead > 0:
                promo = promo[lead:]
            trail = self._trailing_silence_ms(news)
            if trail > 0:
                news = news[:len(news) - trail]
            joined = news + AudioSegment.silent(duration=pause_ms, frame_rate=seg.frame_rate) + promo
            buf = io.BytesIO()
            joined.export(buf, format="mp3")
            buf.seek(0)
            logger.info(
                f"  [AudioGeneratorAgent] Splice OK: noticia {len(news)}ms + pausa exacta {pause_ms}ms + promo {len(promo)}ms"
            )
            return buf.read()
        except Exception as e:
            logger.warning(f"  [AudioGeneratorAgent] Splice de pausa exacta fallo: {e}")
            return None

    def _join_with_pause(self, body_bytes: bytes, closing_bytes: bytes, pause_ms: int = 1000) -> Optional[bytes]:
        """Une dos audios separados con un silencio exacto.

        Prioriza ffmpeg (funciona en Python 3.14 sin pydub/audioop).
        Si no hay ffmpeg, cae a pydub.
        """
        # Método principal: ffmpeg (robusto en py3.14)
        ffmpeg_result = self._ffmpeg_concat_with_pause(body_bytes, closing_bytes, pause_ms)
        if ffmpeg_result:
            return ffmpeg_result

        # Fallback: pydub (solo funciona si pydub+audioop están disponibles)
        if not HAS_PYDUB or not body_bytes or not closing_bytes:
            return None
        try:
            body_seg = self._bytes_to_segment(body_bytes)
            closing_seg = self._bytes_to_segment(closing_bytes)
            if body_seg is None or closing_seg is None:
                return None
            lead = self._leading_silence_ms(closing_seg)
            if lead > 0:
                closing_seg = closing_seg[lead:]
            joined = body_seg + AudioSegment.silent(duration=pause_ms, frame_rate=body_seg.frame_rate) + closing_seg
            buf = io.BytesIO()
            joined.export(buf, format="mp3")
            buf.seek(0)
            return buf.read()
        except Exception:
            return None

    def process_article_audio(self, article_id: Union[int, str], title: str, text: str, description: str = "",
                              narration_parts: Optional[list] = None, tono: Optional[str] = None) -> Optional[str]:
        """
        Proceso completo: limpia texto, genera audio con TTS (voz alternada por
        noticia), ensambla 1 segundo de silencio + frase institucional al azar,
        optimiza y sube a Storage.
        Regla editorial 7.1: la meta_description es exclusiva de SEO y NUNCA se locuta.
        narration_parts: tramos del redactor con su estilo (síntesis multipart si el
        motor lo soporta; el texto unido queda igual que mono para los respaldos).
        Retorna la URL pública del audio o None si falla.
        """
        clean_title = self.clean_text_for_speech(title)
        clean_text = self.clean_text_for_speech(text)

        # Estructura de locución: SOLO Cuerpo radial (Título NO se lee), + 1s silencio + promo
        body_parts = [clean_text] if clean_text else []
        body_speech = ". ".join(body_parts)
        # Adaptador fonético determinista para Edge TTS (respiración, números en
        # palabras, siglas desglosadas, extranjerismos rioplatenses)
        body_speech = adapt_text_for_tts(body_speech, final_pause=True)

        # Adaptación por tramo: el mismo adaptador aplicado a cada tramo del
        # redactor (final_pause solo en el último) para que el multipart suene
        # idéntico al mono pero preservando el corte de entonación por tramo.
        parts_speech: Optional[list] = None
        if narration_parts:
            _usable = [p for p in narration_parts if isinstance(p, dict) and str(p.get("text", "")).strip()]
            for _i, _p in enumerate(_usable):
                _txt = adapt_text_for_tts(self.clean_text_for_speech(str(_p["text"])),
                                          final_pause=(_i == len(_usable) - 1))
                if not _txt:
                    continue
                _meta = _p.get("speech_metadata") or {}
                _style = str(_meta.get("style", "")) if isinstance(_meta, dict) else ""
                parts_speech = parts_speech or []
                parts_speech.append({"text": _txt, "speech_metadata": {"style": _style}})

        # Voz alternada por noticia (directiva editorial): Tomas / Elena
        voice = self.next_voice()
        # Selección determinística por article_id: audio y slide eligen la MISMA frase
        closing_phrase = self.get_random_closing_phrase(article_id)

        logger.info(f"  [AudioGeneratorAgent] [Paso 4: Generando Audio] ID: {article_id} | Caracteres: {len(body_speech)} | VOZ: {voice}")
        logger.info(f'  [AudioGeneratorAgent] Frase institucional de cierre: "{closing_phrase}"')

        # ─── ESTRATEGIA PRINCIPAL: DOBLE SÍNTESIS (robusta y determinista) ───
        # Sintetizamos cuerpo y promo POR SEPARADO con la MISMA voz/motor,
        # luego unimos con exactamente 1000 ms de silencio.
        # Esto garantiza que la frase promocional SIEMPRE se incluya y con la
        # pausa exacta, evitando fallos de detección de silencios en síntesis continua.
        closing_text = closing_phrase
        
        # 1. Sintetizar cuerpo de la noticia
        body_audio = self.text_to_speech(body_speech, voice=voice,
                                         narration_parts=parts_speech, tono=tono)
        if not body_audio:
            logger.error(f"  [AudioGeneratorAgent] Falló síntesis del cuerpo para artículo {article_id}")
            return None
        
        # 2. Sintetizar frase promocional con el MISMO motor que funcionó para el cuerpo
        engine_cuerpo = getattr(self, '_last_engine', None)
        closing_audio = self.text_to_speech(closing_text, voice=voice, prefer_engine=engine_cuerpo)
        
        # 3. Unir con pausa exacta de 1000 ms
        audio_bytes = None
        if closing_audio:
            audio_bytes = self._join_with_pause(body_audio, closing_audio, pause_ms=1000)
            if audio_bytes:
                logger.info(f"  [AudioGeneratorAgent] ✅ Audio ensamblado: cuerpo + 1s pausa + promo (motor: {engine_cuerpo})")
            else:
                logger.warning("  [AudioGeneratorAgent] _join_with_pause falló; intentando síntesis continua como fallback...")
        else:
            logger.warning("  [AudioGeneratorAgent] Falló síntesis de la promo; intentando síntesis continua como fallback...")

        # ─── FALLBACK: Síntesis continua + splice (menos fiable) ───
        if audio_bytes is None:
            logger.info("  [AudioGeneratorAgent] Fallback: síntesis continua noticia+promo en una sola llamada...")
            combined_speech = f"{body_speech} {closing_text}"
            combined_audio = self.text_to_speech(combined_speech, voice=voice)
            if combined_audio:
                audio_bytes = self._splice_exact_pause(combined_audio, pause_ms=1000)
                if audio_bytes:
                    logger.info("  [AudioGeneratorAgent] ✅ Fallback continuo OK")
                else:
                    logger.warning("  [AudioGeneratorAgent] Splice continuo falló; usando solo cuerpo SIN promo como último recurso")
        
        # ─── ÚLTIMO RECURSO: solo cuerpo (NUNCA debería llegar aquí en condiciones normales) ───
        if audio_bytes is None:
            audio_bytes = body_audio
            logger.error(f"  [AudioGeneratorAgent] ⚠️ CRÍTICO: Se publica SOLO el cuerpo sin frase promocional para artículo {article_id}")

        # Optimizar audio (normalizar, filtrar, MP3 128kbps)
        audio_bytes = self.optimize_audio(audio_bytes)

        # Duración REAL del audio final (incluye pausa de 1s + frase institucional).
        # El orquestador la usa para que el slide dure exactamente lo que dura
        # la locución, y así suene siempre completa hasta el final.
        dur = self._ffprobe_duration(audio_bytes)
        if dur:
            self.last_audio_duration = dur
            logger.info(f"  [AudioGeneratorAgent] Duración final del audio: {self.last_audio_duration:.1f}s")
        else:
            logger.warning("  [AudioGeneratorAgent] No se pudo medir duración (ffprobe no disponible)")
            self.last_audio_duration = None

        # Subir a Supabase Storage
        audio_url = self.upload_audio(article_id, audio_bytes, title)
        return audio_url

    def process_articles_batch(self, articles: List[Dict]) -> Dict[Union[int, str], Optional[str]]:
        """
        Procesa un lote de artículos en memoria o consultados.
        Retorna un diccionario {article_id: audio_url}.
        """
        results = {}
        for art in articles:
            art_id = art.get('id')
            if not art_id:
                continue

            title = art.get('titulo_ia') or art.get('title') or ''
            text = art.get('contenido_ia') or art.get('text') or ''
            desc = art.get('meta_description') or art.get('description') or ''

            audio_url = self.process_article_audio(
                article_id=art_id,
                title=title,
                text=text,
                description=desc
            )
            results[art_id] = audio_url
            art['audio_url'] = audio_url
            _dur = getattr(self, 'last_audio_duration', None)
            if _dur:
                art['audio_duration'] = round(_dur, 1)
            time.sleep(1.5)  # Cortesía entre llamadas de TTS

        return results