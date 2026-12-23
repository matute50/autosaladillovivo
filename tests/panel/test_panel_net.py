# -*- coding: utf-8 -*-
"""Tests del descubrimiento de hosts de escucha del panel (Task 1).

Todo acá es puro: ninguna prueba abre sockets ni depende de que ZeroTier esté
arriba en la máquina donde corre pytest.
"""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from utils.panel_net import (  # noqa: E402
    HOST_WILDCARD,
    IPS_LOOPBACK,
    descubrir_zerotier,
    hosts_a_escuchar,
    hosts_pendientes,
    ips_de_interfaces_zerotier,
)

# Recorte de la salida real de `ip -j -4 addr show` en el host (la interfaz
# ZeroTier real se llama zteywxcdhu y su operstate es UNKNOWN, no UP).
DIRS_IP = [
    {
        "ifindex": 1,
        "ifname": "lo",
        "flags": ["LOOPBACK", "UP", "LOWER_UP"],
        "operstate": "UNKNOWN",
        "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8, "scope": "host"}],
    },
    {
        "ifindex": 2,
        "ifname": "enp1s0",
        "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
        "operstate": "UP",
        "addr_info": [{"family": "inet", "local": "192.168.1.24", "prefixlen": 24, "broadcast": "192.168.1.255"}],
    },
    {
        "ifindex": 5,
        "ifname": "zteywxcdhu",
        "flags": ["BROADCAST", "MULTICAST", "UP", "LOWER_UP"],
        "operstate": "UNKNOWN",
        "addr_info": [{"family": "inet", "local": "10.174.202.145", "prefixlen": 24}],
    },
    {
        "ifindex": 7,
        "ifname": "docker0",
        "flags": ["BROADCAST", "MULTICAST", "UP"],
        "operstate": "DOWN",
        "addr_info": [{"family": "inet", "local": "172.17.0.1", "prefixlen": 16}],
    },
]


def test_ips_de_interfaces_zerotier():
    assert ips_de_interfaces_zerotier(DIRS_IP) == ["10.174.202.145"]


def test_descarta_enlaces_sin_ipv4():
    dirs = [{"ifindex": 9, "ifname": "ztabcd1234", "operstate": "DOWN", "addr_info": []}]
    assert ips_de_interfaces_zerotier(dirs) == []


def test_descubrir_zerotier_no_rompe_ante_error():
    def fuente_sin_comando():
        raise OSError("sin ip")

    assert descubrir_zerotier(fuente=fuente_sin_comando) == []
    assert descubrir_zerotier(fuente=lambda: "no es json") == []


def test_hosts_a_escuchar_default():
    assert hosts_a_escuchar(False, ["10.174.202.145"]) == [IPS_LOOPBACK, "10.174.202.145"]


def test_hosts_a_escuchar_sin_zerotier():
    assert hosts_a_escuchar(False, []) == [IPS_LOOPBACK]


def test_hosts_a_escuchar_lan_es_wildcard():
    assert hosts_a_escuchar(True, ["10.174.202.145"]) == [HOST_WILDCARD]


def test_hosts_a_escuchar_deduplica():
    assert hosts_a_escuchar(False, ["127.0.0.1", "10.174.202.145", "10.174.202.145"]) == [
        IPS_LOOPBACK,
        "10.174.202.145",
    ]


def test_hosts_pendientes():
    assert hosts_pendientes(["127.0.0.1"], ["127.0.0.1", "10.174.202.145"]) == ["10.174.202.145"]
    assert hosts_pendientes(["127.0.0.1", "10.174.202.145"], ["10.174.202.145"]) == []
