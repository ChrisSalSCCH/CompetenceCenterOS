-- Series keep their wall-clock time across daylight saving changes; an instance edited on its own is detached from series updates.
ALTER TABLE meeting_series ADD COLUMN IF NOT EXISTS timezone VARCHAR(60) NOT NULL DEFAULT 'Europe/Vienna';
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS series_detached BOOLEAN NOT NULL DEFAULT FALSE;
