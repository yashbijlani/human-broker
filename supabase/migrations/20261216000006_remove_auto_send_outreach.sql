-- 0021_remove_auto_send_outreach: audit P0.4 — drafts are always human-approved.
ALTER TABLE public.users DROP COLUMN IF EXISTS auto_send_outreach;
