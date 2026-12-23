# -*- coding: utf-8 -*-
"""Cabina de mando de Saladillo Vivo — servidor HTTP de solo lectura.

Puerto 8090 por default (el 8080 lo ocupa llama-server). Rutas:
  GET /             -> HTML
  GET /api/state    -> JSON con los 6 bloques
  GET /reports/X    -> X debe estar en la whitelist (prefijo + extensión) y existir
Nunca ejecuta jobs, nunca publica, nunca expone claves.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:  # permite correr `python scripts/panel_estado.py` desde cualquier cwd
    sys.path.insert(0, str(REPO_ROOT))

from utils.panel_facts import (
    HERMES_DEFAULT,
    REPORT_EXTS,
    REPORT_PREFIXES,
    collect_all,
)
from utils.panel_view import render

PUERTO_DEFAULT = 8090
TTL_ESTADO = 15.0


class PanelState:
    """Armado del estado con caché TTL, para no releer todo en cada request."""

    def __init__(self, provider: Callable[[], dict], ttl: float = TTL_ESTADO):
        self.provider = provider
        self.ttl = ttl
        self._cache: Optional[dict] = None
        self._ts = 0.0
        self._lock = threading.Lock()

    def get(self) -> dict:
        with self._lock:
            ahora = time.monotonic()
            if self._cache is None or (ahora - self._ts) > self.ttl:
                self._cache = self.provider()
                self._ts = ahora
            return self._cache


class PanelHandler(BaseHTTPRequestHandler):
    state: PanelState
    reports_dir: Path

    def log_request(self, code="-", size="-") -> None:
        # Log mínimo: solo errores (el refresco cada 30 s no inunda el journal).
        if isinstance(code, int) and code < 400:
            return
        super().log_request(code, size)

    def do_GET(self) -> None:
        if self.path == "/":
            self._responder(render(self.state.get()), "text/html; charset=utf-8")
        elif self.path == "/api/state":
            self._responder(json.dumps(self.state.get(), ensure_ascii=False),
                            "application/json; charset=utf-8")
        elif self.path.startswith("/reports/"):
            self._servir_reporte()
        else:
            self._error(404, "ruta inexistente")

    def _servir_reporte(self) -> None:
        nombre = unquote(self.path[len("/reports/"):])
        ruta = _ruta_reporte_segura(nombre, self.reports_dir)
        if ruta is None:
            self._error(404, "reporte no disponible")
            return
        try:
            datos = ruta.read_bytes()
        except OSError:
            self._error(404, "reporte no disponible")
            return
        self._responder(datos.decode("utf-8", "replace"), "text/plain; charset=utf-8")

    def _responder(self, cuerpo: str, tipo: str) -> None:
        bytes_ = cuerpo.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(bytes_)))
        self.end_headers()
        self.wfile.write(bytes_)

    def _error(self, codigo: int, mensaje: str) -> None:
        bytes_ = mensaje.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(bytes_)))
        self.end_headers()
        self.wfile.write(bytes_)


def _ruta_reporte_segura(nombre: str, reports_dir: Path) -> Optional[Path]:
    """Whitelist: prefijo permitido + extensión permitida + sin travesía de ruta."""
    if not nombre or "/" in nombre or ".." in nombre:
        return None
    if not nombre.startswith(REPORT_PREFIXES):
        return None
    if Path(nombre).suffix not in REPORT_EXTS:
        return None
    ruta = (reports_dir / nombre).resolve()
    if ruta.parent != reports_dir.resolve():
        return None
    return ruta if ruta.is_file() else None


def make_server(host: str, port: int, state: PanelState,
                reports_dir: Optional[Path] = None) -> ThreadingHTTPServer:
    class Handler(PanelHandler):
        pass

    Handler.state = state
    Handler.reports_dir = Path(reports_dir or (HERMES_DEFAULT / "reports"))
    return ThreadingHTTPServer((host, port), Handler)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Cabina de mando de Saladillo Vivo (solo lectura)")
    parser.add_argument("--port", type=int, default=PUERTO_DEFAULT)
    parser.add_argument("--lan", action="store_true",
                        help="escuchar en 0.0.0.0 para verlo desde el celular")
    args = parser.parse_args(argv)

    host = "0.0.0.0" if args.lan else "127.0.0.1"
    state = PanelState(collect_all)

    try:
        httpd = make_server(host, args.port, state)
    except OSError as exc:
        print(f"Puerto {args.port} ocupado o inhábil: {exc}", flush=True)
        return 1

    print(f"Panel de estado en http://{host}:{args.port} (solo lectura)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
