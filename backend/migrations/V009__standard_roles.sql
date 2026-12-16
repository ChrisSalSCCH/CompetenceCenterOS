-- Standard roles (Circle Lead, Circle Representative, Facilitator, Secretary). Additive only.
-- Standard roles are ordinary rows of `roles`; `role_type` marks them. Nothing is deleted or rewritten here:
-- existing roles stay CUSTOM until the startup reconciliation (services/standard_roles.py) assigns them.

ALTER TABLE roles ADD COLUMN IF NOT EXISTS role_type VARCHAR(30) NOT NULL DEFAULT 'CUSTOM'
    CHECK (role_type IN ('CIRCLE_LEAD','CIRCLE_REPRESENTATIVE','FACILITATOR','SECRETARY','CUSTOM'));
ALTER TABLE roles ADD COLUMN IF NOT EXISTS needs_review BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE roles ADD COLUMN IF NOT EXISTS review_note VARCHAR(400) NULL;
ALTER TABLE roles ADD COLUMN IF NOT EXISTS template_customized BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE roles ADD COLUMN IF NOT EXISTS project_id UUID NULL REFERENCES projects(id) ON DELETE SET NULL;

-- At most one live standard role of each type per circle.
CREATE UNIQUE INDEX IF NOT EXISTS uq_roles_standard_type ON roles(circle_id, role_type)
    WHERE role_type <> 'CUSTOM' AND deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_roles_type ON roles(organization_id, role_type) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_roles_review ON roles(organization_id) WHERE needs_review AND deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_roles_project ON roles(project_id) WHERE project_id IS NOT NULL AND deleted_at IS NULL;

-- ------------------------------------------------------------------ elections

CREATE TABLE IF NOT EXISTS role_elections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    circle_id UUID NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'nominating'
        CHECK (status IN ('nominating','proposed','confirmed','cancelled')),
    moderator_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    meeting_id UUID NULL REFERENCES meetings(id) ON DELETE SET NULL,
    proposed_user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    proposal_rationale TEXT NULL,
    term_months INTEGER NULL CHECK (term_months IS NULL OR term_months BETWEEN 1 AND 120),
    result_note TEXT NULL,
    confirmed_at TIMESTAMPTZ NULL,
    confirmed_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL
);
-- Only one running election per role.
CREATE UNIQUE INDEX IF NOT EXISTS uq_role_elections_open ON role_elections(role_id) WHERE status IN ('nominating','proposed');
CREATE INDEX IF NOT EXISTS idx_role_elections_circle ON role_elections(organization_id, circle_id, created_at DESC);

CREATE TABLE IF NOT EXISTS election_nominations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    election_id UUID NOT NULL REFERENCES role_elections(id) ON DELETE CASCADE,
    nominee_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    nominated_by UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    reason VARCHAR(1000) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (election_id, nominated_by)
);
CREATE INDEX IF NOT EXISTS idx_nominations_election ON election_nominations(election_id);

CREATE TABLE IF NOT EXISTS election_objections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    election_id UUID NOT NULL REFERENCES role_elections(id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body VARCHAR(2000) NOT NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','withdrawn')),
    resolution_note VARCHAR(2000) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_objections_election ON election_objections(election_id);

-- ------------------------------------------------------- assignment history

ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS assignment_type VARCHAR(20) NOT NULL DEFAULT 'direct'
    CHECK (assignment_type IN ('direct','appointment','election'));
ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS valid_from DATE NOT NULL DEFAULT CURRENT_DATE;
ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS valid_to DATE NULL;
ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS ended_reason VARCHAR(30) NULL
    CHECK (ended_reason IS NULL OR ended_reason IN ('removed','replaced','resigned','term_ended','role_removed'));
ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS election_id UUID NULL REFERENCES role_elections(id) ON DELETE SET NULL;
ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS decision_note VARCHAR(2000) NULL;
ALTER TABLE role_assignments ADD COLUMN IF NOT EXISTS decided_by UUID NULL REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_assignments_expiry ON role_assignments(valid_to) WHERE deleted_at IS NULL AND valid_to IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_assignments_role_hist ON role_assignments(role_id, valid_from DESC);

-- --------------------------------------------------------------- templates

CREATE TABLE IF NOT EXISTS standard_role_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    role_type VARCHAR(30) NOT NULL
        CHECK (role_type IN ('CIRCLE_LEAD','CIRCLE_REPRESENTATIVE','FACILITATOR','SECRETARY')),
    display_name VARCHAR(120) NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    accountabilities JSONB NOT NULL DEFAULT '[]',
    appointment_method VARCHAR(20) NOT NULL DEFAULT 'election' CHECK (appointment_method IN ('appointment','election')),
    term_months INTEGER NULL CHECK (term_months IS NULL OR term_months BETWEEN 1 AND 120),
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID NULL,
    updated_by UUID NULL,
    UNIQUE (organization_id, role_type)
);

CREATE TABLE IF NOT EXISTS standard_role_template_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    template_id UUID NOT NULL REFERENCES standard_role_templates(id) ON DELETE CASCADE,
    role_type VARCHAR(30) NOT NULL,
    version INTEGER NOT NULL,
    snapshot JSONB NOT NULL,
    changed_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_srt_history ON standard_role_template_history(organization_id, role_type, version DESC);

-- ---------------------------------------------------------------- meetings

ALTER TABLE meetings ADD COLUMN IF NOT EXISTS secretary_id UUID NULL REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS facilitator_is_substitute BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS secretary_is_substitute BOOLEAN NOT NULL DEFAULT FALSE;

-- Events for a later calendar synchronisation (e.g. Outlook). Only written here; a connector processes them.
CREATE TABLE IF NOT EXISTS meeting_calendar_outbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    event_type VARCHAR(20) NOT NULL CHECK (event_type IN ('organizer_changed','participants_changed','rescheduled','cancelled')),
    payload JSONB NOT NULL DEFAULT '{}',
    status VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS idx_calendar_outbox_pending ON meeting_calendar_outbox(created_at) WHERE status = 'pending';
