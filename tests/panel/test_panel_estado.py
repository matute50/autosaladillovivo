# -*- coding: utf-8 -*-
"""Tests del servidor del panel de estado (Task 3).

El server es de solo lectura: tres rutas, whitelist de reportes, caché TTL del estado y
fallo limpio cuando el puerto está ocupado.
"""
import json
import socket
import sys
import threading
from pathlib import Path

import pytest
from urllib.error import HTTPError
from urllib.request import urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel_estado import PanelState, make_server, main  # noqa: E402


class Provider:
    """Provider con contador de llamadas (para probar el TTL)."""

    def __init__(self, estado):
        self.estado = estado
        self.llamadas = 0

    def __call__(self):
        self.llamadas += 1
        return self.estado


ESTADO = {
    "generated_at": "2026-12-22T22:31:41-03:00",
    "global": {"status": "OK", "vigia": "ONLINE", "servicios": {}, "sin_datos": []},
    "pipeline": {"ok": True, "minutes_since": 30.0},
    "cron": {"jobs": 15, "runs": {}, "ok": True},
    "quota": {"limit": 10, "slots": [], "ok": True},
    "reports": [{"name": "parte-2026-12-22.md", "kind": "parte", "ext": ".md",
                 "mtime_iso": "2026-12-22T21:40:00"}],
    "cola": {"pending": 0, "ok": True},
}


@pytest.fixture
def servidor(tmp_path):
    reportes = tmp_path / "reports"
    reportes.mkdir()
    (reportes / "parte-2026-12-22.md").write_text("## parte del día\n")
    (reportes / ".env").write_text("GEMINI_API_KEY=<REDACTED>\n")

    provider = Provider(ESTADO)
    srv = make_server("127.0.0.1", 0, PanelState(provider), reports_dir=reportes)
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv, provider
    srv.shutdown()


def test_get_html_y_json(servidor):
    url, _, provider = servidor

    with urlopen(f"{url}/") as res:
        assert res.status == 200
        assert "text/html" in res.headers["Content-Type"]
        assert "Cabina de mando" in res.read().decode("utf-8")

    with urlopen(f"{url}/api/state") as res:
        assert res.status == 200
        data = json.loads(res.read().decode("utf-8"))
        assert data["global"]["status"] == "OK"
        assert data["pipeline"]["minutes_since"] == 30.0


def test_ruta_desconocida_es_404(servidor):
    url, _, _ = servidor
    with pytest.raises(HTTPError) as exc:
        urlopen(f"{url}/noexiste")
    assert exc.value.code == 404


def test_servir_reporte_whitelist_ok(servidor):
    url, _, _ = servidor
    with urlopen(f"{url}/reports/parte-2026-12-22.md") as res:
        assert res.status == 200
        assert "parte del día" in res.read().decode("utf-8")


def test_rechaza_travesia_de_ruta(servidor):
    url, _, _ = servidor
    with pytest.raises(HTTPError) as exc:
        urlopen(f"{url}/reports/../../.env")
    assert exc.value.code == 404


def test_rechaza_archivo_fuera_de_whitelist(servidor):
    url, _, _ = servidor
    with pytest.raises(HTTPError) as exc:
        urlopen(f"{url}/reports/.env")
    assert exc.value.code == 404


def test_cache_ttl_no_relee_el_mundo(servidor):
    url, _, provider = servidor
    for _ in range(4):
        with urlopen(f"{url}/api/state") as res:
            res.read()
    assert provider.llamadas == 1  # TTL de 15 s: un solo collect para 4 requests


def test_puerto_en_uso_no_rompe():
    bloqueo = socket.socket()
    bloqueo.bind(("127.0.0.1", 0))
    bloqueo.listen(1)
    puerto = bloqueo.getsockname()[1]
    try:
        assert main(["--port", str(puerto)]) == 1
    finally:
        bloqueo.close()
