-- First-party accounts can exceed the daily outreach ceiling.
ALTER TABLE users ADD COLUMN IF NOT EXISTS unlimited_outreach BOOLEAN NOT NULL DEFAULT false;
