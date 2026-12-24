# -*- coding: utf-8 -*-
"""Tests de los recolectores de hechos del panel de estado (Task 1).

Cada test fija una fuente real: archivos de ~/.hermes y data/ replicados en tmp_path.
Ningún recolector puede lanza excepción ni devolver None cuando la fuente falta.
"""
import json
import os
import sqlite3
from datetime import datetime as dt, timezone

from utils.panel_facts import (
    collect_all,
    read_cola,
    read_cron,
    read_cycle,
    read_pc,
    read_quota,
    read_reports,
    read_services,
    read_vigia,
)

JOBS = [
    {"id": "e105e87ef1b8", "name": "saladillo-news-pipeline", "enabled": True},
    {"id": "ea8ce5095487", "name": "nueveb-secretario-hablado", "enabled": False},
]

CYCLE_OK = {
    "execution_id": 1,
    "start_time": "2026-12-22T22:01:04.693147",
    "end_time": "2026-12-22T22:01:41.482769",
    "duration_seconds": 36.789622,
    "scraped_count": 0,
    "drafts_saved_to_db": 1,
    "ai_modified_count": 0,
    "audios_generated_count": 0,
    "slides_generated_count": 0,
    "db_updated_with_ai_audio_slide": 0,
    "published_count": 0,
    "success_rate": 100.0,
    "timestamp": "2026-12-22T22:01:41.482769",
}


def make_hermes(tmp_path, *, vigia="ONLINE", jobs=JOBS, executions=(), reports=(), cola=None):
    """Árbol ~/.hermes de prueba."""
    hermes = tmp_path / "hermes"
    (hermes / "cache").mkdir(parents=True, exist_ok=True)
    (hermes / "cron").mkdir(parents=True, exist_ok=True)
    (hermes / "reports").mkdir(parents=True, exist_ok=True)
    if vigia is not None:
        (hermes / "cache" / "vigia_state").write_text(vigia)
        (hermes / "cache" / "vigia_blackouts.log").write_text(
            "2026-12-15T21:37:00 DOWN\n2026-12-16T07:05:00 UP\n"
        )
    if jobs is not None:
        (hermes / "cron" / "jobs.json").write_text(
            json.dumps({"jobs": jobs, "updated_at": "2026-12-22T22:00:00"})
        )
    if executions:
        con = sqlite3.connect(hermes / "cron" / "executions.db")
        con.execute(
            "CREATE TABLE executions (job_id TEXT, status TEXT, model TEXT, session_id TEXT,"
            " started_at TEXT, finished_at TEXT, outcome TEXT, duration REAL, error TEXT)"
        )
        con.executemany(
            "INSERT INTO executions (job_id, status, finished_at) VALUES (?, ?, ?)", executions
        )
        con.commit()
        con.close()
    for name in reports:
        (hermes / "reports" / name).write_text(f"# {name}\n")
    if cola is not None:
        (hermes / "cache" / "cola_9b").mkdir(parents=True, exist_ok=True)
        (hermes / "cache" / "cola_9b" / "queue-2026-12-22.json").write_text(json.dumps(cola))
    return hermes


def make_repo(tmp_path, *, quota=None, cycle=None):
    """Árbol ~/saladillo-vivo-pro de prueba (solo data/)."""
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True, exist_ok=True)
    if quota is not None:
        (repo / "data" / "gemini_quota_state.json").write_text(json.dumps(quota))
    if cycle is not None:
        (repo / "data" / "cycle_summary.json").write_text(json.dumps(cycle))
    return repo


# --- vigía ---

def test_read_vigia_online_con_blackouts(tmp_path):
    r = read_vigia(make_hermes(tmp_path))
    assert r["ok"] is True
    assert r["state"] == "ONLINE"
    assert r["blackouts"][-1] == "2026-12-16T07:05:00 UP"


def test_read_vigia_archivo_faltante(tmp_path):
    r = read_vigia(make_hermes(tmp_path, vigia=None))
    assert r["ok"] is False
    assert r["state"] is None


# --- servicios ---

def test_read_services_runner_timeout_devuelve_interrogacion():
    def runner(unit, user):
        raise OSError("systemctl no responde")

    r = read_services(runner=runner)
    assert r["openset-llm(9B)"] == "?"
    assert r["freellmapi"] == "?"


def test_read_services_runner_inactivo_devuelve_valor_crudo():
    r = read_services(runner=lambda unit, user: "inactive")
    assert r["openset-llm(9B)"] == "inactive"
    assert r["freellmapi"] == "inactive"


# --- cron 24h ---

def test_read_cron_cuenta_completados_y_fallados(tmp_path):
    hermes = make_hermes(
        tmp_path,
        executions=[
            ("e105e87ef1b8", "completed", "2026-12-22T11:00:00+00:00"),
            ("e105e87ef1b8", "failed", "2026-12-22T10:00:00+00:00"),
            ("ea8ce5095487", "completed", "2026-12-22T09:00:00+00:00"),
        ],
    )
    r = read_cron(hermes, since=dt(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
    assert r["ok"] is True
    assert r["jobs"] == 2
    assert r["runs"]["saladillo-news-pipeline"] == {"ok": 1, "failed": 1}
    assert r["runs"]["nueveb-secretario-hablado"]["ok"] == 1


def test_read_cron_ignora_ejecuciones_fuera_de_ventana(tmp_path):
    hermes = make_hermes(
        tmp_path,
        executions=[
            ("e105e87ef1b8", "completed", "2026-12-20T11:00:00+00:00"),
            ("e105e87ef1b8", "completed", "2026-12-22T11:00:00+00:00"),
        ],
    )
    r = read_cron(hermes, since=dt(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
    assert r["runs"]["saladillo-news-pipeline"] == {"ok": 1, "failed": 0}


def test_read_cron_sin_base_de_datos(tmp_path):
    r = read_cron(make_hermes(tmp_path, executions=()), since=dt(2026, 12, 21, 12, 0))
    assert r["ok"] is False
    assert r["runs"] == {}


# --- cuotas Gemini ---

def test_read_quota_slot_agotado_por_429(tmp_path):
    futuro = dt.now(timezone.utc).timestamp() + 3600
    repo = make_repo(
        tmp_path,
        quota={
            "slots": {
                "2": {"requests": 4, "day": "2026-12-22", "exhausted_until": 0.0},
                "12": {"requests": 10, "day": "2026-12-22", "exhausted_until": futuro},
            },
            "updated": "2026-12-22T20:32:39",
        },
    )
    r = read_quota(repo)
    assert r["ok"] is True
    assert r["limit"] == 10
    by_slot = {s["slot"]: s for s in r["slots"]}
    assert by_slot[2]["remaining"] == 6 and by_slot[2]["agotada"] is False
    assert by_slot[12]["agotada"] is True
    assert by_slot[12]["exhausted_until"] > 0


def test_read_quota_requests_no_negativos(tmp_path):
    repo = make_repo(
        tmp_path,
        quota={"slots": {"3": {"requests": 12, "day": "2026-12-22"}}, "updated": "t"},
    )
    r = read_quota(repo)
    assert r["slots"][0]["remaining"] == 0


def test_read_quota_archivo_faltante(tmp_path):
    r = read_quota(make_repo(tmp_path))
    assert r["ok"] is False
    assert r["slots"] == []


# --- ciclo del pipeline ---

def test_read_cycle_minutes_since(tmp_path):
    repo = make_repo(tmp_path, cycle=CYCLE_OK)
    r = read_cycle(repo, now=dt(2026, 12, 22, 22, 31, 41))
    assert r["ok"] is True
    assert r["drafts"] == 1
    assert r["published"] == 0
    assert r["minutes_since"] == 30.0


def test_read_cycle_duration_entero(tmp_path):
    repo = make_repo(tmp_path, cycle=CYCLE_OK)  # duration_seconds: 36.789622
    r = read_cycle(repo, now=dt(2026, 12, 22, 22, 31, 41))
    assert r["duration_s"] == 37  # 36.8 s redondea a 37 s: nunca decimales


def test_read_cycle_archivo_faltante(tmp_path):
    r = read_cycle(make_repo(tmp_path), now=dt(2026, 12, 22, 22, 31, 41))
    assert r["ok"] is False
    assert r["minutes_since"] is None


# --- reportes 9B ---

def test_read_reports_excluye_prefijos_no_whitelist(tmp_path):
    hermes = make_hermes(tmp_path, reports=["parte-2026-12-22.md", ".env", "otracosa.md"])
    nombres = [r["name"] for r in read_reports(hermes)]
    assert nombres == ["parte-2026-12-22.md"]


def test_read_reports_ordena_por_mtime_descendente(tmp_path):
    hermes = make_hermes(tmp_path, reports=["parte-2026-12-21.md", "parte-2026-12-22.md"])
    viejo = hermes / "reports" / "parte-2026-12-21.md"
    nuevo = hermes / "reports" / "parte-2026-12-22.md"
    os.utime(viejo, (1_700_000_000, 1_700_000_000))
    os.utime(nuevo, (1_800_000_000, 1_800_000_000))
    r = read_reports(hermes)
    assert [x["name"] for x in r] == ["parte-2026-12-22.md", "parte-2026-12-21.md"]
    assert r[0]["ext"] == ".md" and r[0]["kind"] == "parte"


# --- cola 9B ---

def test_read_cola_archivo_del_dia(tmp_path):
    hermes = make_hermes(
        tmp_path,
        cola={"generated": "2026-12-22T21:40:00", "items": [{"t": 1}, {"t": 2}, {"t": 3}]},
    )
    r = read_cola(hermes, day="2026-12-22")
    assert r["ok"] is True
    assert r["pending"] == 3
    assert r["generated"] == "2026-12-22T21:40:00"


def test_read_cola_sin_archivo(tmp_path):
    r = read_cola(make_hermes(tmp_path), day="2026-12-22")
    assert r["ok"] is False
    assert r["pending"] == 0


# --- PC ---

def make_pc(tmp_path, *, meminfo_text=None, zones=None):
    """meminfo: archivo con contenido dado; zones: {nombre: (type, temp_text_o_None)}."""
    pc_dir = tmp_path / "pc"
    pc_dir.mkdir()
    if meminfo_text is not None:
        (pc_dir / "meminfo").write_text(meminfo_text)
    termicas = pc_dir / "thermal"
    termicas.mkdir()
    for nombre, (ztype, temp) in (zones or {}).items():
        zona = termicas / nombre
        zona.mkdir()
        (zona / "type").write_text(ztype)
        if temp is not None:
            (zona / "temp").write_text(temp)
    return pc_dir / "meminfo", termicas


LECTURAS_CPU = ([100, 0, 50, 800, 10, 0, 0, 0, 0, 0], [150, 0, 75, 1200, 15, 0, 0, 0, 0, 0])
# d_total = 480, d_idle = 405 → busy 75/480 → 15.6 % → redondea a 16


def test_read_pc_cpu_ram_y_temperatura(tmp_path):
    meminfo, termicas = make_pc(
        tmp_path,
        meminfo_text="MemTotal:  16000 kB\nMemFree:  1000 kB\nMemAvailable:  4000 kB\n",
        zones={"thermal_zone0": ("acpitz", "27800"), "thermal_zone1": ("x86_pkg_temp", "67400")},
    )
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["ok"] is True
    assert r["cpu"] == 16 and r["ram"] == 75 and r["temp_c"] == 67


def test_read_pc_sin_x86_pkg_temp_no_inventa(tmp_path):
    meminfo, termicas = make_pc(tmp_path, zones={"thermal_zone0": ("acpitz", "27800")})
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["temp_c"] is None and r["ok"] is True


def test_read_pc_sensor_sin_temp_lectura(tmp_path):
    meminfo, termicas = make_pc(tmp_path, zones={"thermal_zone0": ("x86_pkg_temp", None)})
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["temp_c"] is None


def test_read_pc_meminfo_sin_memavailable(tmp_path):
    meminfo, termicas = make_pc(tmp_path, meminfo_text="MemTotal:  16000 kB\nMemFree:  1000 kB\n")
    r = read_pc(lecturas=LECTURAS_CPU, meminfo=meminfo, termicas=termicas)
    assert r["ram"] is None


def test_read_pc_delta_cpu_invalido_nunca_negativo(tmp_path):
    meminfo, termicas = make_pc(
        tmp_path, meminfo_text="MemTotal:  16000 kB\nMemAvailable:  4000 kB\n"
    )
    r = read_pc(lecturas=(LECTURAS_CPU[0], LECTURAS_CPU[0]), meminfo=meminfo, termicas=termicas)
    assert r["cpu"] is None


def test_read_pc_todo_faltante_sin_excepcion(tmp_path):
    r = read_pc(
        lecturas=(LECTURAS_CPU[0], LECTURAS_CPU[0]),
        meminfo=tmp_path / "noexiste",
        termicas=tmp_path / "tampoco",
    )
    assert r["ram"] is None and r["temp_c"] is None and r["cpu"] is None
    assert r["ok"] is False


# --- ensamble ---

PC_CANNED = {"cpu": 42, "ram": 63, "temp_c": 67, "ok": True}


def test_collect_all_sin_fuentes_nunca_none(tmp_path):
    vacio = tmp_path / "nada"
    vacio.mkdir()
    st = collect_all(vacio, vacio, now=dt(2026, 12, 22, 12, 0), runner=lambda u, s: "inactive", pc=PC_CANNED)
    for k in ("global", "pipeline", "cron", "quota", "reports", "cola", "pc"):
        assert st[k] is not None
    assert st["global"]["sin_datos"] == ["pipeline", "cron", "quota", "cola"]
    assert st["global"]["status"] == "PRECAUCIÓN"
    assert st["generated_at"]


def test_collect_all_agrega_bloque_pc(tmp_path):
    hermes = make_hermes(
        tmp_path,
        executions=[("e105e87ef1b8", "completed", "2026-12-22T11:00:00+00:00")],
        reports=["parte-2026-12-22.md"],
        cola={"generated": "2026-12-22T21:40:00", "items": []},
    )
    repo = make_repo(
        tmp_path,
        quota={"slots": {"2": {"requests": 4, "day": "2026-12-22"}}, "updated": "u"},
        cycle=CYCLE_OK,
    )
    st = collect_all(
        hermes,
        repo,
        now=dt(2026, 12, 22, 22, 31, 41),
        runner=lambda unit, user: "active",
        day="2026-12-22",
        pc=PC_CANNED,
    )
    assert st["pc"] == PC_CANNED
    assert "pc" not in st["global"]["sin_datos"]


def test_collect_all_pc_no_empuja_precaucion(tmp_path):
    hermes = make_hermes(
        tmp_path,
        executions=[("e105e87ef1b8", "completed", "2026-12-22T11:00:00+00:00")],
        reports=["parte-2026-12-22.md"],
        cola={"generated": "2026-12-22T21:40:00", "items": []},
    )
    repo = make_repo(
        tmp_path,
        quota={"slots": {"2": {"requests": 4, "day": "2026-12-22"}}, "updated": "u"},
        cycle=CYCLE_OK,
    )
    st = collect_all(
        hermes,
        repo,
        now=dt(2026, 12, 22, 22, 31, 41),
        runner=lambda unit, user: "active",
        day="2026-12-22",
        pc={"cpu": 99, "ram": 99, "temp_c": 95, "ok": True},
    )
    assert st["global"]["status"] == "OK"
    assert st["global"]["sin_datos"] == []


def test_collect_all_todo_online_status_ok(tmp_path):
    hermes = make_hermes(
        tmp_path,
        executions=[("e105e87ef1b8", "completed", "2026-12-22T11:00:00+00:00")],
        reports=["parte-2026-12-22.md"],
        cola={"generated": "2026-12-22T21:40:00", "items": []},
    )
    repo = make_repo(
        tmp_path,
        quota={"slots": {"2": {"requests": 4, "day": "2026-12-22"}}, "updated": "u"},
        cycle=CYCLE_OK,
    )
    st = collect_all(
        hermes,
        repo,
        now=dt(2026, 12, 22, 22, 31, 41),  # reloj local naive, como escribe cycle_summary.json
        runner=lambda unit, user: "active",
        day="2026-12-22",
        pc=PC_CANNED,
    )
    assert st["global"]["status"] == "OK"
    assert st["global"]["sin_datos"] == []
    assert st["global"]["vigia"] == "ONLINE"
    assert st["pipeline"]["minutes_since"] == 30.0
    assert st["reports"][0]["name"] == "parte-2026-12-22.md"
    assert st["pc"] == PC_CANNED
