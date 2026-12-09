# Reviewer Verdict — Item 3 · Gate duro de cuerpo

Protocolo determinista interno (no hay CLI `claude`/`codex`/`opencode` ni `OPENROUTER_API_KEY`
en esta máquina). Revisión en frío del diff completo releído desde cero, contra fuente primaria.

## Disciplina de revisión en frío
- [x] Leído el cambio completo de cero (`git diff agents/`), sin confiar en el resumen del Executor.
- [x] Cada hallazgo verificado contra la fuente primaria, no contra la memoria.
- [x] Existe spec en archivo: `docs/superpowers/plans/2026-12-08-item3-gate-cuerpo-largo.md`.

## Chequeo de spec
- [x] El código coincide con el spec (constantes, detector, gate en ambas auditorías, reintento
  único combinado, `blocked_length`, `force_breve`).
- [x] Edge cases del spec tratados (traducción→largo, exención solo baja severidad, RepairLoop).
- [x] Única desviación documentada como ruling: `LONG_BODY_EXEMPT_CATEGORIES` vacío por defecto.

## Chequeo de regresión
- [x] `mark_draft_blocked(self, article_id, reason='blocked_language')` acepta el 2do arg →
  `blocked_length` llega bien (agents/storage_agent.py:376).
- [x] `plan_repairs` no repara `cuerpo_largo` (no está en `_FIELD_ACTIONS`) → no spamea ni gasta
  ledger (agents/repair_agent.py:18,117).
- [x] No se tocó `srcDoc`+`sandbox`+`--legacy-peer-deps`, ni filtros de imagen, ni pausa de promo.
- [x] Solo free models.

## Chequeo de verificación
- [x] Suite Python real: `env -u PYTHONPATH .venv/bin/python -m pytest tests/` → **464 passed**.
- [x] Frontend gate sobre el árbol a empujar: `npm run build` exit 0 (tabla de prerender),
  `npm run test:frontend` (ver salida en el commit).

```
REVIEWER VERDICT: Item 3 — gate duro de longitud del cuerpo
--------------------------------
Verdict:   PASS
Critical:  ninguna.
Important: (a) LONG_BODY_EXEMPT_CATEGORIES = frozenset() vacío por defecto → TODO cuerpo >150
               bloquea. Ruling conservador: no inventar categorías; poblarla cuando exista
               taxonomía definida (empalma con el ítem abierto 6, política de necrológicas).
           (b) audit_published_article ahora cuenta con body_word_count (`\w+`): números y
               acentos cuentan como tokens. Semánticamente correcto para español; suite verde.
Minor:     (c) 'blocked_length' es un valor nuevo de articles.status en Supabase (texto libre;
               'blocked_language' ya opera igual desde el ítem 2).
           (d) repo/`cache/` estaba untracked y no ignorado → agregado `/cache/` a .gitignore.
Justif:    diff releído en frío; firma de mark_draft_blocked y mapeo de plan_repairs verificados
           contra fuente primaria; 464 tests + build frontend verdes sobre el árbol a publicar.
--------------------------------
```
