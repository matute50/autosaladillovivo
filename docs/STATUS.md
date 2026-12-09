# Estado del sistema (generado)

> ⚠️ Documento **generado** el 2026-12-09 09:31 -03 por `scripts/generate_status.py`. No editar a mano: regenerar con `python3 scripts/generate_status.py`.

## Repositorio

- Rama: `main` — HEAD: 6d135a8 2026-12-09 docs(mejoras): ítem 27 RESUELTO — auditoría de plugins sin uso y desactivación
- Working tree: 4 cambios sin commitear

Últimos 5 commits:

- `6d135a8` 2026-12-09 — docs(mejoras): ítem 27 RESUELTO — auditoría de plugins sin uso y desactivación
- `1d78e26` 2026-12-09 — docs(mejoras): ítem 26 RESUELTO — plugin autosaladillovivo eliminado de ~/.hermes/plugins (106 MB)
- `a1d6805` 2026-12-09 — docs(MEJORAS): cierra ítem 29 (higiene git: 22 tracked junk + 5 ramas fusionadas borradas, respaldadas con tags)
- `7bd4de6` 2026-12-09 — chore(repo): item 29 — elimina tracked junk (~21MB) + .gitignore
- `26d544b` 2026-12-09 — feat(ci): gate de tests unificado scripts/run_tests.sh (ítem 11)

## Cron (últimos 7 días)

| Job | Última corrida | Estado | OK/Fallidas 7d |
| :--- | :--- | :---: | :---: |
| saladillo-news-pipeline | 2026-12-09T09:30:22 | completed | 147/3 |
| freellmapi-autoupdate | 2026-12-09T04:00:20 | failed | 3/1 |
| cron-health-daily | 2026-12-09T06:00:21 | completed | 4/0 |
| gemini-keys-health | 2026-12-09T09:30:21 | running | 2/1 |
| gemini-keys-guardian | 2026-12-09T07:00:21 | completed | 4/0 |
| hermes-skills-sync | 2026-12-09T07:15:20 | completed | 4/0 |
| saladillo-db-purge | 2026-12-09T05:00:20 | completed | 4/0 |
| reboot-safe-window | 2026-12-09T09:30:21 | completed | 325/0 |
| backup-restore-drill-mensual | — | sin ejecuciones | 0/0 |
| videos-loudness-semanal | — | sin ejecuciones | 0/0 |

Incidentes abiertos:

- `freellmapi-autoupdate`: aee99648290b (script, último 2026-12-09T04:00:23)
- `75fc336c22a9`: 6292e86d7b44 (script, último 2026-12-08T19:53:51)

## Plugins Hermes

- Habilitados (6): `hermes-mobile-app-connector`, `hermes-security`, `hindsight`, `panoptes`, `superlocalmemory`, `superpowers/.hermes-plugin`
- Deshabilitados (3): `advanced-delegation`, `agent-importers`, `hermes-pulse`

## Sistema

- Disco `/`: 93 GB usados de 233 GB (40%)
- Gate de tests: `./scripts/run_tests.sh` (correr antes de cada commit; no forma parte de esta generación)

## Fuentes de verdad vigentes

- Backlog/decisiones: `docs/MEJORAS-2026-12-08.md`
- Planos y reviews: `docs/superpowers/`
- Operación del pipeline: skills `saladillo-vivo-pipeline-ops` y `saladillo-news-editorial-filter`
- Notas diarias: vault de Obsidian (`daily-notes/`)
