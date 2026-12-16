-- Integrated meeting management (additive only). Meetings keep working with the existing entities;
-- these tables only add what a meeting itself needs (templates, series, references, outcomes, minutes).

-- ----------------------------------------------------------------- templates

CREATE TABLE IF NOT EXISTS meeting_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    key VARCHAR(40) NOT NULL,
    name VARCHAR(120) NOT NULL,
    meeting_type VARCHAR(20) NOT NULL
        CHECK (meeting_type IN ('tactical','governance','strategy','retrospective','sync','general','custom')),
    description TEXT NOT NULL DEFAULT '',
    phases JSONB NOT NULL DEFAULT '[]',
    roles JSONB NOT NULL DEFAULT '{}',
    decision_rules JSONB NOT NULL DEFAULT '{}',
    documentation JSONB NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    is_system BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL,
    deleted_at TIMESTAMPTZ NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_meeting_templates_key ON meeting_templates(organization_id, key) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_meeting_templates_org ON meeting_templates(organization_id) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS meeting_template_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    template_id UUID NOT NULL REFERENCES meeting_templates(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    snapshot JSONB NOT NULL,
    changed_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (template_id, version)
);
CREATE INDEX IF NOT EXISTS idx_meeting_template_history_tpl ON meeting_template_history(template_id, version DESC);

-- ---------------------------------------------------------------- series

CREATE TABLE IF NOT EXISTS meeting_series (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    circle_id UUID NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    project_id UUID NULL REFERENCES projects(id) ON DELETE SET NULL,
    title VARCHAR(200) NOT NULL,
    template_key VARCHAR(40) NOT NULL,
    template_version INTEGER NOT NULL DEFAULT 1,
    rrule VARCHAR(300) NOT NULL DEFAULT '',
    first_start TIMESTAMPTZ NOT NULL,
    duration_min INTEGER NOT NULL DEFAULT 60 CHECK (duration_min BETWEEN 5 AND 600),
    horizon_until TIMESTAMPTZ NULL,
    teams_link VARCHAR(1000) NULL,
    facilitator_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    secretary_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    participant_rules JSONB NOT NULL DEFAULT '{}',
    default_agenda JSONB NOT NULL DEFAULT '[]',
    recurring_refs JSONB NOT NULL DEFAULT '[]',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL,
    deleted_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS idx_meeting_series_org ON meeting_series(organization_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_meeting_series_circle ON meeting_series(circle_id) WHERE deleted_at IS NULL;

-- ---------------------------------------------------------------- meetings

ALTER TABLE meetings ADD COLUMN IF NOT EXISTS series_id UUID NULL REFERENCES meeting_series(id) ON DELETE SET NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS series_occurrence TIMESTAMPTZ NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS project_id UUID NULL REFERENCES projects(id) ON DELETE SET NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS template_key VARCHAR(40) NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS template_version INTEGER NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS phases_snapshot JSONB NOT NULL DEFAULT '[]';
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS phase_key VARCHAR(40) NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS paused BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS live_rev INTEGER NOT NULL DEFAULT 0;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS ended_at TIMESTAMPTZ NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS phase_started_at TIMESTAMPTZ NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS teams_link VARCHAR(1000) NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS ical_uid UUID NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS ical_sequence INTEGER NOT NULL DEFAULT 0;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS retro_method VARCHAR(30) NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS context JSONB NOT NULL DEFAULT '{}';

-- The old meeting_type CHECK only knew four types; look it up (its name is generated) and widen it.
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'meetings'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%meeting_type%' LOOP
        EXECUTE format('ALTER TABLE meetings DROP CONSTRAINT %I', r.conname);
    END LOOP;
END $$;
ALTER TABLE meetings ADD CONSTRAINT chk_meetings_type
    CHECK (meeting_type IN ('tactical','governance','strategy','retrospective','sync','general','custom'));

CREATE INDEX IF NOT EXISTS idx_meetings_series ON meetings(series_id, scheduled_at) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_meetings_project ON meetings(project_id) WHERE deleted_at IS NULL AND project_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_meetings_series_occurrence ON meetings(series_id, series_occurrence)
    WHERE series_id IS NOT NULL AND series_occurrence IS NOT NULL AND deleted_at IS NULL;

-- ------------------------------------------------------------ participants

ALTER TABLE meeting_participants ADD COLUMN IF NOT EXISTS participation VARCHAR(12) NOT NULL DEFAULT 'participant'
    CHECK (participation IN ('participant','voting','guest'));
ALTER TABLE meeting_participants ADD COLUMN IF NOT EXISTS substitute_for UUID NULL REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE meeting_participants ADD COLUMN IF NOT EXISTS role_id UUID NULL REFERENCES roles(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS meeting_guests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    name VARCHAR(160) NOT NULL,
    email VARCHAR(254) NULL,
    company VARCHAR(160) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL
);
CREATE INDEX IF NOT EXISTS idx_meeting_guests_meeting ON meeting_guests(meeting_id);

-- ----------------------------------------------------------- agenda items

ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS item_type VARCHAR(20) NOT NULL DEFAULT 'topic'
    CHECK (item_type IN ('topic','tension','proposal','election','metric','project','checklist','risk','opportunity','document','custom'));
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS proposer_id UUID NULL REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS role_id UUID NULL REFERENCES roles(id) ON DELETE SET NULL;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS desired_outcome VARCHAR(500) NOT NULL DEFAULT '';
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS phase_key VARCHAR(40) NULL;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS priority INTEGER NOT NULL DEFAULT 0;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS timebox_min INTEGER NULL CHECK (timebox_min IS NULL OR timebox_min BETWEEN 1 AND 480);
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS carried_from_id UUID NULL REFERENCES agenda_items(id) ON DELETE SET NULL;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS proposal_id UUID NULL REFERENCES governance_proposals(id) ON DELETE SET NULL;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS election_id UUID NULL REFERENCES role_elections(id) ON DELETE SET NULL;
ALTER TABLE agenda_items ADD COLUMN IF NOT EXISTS deferred BOOLEAN NOT NULL DEFAULT FALSE;

DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'agenda_items'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%closing%' LOOP
        EXECUTE format('ALTER TABLE agenda_items DROP CONSTRAINT %I', r.conname);
    END LOOP;
END $$;
ALTER TABLE agenda_items ADD CONSTRAINT chk_agenda_kind
    CHECK (kind IN ('checkin','checklist','metrics','projects','tension','custom','closing','proposal','election','opportunity','document','risk','retro'));

CREATE INDEX IF NOT EXISTS idx_agenda_proposal ON agenda_items(proposal_id) WHERE proposal_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_agenda_carried ON agenda_items(carried_from_id) WHERE carried_from_id IS NOT NULL;

-- --------------------------------------------------------- entity references

CREATE TABLE IF NOT EXISTS meeting_entity_refs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    agenda_item_id UUID NULL REFERENCES agenda_items(id) ON DELETE CASCADE,
    entity_type VARCHAR(20) NOT NULL
        CHECK (entity_type IN ('metric','project','task','tension','role','circle','objective','risk','opportunity','proposal','election','document','finance','decision')),
    entity_id UUID NOT NULL,
    mode VARCHAR(10) NOT NULL DEFAULT 'live' CHECK (mode IN ('live','snapshot')),
    snapshot JSONB NULL,
    snapshot_at TIMESTAMPTZ NULL,
    snapshot_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    note VARCHAR(500) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL,
    deleted_at TIMESTAMPTZ NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_meeting_refs ON meeting_entity_refs(meeting_id, COALESCE(agenda_item_id, '00000000-0000-0000-0000-000000000000'::uuid), entity_type, entity_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_meeting_refs_entity ON meeting_entity_refs(organization_id, entity_type, entity_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_meeting_refs_meeting ON meeting_entity_refs(meeting_id) WHERE deleted_at IS NULL;

-- ------------------------------------------------------------------ outcomes

CREATE TABLE IF NOT EXISTS meeting_outcomes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    agenda_item_id UUID NULL REFERENCES agenda_items(id) ON DELETE SET NULL,
    outcome_type VARCHAR(20) NOT NULL
        CHECK (outcome_type IN ('task','project','decision','risk','metric_value','tension','proposal','election','note','request')),
    entity_type VARCHAR(20) NULL,
    entity_id UUID NULL,
    title VARCHAR(300) NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    triggered_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    responsible_role_id UUID NULL REFERENCES roles(id) ON DELETE SET NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'open' CHECK (status IN ('open','implemented','dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_meeting_outcomes_meeting ON meeting_outcomes(meeting_id, created_at);
CREATE INDEX IF NOT EXISTS idx_meeting_outcomes_entity ON meeting_outcomes(organization_id, entity_type, entity_id) WHERE entity_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_meeting_outcomes_open ON meeting_outcomes(organization_id, status) WHERE status = 'open';

-- -------------------------------------------------------------- minutes

CREATE TABLE IF NOT EXISTS meeting_minutes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL UNIQUE REFERENCES meetings(id) ON DELETE CASCADE,
    status VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','reviewed','published')),
    content JSONB NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    reviewed_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    published_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    published_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL
);
CREATE INDEX IF NOT EXISTS idx_meeting_minutes_org ON meeting_minutes(organization_id, status);

CREATE TABLE IF NOT EXISTS meeting_minutes_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    minutes_id UUID NOT NULL REFERENCES meeting_minutes(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    content JSONB NOT NULL,
    change_note VARCHAR(500) NULL,
    changed_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (minutes_id, version)
);

-- --------------------------------------------------------------- checklists

CREATE TABLE IF NOT EXISTS circle_checklist_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    circle_id UUID NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    role_id UUID NULL REFERENCES roles(id) ON DELETE SET NULL,
    text VARCHAR(300) NOT NULL,
    frequency VARCHAR(12) NOT NULL DEFAULT 'weekly' CHECK (frequency IN ('weekly','biweekly','monthly','quarterly')),
    position INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL,
    deleted_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS idx_checklist_items_circle ON circle_checklist_items(circle_id, position) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS checklist_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    item_id UUID NOT NULL REFERENCES circle_checklist_items(id) ON DELETE CASCADE,
    status VARCHAR(12) NOT NULL CHECK (status IN ('done','not_done','not_relevant')),
    comment VARCHAR(1000) NULL,
    recorded_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (meeting_id, item_id)
);
CREATE INDEX IF NOT EXISTS idx_checklist_results_item ON checklist_results(item_id, created_at DESC);

-- ------------------------------------------------------------- retrospective

CREATE TABLE IF NOT EXISTS retro_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    column_key VARCHAR(30) NOT NULL,
    body VARCHAR(1000) NOT NULL,
    author_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    anonymous BOOLEAN NOT NULL DEFAULT TRUE,
    group_id UUID NULL REFERENCES retro_items(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS idx_retro_items_meeting ON retro_items(meeting_id) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS retro_votes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    item_id UUID NOT NULL REFERENCES retro_items(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_retro_votes_item ON retro_votes(item_id);
CREATE INDEX IF NOT EXISTS idx_retro_votes_user ON retro_votes(user_id);

-- --------------------------------------------------------------------- risks

CREATE TABLE IF NOT EXISTS risks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    circle_id UUID NULL REFERENCES circles(id) ON DELETE SET NULL,
    project_id UUID NULL REFERENCES projects(id) ON DELETE SET NULL,
    title VARCHAR(200) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    probability VARCHAR(10) NOT NULL DEFAULT 'medium' CHECK (probability IN ('low','medium','high')),
    impact VARCHAR(10) NOT NULL DEFAULT 'medium' CHECK (impact IN ('low','medium','high')),
    status VARCHAR(12) NOT NULL DEFAULT 'open' CHECK (status IN ('open','mitigating','accepted','closed')),
    owner_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    source_meeting_id UUID NULL REFERENCES meetings(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL,
    deleted_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS idx_risks_org ON risks(organization_id, status) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_risks_circle ON risks(circle_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_risks_project ON risks(project_id) WHERE deleted_at IS NULL;

-- ------------------------------------------------------- calendar and AI

CREATE TABLE IF NOT EXISTS meeting_calendar_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    provider VARCHAR(20) NOT NULL DEFAULT 'outlook' CHECK (provider IN ('outlook','ics')),
    external_id VARCHAR(300) NULL,
    etag VARCHAR(200) NULL,
    sync_status VARCHAR(12) NOT NULL DEFAULT 'pending' CHECK (sync_status IN ('pending','synced','conflict','failed')),
    last_synced_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (meeting_id, provider)
);

CREATE TABLE IF NOT EXISTS meeting_suggestions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    agent VARCHAR(20) NOT NULL CHECK (agent IN ('preparation','assistant','followup')),
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('agenda_item','task','note','question')),
    title VARCHAR(300) NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    payload JSONB NOT NULL DEFAULT '{}',
    source VARCHAR(12) NOT NULL DEFAULT 'rules' CHECK (source IN ('rules','llm')),
    status VARCHAR(12) NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','dismissed')),
    decided_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    decided_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_meeting_suggestions_meeting ON meeting_suggestions(meeting_id, status);
