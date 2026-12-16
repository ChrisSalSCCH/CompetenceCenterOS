-- Governance meeting flow: validity test of objections, project updates as meeting outcomes. Additive only.
ALTER TABLE proposal_comments ADD COLUMN IF NOT EXISTS valid BOOLEAN NULL;
ALTER TABLE proposal_comments ADD COLUMN IF NOT EXISTS tested_by UUID NULL REFERENCES users(id) ON DELETE SET NULL;

DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'meeting_outcomes'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%outcome_type%' LOOP
        EXECUTE format('ALTER TABLE meeting_outcomes DROP CONSTRAINT %I', r.conname);
    END LOOP;
END $$;
ALTER TABLE meeting_outcomes ADD CONSTRAINT chk_meeting_outcome_type
    CHECK (outcome_type IN ('task','project','project_update','decision','risk','metric_value','tension','proposal','election','note','request'));
