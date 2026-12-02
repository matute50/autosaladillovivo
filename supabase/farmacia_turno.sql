-- Farmacia de turno: tabla farmacia_turno
-- Pegar UN bloque a la vez en el SQL Editor de Supabase (el editor revierte todo el lote si una sentencia falla).
-- Solo ASCII. Idempotente: se puede re-ejecutar desde el bloque que fallo.

-- === BLOQUE 1: pegar por separado ===
CREATE TABLE IF NOT EXISTS public.farmacia_turno (
  fecha date NOT NULL,
  nombre text,
  direccion text,
  telefono text,
  fuente text NOT NULL DEFAULT 'desconocida',
  fuentes text[] NOT NULL DEFAULT ARRAY[]::text[],
  discrepancia jsonb,
  stale boolean NOT NULL DEFAULT false,
  actualizado_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT farmacia_turno_pkey PRIMARY KEY (fecha)
);

-- === BLOQUE 2: pegar por separado ===
ALTER TABLE public.farmacia_turno ENABLE ROW LEVEL SECURITY;

-- === BLOQUE 3: pegar por separado ===
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'farmacia_turno'
      AND policyname = 'farmacia_turno_select_public'
  ) THEN
    CREATE POLICY "farmacia_turno_select_public"
      ON public.farmacia_turno
      FOR SELECT
      USING (true);
  END IF;
END
$$;
