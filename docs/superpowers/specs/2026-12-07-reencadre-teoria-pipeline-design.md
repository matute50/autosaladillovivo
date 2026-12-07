# Reencuadre fotoperiodístico profesional en el momento de producir el slide

Fecha: 2026-12-07 · Estado: pendiente de aprobación · Reemplaza el enfoque auditor-céntrico anterior
(corrección del socio humano: la teoría debe operar ANTES de generar cada slide, no como auditoría posterior)

## Intento y por qué

La cadena editorial real es: nota → redacción del texto → mejora de la imagen → grabación del audio
con la mejor modulación → generar el slide → QA → publicar. El reencuadre profesional según
`~/.hermes/skills/superpowers-slide-generation/references/reencadre-fotos.md` debe aplicarse **en el
momento de producir** — como criterio editorial del paso de imagen de cada ciclo desatendido — no
como revisión a posteriori.

## Cómo funciona hoy (el punto de inserción)

En `agents/slide_generator_agent.py::process_images_for_slide()` (por foto, antes del HTML del slide):
1. `detect_attention_center()` (MediaPipe: caras + textos) → `protected_boxes`, `is_banner`.
2. `build_pan_zoom_config()` (solver Safe-Zone) → foco, escala segura y crop.
3. Se construye el slide con ese recorte.

Lo que falta es la capa de **decisión editorial** que la teoría describe: qué informa la imagen en
esta nota, qué píxeles son probatorios y hay que proteger (más allá de caras/textos: carteles,
barreras, escala de multitud, contexto), qué recorte corresponde a la narrativa, y qué queda
prohibido.

## Diseño: `reencadre_advisor_agent.py` (nueva pieza en el loop, antes del solver)

Un agente más del pipeline multi-agente, consistente con `ai_rewriter_agent`, `slide_image_enhance`
y el TTS Gemini que ya corren dentro del ciclo. Por cada foto seleccionada de la nota:

1. **Entrada:** imagen original + título/cuerpo de la nota (la "afirmación de la noticia", §5 paso 1)
   + cajas MediaPipe existentes.
2. **Modelo de visión:** Gemini Flash vía el banco de claves y rotador que el proyecto ya usa
   (la misma maquinaria del TTS). Un llamado por foto.
3. **Prompt = destilación operativa del documento** (§3 formato/narrativa, §4.2 "abrir el ángulo",
   §4.3 prohibiciones, §5 protocolo, §6 menores/crédito). Pide JSON estricto con:
   - `intent`: qué debe comunicar la imagen en ESTA nota (contexto vs retrato vs acción).
   - `probatory_boxes`: elementos a proteger que MediaPipe no ve (carteles, pancartas, barreras,
     perímetro, escala de multitud, daños) → se fusionan con las cajas de caras/texto.
   - `emphasis`: preferencia compositiva (tercios: desplazar el foco del centro geométrico; aire a
     favor de la mirada/acción).
   - `scale_cap`: techo de zoom recomendado por narrativa (multitud → recorte mínimo; retrato único
     → zoom mayor permitido) — reemplaza el techo fijo 1.18 por uno informado.
   - `forbidden_flags`: riesgos semánticos (recorte que podría fabricar un mensaje; menores
     reconocibles → exigir plano abierto o enmascaramiento).
4. **El solver Safe-Zone sigue siendo el ejecutor geométrico:** consume las cajas aumentadas, el
   hint de foco y el scale_cap del advisor. Sus invariantes duras (crop siempre dentro del original,
   nunca recortar una caja protegida, fallback estático honesto) mandan sobre lo que el advisor pida.
5. **Modo degradado:** si el llamado falla o el JSON es inválido → se continúa con el comportamiento
   actual (solo MediaPipe). La publicación NUNCA se bloquea por el advisor.

## Guardas deterministas del solver (trazabilidad al documento)

- Tests de regresión que fijan las invariantes citando §2/§4.1/§5 (crop en bordes, cajas intactas
  en toda la animación, estático honesto cuando la protección es imposible).
- Nunca edición semántica en código: cero relleno, cero fondos inventados, solo píxeles originales
  (§4.3.3/4); asserts en `_finalize`.
- Si el advisor no opina (`scale_cap` ausente), default = comportamiento actual (sin cambio visual
  sorpresa).

## QA pre-publicación (puerta existente, sumada al criterio)

`audit_pre_publication` recibe una verificación nueva: si `forbidden_flags` del advisor no está
vacío → esa foto NO se publica con recorte agresivo; se degrada a recorte mínimo y honesto (frame
completo estático) o se descarta la foto (§5). Trazabilidad en el log del ciclo y en
`pan_zoom_config` (campo `advisor` persistido junto a la config).

## Red de seguridad diaria (opcional, secundaria)

Auditor liviano 1 vez/día (06:30) que verifica la geometría publicada contra `pan_zoom_config` y
una muestra de ~5 fotos con visión, para detectar drift del advisor (si el modelo empieza a
recomendar recortes dudosos). Se implementa solo si el socio humano lo quiere; el corazón del spec
es el advisor en el loop.

## Constraints

- El cron del pipeline sigue `no_agent: true`: el advisor es código Python del pipeline (como el
  rewriter y el TTS), no un agente Hermes en el loop caliente. Exit codes 0/2/1 y flock intactos.
- Coste: ~1 llamado de visión por foto (notas con 2–6 fotos → pocos llamados/día) sobre el banco de
  claves Gemini existente del proyecto. Sin modelos de pago nuevos.
- TDD estricto: tests con respuestas stub antes de tocar el orquestador; fixtures dorados para el
  parseo del JSON.
- Cero regresión si el advisor falla o está desactivado (feature flag).

## Non-goals (v1)

- Cambiar el contenedor 16:9 del slide (formatos verticales/cuadrados por narrativa).
- Reemplazar al solver determinista con un modelo generativo de recorte.
- Correcciones automáticas post-publicación.

## Riesgos y edge cases

- Vision alucina cajas → el solver igual garantiza bordes; además: cajas fusionadas se validan
  (dentro de la imagen, tamaño plausible; si no, se descartan con log).
- `pan_zoom_config` ausente en filas viejas → flag "sin_config" en QA, no error.
- Fotos originales inalcanzables (404) → advisor se saltea, behavior actual.
- Cuota Gemini agotada → degradado MediaPipe-only + WARN en el log del ciclo.

## Decisiones del builder marcadas (corregibles)

- Modelo de visión: Gemini Flash vía rotador existente del proyecto.
- Inserción en `process_images_for_slide` (por foto), no a nivel nota.
- JSON del advisor con los 5 campos de arriba; persistirlo en `pan_zoom_config.advisor`.
- Red de seguridad diaria opcional.
