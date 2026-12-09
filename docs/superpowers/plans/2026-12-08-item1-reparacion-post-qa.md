# Plan Item 1 — Bucle de reparación post-QA-Final

**Fecha:** 2026-12-08 · **Protocolo:** fable-advisor determinista (spec a disco antes de codear) + TDD estricto por slice.

## Goal
Después de la auditoría QA-Final del pipeline, las filas publicadas con errores
reparables se reparan automáticamente (audio / slide / gancho / imagen), se
re-auditan, y el ciclo queda registrado con tope de reintentos. Hoy QA-Final
solo loguea los errores ("detecta pero no repara") y los scripts
`regenerate_recent_audio.py`, `regenerar_slides.py` y `backfill_gancho.py`
nadie los llama.

## Evidencia forense (verificada en el relevamiento 2026-12-08)
- ID 1378 "Necrológica Azpeitia": audio vacío + diapositiva vacío + cuerpo corto → QA-Final error, nunca reparado.
- ID 1376: título inglés + 464 palabras + imagen 80x80 → hoy la imagen queda cubierta por el fix del Item 4; título/cuerpo son Items 2/3.
- `orchestrator_agent.py:541-556`: el bloque QA-Final solo loguea `error_articles`.
- `orchestrator_agent.py:391-430`: las necrológicas omiten audio y slide A PROPÓSITO (`es_necrologica`) — QA las marca error y contaminan la métrica. Decidir eso es el Item 6, no este plan.
- `scripts/regenerate_recent_audio.py` es la receta de regeneración ya probada: audio (`process_article_audio` con `resolve_article_parts`) → `last_audio_duration` → slide con galería completa (`images_urls`, fallback `image_url`) → PATCH `audio_url` + `animation_duration = dur + 1` + `url_slide`.
- `scripts/backfill_gancho.py` es la receta del gancho: rewriter sobre texto publicado → gate (`rejected` / `looks_like_title_copy`) → PATCH solo `titulo_gancho_imagen`.
- `qa_agent.audit_published_article` produce issues con `field` ∈ {title, text, audio_url, url_slide, image_url}.

## Root causes
1. El bloque QA-Final no tiene fase de acción: log y chau.
2. Los regeneradores existen como scripts ad-hoc, sin interfaz invocable desde el pipeline.
3. No hay registro de reintentos → sin tope N, riesgo de ciclo infinito re-generando lo irreparable cada 30 min.
4. No hay separación errores reparables (audio/slide/imagen/gancho) vs editorialmente-pendientes (title/text = Items 2/3, necrológicas = Item 6).

## Diseño

### Nuevo módulo `agents/repair_agent.py`
- `plan_repairs(error_articles: List[Dict]) -> Dict[int, List[str]]` (puro):
  mapea issue-fields de severidad `error` a acciones: `audio_url→'audio'`,
  `url_slide→'slide'`, `image_url→'image'`. Orden canonical: `audio` antes que
  `slide` (el slide necesita el audio nuevo y su duración). `title`/`text` NO
  generan acción (queda para Items 2/3). Solo warnings → fuera.
- `RepairLedger`: contador persistente `data/repair_attempts.json`
  `{article_id: attempts}`; `can_attempt(id)` (max 3 por artículo),
  `register(id)`, tolerante a archivo corrupto (empieza limpio).
- `RepairLoop(storage, audio, slide, rewriter, qa, ledger)`:
  `run(error_articles) -> summary dict`:
  1. filtra necrológicas vía `es_noticia_necrologica(title)` (helper del
     scraper) — preservan la política implícita actual hasta el Item 6.
  2. cap `MAX_PER_CYCLE = 5` por ciclo.
  3. ledger: artículos con ≥3 intentos → skip y log.
  4. fetch fila completa por id (`id,title,text,meta_description,image_url,
     og_image_url,images_urls,audio_url,url_slide,titulo_gancho_imagen`).
  5. ejecuta acciones (misma receta que los scripts ya probados):
     - `audio`: `process_article_audio(..., narration_parts=resolve_article_parts(row))`
       → duración de `last_audio_duration`.
     - `slide`: `process_article_slide(..., image_urls=images_urls completos
       (fallback [image_url]), audio_duration=dur)`.
     - `gancho` (solo si el gancho está vacío o es copia del título):
       rewriter → descarta `rejected` y `looks_like_title_copy` → PATCH solo
       `titulo_gancho_imagen`.
     - `image`: `suggest_image_repair_candidates(row)` + `qa.auto_fix_image`
       (primera candidata ≠ actual).
  6. PATCH `audio_url` (+`animation_duration=dur+1`) y `url_slide` juntos.
  7. re-QA de la fila actualizada (`audit_published_article`) → queda en el
     summary (`still_error` con issues restantes).
  8. `ledger.register(id)` por cada artículo procesado.
  Kill-switch: `QA_REPAIR_ENABLED=0` desactiva el bucle.
- Necrológicas y no-reparables: log explícito "requiere decisión editorial".

### Wiring en `agents/orchestrator_agent.py`
- Método `_post_qa_repair(final_qa_report, storage)` llamado desde el bloque QA-Final
  (después del log de errores), protegido por try/except propio: un fallo del
  bucle jamás rompe el ciclo del pipeline.
- ~~`self.repair_loop` se construye perezosamente~~ **Ruling (Reviewer)**: se
  construye fresh por llamado — el `RepairLedger` lee `data/repair_attempts.json`
  fresco en cada ciclo y así nunca sub-cuenta intentos si el proceso corre
  varios ciclos. El constructor es trivial; no hay estado que valga cachear.

## Slices TDD
- **T1** `plan_repairs` puro (tests en `tests/test_repair_loop.py::TestPlanRepairs`).
- **T2** `RepairLedger` con `tmp_path` (persistencia, tope 3, archivo corrupto).
- **T3** `RepairLoop.run` con agentes fake + `requests` parcheado
  (orden audio→slide, PATCH correcto, gancho gate, skip necrológica, cap 5,
  ledger, re-QA, summary).
- **T4** wiring orquestador: `_post_qa_repair` con repair loop stub
  (llamado solo si errors>0, try/except, no rompe ciclo).

## Fuera de alcance (queda explicitamente afuera)
- Gate de idioma (Item 2) y gate duro de cuerpo (Item 3).
- Política editorial de necrológicas (Item 6) — este plan NO la decide.
- No tocar el contrato frontend `srcDoc`+`sandbox`.
- No relajar filtros de imágenes ni la pausa de 1s de la promo.

## Veredict Reviewer (fable-advisor · en frío · 2026-12-08)
```
REVIEWER VERDICT: Item 1 — bucle de reparación post-QA-Final
--------------------------------
Verdict:   PASS
Critical:  ninguna.
Important: (corregidos en el mismo pase)
  1. Slice T4 declarado en el spec y ausente del código: el hook estaba inline
     en vez del método `_post_qa_repair`. Implementado en
     agents/orchestrator_agent.py:614 + 4 tests wiring (solo-errors>0,
     errors==0, fallo del loop no rompe ciclo).
  2. agents/repair_agent.py RepairLedger usaba path.parent sin garantizar
     pathlib: crash con el str que pasa el orchestrator. Test RED primero
     (TestRepairLedgerPathTypes), fix Path(path) después.
Minor:
  1. agents/repair_agent.py:174 `_repair_audio(row, actions)` — parámetro
     `actions` muerto.
  2. summary['details'] solo registra still_error; los skip por necro/max
     quedan solo en el log (decisión: achicar el JSON del cycle report).
  3. Orden del filtro cap: el spec numeraba cap(2) antes que ledger(3); la
     implementación filtra ledger antes de capotear (cap aplicado a candidatos
     realmente reparables — semántica igual o mejor).
Justif:  Releí el diff completo de cero contra el spec verbatim; verifiqué
  contra fuente primaria el gate looks_like_title_copy (idéntico a
  scripts/backfill_gancho.py:53-57), las claves de rewrite_article,
  get_headers(False) (Content-Type json OK para PATCH) y las firmas
  tono: Optional[str]=None de audio/slide. Suite real: 406 passed
  (29 nuevos). GET read-only a Supabase confirmó que todas las columnas de
  _FETCH_FIELDS existen (200). Preservaciones intactas: srcDoc+sandbox,
  filtros de imagen (reusa gates del Item 4), pausa 1 s de la promo (va
  dentro de process_article_audio, sin tocar). Sin re-publicación: solo
  PATCH a filas ya publicadas. Sin CLI spawneada (NO_CLI_AVAILABLE →
  protocolo determinista; cero modelos pagos).
--------------------------------
```
