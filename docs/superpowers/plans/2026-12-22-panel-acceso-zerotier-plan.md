# Panel de estado sobre ZeroTier — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native) o superpowers:subagent-driven-development para implementar este plan tarea por tarea. Steps usan checkbox (`- [ ]`).

**Goal:** Que el panel de estado escuche a la vez en `127.0.0.1` y en la IP ZeroTier de la máquina, para abrirlo desde cualquier dispositivo propio en cualquier red.

**Architecture:** Un módulo puro (`utils/panel_net.py`) que descubre dónde debe escuchar el panel y decide la lista de hosts. `scripts/panel_estado.py` pasa de un `ThreadingHTTPServer` a un gestor de varios listeners en el mismo puerto, con reintento periódico si ZeroTier se levanta después.

**Tech Stack:** Python 3 stdlib (`http.server`, `subprocess`, `threading`, `json`), pytest. Sin dependencias nuevas.

**Spec:** `docs/superpowers/specs/2026-12-22-panel-acceso-zerotier-design.md`

## Global Constraints

- Solo stdlib: no Flask, no requests, ninguna dependencia nueva.
- El panel sigue siendo **solo lectura**: no corre jobs, no publica, no expone claves ni rutas de `.env`.
- No tocar pipeline, agentes del 9B, Supabase ni Next.js.
- Puerto default `8090`. Host loopback `127.0.0.1`. Wildcard `0.0.0.0`.
- Nombre de interfaz ZeroTier: prefijo `zt` (real: `zteywxcdhu`). `zerotier-cli` **no** se usa: requiere root.
- El servicio systemd (`~/.config/systemd/user/panel-estado.service`) mantiene el mismo `ExecStart`: el nuevo comportamiento es el default.
- Idioma del código y comentarios: español, consistente con `panel_estado.py` / `panel_facts.py`.

## Review Focus

- ZeroTier ausente o sin red unida (`ip` no muestra ninguna interfaz `zt`) → el panel arranca en loopback y sigue vivo. *(Task 1: `test_hosts_a_escuchar_sin_zerotier`)*
- `ip -j` ausente, tardando o devolviendo basura → el descubrimiento devuelve `[]` sin matar el server. *(Task 1: `test_descubrir_zerotier_no_rompe_ante_error`)*
- IP ZeroTier que aparece o cambia **después** del arranque → se agrega sin reiniciar el servicio. *(Task 3: `test_reintento_agrega_listener_cuando_vuelve_zerotier`)*
- Puerto ocupado en el host primario → `main` devuelve 1 (no queda un panel a medias). *(Task 2: `test_main_sin_zerotier_sigue_devolviendo_1_cuando_el_primario_esta_ocupado`)*
- `--lan` → un único listener `0.0.0.0`; no intentar binds que chocan entre wildcard y direcciones específicas. *(Task 1: `test_hosts_a_escuchar_lan_es_wildcard` + Task 2: `test_wildcard_no_duplica_listeners`)*
- Duplicados: si ZeroTier reportara `127.0.0.1` o la misma IP dos veces → un solo listener. *(Task 1: `test_hosts_a_escuchar_deduplica`)*

---

### Task 1: Descubrimiento y lista de hosts (puro)

**Files:**
- Create: `utils/panel_net.py`
- Test: `tests/panel/test_panel_net.py`

**Interfaces:**
- Produces:
  - `IPS_LOOPBACK = "127.0.0.1"`, `HOST_WILDCARD = "0.0.0.0"`, `PREFIJO_ZT = "zt"`
  - `ips_de_interfaces_zerotier(dirs: list[dict]) -> list[str]`
  - `salida_ip_json() -> str` (corre `ip -j -4 addr show`, `timeout=3`)
  - `descubrir_zerotier(fuente: Callable[[], str] = salida_ip_json) -> list[str]`
  - `hosts_a_escuchar(lan: bool, descubiertas: list[str]) -> list[str]`
  - `hosts_pendientes(bound: list[str], descubiertas: list[str]) -> list[str]`

- [ ] **Step 1: Escribir los tests fallidos** en `tests/panel/test_panel_net.py`, con estos casos y fixtures:
  - `test_ips_de_interfaces_zerotier`: fixture `DIRS_IP` recortada de la salida real (`lo`, `enp1s0` 192.168.1.24, `zteywxcdhu` 10.174.202.145, `docker0` 172.17.0.1) → `["10.174.202.145"]` (descarta `lo`, físicas y `docker0`).
  - `test_descarta_enlaces_sin_ipv4`: una interfaz `ztXXXX` sin `addr_info` → `[]`.
  - `test_descubrir_zerotier_no_rompe_ante_error`: `descubrir_zerotier(fuente=lambda: (_ for _ in ()).throw(OSError("sin ip"))) == []`, y también con fuente que devuelve `"no es json"` → `[]`.
  - `test_hosts_a_escuchar_default`: `hosts_a_escuchar(False, ["10.174.202.145"]) == ["127.0.0.1", "10.174.202.145"]`.
  - `test_hosts_a_escuchar_sin_zerotier`: `hosts_a_escuchar(False, []) == ["127.0.0.1"]`.
  - `test_hosts_a_escuchar_lan_es_wildcard`: `hosts_a_escuchar(True, ["10.174.202.145"]) == ["0.0.0.0"]`.
  - `test_hosts_a_escuchar_deduplica`: `hosts_a_escuchar(False, ["127.0.0.1", "10.174.202.145", "10.174.202.145"]) == ["127.0.0.1", "10.174.202.145"]`.
  - `test_hosts_pendientes`: `hosts_pendientes(["127.0.0.1"], ["127.0.0.1", "10.174.202.145"]) == ["10.174.202.145"]` y `hosts_pendientes(["127.0.0.1", "10.174.202.145"], ["10.174.202.145"]) == []`.

- [ ] **Step 2:** `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_net.py -q` → falla (módulo inexistente).
- [ ] **Step 3:** Implementar `utils/panel_net.py`. Firma de `descubrir_zerotier` como arriba; captura `(OSError, ValueError, subprocess.SubprocessError)` y devuelve `[]`. `ips_de_interfaces_zerotier` itera `dirs`, toma `ifname.startswith("zt")` y los `local` de `addr_info`, preservando el orden y descartando `HOST_WILDCARD`.
- [ ] **Step 4:** Reintentar el pytest → `8 passed`.
- [ ] **Step 5:** Commit `feat: panel net — descubrimiento de IPs ZeroTier y hosts de escucha`.

---

### Task 2: Varios listeners en el mismo puerto

**Files:**
- Modify: `scripts/panel_estado.py` (`main`, y un `PanelServers` nuevo; `make_server` se reutiliza sin cambio de firma)
- Test: `tests/panel/test_panel_estado.py` (agregar)

**Interfaces:**
- Consumes: `hosts_a_escuchar`, `descubrir_zerotier`, `IPS_LOOPBACK` de Task 1 (importarlos como nombres de módulo en `scripts/panel_estado.py`, para que el test pueda parchear `panel_estado.descubrir_zerotier`).
- Produces: `class PanelServers` con `__init__(self, port: int, state: PanelState, reports_dir: Optional[Path] = None)`, `abrir(hosts: list[str]) -> None`, `bound: list[str]`, `failed: list[tuple[str, str]]`, `servir() -> None`, `cerrar() -> None`.

- [ ] **Step 1: Tests fallidos** en `tests/panel/test_panel_estado.py`:
  - Helper `puerto_libre()` que reserva y libera un puerto efímero.
  - `test_dos_listeners_mismo_puerto`: `PanelServers(puerto, PanelState(provider))` + `abrir(["127.0.0.1", "127.0.0.2"])` → `bound == ["127.0.0.1", "127.0.0.2"]`, `failed == []`, y un GET a cada una responde 200 con `"Cabina de mando"`. (Usa `127.0.0.2`: stand-in determinista de la IP ZeroTier, mismo puerto.)
  - `test_bound_parcial_no_tumba_el_panel`: `abrir(["127.0.0.1", "240.0.0.1"])` → `bound == ["127.0.0.1"]`, `len(failed) == 1`, y el GET a loopback responde 200. (La dirección inválida da `OSError` — `EINVAL` o `EADDRNOTAVAIL`; el test afirma que quedó en `failed`, no el errno.)
  - `test_wildcard_no_duplica_listeners`: `abrir(hosts_a_escuchar(True, ["10.174.202.145"]))` → `bound == ["0.0.0.0"]`.
  - `test_main_sin_zerotier_sigue_devolviendo_1_cuando_el_primario_esta_ocupado`: monkeypatch `panel_estado.descubrir_zerotier` a `lambda: []` y puerto ocupado → `main([...]) == 1`.
- [ ] **Step 2:** `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel/test_panel_estado.py -q` → los 4 nuevos fallan.
- [ ] **Step 3:** Implementar `PanelServers`: guarda `port/state/reports_dir`; `abrir` llama `make_server(h, port, state, reports_dir)` por host, acumulando en `bound`/`failed` sin propagar `OSError`; `servir()` corre `serve_forever()` del primer listener en el hilo actual y los demás en hilos `daemon=True`; `cerrar()` hace `shutdown()` de todos.
- [ ] **Step 4:** Reescribir `main()`: `hosts = hosts_a_escuchar(args.lan, descubrir_zerotier())`; `PanelServers.abrir(hosts)`; **si `hosts[0]` (el primario) no quedó en `bound`, imprimir el error y `return 1`**; imprimir un `print` por cada host escuchado y uno por cada fallo; `servir()`; `finally: cerrar()`. Actualizar el `--help` de `--lan` a "escuchar en 0.0.0.0 (cubre ZeroTier y la red de casa)".
- [ ] **Step 5:** `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel -q` → `44 passed` (32 previos + 8 de Task 1 + 4 nuevos).
- [ ] **Step 6:** Commit `feat: panel estado — multiple listeners (loopback + ZeroTier) en el mismo puerto`.

---

### Task 3: Reintento cuando ZeroTier se levanta después

**Files:**
- Modify: `scripts/panel_estado.py`
- Test: `tests/panel/test_panel_estado.py`

**Interfaces:**
- Consumes: `hosts_pendientes` (Task 1), `PanelServers` (Task 2).
- Produces: `reintentar_zerotier(servers: PanelServers, cada_s: float, fuente: Callable[[], list[str]], detener: threading.Event) -> None`

- [ ] **Step 1: Test fallido** `test_reintento_agrega_listener_cuando_vuelve_zerotier`: `PanelServers` en puerto libre con `abrir(["127.0.0.1"])`; `fuente` que devuelve `[]` la primera vez y `["127.0.0.2"]` después, levantando `detener` en esa segunda llamada; correr `reintentar_zerotier(..., cada_s=0.05, ...)` en un hilo, `join(3)`, y afirmar `"127.0.0.2" in servers.bound` y que el GET a esa dirección responde 200.
- [ ] **Step 2:** Confirmar que falla.
- [ ] **Step 3:** Implementar `reintentar_zerotier`: `while not detener.wait(cada_s): pendientes = hosts_pendientes(servers.bound, fuente()); if pendientes: servers.abrir(pendientes)`.
- [ ] **Step 4:** En `main`, arrancar el reintento solo si `not args.lan` y `IPS_LOOPBACK in servers.bound`: `threading.Thread(target=..., daemon=True).start()`.
- [ ] **Step 5:** `env -u PYTHONPATH .venv/bin/python -m pytest tests/panel -q` → `45 passed`.
- [ ] **Step 6:** Commit `feat: panel estado — reintento de escucha ZeroTier cada 60 s`.

---

### Task 4: Runbook y verificación en vivo

**Files:**
- Modify: `README.md` (sección del panel)
- Modify: `scripts/panel_estado.py` solo si la verificación en vivo pide ajustar el texto del `print`

- [ ] **Step 1:** `pytest tests/panel -q` y `./scripts/run_tests.sh --python` → gate verde (539 + nuevos).
- [ ] **Step 2:** `systemctl --user restart panel-estado.service` y verificar con `ss -ltnp | grep 8090` que haya **dos** listeners (`127.0.0.1:8090` e `10.174.202.145:8090`).
- [ ] **Step 3:** `curl -s http://10.174.202.145:8090/api/state` → 200 con los 6 bloques; `curl -s http://127.0.0.1:8090/` → 200; `curl -s -o /dev/null -w "%{http_code}" http://10.174.202.145:8090/reports/../../.env` → 404 (la whitelist sigue valiendo desde la red virtual).
- [ ] **Step 4:** README: cómo abrir desde el celular (instalar app ZeroTier, unirse a la red `saladillo vivo`, **autorizar el dispositivo en my.zerotier.com** porque la red es `PRIVATE`), la URL `http://10.174.202.145:8090`, límite del plan gratuito (10 dispositivos), y qué hacer si el panel no contesta por ZeroTier (`ip -4 addr | grep zt`, `journalctl --user -u panel-estado`).
- [ ] **Step 5:** Commit `docs: panel estado — acceso por ZeroTier desde dispositivos propios`.
