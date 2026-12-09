# Diagnóstico: caídas `-15` de workers cron (SIGTERM)

**Veredicto (2026-12-08, cerrado):** los `-15` de los workers cron NO los provoca el cierre de la TUI. Son **reboots de la máquina**. Ningún cambio de código es necesario.

## Evidencia
1. **Código (Hermes v0.23.6):** `GatewayClient.kill()` en `apps/shared/src/node/gateway-client.ts:~1014` es **detach only** — cierra el WebSocket y no envía ninguna señal al gateway. El string `[tui-parent] ... → killing gateway` en `~/.hermes/logs/tui_gateway_crash.log` es wording heredado del lifecycle; la línea siguiente siempre dice `GatewayClient.kill reason=graceful-exit-cleanup (detach only)`.
2. **Experimento natural 2026-12-08:** ≥6 cierres de TUI entre 17:29 y 18:42 (`tui_gateway_crash.log`) sin efecto en el gateway — MainPID 1599 estable desde el boot 14:19, TODAS las ejecuciones cron 14:00–18:30 `completed`, 0 adopciones post-boot (`journalctl --user -u hermes-gateway` grep 'adopting this execution' = 0).
3. **Reboots:** `journalctl --list-boots` = 8 boots en 3 días (12-05 11:55/20:54/22:16, 12-07 09:32/12:46, 12-08 12:01/12:16/14:19). Secuencia capturada: logind `The system will reboot now!` 12:00:56 → gateway `Shutdown context: signal=SIGTERM under_systemd=yes supervisor=systemd` → cron worker `exited with status -15` 12:00:57. Sin rastro de `reboot` en bash_history ni en unattended-upgrades → reboots manuales/vía GUI.

## Comportamiento esperado y recuperación
- systemd **no puede** mantener procesos vivos a través de un reboot. Unit del gateway: `KillMode=mixed`, `KillSignal=SIGTERM`, `TimeoutStopSec=70`; el gateway propaga SIGTERM a sus workers cron ~1 s después de recibirlo.
- La recuperación por adopción funciona como está diseñada: la ejecución interrumpida queda `unknown` en `~/.hermes/cron/executions.db` (tabla `executions`), `cron_incidents` abre un incidente (failure_type `unknown`) y se **auto-resuelve** cuando la corrida siguiente completa (ej. 1334f9ec099e abierto 12-07 09:32 → cerrado 12-08 09:32; e105e87ef1b8 cerrado 12-08 12:32 tras el run de las 12:30). El pipeline es idempotente (dedup editorial), así que una corrida interrumpida no publica duplicados.

## Qué hacer ante cada caso
- **Antes de un reboot manual:** correr `~/.hermes/scripts/reboot-safe-check.sh` (exit 0 = ventana segura, 2 = esperá, 1 = no reiniciar).
- **Si aparece un -15 sin reboot en el historial** (`journalctl --list-boots` no lo cubre): ahí sí abre systematic-debugging — buscar en `tui_gateway_crash.log` una línea kill que NO diga `(detach only)` y en el journal `under_systemd=no` (gateway huérfano levantado por una TUI antigua).
- **No tocar** `KillMode`/`TimeoutStopSec` de la unit: el diseño actual + adopción + auto-resolución es correcto.

## Dónde mirar (queries útiles)
```bash
journalctl --list-boots | tail -6
journalctl --user -u hermes-gateway --since today | grep -E 'SIGTERM|exited with status -15|adopting this execution'
sqlite3 ~/.hermes/cron/executions.db "SELECT job_id,status,claimed_at,finished_at FROM executions WHERE status IN ('unknown','failed') ORDER BY rowid DESC LIMIT 10;"
sqlite3 ~/.hermes/cron/executions.db "SELECT job_id,state,failure_type,first_seen_at,closed_at FROM cron_incidents ORDER BY first_seen_at DESC LIMIT 10;"
```
