-- Synthetic background population support (mirrors 0009_synthetic_profiles).
-- `run_seed` seeds a large varied demo population (app/synthetic.py) flagged
-- is_demo + is_synthetic; the login picker filters is_synthetic out.
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS is_synthetic BOOLEAN NOT NULL DEFAULT false;
