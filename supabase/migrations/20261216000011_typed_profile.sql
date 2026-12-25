-- 0026_typed_profile: typed professional fields on profiles.
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS seniority VARCHAR(32);
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS remote_preference VARCHAR(32);
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS availability VARCHAR(32);
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS comp_expectation VARCHAR(120);
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS work_authorization VARCHAR(120);
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS years_experience INTEGER;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS primary_role VARCHAR(120);
