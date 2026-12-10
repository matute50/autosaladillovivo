# Estado del sistema (generado)

> ⚠️ Documento **generado** el 2026-12-10 06:17 -03 por `scripts/generate_status.py`. No editar a mano: regenerar con `python3 scripts/generate_status.py`.

## Repositorio

- Rama: `main` — HEAD: 14d942c 2026-12-09 docs(status): regenerado con generate_status.py tras el release ken-burns + guardrails editoriales
- Working tree: 7 cambios sin commitear

Últimos 5 commits:

- `14d942c` 2026-12-09 — docs(status): regenerado con generate_status.py tras el release ken-burns + guardrails editoriales
- `57139c7` 2026-12-09 — feat(ai_rewriter): barrera editorial contra apodos deportivos ajenos y "saladillero"
- `7e0125f` 2026-12-09 — feat(ken-burns): movimiento único por foto, velocidad calibrada al segmento y dirección alterna
- `6a39fce` 2026-12-09 — feat(necrologicas): rotación del velador a 15 s por persona (era 4 s)
- `ab795d8` 2026-12-09 — feat(necrologicas): velador sin título, GIF al 100% del ancho, orden fecha/nombre/edad y tipografías ajustadas

## Cron (últimos 7 días)

| Job | Última corrida | Estado | OK/Fallidas 7d |
| :--- | :--- | :---: | :---: |
| saladillo-news-pipeline | 2026-12-10T06:01:00 | completed | 140/3 |
| freellmapi-autoupdate | 2026-12-10T04:00:58 | completed | 3/1 |
| cron-health-daily | 2026-12-10T06:00:59 | completed | 4/0 |
| gemini-keys-health | 2026-12-09T09:30:21 | completed | 2/1 |
| gemini-keys-guardian | 2026-12-09T07:00:21 | completed | 3/0 |
| hermes-skills-sync | 2026-12-09T07:15:20 | completed | 3/0 |
| saladillo-db-purge | 2026-12-10T05:00:58 | completed | 5/0 |
| reboot-safe-window | 2026-12-10T06:15:58 | completed | 334/0 |
| backup-restore-drill-mensual | — | sin ejecuciones | 0/0 |
| videos-loudness-semanal | — | sin ejecuciones | 0/0 |

Incidentes abiertos:

- `75fc336c22a9`: 6292e86d7b44 (script, último 2026-12-08T19:53:51)

## Plugins Hermes

- Habilitados (9): `google`, `hermes-mobile-app-connector`, `hermes-security`, `hindsight`, `panoptes`, `qqbot`, `superlocalmemory`, `superpowers/.hermes-plugin`, `weixin`
- Deshabilitados (3): `advanced-delegation`, `agent-importers`, `hermes-pulse`

## Sistema

- Disco `/`: 94 GB usados de 233 GB (40%)
- Gate de tests: `./scripts/run_tests.sh` (correr antes de cada commit; no forma parte de esta generación)

## Fuentes de verdad vigentes

- Backlog/decisiones: `docs/MEJORAS-2026-12-08.md`
- Planos y reviews: `docs/superpowers/`
- Operación del pipeline: skills `saladillo-vivo-pipeline-ops` y `saladillo-news-editorial-filter`
- Notas diarias: vault de Obsidian (`daily-notes/`)
