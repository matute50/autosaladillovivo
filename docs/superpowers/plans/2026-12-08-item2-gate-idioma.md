# Item 2 — Gate de idioma (QA + reintento de reescritura en español)

**Fecha:** 2026-12-08 · **Prioridad:** P1 · **Lista:** `docs/MEJORAS-2026-12-08.md` ítem 2

## Problema forense

Ciclo 2026-12-08 publicó el ID 1376 con título en inglés ("What the Ticket Desk Can
Say to Everyone Standing", 464 palabras). La regla "Lenguaje obligatorio en español"
existe en la skill editorial pero **ninguna parte del ciclo desatendido la verifica**.

Root causes verificadas en código (2026-12-08):

1. `agents/ai_rewriter_agent.py::create_prompt` — las "5 directivas" del prompt no
   incluyen ninguna regla de idioma. El LLM puede echear el original en inglés.
   ⚠️ La numeración 1-5 está referenciada en comentarios del propio código
   ("regla 5 del prompt", barrera anti-medios) y en la skill
   `saladillo-news-editorial-filter` §7.2 → **no renumerar**; la regla de idioma va
   como preámbulo "IDIOMA (innegociable)".
2. `agents/ai_rewriter_agent.py::local_heuristic_fallback` — el camino silencioso:
   si todos los proveedores fallan, pasa el original crudo (clamp sólo recorta
   palabras). Original inglés → fila publicada en inglés.
3. `agents/qa_agent.py::audit_rewritten_article` / `audit_published_article` — no
   chequean idioma. Y el bloque QA-Paso3 del orchestrador (líneas ~371-381) sólo
   loguea: un `severity='error'` NO bloquea la publicación.
4. `agents/repair_agent.py::plan_repairs` — las filas con issues no reparablemente
   (title/text) desaparecen del plan sin registro: 1376 nunca aparece en ningún lado.

## Diseño

### A. Detector determinista (helper de `qa_agent.py`, capa módulo)
- `_EN_FUNCTION_WORDS`: frozenset de function words **inequívocamente** del inglés
  (the, what, when, where, who, with, from, they, their, this, that, these, those,
  there, will, would, could, should, have, has, had, are, was, were, been, being,
  does, did, not, but, and, for, about, into, between, during, before, after,
  without, everyone, everybody, someone, says, said, say, your, you, them, him,
  his, she, him, over, under, then, than, at, by, on, in, to, of… excluidas las
  ambigüas con español: as, it, may, can? — ver tests).
  Nota: "can" SÍ entra (el token solo "can" no es español rioplatense estándar;
  "el can" aparece como hits en contexto irrelevante y la densidad lo filtra).
- `_count_en_function_words(text) -> (hits, token_count)`: tokens =
  `[A-Za-zÁÉÍÓÚáéíóú]+` lowercasados (sin quitar acentos).
- `_is_non_spanish(text, kind)`:
  - `kind='title'`: hits ≥ 2 y densidad ≥ 0.25.
  - `kind='body'`: tokens ≥ 20 y densidad ≥ 0.10, o hits ≥ 8.
- Anti-falsos-positivos por diseño: sólo function words (no content words) →
  "River Plate", "streaming", "wifi", "Instagram", nombres propios y anglicismos
  de uso común pasan limpios. Cognados técnico-comerciales no están en la lista.
- **Heurística, no LLM**: determinista, testable, costo $0, no gasta cuota Gemini
  (regla "solo modelos free" + auditable en el verdict).

### B. Gate duro PRE-publicación (orquestador, PASO 3)
- `audit_rewritten_article` agrega `add_issue('idioma', 'error', ...)` por título,
  gancho y cuerpo detectados en inglés (field único `'idioma'`, mensaje con field
  y muestra).
- Nuevo método `_qa_paso3_audit_and_gate(modified_list)` en el orchestrador
  (extrae y mejora el bloque log-only existente):
  1. audit por artículo;
  2. si hay issue `idioma`: **UN** reintento
     `rewrite_article(art, force_espanol=True)` → `art.update(...)` → re-auditar;
  3. si sigue el issue `idioma`: **excluir de `modified_list`** (no se publica) +
     log `[QA-Paso3] 🚫 BLOQUEADO por idioma`.
  - El reintento es exactamente uno (no loop).
  - Resto de issues (warning u otros error) mantienen comportamiento actual:
    se publican con log. El bloqueo es SOLO por idioma → cambio quirúrgico.
- `rewrite_article(article_data, force_espanol=False)` → se propaga a
  `create_prompt(title, content, force_espanol=False)`:
  - preámbulo incondicional nuevo: "IDIOMA (innegociable): TODO el output en
    español bonaerense; si el original está en otro idioma, traducí con fidelidad
    absoluta a nombres, números y fechas." (no renumera las 5 directivas)
  - `force_espanol=True` suma una línea de reintento explícito.

### C. Post-publicación (QA-Final + RepairLoop)
- `audit_published_article` agrega issue `('idioma', 'error')` sobre `title`/`text`
  detectados en inglés → 1376-type filas aparecen en `error_articles` del ciclo.
- `RepairLoop.run` gana visibilidad nueva: filas severity error cuyo plan queda
  vacío → `summary['skipped_unreparable'] += 1` + log con los messages. Decisión:
  **no se auto-traducen filas publicadas** — title/text/audio/slide/gancho están
  acoplados; regenerar todo con traducción heurística es terreno del ítem 3 y
  arriesga incoherencia (audio en español sobre título traducido ad-hoc). Quedan
  marcadas para decisión editorial manual.

## Slices TDD

- **T1** `tests/test_language_gate.py`: detector puro — título inglés forense
  (1376), título/cuerpo español limpios, falsos positivos típicos (River Plate,
  streaming, Marca, nombres propios), cuerpo inglés denso, cuerpo corto mixto.
- **T2** Auditorías: `audit_rewritten_article` y `audit_published_article` emiten
  issue `idioma` severity error solo cuando corresponde.
- **T3** Rewriter: `create_prompt` incluye el preámbulo IDIOMA siempre; con
  `force_espanol=True` incluye la línea de reintento; `rewrite_article` propaga el
  flag (verificado patcheando `_call_provider` y leyendo el prompt recibido).
- **T4** Gate del orquestador: `_qa_paso3_audit_and_gate` con stubs — sin idioma
  no reintenta; con idioma y retry bueno queda; con retry malo queda excluido y
  logueado; el retry se llama EXACTAMENTE una vez. (Mismo patrón stub de Item 1 T4.)
- **T5** RepairLoop: fila error con issues no reparablemente →
  `skipped_unreparable` conta y loguea, sin gastar fetch ni ledger.

## Decisiones del Advisor (protocolo determinista, sin CLI)
1. Heurística de function words en vez de LLM (cuota, latencia, testabilidad).
2. Bloqueo pre-publicación SOLO por idioma; los demás issues no cambian de trato.
3. Un único reintento, con prompt reforzado; después, fuera.
4. No traducir filas ya publicadas automáticamente (ver §C).
5. No renumerar las 5 directivas del prompt (dependencias documentadas).
6. El flag `idioma` como field de issue permite filtrar por él en logs/QA sin
   romperse contra `plan_repairs` (que lo ignora a propósito).

## No-objetivos
- Item 3 (gate de longitud de cuerpo), item 6 (política de necrológicas),
  detección de portugués (fuente improbable; el frozenset es extensible).
- Nada toca el contrato `srcDoc`+`sandbox` del frontend ni los filtros de imagen.
