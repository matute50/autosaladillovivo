# -*- coding: utf-8 -*-
"""Cabina de mando de Saladillo Vivo — servidor HTTP de solo lectura.

Puerto 8090 por default (el 8080 lo ocupa llama-server). Escucha en varios hosts del
mismo puerto: 127.0.0.1 (el propio PC) y las IPs ZeroTier (cualquier red propia).
`--lan` es el escape manual: un único listener 0.0.0.0.
Rutas:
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
from utils.panel_net import IPS_LOOPBACK, descubrir_zerotier, hosts_a_escuchar, hosts_pendientes
from utils.panel_view import render

PUERTO_DEFAULT = 8090
TTL_ESTADO = 15.0
REINTENTO_CADA_S = 60.0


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


class PanelServers:
    """Conjunto de escuchas del mismo puerto: loopback + IPs ZeroTier.

    `abrir` acumula éxitos y fallos en vez de propagar el OSError: ZeroTier puede no
    estar arriba y el panel tiene que quedar servido en loopback igual.
    """

    def __init__(self, port: int, state: PanelState, reports_dir: Optional[Path] = None):
        self.port = port
        self.state = state
        self.reports_dir = reports_dir
        self._servers: list[ThreadingHTTPServer] = []
        self._sirviendo = False
        self.failed: list[tuple[str, str]] = []

    @property
    def bound(self) -> list[str]:
        """Hosts efectivamente escuchando, en el orden en que se abrieron."""
        return [servidor.server_address[0] for servidor in self._servers]

    def abrir(self, hosts: list[str]) -> None:
        for host in hosts:
            if host in self.bound:
                continue
            try:
                servidor = make_server(host, self.port, self.state, self.reports_dir)
            except OSError as exc:
                if not any(h == host for h, _ in self.failed):
                    self.failed.append((host, str(exc)))
                continue
            self._servers.append(servidor)
            # El reintento puede abrir escuchas cuando el panel ya está sirviendo:
            # esas nacen directamente en su propio hilo daemon.
            if self._sirviendo:
                threading.Thread(target=servidor.serve_forever, daemon=True).start()

    def servir(self) -> None:
        """El primer listener atiende en el hilo actual; el resto, en hilos daemon."""
        if not self._servers:
            return
        self._sirviendo = True
        extras = self._servers[1:]
        hilos = [threading.Thread(target=s.serve_forever, daemon=True) for s in extras]
        for hilo in hilos:
            hilo.start()
        self._servers[0].serve_forever()

    def cerrar(self) -> None:
        """Apaga las escuchas.

        `shutdown()` solo es seguro en un listener que ya entró a `serve_forever()`: espera
        la señal de cierre y si nunca sirvió, bloquea para siempre. Los que solo se
        abrieron (el panel no arrancó, o el reintento los cerró) se cierran con
        `server_close()`, que libera el socket sin esperar nada.
        """
        for servidor in self._servers:
            if self._sirviendo:
                servidor.shutdown()
            else:
                servidor.server_close()


def reintentar_zerotier(
    servers: "PanelServers",
    cada_s: float,
    fuente: Callable[[], list[str]],
    detener: threading.Event,
) -> None:
    """Bucle que cada `cada_s` segundos pregunta por IPs ZeroTier y abre las que falten.

    `detener` corta el bucle limpiamente (lo usa main para apagar el hilo al salir).
    Idempotente: `servers.abrir` ignora hosts ya en `bound`.
    """
    while not detener.wait(cada_s):
        pendientes = hosts_pendientes(servers.bound, fuente())
        if pendientes:
            servers.abrir(pendientes)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Cabina de mando de Saladillo Vivo (solo lectura)")
    parser.add_argument("--port", type=int, default=PUERTO_DEFAULT)
    parser.add_argument("--lan", action="store_true",
                        help="escuchar en 0.0.0.0 (cubre ZeroTier y la red de casa)")
    args = parser.parse_args(argv)

    hosts = hosts_a_escuchar(args.lan, descubrir_zerotier())
    state = PanelState(collect_all)
    servers = PanelServers(args.port, state)
    servers.abrir(hosts)

    if hosts[0] not in servers.bound:
        detalle = servers.failed[0][1] if servers.failed else "sin listener"
        print(f"No se pudo abrir http://{hosts[0]}:{args.port}: {detalle}", flush=True)
        servers.cerrar()
        return 1

    for host in servers.bound:
        print(f"Panel de estado en http://{host}:{args.port} (solo lectura)", flush=True)
    for host, error in servers.failed:
        print(f"Sin escucha en {host}:{args.port}: {error}", flush=True)

    # El reintento solo tiene sentido sin --lan (un 0.0.0.0 ya cubre ZeroTier) y solo
    # si quedó el loopback escuchando (que es el primario).
    detener = threading.Event()
    hilos_reintento: list[threading.Thread] = []
    if not args.lan and IPS_LOOPBACK in servers.bound:
        hilo = threading.Thread(
            target=reintentar_zerotier,
            kwargs={"servers": servers, "cada_s": REINTENTO_CADA_S,
                   "fuente": descubrir_zerotier, "detener": detener},
            daemon=True,
        )
        hilos_reintento.append(hilo)
        hilo.start()

    try:
        servers.servir()
    except KeyboardInterrupt:
        pass
    finally:
        detener.set()
        for hilo in hilos_reintento:
            hilo.join(timeout=1)
        servers.cerrar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
