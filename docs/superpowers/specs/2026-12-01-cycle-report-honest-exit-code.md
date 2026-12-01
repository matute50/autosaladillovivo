# Spec — Reporte de ciclo honesto y código de salida (2026-12-01)

## Contexto

El pipeline de Saladillo Vivo se dispara **solo** desde el job Hermes
`saladillo-news-pipeline` (id `e105e87ef1b8`, `no_agent: true`, `*/30 * * * *`,
24/7). El runner `~/.hermes/scripts/saladillo_pipeline.sh` ejecuta
`complete_automation.py --once` y traduce el exit code a una línea de estado.

Hermes trata **cualquier** exit != 0 como incidente/alerta, así que el runner
mapea `2 → 0` (ciclo vacío = resultado normal) y deja el detalle en el log.
Eso solo funciona si el 2 que llega **describe el ciclo real**.

## Problema detectado (con evidencia)

Ciclo 08:01 del 2026-12-01 (job Hermes, `last_status: ok`):

- `~/.hermes/logs/pipeline.log` → `ℹ️ Ciclo vacío: ningún artículo nuevo para procesar.`
- Salida entregada por el cron (`cron/output/e105e87ef1b8/2026-12-01_08-01-55.md`) → `CICLO OK: noticias publicadas`
- `data/cycle_summary.json` → `start_time 2026-12-01T07:39:46` (resumen del **ciclo anterior**)

`execute_full_pipeline()` sale por `return True` en sus dos ramas vacías
(ningún scrap / scrap todo duplicado) **antes** de escribir
`data/cycle_summary.json`. `complete_automation.py --once` lee ese archivo para
decidir el exit code → lee el resumen viejo (`scraped 8`, `published 6`) y
reporta éxito.

Por qué importa con el 24/7: la mayor parte de los ciclos nocturnos están vacíos.
Con el bug, un scraper que deja de producir se reportaría como "publicado" para
siempre, heredando los números del último ciclo bueno.

## Diseño (fuente única de verdad)

Tres helpers puros a nivel de módulo en `agents/orchestrator_agent.py`:

- `build_cycle_report(start_time, **contadores)` → dict con las claves exactas
  que consume el entry point.
- `write_cycle_report(report, data_dir=DATA_DIR)` → escribe SIEMPRE, inclusive
  en ciclos vacíos (sobrescribe, nunca hereda).
- `semantic_exit_code(report, *, success=True)` → `1` fallo crítico,
  `2` sin noticias nuevas (incluye resumen ausente/vacío), `0` publicado.

Wiring:
1. Rama vacía A (sin scraping y sin borradores pendientes) → escribe reporte +
   `execution_count`/`last_execution` + `return True`.
2. Rama vacía B (scraping pero todo clasificado duplicado/actualización) → idem,
   con `scraped_count = len(scraped_articles)`.
3. Camino de éxito → mismo helper (reemplaza el dict inline).
4. `complete_automation.py --once` borra `cycle_summary.json` **antes** de correr
   (defensa: un crash no puede heredar números viejos) y usa
   `semantic_exit_code(summary, success=success)` en lugar de su propia lógica.

## Alternativas evaluadas

- **A. Arreglar solo el orquestador.** Cubre las ramas vacías pero deja la
  lógica de exit code duplicada en dos archivos; un crash seguiría leyendo el
  resumen viejo.
- **B. Arreglar solo el entry point** (comparar `start_time` del resumen con el
  arranque). Frágil: depende de relojes y no informa los contadores reales.
- **C. Ambas capas** (elegida): el orquestador siempre escribe su resumen y el
  entry point descarta el stale + delega la semántica al mismo helper.

## Edge cases tratados

- Resumen ausente (crash antes de escribir) → `2`, nunca éxito.
- `ai_modified == 0` → `success_rate = 100.0` (evita ZeroDivisionError).
- Borrado del resumen viejo: `OSError` se loguea y no aborta el ciclo.
- `execution_count`/`last_execution` incrementados en las tres rutas de salida
  (bookkeeping parejo). Verificado que la cadencia del modo daemon sale de
  `get_next_execution_time()` (franjas 30 min / 1 h / 3 h sobre `datetime.now()`),
  no de `last_execution`: este cambio no altera la cadencia.

## Verificación (ejecutada)

- TDD RED→GREEN: `tests/cycle/test_cycle_report.py` (9 tests) → 9 passed.
- Suite completa: `163 passed` (`pytest -q`).
- Runner en vivo 08:10:40 → `[2026-12-01 08:11:20] CICLO VACÍO: sin noticias
  nuevas (exit=2 del pipeline, no es error).` / `EXIT_RUNNER=0`, y
  `cycle_summary.json` escrito con `scraped_count: 0`, `published_count: 0`,
  `start_time: 2026-12-01T08:10:42` (resumen del propio ciclo).

## REVIEWER VERDICT: reporte de ciclo honesto + exit code 24/7

```
REVIEWER VERDICT: ciclo_summary.json / semantic_exit_code (Saladillo Vivo)
--------------------------------
Verdict:   PASS
Critical:  ninguno.
Important: (corregido en el mismo pase) las dos ramas vacías no incrementaban
           execution_count/last_execution de forma pareja; hoy las tres rutas de
           salida lo hacen. Se verificó contra agents/orchestrator_agent.py:148
           (get_next_execution_time) que la cadencia daemon no depende de esos
           contadores → sin regresión de scheduling.
Minor:     (1) success_rate = 100.0 en un ciclo vacío puede leerse como "todo
           bien"; el valor honesto es published_count = 0, que es lo que consume
           semantic_exit_code. (2) cycle_summary.json queda ausente durante la
           ventana que dura el ciclo; único consumidor es complete_automation.py
           (grep repo sin backups) → sin impacto. (3) La cadencia interna del
           modo daemon (30 min / 1 h / 3 h por franja) NO es 24/7 cada 30 min;
           el requisito 24/7 lo cumple el cron de Hermes, único disparador.
Justif:    El diff se leyó de cero contra git, los consumidores del resumen se
           verificaron con grep, la cadencia se verificó en el source, y la
           verificación es output real (9 + 163 tests y un ciclo en vivo).
--------------------------------
```
