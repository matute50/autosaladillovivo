# Backup integral con rotación — backup-daily.sh v2 (desde 2026-12-08)

## Qué es
Script `~/.hermes/scripts/backup-daily.sh` invocado por crontab de sistema a las `0 3 * * *`. Genera UN tar.gz diario por fecha con TODO lo no-regenerable del ecosistema.

## Cobertura (secciones del tar)
- `hermes/` → ~/.hermes: config.yaml, .env(.local), SOUL.md, MEMORY.md, USER.md, auth.json, .hermes_history, skills, cron, memories, plugins, plugin-data, desktop-plugins, hindsight, sessions, caches de modelos, scripts.
- `obsidian-vault/` → vault completo (`~/Documents/Obsidian Vault`, ~113 notas).
- `postgres/hindsight.dump` → `pg_dump -Fc` de la DB hindsight. Postgres vive en `~/.pg0` (instalación 18.1.0, instancia `hindsight`, puerto 5432, pg_hba solo scram). Credenciales leídas EN RUNTIME de `~/.pg0/instances/hindsight/instance.json` (nunca hardcodeadas). Clave de autenticación de la instancia: ahí mismo.
- `saladillo-vivo-pro/` → solo lo local no-versionado: `.env` + `data/` (news_local.db, audios, slides).
- `freellmapi/` → todo el árbol local MENOS `node_modules` y `.git` (código está en GitHub; HEAD queda en `system/repos.txt`).
- `system/` → crontab.txt, unidades systemd (freellmapi/host-tuning/network-recover de sistema + hermes-gateway/hermes-dashboard de usuario), pip freeze saladillo y hermes, npm ls freellmapi, HEADs+remotes de repos.
- `MANIFIESTO.md` → instructivo de restauración paso a paso desde cero.

## Salida y retención
- Local: `/home/matias/copia_de_seguridad/diarios/hermes_backup_YYYY-MM-DD.tar.gz` (+ `.sha256`), se conservan 7 días (find -mtime +7 -delete). `hermes_backup_latest.tar.gz` es symlink al del día.
- Offsite: `drive:hermes-backups/diarios/<YYYY-MM-DD>/` vía rclone; carpetas por fecha remotas >7 días se purgan.
- Tamaño real: ~489 MB / ~9500 entradas. Disk usage 7 días ≈ 3.5 GB.

## Diseño de verificación (probado 2026-12-08)
- El script cuenta errores por sección (`fail()`); sale exit 1 si pg_dump, verificación del tar o el upload a Drive fallan → cron lo reporta. exit 0 = todo OK.
- Guard: `tar -tzf` fallido o <400 entradas → error.
- Rotación probada con dummy de 13 días (borrado) y 2 días (conservado); purga remota probada con carpeta fake 2026-11-01 (borrada).

## Pitfalls
- `rclone lsd` NO soporta `--json` en la versión instalada → usar `rclone lsf --dirs-only` para la purga remota.
- pg_dump necesita scram: leer user/db/port/password de `~/.pg0/instances/hindsight/instance.json` con python en runtime.
- El upload completo demora 3-8 min; correrlo de noche (cron 03:00) y en background si se prueba de día.
- El backup contiene secretos en texto plano (.env, auth.json, .hermes_history con tokens). Decisión del usuario (2026-12-08): SIN cifrado del offsite (Drive = cuenta personal del usuario, riesgo aceptado).

## Drill mensual de restauración (desde 2026-12-08)
Script `~/.hermes/scripts/backup-restore-drill.sh` agendado como cron de Hermes `backup-restore-drill-mensual` (job `8ed4ffe0c57f`, `30 4 1 * *` BUE, no-agent). Simula una restauración REAL en sandbox: sha256 → extracción en `copia_de_seguridad/drill-test` → piezas críticas → restore de verdad del dump a DB temporal `drill_YYYYMMDD` del pg0 (y drop) → presencia offsite (soft) → limpieza. Exit 0 = "DRILL OK"; exit 1 alerta con la lista de problemas. Probado GREEN (backup 2026-12-08: 25 tablas restauradas) y RED (tar truncado → 11 errores detectados).

## Restauración (resumen; detalle en MANIFIESTO.md del tar)
1. Instalar SO base + clonar repos según `system/repos.txt`.
2. Hermes: instalador → copiar ~/.hermes desde `hermes/` (caches se regeneran).
3. pg0: crear instancia hindsight → `createdb hindsight; pg_restore -d hindsight postgres/hindsight.dump`.
4. Vault → `~/Documents/Obsidian Vault`.
5. Saladillo Vivo: restaurar `.env` + `data/`; `npm ci`; `pip install -r requirements.txt` (o `system/pip-saladillo.txt`).
6. crontab desde `system/crontab.txt`; unidades systemd a sus rutas; daemon-reload + enable.
