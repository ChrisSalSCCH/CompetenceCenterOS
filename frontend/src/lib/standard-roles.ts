import type { Item } from '@/lib/types'

export type StandardType = 'CIRCLE_LEAD' | 'CIRCLE_REPRESENTATIVE' | 'FACILITATOR' | 'SECRETARY'
export type RoleType = StandardType | 'CUSTOM'
export type AssignmentType = 'direct' | 'appointment' | 'election'
export type RoleKind = 'standard' | 'project' | 'functional'
export type ElectionStatus = 'nominating' | 'proposed' | 'confirmed' | 'cancelled'

export const STANDARD_TYPES: StandardType[] = ['CIRCLE_LEAD', 'CIRCLE_REPRESENTATIVE', 'FACILITATOR', 'SECRETARY']

/** English source strings; translated with t(). */
export const ROLE_TYPE_LABEL: Record<RoleType, string> = {
  CIRCLE_LEAD: 'Circle Lead',
  CIRCLE_REPRESENTATIVE: 'Circle Representative',
  FACILITATOR: 'Facilitator',
  SECRETARY: 'Secretary',
  CUSTOM: 'Functional role',
}

export const ASSIGNMENT_LABEL: Record<AssignmentType, string> = {
  direct: 'Direct assignment',
  appointment: 'Appointment',
  election: 'Election',
}

export const ELECTION_STEPS = ['Nomination', 'Proposal', 'Objections', 'Confirmation'] as const

export interface RoleKindSource {
  role_type: RoleType
  project_id?: string | null
}

export function roleKind(role: RoleKindSource): RoleKind {
  if (role.role_type !== 'CUSTOM') return 'standard'
  return role.project_id ? 'project' : 'functional'
}

/** Splits roles into standard, functional and project roles (keeps the order of each group). */
export function groupRolesByKind<T extends RoleKindSource>(roles: T[]): Record<RoleKind, T[]> {
  const out: Record<RoleKind, T[]> = { standard: [], functional: [], project: [] }
  for (const r of roles) out[roleKind(r)].push(r)
  out.standard.sort((a, b) => STANDARD_TYPES.indexOf(a.role_type as StandardType) - STANDARD_TYPES.indexOf(b.role_type as StandardType))
  return out
}

/** Whole days from `now` until the last day of a term (negative once it is over); null without a term end. */
export function daysUntil(validTo: string | null | undefined, now: Date = new Date()): number | null {
  if (!validTo) return null
  const end = new Date(`${validTo.slice(0, 10)}T23:59:59`)
  if (Number.isNaN(end.getTime())) return null
  return Math.ceil((end.getTime() - now.getTime()) / 86_400_000) - 1
}

export function termEndsSoon(validTo: string | null | undefined, now: Date = new Date(), withinDays = 30): boolean {
  const d = daysUntil(validTo, now)
  return d !== null && d >= 0 && d <= withinDays
}

/**
 * Current step of the election process: 1 nomination, 2 proposal (nominations exist), 3 objections to resolve,
 * 4 confirmation, 5 finished. 0 means cancelled.
 */
export function electionStep(status: ElectionStatus, nominations: number, openObjections: number): number {
  if (status === 'cancelled') return 0
  if (status === 'confirmed') return 5
  if (status === 'proposed') return openObjections > 0 ? 3 : 4
  return nominations > 0 ? 2 : 1
}

/** Number of nominations per nominee, most nominated first. */
export function tallyNominations(nominations: { nominee_id: string; nominee_name: string }[]): { nominee_id: string; nominee_name: string; count: number }[] {
  const map = new Map<string, { nominee_id: string; nominee_name: string; count: number }>()
  for (const n of nominations) {
    const cur = map.get(n.nominee_id)
    if (cur) cur.count += 1
    else map.set(n.nominee_id, { nominee_id: n.nominee_id, nominee_name: n.nominee_name, count: 1 })
  }
  return [...map.values()].sort((a, b) => b.count - a.count || a.nominee_name.localeCompare(b.nominee_name))
}

export interface StandardHolder {
  assignment_id: string
  user_id: string
  name: string
  avatar_color: string
  assignment_type: AssignmentType
  valid_from: string | null
  valid_to: string | null
}

export interface AssignmentHistory {
  id: string
  role_id: string
  user_id: string
  name: string
  assignment_type: AssignmentType
  valid_from: string | null
  valid_to: string | null
  ended_reason: string | null
  decision_note: string | null
  election_id: string | null
}

export interface StandardRoleCard {
  id: string
  name: string
  purpose: string
  role_type: StandardType
  accountabilities: Item[]
  domains: Item[]
  authorities: Item[]
  can_govern: boolean
  template_customized: boolean
  holder: StandardHolder | null
  history: AssignmentHistory[]
  election: { id: string; role_id: string; status: ElectionStatus; proposed_user_id: string | null; proposed_name: string | null } | null
  appointment_method: 'appointment' | 'election'
  term_months: number | null
  can_appoint: boolean
  can_moderate: boolean
}

export interface CircleMember {
  user_id: string
  name: string
  avatar_color: string
  access_level: string
  roles: { id: string; name: string; role_type: RoleType }[]
  derived: { via: 'circle_representative'; circle_id: string; circle_name: string; role_id: string }[]
}

export interface CircleStandardRoles {
  circle_id: string
  has_parent: boolean
  roles: StandardRoleCard[]
  needs_review: { id: string; name: string; review_note: string | null; holders: string[] }[]
  members: CircleMember[]
}

export interface ElectionFull {
  id: string
  status: ElectionStatus
  role: { id: string; name: string; role_type: StandardType; circle_id: string }
  circle_id: string
  circle_name: string
  role_name: string
  moderator_id: string | null
  moderator_name: string | null
  proposed_user_id: string | null
  proposed_name: string | null
  proposal_rationale: string | null
  term_months: number | null
  result_note: string | null
  confirmed_at: string | null
  confirmed_by_name: string | null
  created_at: string
  current_holders: { user_id: string; name: string }[]
  nominations: { id: string; nominee_id: string; nominee_name: string; nominated_by: string; nominated_by_name: string; reason: string; created_at: string }[]
  objections: { id: string; author_id: string; author_name: string; body: string; status: 'open' | 'resolved' | 'withdrawn'; resolution_note: string | null; created_at: string }[]
  voter_count: number
  can_moderate: boolean
  can_document: boolean
  can_nominate: boolean
  can_object: boolean
}

export interface DerivedMembership {
  circle_id: string
  circle_name: string
  via_circle_id: string
  via_circle_name: string
  role_id: string
}

export interface RoleTemplate {
  id: string
  role_type: StandardType
  display_name: string
  purpose: string
  accountabilities: string[]
  appointment_method: 'appointment' | 'election'
  term_months: number | null
  version: number
  roles: number
  customized: number
}

export interface TemplateHistoryRow {
  id: string
  role_type: StandardType
  version: number
  snapshot: { display_name?: string; purpose?: string; accountabilities?: string[]; appointment_method?: string; term_months?: number | null }
  created_at: string
  changed_by_name: string | null
}

export interface OverviewRow {
  id: string
  name: string
  role_type: StandardType
  circle_id: string
  circle_name: string
  user_id: string | null
  holder_name: string | null
  assignment_type: AssignmentType | null
  valid_to: string | null
  election_id: string | null
}
