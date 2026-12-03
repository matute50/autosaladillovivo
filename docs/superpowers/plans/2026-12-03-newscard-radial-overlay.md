# NewsCard radial overlay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reemplazar la viñeta + 2 gradientes lineales de `NewsCard` por una sola capa radial: 0 de oscuridad en el centro geométrico de la imagen, rampa hasta rgba(0,0,0,0.95) en los cuatro límites (esquinas incluidas).

**Architecture:** Un único div overlay en `NewsCard.tsx` con `radial-gradient(ellipse closest-side at center, transparent 0%, rgba(0,0,0,0.95) 100%)`. La elipse closest-side tiene semiejes = mitad del ancho/alto de la card, por lo que pasa por los puntos medios de los cuatro bordes; todo lo exterior (esquinas) queda fijado en el color final. Verificación con un probe de píxeles (PIL) sobre capturas del navegador + el fit-test estándar de la skill `saladillo-vivo-newscard-fit-test`.

**Tech Stack:** Next.js + Tailwind (arbitrary values), framer-motion (sin cambios), Pillow 13 para el probe, browser CDP para capturas.

**Spec:** `docs/superpowers/specs/2026-12-03-newscard-radial-overlay-design.md`

## Global Constraints

- No tocar `NoticiaClient.tsx`, player/slide, tipografía responsive, botón play, hover scale ni animación de entrada.
- Sin dependencias nuevas (Pillow ya está en `requirements.txt`).
- Fit-test de NewsCard: 0 fallos y `max overlay_pct < 100` en los 6 viewports de la skill (360x640, 390x844, 768x1024, 1024x768, 1280x800, 1920x1080).
- `npm run lint` y `npm run build` en verde.

## Review Focus

- Título blanco sobre foto muy clara en el borde inferior: se espera banda ≥0.95 en TODO el borde inferior (pinned por el probe,assert bottom).
- Card destacada y estándar comparten overlay: el probe corre sobre una destacada y una estándar.
- Chip de hora (esquina superior izquierda) legible: esquinas ≥0.85 (assert corner).
- Regresión silenciosa del hover `group-hover:scale-110` o del `via-black/60` restante: assert de presencia/ausencia de clases en el DOM.
- Cards chicas 194x109 (grid en 1024x768): cubierto por el fit-test en ese viewport.

## Task 1: Overlay radial simétrico en NewsCard

**Files:**
- Modify: `src/components/NewsCard.tsx:214-217`
- Create: `scripts/newscard_overlay_probe.py`
- Test: probe (pixel profile) + fit-test de la skill `saladillo-vivo-newscard-fit-test`

**Interfaces:**
- Consumes: nada de tasks anteriores.
- Produces: `scripts/newscard_overlay_probe.py --ref <png_sin_overlay> --shot <png_con_overlay> --card x,y,w,h --dpr <f>` → imprime JSON `{center, top, bottom, left, right, corner_tl, corner_br}` con alpha estimado (0=transparente, 1=negro) y exit 0 si pasa, 1 si falla. El mismo script sirve después para el check en producción (`https://www.saladillovivo.com.ar/`).

- [ ] **Step 1: Escribir el probe fallido** — `scripts/newscard_overlay_probe.py` con argparse según la interfaz de arriba. Alpha por punto: dado `L_ref` (luma 0..255 del punto en la captura sin overlay) y `L_shot` (con overlay), `a = 1 - L_shot / max(L_ref, 1)` (overlay es negro sobre la foto). Averiguar sobre una rejilla de ±6 px por punto para tolerar texturas. Criterios de pase (valores exactos del spec):
  - `center <= 0.08`
  - `top, bottom, left, right >= 0.85` (puntos medios de los bordes; si `L_ref < 40` en ese punto, usar `min(alpha, 1)` y exigir `L_shot <= 20` en su lugar)
  - `corner_tl, corner_br >= 0.85` (mismo fallback)
  - `center < min(top, bottom, left, right) - 0.3` (perfil monótono hacia afuera)

- [ ] **Step 2: Obtener las dos capturas y correr el probe contra el código ACTUAL → debe FALLAR**
  - `npm run build` y `npm run start` (background, notify ["Local:"]).
  - En browser_exec (1920x1080): cargar `http://localhost:3000/`, tomar la primera card del grid (y después una destacada), obtener `el.getBoundingClientRect()` del contenedor `div.aspect-video`.
  - Captura A: viewport completo con overlay. Captura B: mismo viewport con `js` ocultando solo los divs overlay de esa card (todos los `div` hijos cuyo `getComputedStyle().backgroundImage` contenga `gradient` o cuya `boxShadow` contenga `inset`).
  - Guardar ambos PNG en el workspace y correr el probe. Esperado: **FAIL** (center ≈ 0.5–0.6 por el `via-black/60` actual).

- [ ] **Step 3: Implementar** — reemplazar las tres capas en `src/components/NewsCard.tsx` (bloque comentado "Viñeta Negra Intensificada") por una sola capa. Valores exactos fijados por el spec:

```jsx
{/* Overlay radial simétrico: 0 en el centro geométrico, 95% en los cuatro límites (esquinas fuera de la elipse) */}
<div className="absolute inset-0 z-10 pointer-events-none bg-[radial-gradient(ellipse_closest-side_at_center,transparent_0%,rgba(0,0,0,0.95)_100%)]" />
```

No tocar nada más del componente.

- [ ] **Step 4: Verificar GREEN** — rebuild + restart, repetir Step 2. Esperado: probe PASS en destacada y estándar. Chequeo DOM extra: `js` assert de que el overlay tiene `backgroundImage` con `radial-gradient` y `closest-side`, que la imagen conserva `group-hover:scale-110`, y que ya no existe ningún `linear-gradient` ni `inset` shadow dentro de la card.

- [ ] **Step 5: Fit-test completo** — procedimiento de la skill `saladillo-vivo-newscard-fit-test` (6 viewports, títulos de 14 palabras con su tier tipográfico inline). Esperado: `fails==0` y `max overlay_pct < 100` en todos.

- [ ] **Step 6: Lint + build** — `npm run lint && npm run build`, exit 0.

- [ ] **Step 7: Commit** — `git add src/components/NewsCard.tsx scripts/newscard_overlay_probe.py docs/superpowers/specs/2026-12-03-newscard-radial-overlay-design.md && git commit -m "feat(newscard): overlay radial simétrico 0→95% en los cuatro bordes"`

## Self-review

- Cobertura del spec: perfil radial (Task 1 Step 3), legibilidad bordes (Review Focus 1-3 + asserts), scope "solo NewsCard" (Global Constraints), sin deps nuevas (Global Constraints). ✔
- Pasos unívocos: cada step una acción con resultado chequeable; el JSX va exacto porque el spec fija los valores. ✔
- Tipos/nombres consistentes: la CLI del probe se usa igual en Steps 2 y 4. ✔
