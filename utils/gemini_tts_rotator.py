"""
Cliente TTS Gemini 3.8 con casting persistente (google-genai SDK)
=================================================================
Migración: gemini-2.5-flash-preview-tts  ->  gemini-3.8-flash-tts
(endpoint `/v1beta/interactions`, obligatorio vía http_options api_version="v1beta")

Arquitectura de dirección vocal de 3 niveles (ver constants/voice_directing.py):
  1. IDENTIDAD: voice_id casteado una sola vez (Voice Design prompted), guardado
     por key en data/voice_cast.json. NUNCA se reenvía descripción de edad,
     físico o acento en cada request: eso es lo que produce voice drift.
  2. ESTILO: speech_metadata.style por tramo (inglés, 2-6 palabras, actitud/ritmo).
  3. PROSODIA: el texto llega ya puntuado y con tags vocales inline del whitelist.

Multi-tramo: cada parte del JSON del redactor se manda como bloque de texto del
PROPIO request con su anotación de estilo, sobre el mismo voice_id. Así el
cambio de tono ocurre dentro de la misma locución, sin recasting.

Notas verificadas contra la API real:
  - El SDK google-genai (>=2.x) SÍ acepta las keys formato AQ.Ab... con
    api_key simple; la limitación OAuth que tenía esta versión vieja no aplica.
  - Un voice_id de Voice Design pertenece al proyecto de la key que lo creó:
    otras keys reciben 404, por eso el cast es por slot.
  - Free tier del modelo full: ~10 requests/día por key (el lite da más margen).
  - El audio vuelve como WAV 24 kHz mono dentro de steps[].content[].type=audio.
"""
import os
import io
import re
import time
import base64
import wave
import logging
from typing import Dict, List, Optional, Tuple

from constants.voice_directing import (
    ROLE_CONDUCTOR,
    TTS_DAILY_LIMIT_DEFAULT,
    TTS_LITE_MODEL_DEFAULT,
    TTS_MODEL_DEFAULT,
    VOICE_ARCHETYPES,
)
from utils.voice_cast import VoiceCast, get_voice_cast

logger = logging.getLogger("Gemini_TTS_Rotator")

# Legacy: el casting real vive en data/voice_cast.json (Voice Design prompted)
GEMINI_VOICE = "cast:conductor"

# Modelos por defecto (2.5-flash-preview-tts se apaga el 18/12/2026)
GEMINI_TTS_MODEL_DEFAULT = TTS_MODEL_DEFAULT
GEMINI_TTS_LITE_MODEL_DEFAULT = TTS_LITE_MODEL_DEFAULT

# Interactions sólo existe en v1beta
GEMINI_TTS_API_VERSION_DEFAULT = "v1beta"

# Cuota diaria real del free tier para el modelo full
DAILY_LIMIT_REQUESTS = int(os.getenv("GEMINI_TTS_DAILY_LIMIT", str(TTS_DAILY_LIMIT_DEFAULT)))


def is_wav_payload(data: bytes) -> bool:
    """¿El payload ya es un contenedor WAV completo (cabecera RIFF/WAVE)?

    Las familias 3.8 devuelven WAV con header; 2.5-preview devolvía PCM crudo.
    La comparte el rotador y el AudioGeneratorAgent para no pisar el sample
    rate del audio al re-envolverlo.
    """
    return len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def _decode_inline(raw) -> Optional[bytes]:
    if isinstance(raw, bytes):
        try:
            return base64.b64decode(raw, validate=True)
        except Exception:
            return raw
    if isinstance(raw, str):
        try:
            return base64.b64decode(raw)
        except Exception:
            return None
    return None


def _parse_retry_in(text: str) -> float:
    """Extrae el 'retry in Xh Ym' que Google trae en el 429 de quota; fallback 12h."""
    t = text or ""
    m = re.search(r"retry in\s+(\d+)\s*h\s*(\d+)?\s*m?", t, re.I)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2) or 0) * 60
    m = re.search(r"retry in\s+(\d+)\s*m\s*(\d+)?\s*s?", t, re.I)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    return 12 * 3600


def _http_code(text: str) -> Optional[int]:
    m = re.search(r"\b(4\d{2}|5\d{2})\b", text or "")
    return int(m.group(1)) if m else None


def quota_state_path() -> str:
    """Ruta del estado de cuota diaria del rotador.

    Por defecto data/gemini_quota_state.json (lo que usa producción entre ciclos de
    cron). GEMINI_QUOTA_STATE_FILE la pisa: así los tests escriben en un archivo
    temporal propio y jamás tocan el estado real de las keys.
    """
    env = os.getenv("GEMINI_QUOTA_STATE_FILE")
    if env:
        return os.path.abspath(env)
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "gemini_quota_state.json")


class GeminiTTSRotator:
    """Rotador de keys Gemini TTS 3.8 con casting persistente por key."""

    def __init__(self, env_keys=None, cast: Optional[VoiceCast] = None):
        self.keys: List[str] = []
        self.slots: List[int] = []          # n° de GEMINI_API_KEY_NN (para el cast)
        self.clients: Dict[str, object] = {}
        self.current_index = 0
        self.usage: Dict[str, Dict] = {}
        self.cast = cast or get_voice_cast()
        self._sdk_ok = False
        self._load_keys(env_keys)
        # Cuota diaria persistida entre ciclos de cron (data/gemini_quota_state.json):
        # una key agotada (429) queda fuera hasta que Google la libere, así cada
        # ciclo no vuelve a golpearla ni quema minutos del timeout del pipeline.
        # La ruta se puede pisar con GEMINI_QUOTA_STATE_FILE: los tests la apuntan a
        # un archivo temporal (conftest) para no escribir nunca el estado de producción.
        self._quota_file = quota_state_path()
        self._load_quota_state()

    # ---------------------------------------------------------------- config
    @staticmethod
    def model() -> str:
        """Modelo principal (noticias): env GEMINI_TTS_MODEL o default 3.8."""
        return os.getenv("GEMINI_TTS_MODEL") or GEMINI_TTS_MODEL_DEFAULT

    @staticmethod
    def lite_model() -> str:
        """Modelo liviano (cables breves / reportes automáticos)."""
        return os.getenv("GEMINI_TTS_LITE_MODEL") or GEMINI_TTS_LITE_MODEL_DEFAULT

    @staticmethod
    def api_version() -> str:
        return os.getenv("GEMINI_TTS_API_VERSION") or GEMINI_TTS_API_VERSION_DEFAULT

    @staticmethod
    def timeout_ms() -> int:
        return int(os.getenv("GEMINI_TTS_TIMEOUT_MS", "180000"))

    @staticmethod
    def call_timeout_s() -> float:
        """Wall-clock duro por síntesis (acota hops de automatic_continuation del SDK).
        Una key lenta o colgada no puede pasar de este tiempo; el rotador rota."""
        try:
            return float(os.getenv("GEMINI_TTS_CALL_TIMEOUT_S", "90"))
        except ValueError:
            return 90.0

    @staticmethod
    def strict() -> bool:
        """Gate de validación: 0 desactiva el rechazo por auditoría (para debugging)."""
        return os.getenv("GEMINI_TTS_STRICT", "1").strip().lower() not in ("0", "false", "no")

    @staticmethod
    def gate_mode() -> str:
        """Qué hace el gate cuando la auditoría encuentra problemas.

        "repair" (default de producción): repara la carga útil (style ausente o inválido
        -> preset de sección, acotaciones actorales borradas) y sintetiza con Gemini.
        El motor principal no puede ser saltado por un problema de formato.
        "enforce": comportamiento histórico, rechaza antes de gastar cuota.

        GEMINI_TTS_STRICT fijado explícitamente a 1 implica "enforce" (compatibilidad).
        """
        raw = os.getenv("GEMINI_TTS_GATE", "").strip().lower()
        if raw in ("repair", "enforce"):
            return raw
        if os.getenv("GEMINI_TTS_STRICT") is not None and GeminiTTSRotator.strict():
            return "enforce"
        return "repair"

    @staticmethod
    def daily_limit() -> int:
        return int(os.getenv("GEMINI_TTS_DAILY_LIMIT", str(DAILY_LIMIT_REQUESTS)))

    # ----------------------------------------------------------------- keys
    def _load_from_env(self) -> List[str]:
        """Lee GEMINI_API_KEY_01.._14 desde entorno / .env / .hermes/.env.

        Prioridad por slot (gana la última fuente que tenga valor):
        variables de entorno < .hermes/.env < .env del proyecto.
        El .env del proyecto es la fuente de verdad: si existe, las variables
        de entorno se ignoran (pueden traer keys viejas exportadas por una
        versión anterior de .hermes/.env y llenar slots borrados a propósito).
        """
        project_env = "/home/matias/saladillo-vivo-pro/.env"
        env_keys = [""] * 14
        if not os.path.exists(project_env):
            for i in range(1, 15):
                key = os.getenv(f"GEMINI_API_KEY_{i:02d}") or os.getenv(f"GEMINI_API_KEY_{i}")
                if key:
                    env_keys[i - 1] = key

        for env_path in ["/home/matias/.hermes/.env", project_env]:
            if os.path.exists(env_path):
                with open(env_path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip().strip("\r").strip()
                        if line.startswith("GEMINI_API_KEY_") and not line.startswith("#"):
                            var, _, val = line.partition("=")
                            idx_str = var.replace("GEMINI_API_KEY_", "").strip()
                            if idx_str.isdigit():
                                idx = int(idx_str)
                                if 1 <= idx <= 14:
                                    val = val.strip().strip("'\"")
                                    if val:
                                        env_keys[idx - 1] = val
        return env_keys

    def _load_keys(self, env_keys) -> None:
        try:
            from google import genai  # noqa: F401
            from google.genai import types  # noqa: F401
            self._sdk_ok = True
        except ImportError:
            self._sdk_ok = False
            logger.warning("google-genai no instalado. Rotador Gemini inactivo.")
            return

        if env_keys is None:
            env_keys = self._load_from_env()

        for i, key in enumerate(env_keys):
            if not key or "AQUI" in key or "TU_KEY_GEMINI" in key:
                continue
            if not (key.startswith("AIza") or key.startswith("AQ.Ab")):
                logger.warning(f"Key {i + 1} formato no reconocido: {key[:10]}...")
                continue
            self.keys.append(key)
            self.slots.append(i + 1)
            self.usage[key] = {"requests": 0, "day": ""}

        if self.keys:
            cast_info = self.cast.status()
            casteadas = sum(1 for s in self.slots if self.cast.voice_for(s, ROLE_CONDUCTOR))
            logger.info(
                f"✅ Rotador Gemini 3.8 inicializado con {len(self.keys)} keys "
                f"| modelo: {self.model()} | api_version: {self.api_version()} "
                f"| cast: {casteadas}/{len(self.keys)} slots ({cast_info['file']})"
            )
        else:
            logger.warning("⚠️ No hay keys Gemini válidas. Rotador inactivo.")

    # -------------------------------------------------------------- clients
    def _client_for(self, idx: int):
        """Cliente SDK perezoso por key (http_options v1beta, obligatorio para 3.8 TTS)."""
        key = self.keys[idx]
        if key not in self.clients:
            from google import genai
            from google.genai import types as gtypes
            self.clients[key] = genai.Client(
                api_key=key,
                http_options=gtypes.HttpOptions(
                    api_version=self.api_version(),
                    timeout=self.timeout_ms(),
                    # attempts=1 = CERO reintentos internos del SDK. Con attempts
                    # default, un 429 (free tier: 10 req/día por key en 3.8 TTS)
                    # era reintentado internamente con backoff durante horas,
                    # cuelga el ciclo completo y nunca llegaba al fallback.
                    # El rotador es quien exhausta la key y rota a la siguiente.
                    retry_options=gtypes.HttpRetryOptions(attempts=1),
                ),
            )
        return self.clients[key]

    # ------------------------------------------------------------- cuota state
    def _load_quota_state(self) -> None:
        """Reaplica el uso/exhaustamiento guardado por ciclos anteriores."""
        import json
        try:
            with open(self._quota_file, encoding="utf-8") as f:
                state = json.load(f)
            for slot_str, info in (state.get("slots") or {}).items():
                try:
                    slot = int(slot_str)
                except (TypeError, ValueError):
                    continue
                if slot in self.slots:
                    key = self.keys[self.slots.index(slot)]
                    self.usage[key] = {
                        "requests": int(info.get("requests", 0) or 0),
                        "day": info.get("day", time.strftime("%Y-%m-%d")),
                        "exhausted_until": float(info.get("exhausted_until", 0) or 0),
                    }
        except Exception:
            pass  # sin estado: arrancamos con usage limpio (comportamiento previo)

    def _save_quota_state(self) -> None:
        import json
        try:
            slots = {}
            for idx, key in enumerate(self.keys):
                u = self.usage.get(key, {})
                slots[str(self.slots[idx])] = {
                    "requests": u.get("requests", 0),
                    "day": u.get("day", ""),
                    "exhausted_until": u.get("exhausted_until", 0),
                }
            os.makedirs(os.path.dirname(self._quota_file), exist_ok=True)
            tmp = self._quota_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"slots": slots,
                           "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}, f, indent=2)
            os.replace(tmp, self._quota_file)
        except Exception as e:
            logger.warning(f"Gemini TTS: no se pudo persistir cuota: {e}")

    def _reset_day_if_needed(self, key: str) -> None:
        today = time.strftime("%Y-%m-%d")
        if self.usage[key]["day"] != today:
            self.usage[key] = {"requests": 0, "day": today, "exhausted_until": 0.0}

    def _exhaust(self, idx: int, motivo: str, hasta: Optional[float] = None) -> None:
        key = self.keys[idx]
        self.usage[key]["requests"] = self.daily_limit()
        self.usage[key]["exhausted_until"] = hasta if hasta is not None else time.time() + 12 * 3600
        self._save_quota_state()
        logger.warning(f"Gemini TTS key_{self.slots[idx]:02d}: {motivo}")

    def _next_candidate(self) -> Optional[Tuple[int, str]]:
        """Round-robin saltando keys sin cuota disponible o exhaustadas por 429."""
        for _ in range(len(self.keys)):
            idx = self.current_index
            self.current_index = (self.current_index + 1) % len(self.keys)
            key = self.keys[idx]
            self._reset_day_if_needed(key)
            if time.time() < self.usage[key].get("exhausted_until", 0.0):
                continue
            if self.usage[key]["requests"] < self.daily_limit():
                return idx, key
        return None

    # ----------------------------------------------------------------- body
    def _interactions_body(self, model: str, parts: List[Dict], voice_id: str) -> Dict:
        """Un request unario: N tramos con su estilo, sobre el MISMO voice_id."""
        content = []
        for part in parts:
            text = part.get("text", "")
            style = (part.get("speech_metadata") or {}).get("style")
            annotations = []
            if style:
                annotations.append({"type": "speech_metadata", "style": style})
            content.append({"type": "text", "text": text, "annotations": annotations})

        return {
            "model": model,
            "input": [{"type": "user_input", "content": content}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice_id}]},
        }

    # ------------------------------------------------------------ síntesis
    def synthesize(self, prompt: str, style: Optional[str] = None,
                   role: str = ROLE_CONDUCTOR, model: Optional[str] = None,
                   use_lite: bool = False) -> Optional[bytes]:
        """Compat: texto plano -> un solo tramo. Devuelve MP3 bytes o None."""
        parts = [{"text": prompt, "speech_metadata": {"style": style or ""}}]
        return self.synthesize_parts(parts, role=role, model=model, use_lite=use_lite)

    def synthesize_parts(self, parts: List[Dict], role: str = ROLE_CONDUCTOR,
                         model: Optional[str] = None, use_lite: bool = False,
                         section: str = "", tono: str = "",
                         strict: Optional[bool] = None) -> Optional[bytes]:
        """Sintetiza el JSON multipart del redactor (1 a 3 tramos, mismo orador).

        Gate previo: normaliza (rutas, importes, horarios, URLs, siglas) y valida el esquema.
        Modo "repair" (default): si el gate encuentra problemas, se reparan (style ausente
        o inválido -> preset de sección, acotaciones actorales fuera del texto hablado) y
        se llama a la API igual — el gate nunca cambia el motor de voz.
        Modo "enforce" (GEMINI_TTS_GATE=enforce o GEMINI_TTS_STRICT=1 explícito): rechaza
        antes de gastar cuota y devuelve None para que el caller use un respaldo.
        """
        if not self._sdk_ok or not self.keys:
            raise RuntimeError("Rotador Gemini no inicializado")

        from utils import tts_normalizer

        strict_flag = self.strict() if strict is None else strict
        reparado = False
        limpia, problemas = tts_normalizer.validate_parts(
            parts, strict=strict_flag, section=section, tono=tono
        )
        if not limpia and self.gate_mode() != "enforce":
            limpia, problemas = tts_normalizer.repair_parts(
                parts, section=section, tono=tono
            )
            reparado = bool(limpia)
        if not limpia:
            modo = "enforce" if self.gate_mode() == "enforce" else "repair"
            logger.error(
                f"Gemini TTS: JSON multipart rechazado (gate {modo}) → "
                + " | ".join(problemas[:8])
            )
            return None
        if reparado:
            logger.warning(
                "Gemini TTS: el gate reparó la carga útil y sintetiza igual → "
                + " | ".join(problemas[:6])
            )
        avisos = [p for p in problemas if p not in ("",)]
        if avisos:
            logger.warning("Gemini TTS avisos de estilo/prosodia: " + " | ".join(avisos[:6]))

        modelo = model or (self.lite_model() if use_lite else self.model())
        arch = VOICE_ARCHETYPES.get(role, VOICE_ARCHETYPES[ROLE_CONDUCTOR])

        for _ in range(len(self.keys)):
            candidate = self._next_candidate()
            if not candidate:
                break
            idx, _key = candidate
            voice_id, origen = self.cast.resolve(self.slots[idx], role)
            blocks = self._call_interactions(idx, modelo, limpia, voice_id, role=role)
            if blocks:
                audio = self._blocks_to_mp3(blocks)
                if audio:
                    slot = self.slots[idx]
                    logger.info(
                        f"🎙️ Gemini {modelo} key_{slot:02d} | rol: {arch['display_name']} "
                        f"| voice: {voice_id} ({origen}) | tramos: {len(limpia)} "
                        f"| {len(audio)} bytes | reqs: {self.usage[self.keys[idx]]['requests']}/{self.daily_limit()}"
                    )
                    return audio

        logger.warning("Gemini TTS: ninguna key disponible generó audio")
        return None

    def _call_interactions(self, idx: int, model: str, parts: List[Dict],
                           voice_id: str, role: str, allow_voice_swap: bool = True) -> Optional[List[bytes]]:
        """Un intento contra /interactions con una key. Devuelve bloques de audio o None."""
        slot = self.slots[idx]
        key = self.keys[idx]
        body = self._interactions_body(model, parts, voice_id)

        try:
            # timeout numérico (s) acota TODA la llamada, incluidos los hops de
            # automatic_continuation del SDK: una key lenta/colgada no puede
            # pasar de este wall-clock y el rotador continúa con la siguiente.
            interaction = self._client_for(idx).interactions.create(
                **body, timeout=self.call_timeout_s()
            )
        except Exception as e:
            msg = getattr(e, "message", None) or str(e)
            code = getattr(e, "code", None) or _http_code(msg)
            up = (msg or "").upper()

            if code == 429 or "RESOURCE_EXHAUSTED" in up or "RATE" in up:
                espera = _parse_retry_in(msg)
                self._exhaust(
                    idx,
                    f"cuota diaria agotada (429; Google sugiere retry en "
                    f"{int(espera // 3600)}h{int((espera % 3600) // 60)}m)",
                    hasta=time.time() + espera,
                )
                return None
            if code in (404, 400) and "VOICE" in up:
                logger.warning(f"Gemini TTS key_{slot:02d}: voice {voice_id} no válido en este proyecto")
                if allow_voice_swap:
                    self.cast.drop(slot, role, only_voice_id=voice_id)
                    fallback = self.cast.fallback_voice(role)
                    return self._call_interactions(idx, model, parts, fallback,
                                                   role=role, allow_voice_swap=False)
                return None
            if code in (400, 404) and "MODEL" in up:
                logger.error(f"Gemini TTS key_{slot:02d}: modelo {model} no disponible para esta key")
                return None
            if code in (401, 402, 403):
                self._exhaust(idx, f"key desactivada (HTTP {code})")
                return None
            logger.warning(f"Gemini TTS error en key_{slot:02d}: {type(e).__name__}: {str(msg)[:200]}")
            return None

        self.usage[key]["requests"] += 1
        self._save_quota_state()
        blocks = _audio_blocks(interaction)
        if not blocks:
            logger.error(f"Gemini TTS key_{slot:02d}: la respuesta no trajo audio")
            return None
        return blocks

    # --------------------------------------------------------------- audio
    @staticmethod
    def _blocks_to_mp3(blocks: List[bytes]) -> Optional[bytes]:
        """Une los bloques del response y entrega MP3 (contrato con Supabase).

        3.8 devuelve WAV 24 kHz mono: se respeta su header (no se re-envuelve a
        24 kHz como hacía el camino de 2.5 preview con PCM crudo).
        """
        if not blocks:
            return None
        if len(blocks) == 1:
            wav_bytes = _ensure_wav(blocks[0])
        else:
            wav_bytes = _join_wav_blocks(blocks)
        if not wav_bytes:
            return None
        return _wav_to_mp3(wav_bytes)

    # -------------------------------------------------------------- estado
    def get_status(self) -> dict:
        today = time.strftime("%Y-%m-%d")
        limit = self.daily_limit()
        keys_status = []
        for i, key in enumerate(self.keys):
            self._reset_day_if_needed(key)
            slot = self.slots[i]
            voice_id, origen = self.cast.resolve(slot, ROLE_CONDUCTOR)
            keys_status.append({
                "key": f"key_{slot:02d}",
                "requests": self.usage[key]["requests"],
                "limit": limit,
                "pct": (self.usage[key]["requests"] / limit * 100) if limit else 0,
                "voice_conductor": voice_id,
                "voice_conductor_origin": origen,
                "voice_coconductor": self.cast.voice_for(slot, "coconductor"),
            })
        return {
            "keys": keys_status,
            "day": today,
            "model": self.model(),
            "lite_model": self.lite_model(),
            "api_version": self.api_version(),
            "cast": self.cast.status(),
        }


# ------------------------------------------------------------------ helpers
def _audio_blocks(interaction) -> List[bytes]:
    """Extrae los bloques de audio de un Interaction (steps[].content[].type=audio)."""
    try:
        data = interaction.model_dump() if hasattr(interaction, "model_dump") else dict(interaction)
    except Exception:
        return []

    blocks: List[bytes] = []
    for step in data.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for item in step.get("content") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") in ("audio", "output_audio"):
                raw = _decode_inline(item.get("data") or item.get("inline_bytes")
                                     or item.get("inlineBytes"))
                if raw:
                    blocks.append(raw)

    if not blocks:
        top = data.get("output_audio")
        if isinstance(top, dict):
            raw = _decode_inline(top.get("data") or top.get("bytes"))
            if raw:
                blocks.append(raw)
    return blocks


def _ensure_wav(payload: bytes, sample_rate: int = 24000) -> bytes:
    """WAV pasa intacto; PCM crudo (formato 2.5 preview) se envuelve en WAV."""
    if is_wav_payload(payload):
        return payload
    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(payload)
    wav_buffer.seek(0)
    return wav_buffer.read()


def _join_wav_blocks(blocks: List[bytes]) -> Optional[bytes]:
    """Concatena varios bloques de audio conservando el sample rate del primero."""
    frames: List[bytes] = []
    rate, channels, width = 24000, 1, 2
    for payload in blocks:
        if is_wav_payload(payload):
            try:
                with wave.open(io.BytesIO(payload), "rb") as wf:
                    rate, channels, width = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
                    frames.append(wf.readframes(wf.getnframes()))
                    continue
            except Exception as e:
                logger.warning(f"bloque WAV ilegible, se toma como PCM: {e}")
        frames.append(payload)
    if not frames:
        return None
    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(width)
        wf.setframerate(rate)
        wf.writeframes(b"".join(frames))
    out.seek(0)
    return out.read()


def _wav_to_mp3(wav_bytes: bytes, bitrate: str = "128k") -> bytes:
    """WAV -> MP3 con ffmpeg (formato que guarda/publica el pipeline)."""
    try:
        import subprocess
        proc = subprocess.run(
            ["ffmpeg", "-y", "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", bitrate,
             "-f", "mp3", "pipe:1"],
            input=wav_bytes,
            capture_output=True,
            timeout=90,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
        logger.warning(f"ffmpeg falló: {proc.stderr.decode()[:200]}")
        return wav_bytes
    except Exception as e:
        logger.warning(f"ffmpeg no disponible o error: {e}")
        return wav_bytes


# Instancias globales (inicialización perezosa: no falla sin keys)
tts_rotator = GeminiTTSRotator()
gemini_rotator = tts_rotator
