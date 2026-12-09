-- Necrológicas "Velador" — esquema Supabase (project otwvfihzaznyjvjtkvvd)
-- Idempotente: se puede re-ejecutar sin errores ni datos perdidos.
-- Pegar en Dashboard -> SQL Editor, un PASO a la vez.

-- PASO 1: tabla
CREATE TABLE IF NOT EXISTS public.necrologicas (
  id BIGSERIAL PRIMARY KEY,
  wp_id BIGINT NOT NULL UNIQUE,
  slug TEXT NOT NULL,
  title TEXT NOT NULL,
  nombre TEXT NOT NULL,
  edad INT,
  fecha_fallecimiento DATE NOT NULL,
  fecha_sepelio DATE,
  url TEXT NOT NULL,
  publicado_at TIMESTAMPTZ NOT NULL,
  scraped_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- PASO 2: indice de lectura (la home lee por fecha desc)
CREATE INDEX IF NOT EXISTS idx_necrologicas_fecha
  ON public.necrologicas (fecha_fallecimiento DESC);

-- PASO 3: RLS con lectura publica (anon key del front) y escritura solo service-role
ALTER TABLE public.necrologicas ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS necrologicas_public_read ON public.necrologicas;
CREATE POLICY necrologicas_public_read ON public.necrologicas
  FOR SELECT USING (true);
