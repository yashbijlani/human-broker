-- Human approval before outreach, with an explicit auto-send preference.
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS auto_send_outreach BOOLEAN NOT NULL DEFAULT false;

UPDATE pending_outreaches
SET status = 'awaiting_approval'
WHERE status = 'awaiting_profile_approval';
