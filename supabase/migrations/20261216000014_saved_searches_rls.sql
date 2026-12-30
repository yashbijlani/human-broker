-- 0029_saved_searches_rls: enable RLS on saved_searches (deny-by-default for anon/authenticated).
ALTER TABLE public.saved_searches ENABLE ROW LEVEL SECURITY;
