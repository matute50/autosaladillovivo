-- Migración: agregar columna JSONB con las 5 opciones creativas del gancho de imagen
-- Generadas por la LLM antes de la selección automática del mejor gancho.
-- Ejecutar en Supabase SQL Editor o con: supabase db push

ALTER TABLE articles
  ADD COLUMN IF NOT EXISTS titulo_gancho_imagen_opciones JSONB DEFAULT '[]'::jsonb;

-- Índice GIN para poder buscar en el array si se necesita en el futuro
CREATE INDEX IF NOT EXISTS idx_titulo_gancho_opciones
  ON articles USING GIN (titulo_gancho_imagen_opciones);

COMMENT ON COLUMN articles.titulo_gancho_imagen_opciones IS
  'Array JSONB con las 5 opciones creativas de gancho generadas por la LLM (paradoja, juego de palabras, intriga, acción ultra-corta, dos puntos). El campo titulo_gancho_imagen contiene la opción elegida automáticamente.';
