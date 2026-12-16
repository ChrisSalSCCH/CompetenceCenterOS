-- Pausing a meeting stops the phase timer: remember when it was paused and how long in total.
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS paused_at TIMESTAMPTZ NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS paused_seconds INTEGER NOT NULL DEFAULT 0 CHECK (paused_seconds >= 0);
