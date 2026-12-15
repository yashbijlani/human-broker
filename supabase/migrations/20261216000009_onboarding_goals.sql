-- 0024_onboarding_goals (P1): onboarding checklist picks + first-completed timestamp.
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS onboarding_goals JSONB NOT NULL DEFAULT '[]';
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS onboarding_completed_at TIMESTAMPTZ;
