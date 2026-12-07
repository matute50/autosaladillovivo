"""
Reencuadre Advisor Agent
Destilación operativa de `references/reencadre-fotos.md` (§3-§6).
"""
import json
import logging
from typing import Dict, List, Optional, Tuple, Any

logger = logging.getLogger("ReencadreAdvisor")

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
