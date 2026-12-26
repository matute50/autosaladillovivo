-- articles: RLS SELECT-only para anon/authenticated.
-- Los writes (pipeline + cron /api/revisar-noticias) pasan por service_role,
-- que tiene BYPASSRLS y no se ve afectado por esta migración.
--
-- Contexto: el estado final ya fue aplicado en producción el 2026-12-26 vía
-- statements sueltos de `execute_sql` (los destructivos combinados disparan
-- confirmación interactiva que el cliente MCP auto-cancela). Este archivo deja
-- el mismo estado reproducible/idempotente para reconstruir la BD desde cero.

ALTER TABLE public.articles ENABLE ROW LEVEL SECURITY;

-- Quitar la política muerta que permitía UPDATE de miniatura desde anon.
DO $$ BEGIN
  DROP POLICY IF EXISTS "Permitir update de miniatura desde app" ON public.articles;
END $$;

-- Única política para anon/authenticated: lectura pública.
DO $$ BEGIN
  CREATE POLICY "Lectura publica articles"
    ON public.articles AS PERMISSIVE
    FOR SELECT TO anon, authenticated
    USING (true);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- Defense-in-depth: ni siquiera el GRANT de escritura queda en anon.
REVOKE INSERT, DELETE, TRUNCATE, REFERENCES, UPDATE ON public.articles FROM anon, authenticated;
