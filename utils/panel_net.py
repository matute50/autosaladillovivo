# -*- coding: utf-8 -*-
"""Dónde debe escuchar el panel de estado: loopback + la red ZeroTier.

Puro por diseño: el descubrimiento se apoya en `ip -j -4 addr show` (no en
`zerotier-cli`, que exige root y el panel corre como servicio de usuario) y
ninguna función de este módulo abre sockets.
"""
from __future__ import annotations

import json
import subprocess
from typing import Callable

IPS_LOOPBACK = "127.0.0.1"
HOST_WILDCARD = "0.0.0.0"
PREFIJO_ZT = "zt"


def ips_de_interfaces_zerotier(dirs: list[dict]) -> list[str]:
    """IPs IPv4 de las interfaces ZeroTier (nombre con prefijo `zt`), en orden y sin duplicados."""
    ips: list[str] = []
    for enlace in dirs:
        if not str(enlace.get("ifname", "")).startswith(PREFIJO_ZT):
            continue
        for addr in enlace.get("addr_info") or []:
            local = addr.get("local")
            if local and local != HOST_WILDCARD and local not in ips:
                ips.append(local)
    return ips


def salida_ip_json() -> str:
    """Salida JSON de `ip -j -4 addr show`, sin privilegios y con techo de 3 s."""
    proc = subprocess.run(
        ["ip", "-j", "-4", "addr", "show"],
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    )
    return proc.stdout


def descubrir_zerotier(fuente: Callable[[], str] = salida_ip_json) -> list[str]:
    """IPs ZeroTier disponibles. Cualquier fallo de la red virtual devuelve [] y no tira:
    el panel debe seguir vivo en loopback aunque ZeroTier no esté."""
    try:
        return ips_de_interfaces_zerotier(json.loads(fuente()))
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def hosts_a_escuchar(lan: bool, descubiertas: list[str]) -> list[str]:
    """Hosts del panel. El primero es el primario: si ese bind falla, el panel no arranca.

    `lan=True` es un único listener 0.0.0.0: ya cubre loopback, red de casa y ZeroTier,
    y abrir escuchas específicas encima chocaría con el wildcard.
    """
    if lan:
        return [HOST_WILDCARD]
    hosts = [IPS_LOOPBACK]
    for ip in descubiertas:
        if ip not in hosts:
            hosts.append(ip)
    return hosts


def hosts_pendientes(bound: list[str], descubiertas: list[str]) -> list[str]:
    """Qué falta abrir para cubrir las IPs descubiertas; lo usa el reintento periódico."""
    return [ip for ip in descubiertas if ip not in bound]
