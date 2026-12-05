ALTER TABLE pending_outreaches ALTER COLUMN status SET DEFAULT 'awaiting_approval';
CREATE UNIQUE INDEX IF NOT EXISTS uq_pending_intro_pair
    ON introduction_requests (sender_id, recipient_id) WHERE status = 'pending';
