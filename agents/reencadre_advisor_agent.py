"""
Reencuadre Advisor Agent
Destilación operativa de `references/reencadre-fotos.md` (§3-§6).
"""
import json
import logging
import base64
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("ReencadreAdvisor")

try:
    import requests
    HAS_REQUESTS = True
except ImportError:  # mismo patrón que los demás agentes del pipeline
    HAS_REQUESTS = False

def advisor_enabled(env: Dict[str, str]) -> bool:
    return env.get("REENCADRE_ADVISOR_ENABLED") == "1"

def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))

def parse_advice(raw_text: str, img_w: int, img_h: int) -> Optional[Dict]:
    try:
        data = json.loads(raw_text)
        # Validación mínima de estructura
        if not isinstance(data.get("probatory_boxes"), list) or not isinstance(data.get("forbidden_flags"), list):
            return None
        
        # Clamp scale_cap
        if "scale_cap" in data and isinstance(data["scale_cap"], (int, float)):
            data["scale_cap"] = _clamp(float(data["scale_cap"]), 1.0, 1.18)
        
        # Clamp focus_hint
        if data.get("focus_hint") and isinstance(data["focus_hint"], list) and len(data["focus_hint"]) == 2:
            fx = _clamp(float(data["focus_hint"][0]), 2.0, 98.0)
            fy = _clamp(float(data["focus_hint"][1]), 2.0, 98.0)
            data["focus_hint"] = (fx, fy)
        else:
            data["focus_hint"] = None
            
        # Filtrar cajas imposibles
        valid_boxes = []
        for box in data["probatory_boxes"]:
            x, y, w, h = box.get("x", 0), box.get("y", 0), box.get("w", 0), box.get("h", 0)
            if (x >= 0 and y >= 0 and (x + w) <= img_w and (y + h) <= img_h and 
                w > 0 and h > (0.02 * img_h)): # Altura mínima plausible
                valid_boxes.append(box)
        data["probatory_boxes"] = valid_boxes
        
        return data
    except (json.JSONDecodeError, ValueError, TypeError):
        return None


# ── Llamado de visión Gemini (banco de claves, fallback, degradación) ───────

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
_VISION_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash"]
_VISION_TIMEOUT_S = 20


def _post_json(url: str, payload: Dict, timeout: int) -> Tuple[int, str]:
    """POST JSON y devuelve (status_code, body_text). Helper fino para testeear
    sin red: los tests monkeypatchean esta función directamente."""
    if not HAS_REQUESTS:
        raise RuntimeError("requests no disponible")
    r = requests.post(url, json=payload, timeout=timeout)
    return r.status_code, r.text


def resolve_gemini_key(env: Dict[str, str]) -> Optional[str]:
    """Mismo patrón de ai_rewriter_agent.py: key singular o banco GEMINI_API_KEY_NN."""
    key = env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")
    if key:
        return key
    for i in range(1, 15):
        key = env.get(f"GEMINI_API_KEY_{i:02d}") or env.get(f"GEMINI_API_KEY_{i}")
        if key:
            return key
    return None


ADVICE_JSON_SHAPE = """{
  "intent": "una frase corta (max 120 chars): que debe comunicar esta foto EN ESTA nota",
  "probatory_boxes": [{"x": 0, "y": 0, "w": 0, "h": 0, "label": "que es"}],
  "focus_hint": [fx, fy],
  "scale_cap": 1.0,
  "forbidden_flags": [],
  "rationale": "max 240 chars"
}"""

REENCADRE_PROMPT = """Eres un reencuadrador fotoperiodístico. Te doy una foto que se usará en un slide
nuevo con recorte 16:9 y el título de la nota de la que depende. Tu trabajo: decidir el
reencuadre profesional de esa foto SEGÚN la teoría del reencuadre fotoperiodístico:

1. INTENT (§3): qué debe comunicar la imagen en ESTA nota (contexto, retrato o acción) y con
   qué tipo de encuadre se comunica mejor.
2. PÍXELES PROBATARIOS (§5): marca en coordenadas de la imagen original (x, y, w, h en píxeles)
   los elementos que la nota necesita y que deben quedar SIEMPRE visibles: carteles, pancartas,
   banderas, barreras, daños, número de asistentes, contexto que ancla el relato. No marques
   caras (ya están detectadas) salvo que sean la afirmación central.
3. COMPOSICIÓN (§3.2): proponé focus_hint [fx, fy] en porcentajes (0-100) aplicando la regla de
   los tercios: desplazado a favor de la mirada o la acción, aire de lectura. No centro mecánico.
4. ESCALA (§4.3): proponé scale_cap (1.0-1.18) según la narrativa: muchedumbre o relato de
   magnitud -> recorte mínimo (cerca de 1.0) para no concentrar y no sugerir más afluencia de la
   real; retrato o acción individual -> zoom más alto permitido.
5. PROHIBICIONES (§4.2/§4.3): si el recorte 16:9 forzado podría fabricar un mensaje que la foto
   no muestra (cortar evidencias, sugerir cercanía que no existe, perder la escala del hecho),
   o si hay menores claramente reconocibles que exigirían plano abierto o enmascaramiento (§6),
   agregá la bandera correspondiente en forbidden_flags: "semantic_risk" y/o "minors".

Devolvé SOLO el JSON exacto, sin markdown:
""" + ADVICE_JSON_SHAPE


def call_vision_gemini(image_bytes: bytes, prompt: str, api_key: str) -> Optional[str]:
    """POST Gemini generateContent (visión). Fallback 2.5 → 2.0. Cualquier falla → None."""
    if not HAS_REQUESTS:
        logger.warning("ReencadreAdvisor: requests no disponible, sin visión")
        return None
    b64 = base64.b64encode(image_bytes).decode("ascii")
    for model in _VISION_MODELS:
        url = _GEMINI_URL.format(model=model, key=api_key)
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                ],
            }]
        }
        try:
            status, body = _post_json(url, payload, timeout=_VISION_TIMEOUT_S)
        except Exception as e:
            logger.warning(f"ReencadreAdvisor: fallo de red ({model}): {e}")
            return None
        if status == 200:
            try:
                data = json.loads(body)
                parts = data["candidates"][0]["content"]["parts"]
                return "".join(p.get("text", "") for p in parts if "text" in p)
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
                logger.warning(f"ReencadreAdvisor: respuesta no parseable ({model}): {e}")
                return None
        if status in (429, 401, 403):
            logger.warning(f"ReencadreAdvisor: HTTP {status} ({model}), sin reintentar")
            return None
        logger.warning(f"ReencadreAdvisor: HTTP {status} ({model}), probando fallback")
    return None


def advise_reencadre(image_bytes: bytes, headline: str, img_w: int, img_h: int,
                     existing_boxes: Optional[List[Dict]] = None,
                     env: Optional[Dict[str, str]] = None) -> Optional[Dict]:
    """Punto de entrada del advisor. Flag off / headline vacío / key ausente /
    cualquier fallo -> None (el pipeline sigue con su comportamiento actual)."""
    env = env if env is not None else {}
    if not advisor_enabled(env):
        return None
    if not headline or not headline.strip():
        return None  # sin afirmación de la nota no hay contexto editorial suficiente
    api_key = resolve_gemini_key(env)
    if not api_key:
        logger.warning("ReencadreAdvisor: sin key Gemini, degradando")
        return None
    known = f"Cajas ya detectadas (caras/textos, no las repitas): {len(existing_boxes or [])}"
    raw = call_vision_gemini(image_bytes, REENCADRE_PROMPT + f"\nTítulo de la nota: {headline}\n{known}\n", api_key)
    if raw is None:
        return None
    return parse_advice(raw, img_w, img_h)


def merge_advisor_boxes(existing: List[Dict], advice: Optional[Dict],
                       img_w: int, img_h: int) -> List[Dict]:
    """Merge seguro: evita solapamiento excesivo entre detectadas y evidence."""
    if not advice or not advice.get("probatory_boxes"):
        return existing
    
    merged = list(existing)
    for box in advice["probatory_boxes"]:
        # check overlap con existente
        is_covered = False
        for e in existing:
            # IoU simple
            inter_x = max(0, min(e.get("x",0)+e.get("w",0), box.get("x",0)+box.get("w",0)) - max(e.get("x",0), box.get("x",0)))
            inter_y = max(0, min(e.get("y",0)+e.get("h",0), box.get("y",0)+box.get("h",0)) - max(e.get("y",0), box.get("y",0)))
            if inter_x * inter_y > 0.5 * (box.get("w",0)*box.get("h",0)):
                is_covered = True
                break
        if not is_covered:
            merged.append({"type": "evidence", **box})
    return merged
