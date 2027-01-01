ALTER TABLE public.introduction_requests ADD COLUMN IF NOT EXISTS decline_reason VARCHAR(40);
ALTER TABLE public.introduction_requests ADD COLUMN IF NOT EXISTS outcome_feedback VARCHAR(24);
ALTER TABLE public.introduction_requests ADD COLUMN IF NOT EXISTS outcome_feedback_at TIMESTAMPTZ;
