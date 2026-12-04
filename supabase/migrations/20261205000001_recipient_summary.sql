-- Mirror of apps/api/migrations/versions/0012_recipient_summary.py
ALTER TABLE introduction_requests
    ADD COLUMN IF NOT EXISTS recipient_profile_summary JSONB NOT NULL DEFAULT '{}'::jsonb;
