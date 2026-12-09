# Reviewer Verdict — Item 2 · Gate de idioma (fable-advisor · protocolo determinista, revisión en frío)

Sin CLI de subagente disponible (`claude`/`codex`/`opencode` ausentes) → revisión en frío con checklist completo + re-verificación contra fuentes primarias (código actual, tests reales, Supabase GET read-only). El Reviewer NO tocó archivos; el Executor aplicó correcciones post-verdict (marcadas).

Brief: `cache/scratch/reviewer-brief-item2-language.md` · Spec: `docs/superpowers/plans/2026-12-08-item2-gate-idioma.md`

```
REVIEWER VERDICT: gate de idioma (QA + reintento forzado + post-publicación)
--------------------------------
Verdict:   PASS (2 gaps de spec y 1 leak operativo encontrados; corregidos
           por el Executor en el mismo pase, suite re-ejecutada: 439/439)
Critical:  ninguna.
Important:
  I1. Spec §C/T5 NO implementado en el primer pase: RepairLoop no hacía
      visible las filas severity error cuyo plan quedaba vacío ('idioma'),
      exactamente la falla forense que originó el ítem ("1376 nunca aparece
      en ningún lado"). → Executor agregó summary['skipped_unreparable'] +
      log con messages (agents/repair_agent.py), 2 tests nuevos.
  I2. Whitelist incompleto vs spec §A: faltaban 'over' y 'under'. →
      agregados + test de completitud de la lista del spec.
  I3. LEAK OPERATIVO (no estaba en el spec): un draft bloqueado por idioma
      quedaba status='draft' en Supabase y find_pending_ai_articles lo
      reencolaba en CADA ciclo siguiente (gasto de rewriter x2/ciclo sine
      die). → Executor agregó storage_agent.mark_draft_blocked()
      (status='blocked_language', visible para el script diagnóstico,
      fuera del pool) + orquestador lo llama solo para drafts bloqueados;
      los UPDATE bloqueados no escriben DB (publicación vieja intacta).
      3 tests nuevos (T6).
Minor:
  M1. El regex de tokens añade Ñ/Ü/apóstrofo respecto del spec (§A dice
      [A-Za-zÁÉÍÓÚáéíóú]+): mejora deliberada (tokens españoles con Ñ no
      caen del denominador); no cambia umbrales.
  M2. test_language_gate.py tiene 4 warnings de tipos de Pyright en el
      stub (_OrchStub.storage_agent); pytest lint no forma parte del CI
      del repo. Cosmético.
  M3. 'can' entra en la lista (el spec lo discute y lo aprueba con nota);
      verificado que no rompe el corpus español real (0 FP en 43 filas).
Justif:
  Q1 FP/ambigüedad: whitelist solo function words; corpus real 30 días
     (43 filas leídas read-only desde Supabase) → 0 falsos positivos con
     anglicismos reales (River Plate, streaming, wifi, fixtures, necro).
     Test dedicado. La conjunción 'y' y diptongos no intervienen (gate es
     de texto, no de TTS).
  Q2 FP crítico cubierto: 1376 detectado LIVE (_is_non_spanish sobre la
     fila real devuelve True en título y cuerpo).
  Q3 colisiones con español: revisadas una por una ('at','by','or','in',
     'to','of','on','us','can','one','not','but') → ningún token es palabra
     rioplatense sola; las ambigüas (as, it, may, no, si, me, te, se)
     están excluidas del whitelist a propósito y hay test que lo fija.
  Q4 idempotencia: gate corre una vez por artículo en PASO3 ANTES del
     backup local; retry exactamente 1 (test lo afirma); reintento exitoso
     reemplaza campos sobre el mismo dict (update) y sigue el flujo normal;
     borrador bloqueado sale del pool con status='blocked_language' →
     ciclo siguiente no re-procesa. UPDATE bloqueado: sin escritura DB.
  Q5 límites: título denso corto (2 hits + densidad ≥0.25) cubierto con el
     título forense real como fixture; cuerpo denso (≥8 hits) y cuerpo
     mixto corto cubiertos por tests. Cuerpos 10-20 tokens con 2-3 hits
     quedan abajo de ambos umbrales → límite aceptado y documentado
     (heuristic; el preámbulo IDIOMA del prompt cubre el caso general).
  Q6RepairLoop no intenta "reparar" idioma: plan_repairs filtra por
     _FIELD_ACTIONS = {audio_url, url_slide, image_url}; el field 'idioma'
     queda fuera por diseño (verificado en código) → I1 lo hace visible.
  Q7 thresholds: 0.25 título / 0.10 cuerpo calibrados contra el corpus real
     (1 TP, 0 FP) y los fixtures de la suite; no se tocaron en el pase.
  Q8 scope creep: el gate bloquea SOLO por idioma; el resto de issues
     mantiene el comportamiento log-only anterior (verificado en diff). El
     script backfill es report-only (único requests.get, sin escrituras).
Tests:  tests/test_language_gate.py 31 + tests/test_repair_loop.py 31
        suite completa: 439 passed, 2 warnings (preexistentes).
Evidencia en vivo: backfill 72 h → 43 filas: 42 ok / 1 block_new (1376).
        Sweep 30 días read-only → mismo resultado (0 FP adicionales).
Rulings del Reviewer:
  - La decisión de NO auto-traducir filas publicadas es correcta: los
    assets (audio sobre título/texto originales, slide con gancho, karaoke)
    están acoplados; una traducción automática ad-hoc los desincroniza.
  - El detector es heurístico y sólo cubre inglés: portugués/italiano
    pasarían como español (asimetría aceptada por el spec, §No-objetivos;
    el frozenset es extensible si un feed lo exige).
--------------------------------
```

## Deltas aplicados por el Executor tras el verdict
1. `agents/repair_agent.py`: `skipped_unreparable` + log (I1).
2. `agents/qa_agent.py`: 'over'/'under' al whitelist (I2).
3. `agents/storage_agent.py`: `mark_draft_blocked()`; `agents/orchestrator_agent.py`: `_descolgar_draft_si_bloqueado` en las dos ramas de bloqueo (I3).
4. Tests: +2 (TestUnreparableVisibility), +2 (TestWhitelistCompleteness), +3 (TestDraftBlockedNoRequeue) → 439/439 verdes tras los fixes.
