export type MeetingType = 'tactical' | 'governance' | 'strategy' | 'retrospective' | 'sync' | 'general' | 'custom'
export type EntityType = 'metric' | 'project' | 'task' | 'tension' | 'role' | 'circle' | 'objective' | 'risk' | 'opportunity' | 'proposal' | 'election' | 'document' | 'finance' | 'decision'

export const ENTITY_TYPES: EntityType[] = ['metric', 'project', 'task', 'tension', 'role', 'circle', 'objective', 'risk', 'opportunity', 'proposal', 'election', 'document', 'finance', 'decision']

export interface Phase {
  key: string
  title: string
  kind: string
  timebox_min: number | null
  agenda: boolean
  logged: boolean
  scope: 'meeting' | 'item'
  description: string
}

export interface MeetingRow {
  id: string
  title: string
  meeting_type: MeetingType
  scheduled_at: string
  duration_min: number
  status: 'scheduled' | 'in_progress' | 'completed' | 'cancelled'
  circle_id: string
  circle_name: string
  facilitator_name: string | null
  participant_count: number
  series_id: string | null
  template_key: string | null
  project_id: string | null
  teams_link: string | null
}

export interface MeetingTemplate {
  id: string
  key: string
  name: string
  meeting_type: MeetingType
  description: string
  phases: Phase[]
  roles: Record<string, boolean>
  decision_rules: Record<string, unknown>
  documentation: Record<string, unknown>
  version: number
  is_system: boolean
}

export interface RetroMethod {
  name: string
  columns: [string, string][]
}

export interface TemplatesResponse {
  templates: MeetingTemplate[]
  retro_methods: Record<string, RetroMethod>
}

export interface SeriesRow {
  id: string
  circle_id: string
  circle_name: string
  title: string
  template_key: string
  rrule: string
  first_start: string
  duration_min: number
  timezone: string
  teams_link: string | null
  active: boolean
  next_at: string | null
  instance_count: number
}

export interface SeriesDetail extends SeriesRow {
  instances: { id: string; title: string; scheduled_at: string; duration_min: number; status: string; series_detached: boolean }[]
}

export interface EntityHit {
  entity_type: EntityType
  entity_id: string
  title: string
  subtitle: string
  status: string
}

export interface EntityCardData extends EntityHit {
  url: string
  summary: Record<string, unknown>
  actions: string[]
}

export interface MeetingRef {
  id: string
  meeting_id: string
  agenda_item_id: string | null
  entity_type: EntityType
  entity_id: string
  mode: 'live' | 'snapshot'
  note: string | null
  snapshot_at: string | null
  live: EntityCardData | null
  snapshot: EntityCardData | null
  hidden: boolean
}

export interface AgendaItem {
  id: string
  position: number
  title: string
  kind: string
  notes: string
  outcome: string
  status: 'pending' | 'done'
  tension_id: string | null
  tension_title: string | null
  tension_description: string | null
  tension_creator: string | null
  tension_priority: string | null
  project_name: string | null
  phase_key: string | null
  proposal_id: string | null
  election_id: string | null
  description: string
  desired_outcome: string
  timebox_min: number | null
  deferred: boolean
  carried_from_id: string | null
  proposer_id: string | null
}

export interface Participant {
  user_id: string
  name: string
  attended: boolean
  avatar_color: string
  participation: 'participant' | 'voting' | 'guest'
}

export interface MeetingFull extends MeetingRow {
  facilitator_id: string | null
  secretary_id: string | null
  secretary_name: string | null
  facilitator_is_substitute: boolean
  secretary_is_substitute: boolean
  standard_facilitator_id: string | null
  standard_secretary_id: string | null
  running_elections: { id: string; status: string; role_name: string }[]
  can_document: boolean
  can_run: boolean
  current_step: number
  phase_key: string | null
  phases_snapshot: Phase[]
  paused: boolean
  started_at: string | null
  ended_at: string | null
  retro_method: string | null
  ical_uid: string
  checkin_notes: string
  notes: string
  participants: Participant[]
  agenda: AgendaItem[]
  decisions: { id: string; title: string; rationale: string; decided_by_name: string | null }[]
  tasks: { id: string; title: string; status: string; due_date: string | null; assignee_name: string | null }[]
  proposals: { id: string; title: string; status: string }[]
  metrics: { id: string; name: string; unit: string; target_value: number; current_value: number; direction: string }[]
  projects: { id: string; name: string; status: string; due_date: string | null }[]
  open_tensions: { id: string; title: string; priority: string }[]
}

export type OutcomeType = 'task' | 'project' | 'project_update' | 'decision' | 'risk' | 'tension' | 'metric_value' | 'request' | 'note' | 'proposal' | 'election'

export interface Outcome {
  id: string
  outcome_type: OutcomeType
  entity_type: string | null
  entity_id: string | null
  title: string
  detail: string
  status: 'open' | 'implemented' | 'dismissed'
  agenda_item_id: string | null
  created_at: string
  triggered_by_name: string | null
  role_name: string | null
}

export interface LiveUnchanged {
  rev: string
  server_time: string
  changed: false
}

export interface LiveState {
  rev: string
  server_time: string
  changed: true
  meeting: MeetingFull
  outcomes: Outcome[]
  phase_elapsed_s: number
  meeting_elapsed_s: number
  received_at: number
}

export interface Suggestion {
  id: string
  agent: 'preparation' | 'assistant' | 'followup'
  kind: 'agenda_item' | 'task' | 'note' | 'question'
  title: string
  detail: string
  source: 'rules' | 'llm'
  status: 'proposed' | 'accepted' | 'dismissed'
}

export interface ChecklistRow {
  id: string
  text: string
  frequency: string
  role_name: string | null
  result: { status: 'done' | 'not_done' | 'not_relevant'; comment: string | null } | null
  history: { status: string; comment: string | null; at: string }[]
  due: boolean
}

export interface ReviewData {
  since: string
  cards: EntityCardData[]
}

export interface PreparationData {
  previous: { id: string; title: string; scheduled_at: string } | null
  open_actions: { id: string; title: string; status: string; due_date: string | null; assignee_name: string | null; overdue: boolean | null }[]
  carried: { id: string; title: string; kind: string }[]
  last_decisions: { id: string; title: string; outcome: string }[]
  open_tensions: { id: string; title: string; priority: string }[]
}

export interface RetroItem {
  id: string
  column_key: string
  body: string
  group_id: string | null
  votes: number
  my_vote: boolean
  mine: boolean
  author_name: string | null
}

export interface RetroBoardData {
  method: string
  method_name: string
  columns: [string, string][]
  phase_key: string | null
  revealed: boolean
  hidden_count: number
  items: RetroItem[]
  votes_left: number
  max_votes: number
}

export interface FieldDiff {
  key: string
  before: unknown
  after: unknown
  changed: boolean
  added: string[]
  removed: string[]
}

export interface ProposalComment {
  id: string
  kind: 'question' | 'answer' | 'reaction' | 'objection' | 'comment' | 'integration'
  body: string
  status: 'open' | 'resolved' | 'withdrawn'
  resolution_note: string | null
  valid: boolean | null
  author_id: string
  author_name: string
}

export interface ProposalProcess {
  proposal: { id: string; title: string; description: string; reason: string; expected_impact: string; status: string; workflow: string; initiator_name: string; open_objections: number }
  comments: ProposalComment[]
  comparison: { op: string; entity_type: string; id: string | null; name: string; fields: FieldDiff[] }[]
  phase_key: string | null
  item_id: string
  can_run: boolean
  can_amend: boolean
  final: boolean
}

export interface MinutesContent {
  meeting: { id: string; title: string; type: string; circle: string | null; scheduled_at: string; started_at: string | null; ended_at: string | null; planned_min: number; actual_min: number | null }
  facilitator: string | null
  secretary: string | null
  participants: { name: string; attended: boolean; participation: string }[]
  guests: { name: string; company: string | null }[]
  summary: string
  agenda: { id: string; position: number; title: string; kind: string; status: string; deferred: boolean; notes: string; outcome: string }[]
  kpis: { id: string; name: string; unit: string; current_value: number; target_value: number; deviation: number }[]
  projects: { id: string; name: string; status: string }[]
  decisions: { id: string; title: string; outcome: string; rationale: string }[]
  governance_changes: { id: string; summary: string }[]
  tasks: { id: string; title: string; assignee: string | null; due_date: string | null; current_status?: string | null }[]
  outcomes: { id: string; type: string; title: string; status: string }[]
  open_tensions: { id: string; title: string; priority: string }[]
  deferred: { id: string; title: string }[]
  retro: { title: string; column: string; votes: number }[]
}

export interface MinutesRecord {
  id: string
  status: 'draft' | 'reviewed' | 'published'
  version: number
  content: MinutesContent
  can_edit: boolean
  published_at: string | null
}

export interface BacklinkRow {
  meeting_id: string
  title: string
  scheduled_at: string
  meeting_type: MeetingType
  circle_name: string
  decisions: { id: string; title: string }[]
}
