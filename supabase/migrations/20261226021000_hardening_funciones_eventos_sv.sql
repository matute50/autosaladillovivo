-- Endurecimiento complementario (post-22-tablas), verificado en vivo 2026-12-26:
--   function_search_path_mutable 15->0, rls_enabled_no_policy 2->0,
--   anon_security_definer_function_executable 2->1 (queda incrementar_veces_aplicada, intencional).
-- RPCs de lectura del front siguen devolviendo 200.

-- 1) eventos y sv: RLS ya estaba ON pero sin policy -> policy SELECT publica (tablas ~vacias).
CREATE POLICY lectura_publica_eventos ON public.eventos FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY lectura_publica_sv ON public.sv FOR SELECT TO anon, authenticated USING (true);

-- 2) notify_make_on_new_article es funcion de TRIGGER (se dispara con el INSERT de articles
--    por service_role). Que anon la llame por REST es exposicion innecesaria -> revocar EXECUTE.
--    El trigger sigue disparandose igual (no necesita EXECUTE del rol que inserta).
REVOKE EXECUTE ON FUNCTION public.notify_make_on_new_article() FROM anon, authenticated, PUBLIC;

-- 3) Fijar search_path en las funciones (neutraliza ataques de search_path y las hace
--    deterministas). notify_make usa extensions.http_post -> incluye 'extensions'.
ALTER FUNCTION public.cleanup_old_data() SET search_path = public, pg_temp;
ALTER FUNCTION public.get_articles_triggers() SET search_path = public, pg_temp;
ALTER FUNCTION public.get_constraint_triggers() SET search_path = public, pg_temp;
ALTER FUNCTION public.get_most_watched_videos_weekly() SET search_path = public, pg_temp;
ALTER FUNCTION public.get_random_video_excluding_sv() SET search_path = public, pg_temp;
ALTER FUNCTION public.get_videos_by_category(text, integer) SET search_path = public, pg_temp;
ALTER FUNCTION public.get_videos_prioritized(integer) SET search_path = public, pg_temp;
ALTER FUNCTION public.handle_updated_at() SET search_path = public, pg_temp;
ALTER FUNCTION public.increment_azure_usage(integer) SET search_path = public, pg_temp;
ALTER FUNCTION public.incrementar_veces_aplicada(uuid[]) SET search_path = public, pg_temp;
ALTER FUNCTION public.incrementar_veces_aplicada(uuid) SET search_path = public, pg_temp;
ALTER FUNCTION public.set_updated_at() SET search_path = public, pg_temp;
ALTER FUNCTION public.trigger_set_timestamp() SET search_path = public, pg_temp;
ALTER FUNCTION public.update_updated_at_column() SET search_path = public, pg_temp;
ALTER FUNCTION public.notify_make_on_new_article() SET search_path = public, extensions, pg_temp;

-- Nota: NO se toca incrementar_veces_aplicada (RPC SECURITY DEFINER de lectura/contador del
-- front, otorgada a anon a proposito). Se deja anon-executable por diseno.
