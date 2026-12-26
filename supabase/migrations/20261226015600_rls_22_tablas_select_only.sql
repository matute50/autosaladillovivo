-- 22 tablas publicas (PostgREST expuesto): de RLS apagado + grants totales a anon,
-- a RLS ON con policy SELECT publica. Anon/authenticated quedan SOLO lectura.
-- Las escrituras siguen por service_role/postgres (BYPASSRLS) y por las RPCs
-- SECURITY DEFINER (cleanup_old_data, incrementar_veces_aplicada, notify_make_on_new_article).
--
-- Verificado en vivo 2026-12-26: SELECT anon 200 (videos/stream_config/streaming/
-- textos_ticker/eventos_reproduccion/intros), anon DELETE videos -> 42501. Advisor
-- `rls_disabled_in_public` bajó de 22 a 0.
-- El front no hace INSERT/UPDATE/DELETE directos (0 en src), por eso no se rompe nada.

-- Habilitar RLS
ALTER TABLE public.articles_crudos ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.banner ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.banners ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.entrevistas ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eventos_calendario ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eventos_reproduccion ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.imagenes_header ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.intros ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.news ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."public.eventos" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.publicaciones_redes_sociales ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reproducciones ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.resumen ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.slides ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."stream-videos" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stream_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.streaming ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.test_connection ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.textos_ticker ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.videos ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.videos_external ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.videos_youtube ENABLE ROW LEVEL SECURITY;

-- Policy de lectura publica (anon, authenticated)
CREATE POLICY lectura_publica_articles_crudos ON public.articles_crudos FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_banner ON public.banner FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_banners ON public.banners FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_entrevistas ON public.entrevistas FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_eventos_calendario ON public.eventos_calendario FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_eventos_reproduccion ON public.eventos_reproduccion FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_imagenes_header ON public.imagenes_header FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_intros ON public.intros FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_news ON public.news FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_public_eventos ON public."public.eventos" FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_publicaciones_rs ON public.publicaciones_redes_sociales FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_reproducciones ON public.reproducciones FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_resumen ON public.resumen FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_slides ON public.slides FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_stream_videos ON public."stream-videos" FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_stream_config ON public.stream_config FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_streaming ON public.streaming FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_test_connection ON public.test_connection FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_textos_ticker ON public.textos_ticker FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_videos ON public.videos FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_videos_external ON public.videos_external FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_videos_youtube ON public.videos_youtube FOR SELECT TO anon, authenticated USING (true);

-- Defense-in-depth: quitar los grants de escritura a anon/authenticated (queda SELECT, TRIGGER)
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES
  ON public.articles_crudos, public.banner, public.banners, public.entrevistas,
     public.eventos_calendario, public.eventos_reproduccion, public.imagenes_header,
     public.intros, public.news, public."public.eventos", public.publicaciones_redes_sociales,
     public.reproducciones, public.resumen, public.slides, public."stream-videos",
     public.stream_config, public.streaming, public.test_connection, public.textos_ticker,
     public.videos, public.videos_external, public.videos_youtube
  FROM anon, authenticated;
