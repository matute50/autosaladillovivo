"""
utils/voice_cast.py — Casting persistente (Voice Design) para Gemini TTS
========================================================================
Los dos arquetipos de Saladillo Vivo se crean UNA SOLA VEZ con
Voice Design type="prompted" y quedan guardados por su voice_id en
data/voice_cast.json. Cada síntesis envía únicamente el voice_id: así el
timbre no vuelve a "describirse" en cada request y no hay voice drift.

Dato verificado contra la API real: un voice_id de Voice Design pertenece al
proyecto de la key que lo creó (otras keys reciben 404 NOT_FOUND), por eso el
cast se guarda POR KEY (slot) y no globalmente.

API usada (v1beta):
  POST /v1beta/voices      -> {"store": true, "voice": {...type prompted...}}
  GET  /v1beta/voices      -> listados (prompted + prebuilt)
  GET  /v1beta/voices/{id} -> verificación de existencia
"""
import os
import io
import json
import time
import hashlib
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from constants.voice_directing import (
    ROLES,
    ROLE_CONDUCTOR,
    VOICE_ARCHETYPES,
    TTS_MODEL_DEFAULT,
)

logger = logging.getLogger("VoiceCast")

API_BASE = os.getenv("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta")
DEFAULT_CAST_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "voice_cast.json"
)


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]


class VoiceCast:
    """Registro local de identidades persistentes por key/slot."""

    def __init__(self, path: Optional[str] = None, api_key_header: str = "x-goog-api-key"):
        self.path = Path(path or os.getenv("GEMINI_TTS_CAST_FILE", DEFAULT_CAST_FILE))
        self.api_key_header = api_key_header
        self._data: Dict = {}
        self.reload()

    # ------------------------------------------------------------------ acceso
    def reload(self) -> Dict:
        if self.path.exists():
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except Exception as e:
                logger.warning(f"VoiceCast: no se pudo leer {self.path}: {e}")
                self._data = {}
        else:
            self._data = {}
        self._data.setdefault("_descripcion", (
            "Casting persistente (Voice Design prompted) por key Gemini. "
            "Nunca reenviar descripciones de edad/física/acentos en la síntesis."
        ))
        self._data.setdefault("model", TTS_MODEL_DEFAULT)
        self._data.setdefault("archetypes", {})
        self._data.setdefault("cast", {})
        return self._data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    @staticmethod
    def _slot_key(slot) -> str:
        return f"{int(slot):02d}"

    def voice_for(self, slot, role: str) -> Optional[str]:
        """voice_id casteado para (slot, role), o None si todavía no existe."""
        entry = self._data.get("cast", {}).get(self._slot_key(slot), {}).get(role)
        if isinstance(entry, dict):
            return entry.get("voice_id")
        return entry if isinstance(entry, str) else None

    def fallback_voice(self, role: str) -> str:
        """Voz prebuilt inicial (kore / algenib) para arranque sin cast."""
        return VOICE_ARCHETYPES.get(role, VOICE_ARCHETYPES[ROLE_CONDUCTOR])["prebuilt_fallback"]

    def resolve(self, slot, role: str) -> Tuple[str, str]:
        """(voice_id, origen) — origen: 'cast' (persistente) o 'prebuilt' (fallback)."""
        vid = self.voice_for(slot, role)
        if vid:
            return vid, "cast"
        return self.fallback_voice(role), "prebuilt"

    def record(self, slot, role: str, voice_id: str, model: str) -> None:
        slot_k = self._slot_key(slot)
        self._data["cast"].setdefault(slot_k, {})[role] = {
            "voice_id": voice_id,
            "model": model,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        arch = VOICE_ARCHETYPES.get(role, {})
        self._data["archetypes"][role] = {
            "display_name": arch.get("display_name"),
            "gender": arch.get("gender"),
            "prompt_sha256": _prompt_hash(arch.get("prompt", "")),
        }
        self.save()

    def drop(self, slot, role: str, only_voice_id: Optional[str] = None) -> bool:
        """Elimina una entrada de cast (voice 404 / inválido)."""
        slot_k = self._slot_key(slot)
        entry = self._data.get("cast", {}).get(slot_k, {}).get(role)
        if not entry:
            return False
        if only_voice_id and isinstance(entry, dict) and entry.get("voice_id") != only_voice_id:
            return False
        del self._data["cast"][slot_k][role]
        self.save()
        return True

    def status(self) -> Dict:
        cast = self._data.get("cast", {})
        out = {}
        for slot, roles in cast.items():
            out[slot] = {
                role: (entry.get("voice_id") if isinstance(entry, dict) else entry)
                for role, entry in roles.items()
            }
        return {"file": str(self.path), "model": self._data.get("model"), "cast": out}

    # ------------------------------------------------------------------ red
    def _headers(self, api_key: str) -> Dict[str, str]:
        return {self.api_key_header: api_key, "Content-Type": "application/json"}

    def list_prompted(self, api_key: str) -> List[Dict]:
        """Voices prompted del proyecto de esa key."""
        import requests
        resp = requests.get(
            f"{API_BASE}/voices",
            headers=self._headers(api_key),
            params={"pageSize": 100},
            timeout=45,
        )
        if resp.status_code != 200:
            logger.warning(f"VoiceCast: list falló HTTP {resp.status_code}: {resp.text[:180]}")
            return []
        voices = resp.json().get("voices", []) or []
        return [v for v in voices if (v.get("type") or v.get("kind")) == "prompted"]

    def read_voice(self, api_key: str, voice_id: str) -> Optional[Dict]:
        """Verifica que el voice_id exista en el proyecto de esa key."""
        import requests
        resp = requests.get(f"{API_BASE}/voices/{voice_id}", headers=self._headers(api_key), timeout=45)
        if resp.status_code == 200:
            return resp.json().get("voice") or resp.json()
        logger.warning(f"VoiceCast: {voice_id} no existe en esta key (HTTP {resp.status_code})")
        return None

    def create_voice(self, api_key: str, role: str, model: Optional[str] = None,
                     overwrite: bool = False) -> Optional[str]:
        """Crea la identidad persistente (Voice Design prompted) y devuelve su voice_id."""
        model = model or os.getenv("GEMINI_TTS_MODEL") or TTS_MODEL_DEFAULT
        arch = VOICE_ARCHETYPES.get(role)
        if not arch:
            raise ValueError(f"Rol desconocido: {role}")

        import requests
        body = {
            "store": True,
            "voice": {
                "model": model,
                "type": "prompted",
                "display_name": arch["display_name"],
                "gender": arch["gender"],
                "language_code": arch.get("language_code", "es-AR"),
                "prompted": {"input": arch["prompt"]},
            },
        }
        resp = requests.post(f"{API_BASE}/voices", headers=self._headers(api_key), json=body, timeout=180)
        if resp.status_code != 200:
            logger.error(f"VoiceCast: creación de '{arch['display_name']}' falló HTTP {resp.status_code}: {resp.text[:250]}")
            return None
        payload = resp.json()
        voice_id = (payload.get("voice") or {}).get("id") or payload.get("id")
        if not voice_id:
            logger.error(f"VoiceCast: la API no devolvió id: {str(payload)[:200]}")
            return None
        return voice_id

    def ensure_cast(self, keys_by_slot: Dict[int, str], model: Optional[str] = None,
                    overwrite: bool = False) -> Dict:
        """Garantiza cast para cada key/rol; reutiliza voices prompted existentes.

        keys_by_slot: {slot_int: api_key}. Devuelve resumen para logging/CLI.
        """
        model = model or os.getenv("GEMINI_TTS_MODEL") or TTS_MODEL_DEFAULT
        resumen = {"created": {}, "reused": {}, "failed": {}, "skipped": {}}

        for slot, api_key in sorted(keys_by_slot.items()):
            if not api_key:
                continue
            existentes = {}
            try:
                existentes = {
                    v.get("display_name"): v.get("id") for v in self.list_prompted(api_key)
                    if v.get("display_name") and v.get("id")
                }
            except Exception as e:
                logger.warning(f"VoiceCast slot {slot:02d}: no se pudo listar voices: {e}")

            for role in ROLES:
                arch = VOICE_ARCHETYPES[role]
                actual = self.voice_for(slot, role)
                if actual and not overwrite:
                    verificado = self.read_voice(api_key, actual)
                    if verificado:
                        resumen["reused"][f"{slot:02d}:{role}"] = actual
                        continue
                    logger.warning(
                        f"VoiceCast slot {slot:02d}:{role}: voice_id {actual} ya no existe, se recrea"
                    )
                    self.drop(slot, role, only_voice_id=actual)

                # ¿Ya existe una voz prompted con ese display_name en el proyecto?
                reuse_id = existentes.get(arch["display_name"])
                if reuse_id and not overwrite:
                    self.record(slot, role, reuse_id, model)
                    resumen["reused"][f"{slot:02d}:{role}"] = reuse_id
                    continue

                new_id = self.create_voice(api_key, role, model=model)
                if new_id:
                    self.record(slot, role, new_id, model)
                    resumen["created"][f"{slot:02d}:{role}"] = new_id
                else:
                    resumen["failed"][f"{slot:02d}:{role}"] = "creación falló"

        self._data["model"] = model
        self.save()
        return resumen


# Instancia perezosa compartida (no falla si el archivo aún no existe)
_voice_cast: Optional[VoiceCast] = None


def get_voice_cast(path: Optional[str] = None) -> VoiceCast:
    global _voice_cast
    if _voice_cast is None:
        _voice_cast = VoiceCast(path=path)
    return _voice_cast
