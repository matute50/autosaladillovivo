-- Migration: 2026-12-01-pan-zoom-config.sql
-- Config Ken Burns segura (Safe-Zone Solver) por foto, calculada en
-- agents/ken_burns_safe.py y persistida por SlideGeneratorAgent.
--
-- Esquema JSON por elemento (arreglo jsonb, un objeto por foto del slide):
-- {
--   "url":            string,   -- URL final de la foto procesada
--   "mode":           "zoom_in" | "banner_pulse" | "static",
--   "scale_start":    number,   -- escala inicial (1.0 normal; 1.03 banner)
--   "scale_end":      number,   -- escala FINAL MÁXIMA SEGURA (jamás recorta rostros/textos)
--   "focus_x":        number,   -- % (2..98) focal; Regla 1: ojos/frente 1 rostro o centro geométrico del conjunto
--   "focus_y":        number,
--   "easing":         "cubic-bezier(0.25, 0.1, 0.25, 1.0)",
--   "fit":            "cover" | "contain",
--   "crop":           {"left": px, "top": px, "width": px, "height": px},  -- reencuadre 16:9 con cajas protegidas
--   "max_safe_scale": number,   -- tope matemático hallado por el solver
--   "violations":     [string], -- cajas recortadas (debe quedar vacío)
--   "protected_boxes":[{"kind":"face|text","x":px,"y":px,"w":px,"h":px}],
--   "reason":         string,
--   "duration_ms":    number    -- sincronizado con el audio TTS del slide (si hay)
-- }

ALTER TABLE public.articles
  ADD COLUMN IF NOT EXISTS pan_zoom_config jsonb DEFAULT NULL;

COMMENT ON COLUMN public.articles.pan_zoom_config IS
  'Ken Burns seguro por foto (Safe-Zone Solver): mode/scale_end/focus/crop con rostros y textos 100% contenidos';
