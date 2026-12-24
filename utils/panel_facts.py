# -*- coding: utf-8 -*-
"""Recolectores de hechos del panel de estado de Saladillo Vivo.

Solo stdlib. Cada recolector lee una fuente real y NUNCA lanza excepción ni devuelve
None: si la fuente falta o está corrupta, el bloque trae ok=False y el panel lo pinta
como "sin datos". Ninguno escribe ni ejecuta jobs: el panel es de solo lectura.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
HERMES_DEFAULT = Path(os.path.expanduser("~/.hermes"))

# Mismo default que utils/gemini_tts_rotator.py (constants/voice_directing.py:78).
LIMIT = int(os.getenv("GEMINI_TTS_DAILY_LIMIT", "10"))

# Sufijos de reporte que el panel puede listar/servir.
REPORT_PREFIXES = ("parte-", "incidentes-", "auditoria-nombres-", "diagnostico-", "cola-")
REPORT_EXTS = (".md", ".txt")
REPORTS_LIMIT = 8

SERVICES = {
    "openset-llm(9B)": ("openset-llm", True),   # unidad --user del 9B
    "freellmapi": ("freellmapi", False),        # servicio de sistema
}


def _now_aware(now: Optional[datetime] = None) -> datetime:
    """`now` ingenuo se interpreta en la zona horaria local."""
    if now is None:
        return datetime.now().astimezone()
    if now.tzinfo is None:
        return now.astimezone()
    return now


def _parse_iso(value: str) -> Optional[datetime]:
    """ISO con o sin offset; ingenuo se asume local. None si no se puede parsear."""
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.astimezone()


# --- Vigía ---

def read_vigia(hermes: Path) -> dict:
    """`~/.hermes/cache/vigia_state` + últimos blackouts registrados."""
    state_path = hermes / "cache" / "vigia_state"
    state = None
    try:
        state = state_path.read_text(encoding="utf-8").strip() or None
    except OSError:
        pass
    blackouts: list[str] = []
    try:
        lines = (hermes / "cache" / "vigia_blackouts.log").read_text(encoding="utf-8").splitlines()
        blackouts = [line.strip() for line in lines if line.strip()][-6:]
    except OSError:
        pass
    return {"state": state, "blackouts": blackouts, "ok": state is not None}


# --- Servicios ---

def _systemctl_is_active(unit: str, user: bool) -> str:
    cmd = ["systemctl"] + (["--user"] if user else []) + ["is-active", unit]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()


def read_services(runner: Optional[Callable[[str, bool], str]] = None) -> dict:
    """Estado de los servicios locales. Timeout o fallo -> "?" (el panel sigue vivo)."""
    check = runner or _systemctl_is_active
    out: dict = {}
    for label, (unit, user) in SERVICES.items():
        try:
            out[label] = check(unit, user) or "?"
        except Exception:
            out[label] = "?"
    return out


# --- Cron 24 h ---

def read_cron(hermes: Path, since: datetime) -> dict:
    """Jobs configurados + corridas completadas/fallidas desde `since`.

    `executions.db` no tiene tabla `jobs`: los nombres se resuelven con jobs.json.
    """
    jobs_total = 0
    names: dict[str, str] = {}
    try:
        data = json.loads((hermes / "cron" / "jobs.json").read_text(encoding="utf-8"))
        jobs = data.get("jobs", data if isinstance(data, list) else [])
        jobs_total = len(jobs)
        names = {j["id"]: j.get("name") or j["id"] for j in jobs if isinstance(j, dict) and "id" in j}
    except (OSError, ValueError):
        pass

    runs: dict[str, dict[str, int]] = {}
    last_error: Optional[str] = None
    db = hermes / "cron" / "executions.db"
    since_aware = _now_aware(since)
    try:
        con = sqlite3.connect(db)
        rows = con.execute(
            "SELECT job_id, status, finished_at FROM executions WHERE finished_at IS NOT NULL"
        ).fetchall()
        con.close()
        for job_id, status, finished_at in rows:
            dt = _parse_iso(finished_at)
            if dt is None or dt < since_aware:
                continue
            name = names.get(job_id, job_id)
            bucket = runs.setdefault(name, {"ok": 0, "failed": 0})
            if status == "completed":
                bucket["ok"] += 1
            else:
                bucket["failed"] += 1
                if last_error is None or finished_at > last_error:
                    last_error = finished_at
    except sqlite3.Error:
        return {"jobs": jobs_total, "runs": {}, "last_error": None, "ok": False}

    return {"jobs": jobs_total, "runs": runs, "last_error": last_error, "ok": bool(runs)}


# --- Cuotas Gemini ---

def read_quota(repo: Path) -> dict:
    """`data/gemini_quota_state.json` escrito por utils/gemini_tts_rotator.py."""
    try:
        data = json.loads((repo / "data" / "gemini_quota_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"updated": None, "limit": LIMIT, "slots": [], "ok": False}

    now_ts = datetime.now().timestamp()
    slots: list[dict] = []
    for key, raw in (data.get("slots") or {}).items():
        if not isinstance(raw, dict):
            continue
        try:
            slot = int(key)
        except (TypeError, ValueError):
            slot = key  # type: ignore[assignment]
        requests = int(raw.get("requests") or 0)
        exhausted_until = float(raw.get("exhausted_until") or 0.0)
        slots.append(
            {
                "slot": slot,
                "requests": requests,
                "remaining": max(0, LIMIT - requests),
                "agotada": exhausted_until > now_ts,
                "exhausted_until": exhausted_until,
                "day": raw.get("day"),
            }
        )
    slots.sort(key=lambda s: (isinstance(s["slot"], str), s["slot"]))
    return {
        "updated": data.get("updated"),
        "limit": LIMIT,
        "slots": slots,
        "ok": bool(slots),
    }


# --- Ciclo del pipeline ---

def _segundos_enteros(valor) -> Optional[int]:
    """Duración para el panel: siempre segundos enteros; None si falta o no es numérica."""
    try:
        return int(round(float(valor)))
    except (TypeError, ValueError):
        return None


def read_cycle(repo: Path, now: Optional[datetime] = None) -> dict:
    """`data/cycle_summary.json` del último ciclo completo."""
    try:
        c = json.loads((repo / "data" / "cycle_summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}

    end = _parse_iso(c.get("end_time") or "")
    minutes = None
    if end is not None:
        minutes = round((_now_aware(now) - end).total_seconds() / 60, 1)

    return {
        "start": c.get("start_time"),
        "duration_s": _segundos_enteros(c.get("duration_seconds")),
        "scraped": c.get("scraped_count"),
        "drafts": c.get("drafts_saved_to_db"),
        "slides": c.get("slides_generated_count"),
        "audios": c.get("audios_generated_count"),
        "published": c.get("published_count"),
        "minutes_since": minutes,
        "ok": bool(c),
    }


# --- Reportes 9B ---

def read_reports(hermes: Path) -> list[dict]:
    """Reportes de 9B listables por el panel (whitelist de prefijo + extensión)."""
    out: list[dict] = []
    try:
        entries = list((hermes / "reports").iterdir())
    except OSError:
        return out
    for p in entries:
        if not p.is_file() or p.suffix not in REPORT_EXTS:
            continue
        prefix = next((pre for pre in REPORT_PREFIXES if p.name.startswith(pre)), None)
        if prefix is None:
            continue
        out.append(
            {
                "name": p.name,
                "kind": prefix.rstrip("-"),
                "ext": p.suffix,
                "mtime_iso": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
            }
        )
    out.sort(key=lambda r: r["mtime_iso"], reverse=True)
    return out[:REPORTS_LIMIT]


# --- Cola de 9B ---

def read_cola(hermes: Path, day: Optional[str] = None) -> dict:
    """`cache/cola_9b/queue-YYYY-MM-DD.json` del día indicado (hoy por defecto)."""
    day = day or date.today().isoformat()
    path = hermes / "cache" / "cola_9b" / f"queue-{day}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"pending": 0, "generated": None, "ok": False}
    items = data.get("items") or []
    return {"pending": len(items), "generated": data.get("generated"), "ok": True}


# --- PC ---

def _lectura_cpu(path: Path = Path("/proc/stat")) -> Optional[list[int]]:
    """Línea global `cpu ` de /proc/stat como lista de enteros (o None)."""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("cpu "):
                return [int(x) for x in line.split()[1:]]
    except (OSError, ValueError):
        return None
    return None


def _muestrear_cpu(espera_s: float = 0.5) -> Optional[tuple[list[int], list[int]]]:
    """Dos lecturas de /proc/stat separadas `espera_s` segundos."""
    primera = _lectura_cpu()
    if primera is None:
        return None
    time.sleep(espera_s)
    segunda = _lectura_cpu()
    return (primera, segunda) if segunda is not None else None


def _cpu_porcentaje(lecturas: Optional[tuple[list[int], list[int]]]) -> Optional[int]:
    """% de CPU entre dos lecturas de /proc/stat: busy/total redondeado, recortado a 0-100."""
    if lecturas is None:
        return None
    antes, despues = lecturas
    total = sum(despues) - sum(antes)
    holgura = (
        despues[3] + (despues[4] if len(despues) > 4 else 0)
        - (antes[3] + (antes[4] if len(antes) > 4 else 0))
    )
    if total <= 0:
        return None
    return max(0, min(100, round(100 * (total - holgura) / total)))


def _memoria_porcentaje(meminfo: Path) -> Optional[int]:
    """% de RAM en uso: (MemTotal − MemAvailable) / MemTotal de /proc/meminfo."""
    valores: dict[str, int] = {}
    try:
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            nombre, sep, resto = line.partition(":")
            if sep and nombre in ("MemTotal", "MemAvailable"):
                valores[nombre] = int(resto.split()[0])
    except (OSError, ValueError, IndexError):
        return None
    total, disponible = valores.get("MemTotal"), valores.get("MemAvailable")
    if not total or disponible is None:
        return None
    return max(0, min(100, round(100 * (total - disponible) / total)))


def _temperatura_cpu(termicas: Path) -> Optional[int]:
    """Temperatura del CPU: zona térmica de type x86_pkg_temp (°C enteros).

    Solo esa zona es la del CPU; sin ella no se inventa con acpitz ni otras.
    """
    try:
        zonas = sorted(termicas.glob("thermal_zone*"))
    except OSError:
        return None
    for zona in zonas:
        try:
            if (zona / "type").read_text(encoding="utf-8").strip() != "x86_pkg_temp":
                continue
            return round(int((zona / "temp").read_text(encoding="utf-8").strip()) / 1000)
        except (OSError, ValueError):
            continue
    return None


def read_pc(
    lecturas: Optional[tuple[list[int], list[int]]] = None,
    meminfo: Path = Path("/proc/meminfo"),
    termicas: Path = Path("/sys/class/thermal"),
) -> dict:
    """CPU %, RAM % y temperatura del CPU. Informativo: no empuja el estado global.

    `lecturas` es inyectable para tests; si es None se miden dos /proc/stat con 0,5 s de
    espera. Cada fuente faltante deja su campo en None; nunca levanta ni devuelve None.
    """
    if lecturas is None:
        lecturas = _muestrear_cpu()
    cpu = _cpu_porcentaje(lecturas)
    ram = _memoria_porcentaje(meminfo)
    temp = _temperatura_cpu(termicas)
    return {
        "cpu": cpu,
        "ram": ram,
        "temp_c": temp,
        "ok": any(v is not None for v in (cpu, ram, temp)),
    }


# --- Ensamble ---

def collect_all(
    hermes: Path = HERMES_DEFAULT,
    repo: Path = REPO_ROOT,
    now: Optional[datetime] = None,
    runner: Optional[Callable[[str, bool], str]] = None,
    day: Optional[str] = None,
    pc: Optional[dict] = None,
) -> dict:
    """Los bloques del panel + estado global derivado; `pc` es informativo."""
    now_aware = _now_aware(now)
    vigia = read_vigia(hermes)
    servicios = read_services(runner)
    cron = read_cron(hermes, since=now_aware - timedelta(hours=24))
    quota = read_quota(repo)
    cycle = read_cycle(repo, now=now_aware)
    cola = read_cola(hermes, day=day)
    pc_bloque = pc if pc is not None else read_pc()

    sin_datos = [
        nombre
        for nombre, bloque in (
            ("pipeline", cycle),
            ("cron", cron),
            ("quota", quota),
            ("cola", cola),
        )
        if not bloque["ok"]
    ]

    libres = sum(s["remaining"] for s in quota["slots"])
    fallos_cron = sum(b["failed"] for b in cron["runs"].values())
    servicios_caidos = [label for label, value in servicios.items() if value != "active"]

    if vigia["state"] is not None and vigia["state"] != "ONLINE":
        status = "CAÍDA"
    elif vigia["state"] is None or servicios_caidos or fallos_cron or quota["ok"] and libres == 0:
        status = "PRECAUCIÓN"
    else:
        status = "OK"

    return {
        "generated_at": now_aware.isoformat(timespec="seconds"),
        "global": {
            "status": status,
            "vigia": vigia["state"],
            "servicios": servicios,
            "blackouts": vigia["blackouts"],
            "sin_datos": sin_datos,
        },
        "pipeline": cycle,
        "cron": cron,
        "quota": quota,
        "reports": read_reports(hermes),
        "cola": cola,
        "pc": pc_bloque,
    }
