# Estado de cuota Gemini TTS y aislamiento de tests

## Qué es
`utils/gemini_tts_rotator.py` persiste la cuota diaria en `data/gemini_quota_state.json`
(gitignored vía `data/*.json`) para que un key con 429 quede fuera hasta que Google lo
libere y cada ciclo de cron no vuelva a golpearla.

**El estado está indexado por N° de slot (`"1"`, `"2"`, ...), no por string de key.**
Eso hace que cualquier proceso que instancie el rotador con los slots 1..3 escriba sobre
el estado real de `GEMINI_API_KEY_01..03`.

## Bug histórico (resuelto 2026-12-01, commit "fix(tts): estado de cuota aislable")
La suite `tests/tts/` usaba keys fake `AIzaTEST01..03` sobre los mismos slots 1..3:
1. cargaba el archivo de producción,
2. agotaba sus 3 slots (los tests de 429/cuota lo hacen a propósito),
3. sobrescribía el archivo sólo con esos 3 slots → **borraba el estado de las 10 keys reales**
   y dejaba a producción creyendo que las keys 01-03 estaban agotadas (con
   `exhausted_until` a horas en el futuro).

Síntomas que lo delatan:
- Un test pasa solo y falla dentro de la suite → **order-dependence** por estado en disco.
- Log `Gemini TTS: ninguna key disponible generó audio` en tests que usan `FakeClient`.
- `data/gemini_quota_state.json` con slots 1,2,3 recién escritos y `requests: 10` cuando
   nadie corrió el pipeline.

## Contrato actual
- `quota_state_path()` lee `GEMINI_QUOTA_STATE_FILE`; sin env, default `data/gemini_quota_state.json`.
- `tests/tts/conftest.py` tiene un fixture `autouse` que setea `GEMINI_QUOTA_STATE_FILE` a
  `tmp_path` por test → cero contaminación cruzada y cero dependencia del orden.
- Tests del contrato: `tests/tts/test_quota_isolation.py` (4 tests).

## Cómo verificarlo
```bash
# suite completa (exit code real, sin pipe)
.venv/bin/python -m pytest tests/ -q --no-header -p no:warnings --tb=line
# después de correrla, el archivo de producción NO debe existir/recrearse
ls -la data/gemini_quota_state.json
# producción real: una síntesis corta y ver que el archivo queda con slots reales (2,5..13)
.venv/bin/python -c "from utils.gemini_tts_rotator import GeminiTTSRotator as R; print(len(R().synthesize('Prueba de cuota.', style=None)))"
```

## Cómo limpiar estado corrupto
`rm -f data/gemini_quota_state.json` — se recrea solo en la próxima síntesis real. Costo:
se vuelve a gastar un request en una key que estaba marcada 429.

## Regla para tests futuros del rotador
Nunca instanciar `GeminiTTSRotator()` en un test sin el fixture de `tmp_path` (o sin pasar
`GEMINI_QUOTA_STATE_FILE` explícito). Si un test nuevo vive fuera de `tests/tts/` y toca el
rotador, agregarle el mismo `monkeypatch.setenv`.
