# Alertas selectivas a Telegram (patrón watchdog + failure_deliver)

Implementado 2026-12-08 (docs/MEJORAS-2026-12-08.md ítem 7).

## Cómo funciona
- Los jobs cron operativos usan `deliver: local` (éxitos silenciados) + `failure_deliver: telegram:2023348732` (DM "Matias").
- Jobs con la cobertura: saladillo-news-pipeline (e105e87ef1b8), gemini-keys-health (1334f9ec099e), gemini-keys-guardian (f335b96f20f2), cron-health-daily (f7a8b9c0d1e2), saladillo-db-purge (41c8cfda9309), freellmapi-autoupdate (d110f2fdd585), videos-loudness-semanal (a766a699998e), backup-restore-drill-mensual (8ed4ffe0c57f).
- Regla del exit code en scripts `no_agent`: 0 = todo bien (stdout vacío → nadie recibe nada); ≠0 → el notification engine manda el aviso al chat.

## Exit codes de los scripts de monitoreo (convención, no cambiantes a la ligera)
- `saladillo_pipeline.sh`: 1 = fallo real (skip horario = 0).
- `gemini_keys_guardian.sh`: 1 = keys MUERTAS o .env ilegible; 0 = todo OK o cuota agotada 🟡 (el rotador las salta solo).
- `gemini_keys_health.py`: 1 = 0/N keys vivas o sin .env.
- `cron_health_check.sh`: digest — reporte completo SIEMPRE a `~/.hermes/cron/output/cron-health-daily/`; stdout SOLO digest compacto y exit 1 si hay problemas (incidentes abiertos, scripts rotos/no ejecutables, racha de fallos ≥2 de un job, systemd `freellmapi` caído, HTTP :3001 sin respuesta, RAM disponible <10% o <1 GB).

## Dato de realidad (verificado 2026-12-08)
FreeLLMAPI **ya no es contenedor Docker** (`freellmapi-freellmapi-1` ya no existe; `docker ps` está vacío). Es la unidad systemd `freellmapi.service` (node, puerto 3001, 401 sin token = sano). El health-check monitorea systemd + sonda HTTP, no docker.

## Verificación de una alerta
`hermes cron runs <job_id>` muestra la corrida fallida con stdout; `~/.hermes/logs/agent.log` registra `delivered to telegram:<chat> ... message_id=N`. Prueba de 2026-12-08: mensaje_id=137 llegó al DM.

## Anti-spam
Si un job fallara de forma sostenida (p. ej. pipeline caído varias veces por día), manda 1 aviso por corrida. Si spamea, quitarle `failure_deliver` y dejar que solo el digest diario de cron-health-daily lo reporte (streak ≥2).