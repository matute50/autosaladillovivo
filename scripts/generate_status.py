#!/usr/bin/env python3
"""Genera docs/STATUS.md con el estado VIVO del sistema. No editar a mano.

Reemplaza a los viejos estado_actual.md / DRIFT_REPORT estáticos: al ser
regenerable desde datos reales (git, cron executions.db, disk, plugins),
no puede quedar obsoleto — se regenera y listo.

Uso:
    python3 scripts/generate_status.py [--executions N]   # N corridas por job (default 3)
"""
import argparse
import json
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HERMES = Path.home() / ".hermes"
OUT = REPO / "docs" / "STATUS.md"


def git(*args: str) -> str:
    r = subprocess.run(["git", "-C", str(REPO), *args],
                       capture_output=True, text=True)
    return r.stdout.strip()


def md_escape(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ")


def section_git() -> list[str]:
    branch = git("branch", "--show-current")
    head = git("log", "-1", "--format=%h %ad %s", "--date=short")
    dirty = [l for l in git("status", "--porcelain").splitlines() if l]
    lines = [
        "## Repositorio",
        "",
        f"- Rama: `{branch}` — HEAD: {md_escape(head)}",
        f"- Working tree: {'LIMPIO' if not dirty else f'{len(dirty)} cambios sin commitear'}",
        "",
        "Últimos 5 commits:",
        "",
    ]
    for l in git("log", "-5", "--format=- `%h` %ad — %s", "--date=short").splitlines():
        lines.append(l)
    return lines


def section_cron(exec_n: int) -> list[str]:
    jobs_path = HERMES / "cron" / "jobs.json"
    exec_db = HERMES / "cron" / "executions.db"
    lines = ["## Cron (últimos 7 días)", ""]
    if not jobs_path.exists() or not exec_db.exists():
        return lines + ["_(no se encontró ~/.hermes/cron/jobs.json o executions.db)_"]

    jobs_raw = json.loads(jobs_path.read_text())
    jobs = jobs_raw if isinstance(jobs_raw, list) else jobs_raw.get("jobs", [])
    names = {j.get("id"): j.get("name", j.get("id")) for j in jobs}

    con = sqlite3.connect(f"file:{exec_db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cutoff = datetime.now().astimezone() - timedelta(days=7)

    rows = [dict(r) for r in con.execute(
        "SELECT job_id, status, started_at, finished_at, error FROM executions "
        "ORDER BY claimed_at DESC LIMIT 500")]
    per_job: dict[str, list[dict]] = {}
    for r in rows:
        per_job.setdefault(r["job_id"], []).append(r)

    lines.append("| Job | Última corrida | Estado | OK/Fallidas 7d |")
    lines.append("| :--- | :--- | :---: | :---: |")
    for jid, name in names.items():
        runs = per_job.get(jid, [])[:exec_n]
        last = runs[0] if runs else None
        ok = sum(1 for r in per_job.get(jid, [])
                 if r["status"] == "completed" and _recent(r, cutoff))
        bad = sum(1 for r in per_job.get(jid, [])
                  if r["status"] in ("failed", "missed", "unknown") and _recent(r, cutoff))
        last_txt = md_escape((last.get("started_at") or "")[:19]) if last else "—"
        last_status = last["status"] if last else "sin ejecuciones"
        lines.append(f"| {md_escape(name)} | {last_txt} | {last_status} | {ok}/{bad} |")

    open_inc = list(con.execute(
        "SELECT job_id, error_sig, failure_type, last_seen_at FROM cron_incidents "
        "WHERE state NOT IN ('resolved','closed') ORDER BY last_seen_at DESC LIMIT 10"))
    lines.append("")
    if open_inc:
        lines.append("Incidentes abiertos:")
        lines.append("")
        for r in open_inc:
            name = names.get(r["job_id"], r["job_id"])
            lines.append(f"- `{name}`: {md_escape(r['error_sig'])[:120]} "
                         f"({r['failure_type']}, último {str(r['last_seen_at'])[:19]})")
    else:
        lines.append("Incidentes abiertos: **ninguno** ✅")
    con.close()
    return lines


def _parse(ts: str | None):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        return None


def _recent(r: dict, cutoff: datetime) -> bool:
    p = _parse(r["started_at"])
    return p is not None and p > cutoff


def section_plugins() -> list[str]:
    cfg = HERMES / "config.yaml"
    lines = ["## Plugins Hermes", ""]
    if not cfg.exists():
        return lines + ["_(no se encontró ~/.hermes/config.yaml)_"]
    enabled, disabled, current = [], [], None
    in_plugins = False
    for raw in cfg.read_text().splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        stripped = raw.strip()
        if indent == 0:
            in_plugins = stripped == "plugins:"
            current = None
            continue
        if not in_plugins:
            continue
        if stripped.endswith(":") and not stripped.startswith("- "):
            key = stripped[:-1]
            current = key if key in ("enabled", "disabled") else None
            continue
        if stripped.startswith("- ") and current:
            (enabled if current == "enabled" else disabled).append(stripped[2:])
    lines.append(f"- Habilitados ({len(enabled)}): " + ", ".join(f"`{p}`" for p in enabled))
    if disabled:
        lines.append(f"- Deshabilitados ({len(disabled)}): " + ", ".join(f"`{p}`" for p in disabled))
    return lines


def section_system() -> list[str]:
    u = shutil.disk_usage("/")
    lines = [
        "## Sistema",
        "",
        f"- Disco `/`: {u.used / 2**30:.0f} GB usados de {u.total / 2**30:.0f} GB ({u.used / u.total * 100:.0f}%)",
        "- Gate de tests: `./scripts/run_tests.sh` (correr antes de cada commit; no forma parte de esta generación)",
        "",
        "## Fuentes de verdad vigentes",
        "",
        "- Backlog/decisiones: `docs/MEJORAS-2026-12-08.md`",
        "- Planos y reviews: `docs/superpowers/`",
        "- Operación del pipeline: skills `saladillo-vivo-pipeline-ops` y `saladillo-news-editorial-filter`",
        "- Notas diarias: vault de Obsidian (`daily-notes/`)",
    ]
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executions", type=int, default=3, help="corridas mostradas por job")
    args = ap.parse_args()

    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    out = [
        "# Estado del sistema (generado)",
        "",
        f"> ⚠️ Documento **generado** el {now} por `scripts/generate_status.py`. "
        "No editar a mano: regenerar con `python3 scripts/generate_status.py`.",
        "",
    ]
    out += section_git() + [""]
    out += section_cron(args.executions) + [""]
    out += section_plugins() + [""]
    out += section_system() + [""]

    OUT.write_text("\n".join(out), encoding="utf-8")
    print(f"OK: {OUT} escrito ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
