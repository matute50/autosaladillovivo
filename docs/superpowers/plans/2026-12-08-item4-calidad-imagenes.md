# Plan · Item 4 — Calidad de imágenes de entrada (2026-12-08)

Protocolo: fable-advisor (sin CLI disponible → protocolo determinista). Executor sigue este spec verbatim.

## Goal

El pipeline nunca debe aceptar una miniatura WordPress (`-WxH.ext`) como `image_url`; siempre debe quedar la versión full, y QA debe bloquear o reparar thumbnails con gate de resolución mínima (≥640 px).

## Evidencia forense (artículo 1376, Supabase)

- `image_url` = `og_image_url` = `thumbnail_url` = único elemento de `images_urls`: `.../camiones1-80x80.webp` (1,5 KB real).
- El original `.../camiones1.webp` existe en el portal (curl HEAD: 200, 65 KB).
- Nota quedó en `draft`, nunca publicada (QA-Final la frenó; QA-Paso2 detectó pero no pudo reparar).

## Root causes (cinco agujeros)

1. `agents/image_extractor_agent.py:59-90` — `canonicalize_image_url()` NO limpia el sufijo WP. `WP_DIMENSION_REGEX` (línea 28) solo se usa para la clave de dedupe (`get_base_filename_key`, línea 97), nunca para la URL final.
2. `agents/image_extractor_agent.py:137-141` — dedupe "primera vista": el og thumbnail entra primero y "absorbe" la full del cuerpo (misma basekey) → `images_urls` queda solo con el thumbnail.
3. `agents/orchestrator_agent.py:318` — la reparación QA-Paso2 lee `art.get('images', [])`, pero el scraper guarda la galería en `images_urls` (el propio orquestador usa `images_urls` correctamente en línea 434) → candidatos SIEMPRE vacíos → "No se pudo reparar".
4. La reparación jamás intenta el truco de remover el sufijo a la URL actual.
5. `agents/qa_agent.py` — `audit_pre_publication` (sección imagen) solo chequea HTTP 200 + bytes (warning si <10 KB); no tiene gate de resolución por dimensionalidad de URL (≥640 px). `_THUMBNAIL_RE` (línea 28) solo cubre 2-3 dígitos (`\d{2,3}`), deja pasar p. ej. `-1024x200`.

## Diseño (decisiones del Advisor)

### A. Canonicalizar con strip de sufijo WP
En `canonicalize_image_url()`: si el path cierra con `-WxH.<ext>` (1+ dígitos, opcional `?query` detrás), reemplazar por `.<ext` (URL original). Aplicar ANTES del dedupe. Sin red: el strip es puro de URL.
- Consecuencia: agujeros 1 y 2 se resuelven juntos — og thumbnail y full del cuerpo canonicanean a la MISMA URL y el dedupe "primera vista" queda inocuo.
- Ruled out: HEAD-check por candidato en canonicalización (red extra por imagen, y QA ya valida HEAD después). Ruled out: limpiar solo para dominios WP conocidos (el patrón `-WxH.ext` es suficiente y el fallback si el original no existe lo cubre QA).

### B. Gate de resolución por URL en QA
Helper `_parse_url_dimensions(url)` en qa_agent: extrae `(w, h)` de `-WxH` o `?w=/resize=`. Regla: si hay dimensiones Y max(w,h) < 640 → `error` en `_is_valid_image_url` (usado por QA-Paso2) y en `audit_pre_publication`. URLs sin marcas dimensionales no se bloquean (no se miden píxeles acá; el gate de píxeles reales del slide <640×360 ya existe y no se toca).
- Extiende `_THUMBNAIL_RE` a `\d{1,4}` para la rama dimensional (la regla de <640 manda; `-768x432` pasa, `-512x384` no).

### C. Reparación QA-Paso2 robusta
Extraer helper puro en qa_agent: `suggest_image_repair_candidates(article) -> list[str]`:
1. Variante desufijada de la `image_url` actual (canonicalizada).
2. Candidatos de galería, usando la clave correcta `images_urls` (fallback `images` por compatibilidad).
Ordenados, deduplicados, filtrados por `is_valid_image_url`.
Orchestrator (líneas 314-328) pasa a consumir el helper; mantiene logging `QA-Paso2`. Sin HEAD-check en reparación (los tests cubren pureza; HEAD ya ocurre en QA-Final).

## Micro-tareas (RED → GREEN, vertical, en orden)

1. **T1** `tests/test_image_canonicalization.py`: `canonicalize_image_url` strip de `-80x80.webp` (caso camiones1), `-300x200.jpg`, con `?query`, y no-matches (sin sufijo, `logo-80x80` ya descartado por noise). → implementar A.
2. **T2** mismo archivo: `extract_images_from_article` con fixture HTML local (og `-80x80` + body full, parchando `requests.get` — red no evitable): resultado = 1 sola URL full. (Prueba el efecto conjunto A+dedupe.)
3. **T3** `tests/test_qa_pre_publish_gate.py` (extender): `_is_valid_image_url` rechaza `-512x384.jpg`, acepta `-768x432.jpg`; `audit_scraped_article` → severity error para `-512x384`. → implementar B.
4. **T4** `tests/test_image_repair_suggestions.py`: `suggest_image_repair_candidates` con artículo estilo 1376 (galería vacía, clave `images_urls`) devuelve primero la variante desufijada. → implementar helper; luego cablear orquestador (verificación por grep + suite completa, no red).

## Criterios de aceptación

- Suite pytest completa verde (baseline: 73 tests) sin modificaciones de tests existentes salvo extensiones.
- Caso 1376 reproducido en test (fixture) y resuelto: image_url final = versión full.
- No se tocan filas publicadas ni el frontend. No se toca el gate Ken Burns <640×360 existente.
## Phase 3 · Reviewer verdict (auditoría en frío, 2026-12-08)

```
REVIEWER VERDICT: Item 4 — calidad de imágenes (canonicalización + gate ≥640 + reparación QA-Paso2)
--------------------------------
Verdict:   PASS
Critical:  ninguna
Important: agents/qa_agent.py:28 — _THUMBNAIL_RE quedó muerto (el gate dimensional
           lo reemplazó). Corregido en el mismo pase: constante eliminada con nota
           de ruling; suite re-corrida verde después del fix.
Minor:     1) Regex de strip duplicada: image_extractor_agent.py omite 'avif' en
              canonicalize (qa_agent sí lo incluye). QA gate+reparación cubren avif;
              un .avif thumbnail no se canonicaliza en extractor pero queda bloqueado
              por QA. Follow-up candidato.
           2) Helper _parse_url_dimensions insertado dentro del bloque de regex de
              qa_agent.py (estético, sin impacto).
Justif:    Diff leído de cero contra el spec; los 4 slices TDD mostraron su RED real
           (T2 demostrado con stash sobre código viejo, T3 3-failed, T4 ImportError);
           suite completa 377/377 verde dos veces (antes y después del cleanup);
           HEAD live confirma que la URL producida por canonicalize existe
           (camiones1.webp 200/65KB vs thumbnail 1.5KB).
--------------------------------
```

Rulings del Reviewer:
- Spec B decía "extender _THUMBNAIL_RE a \d{1,4}"; la implementación lo reemplazó por
  gate dimensional (`-900x600` ahora es válido). Documentado: es la regla del spec
  ("max ≥640 manda"), no una relajación — URLs chicas siguen rechazadas y todos los
  demás filtros (noise, logo, literales, placeholder) quedaron intactos.
- `suggest_image_repair_candidates` propone solo variantes desufijadas (nunca raws con
  sufijo): evita proponer logos grandes con dims válidas; los 404 de originales
  inventados los frena QA-Final con su HEAD-check existente.

## Resultado final

- Extractor canonicaliza (`-WxH.ext` → `.ext`) ANTES del dedupe → og thumbnail y full
  del cuerpo colisionan en la misma URL y gana la full.
- QA gate dimensional ≥640 px en `_is_valid_image_url` y `audit_pre_publication`.
- QA-Paso2 consume `suggest_image_repair_candidates` (clave correcta `images_urls` +
  variante desufijada primera) → el bug `art.get('images')` desapareció.
- Tests nuevos: tests/test_image_canonicalization.py (5), tests/test_image_extractor_full_pref.py (2),
  TestImageUrlResolutionGate en tests/test_qa_pre_publish_gate.py (5), tests/test_image_repair_suggestions.py (5).
- Suite: 377/377 passed.

## Fuera de alcance

- Variantes `?resize=W,H&sslz=...` más allá del query-strip básico (anotado como Minor).
- Depuración manual del draft 1376 (nota spam en inglés — corresponde al item 6 editorial; la purga nocturna la limpia igual).
- Descarga de imagen para medir píxeles reales en QA (costo; el gate de píxeles ya existe del lado del slide).
