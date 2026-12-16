import api from '@/lib/api'
import type { MeetingRow, MeetingType, Phase } from '@/lib/meetings-types'

export const MEETING_TYPES: { key: MeetingType; label: string }[] = [
  { key: 'tactical', label: 'Tactical meeting' },
  { key: 'governance', label: 'Governance meeting' },
  { key: 'strategy', label: 'Strategy meeting' },
  { key: 'retrospective', label: 'Retrospective' },
  { key: 'sync', label: 'Sync meeting' },
  { key: 'general', label: 'General circle meeting' },
  { key: 'custom', label: 'Custom meeting' },
]

export function typeLabel(type: string): string {
  return MEETING_TYPES.find((t) => t.key === type)?.label ?? type
}

/** Key of the phase after `current`, or null at the end. */
export function nextPhaseKey(phases: Phase[], current: string | null, scope: Phase['scope'] = 'meeting'): string | null {
  const keys = phases.filter((p) => p.scope === scope).map((p) => p.key)
  const i = current ? keys.indexOf(current) : -1
  return i + 1 < keys.length ? keys[i + 1] : null
}

export type Target = { kind: 'phase'; key: string } | { kind: 'step'; index: number }

/**
 * Where "next" leads: on to the next topic of the same phase (several tensions, several proposals), else to the next phase.
 * Process phases of a proposal (scope "item") are entered through the first proposal on the agenda.
 */
export function nextTarget(phases: Phase[], phaseKey: string | null, agenda: { phase_key: string | null; kind: string }[], step: number): Target | null {
  const cur = phases.find((p) => p.key === phaseKey)
  const item = agenda[step]
  if (cur?.scope === 'item' && item) {
    const idx = agenda.findIndex((a, i) => i > step && a.kind === item.kind)
    if (idx >= 0) return { kind: 'step', index: idx }
  } else if (item && item.phase_key === phaseKey) {
    const idx = agenda.findIndex((a, i) => i > step && a.phase_key === phaseKey)
    if (idx >= 0) return { kind: 'step', index: idx }
  }
  const from = phases.findIndex((p) => p.key === phaseKey)
  for (let j = from + 1; j < phases.length; j += 1) {
    const ph = phases[j]
    if (ph.scope === 'item') {
      const first = agenda.findIndex((a) => a.kind === ph.kind)
      if (first >= 0 && cur?.scope !== 'item') return { kind: 'step', index: first }
    } else {
      return { kind: 'phase', key: ph.key }
    }
  }
  return null
}

export type TimeState = 'ok' | 'warning' | 'over' | 'none'

/** How a running phase compares with its timebox: warning from 80 percent, over after 100 percent. */
export function timeState(elapsedSeconds: number, timeboxMin: number | null | undefined): TimeState {
  if (!timeboxMin) return 'none'
  const ratio = elapsedSeconds / (timeboxMin * 60)
  if (ratio >= 1) return 'over'
  return ratio >= 0.8 ? 'warning' : 'ok'
}

export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  const ss = String(s % 60).padStart(2, '0')
  if (s >= 3600) return `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${ss}`
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${ss}`
}

export function dayKey(iso: string): string {
  const d = new Date(iso)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** The days of a month grid (Monday first), including the days of neighbouring months that fill the weeks. */
export function monthGrid(year: number, month: number): Date[] {
  const first = new Date(year, month, 1)
  const offset = (first.getDay() + 6) % 7
  const start = new Date(year, month, 1 - offset)
  const last = new Date(year, month + 1, 0)
  const total = Math.ceil((offset + last.getDate()) / 7) * 7
  return Array.from({ length: total }, (_, i) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + i))
}

export function groupByDay(meetings: MeetingRow[]): Map<string, MeetingRow[]> {
  const map = new Map<string, MeetingRow[]>()
  for (const m of meetings) {
    const key = dayKey(m.scheduled_at)
    map.set(key, [...(map.get(key) ?? []), m])
  }
  return map
}

/** Read a value from an untyped summary of an entity card. */
export function num(summary: Record<string, unknown>, key: string): number | null {
  const v = summary[key]
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isNaN(n) ? null : n
}

export function text(summary: Record<string, unknown>, key: string): string {
  const v = summary[key]
  return typeof v === 'string' || typeof v === 'number' ? String(v) : ''
}

/** Download a file the API protects with the session token (calendar entries, PDF). */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const res = await api.get<Blob>(path, { responseType: 'blob' })
  const url = URL.createObjectURL(res.data)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export const WEEKDAYS: { code: string; label: string }[] = [
  { code: 'MO', label: 'Mon' }, { code: 'TU', label: 'Tue' }, { code: 'WE', label: 'Wed' }, { code: 'TH', label: 'Thu' }, { code: 'FR', label: 'Fri' },
]

export type Recurrence = 'none' | 'daily' | 'weekly' | 'biweekly' | 'monthly'

/** Build the RRULE of the simple recurrence choices of the scheduling dialog. */
export function buildRrule(kind: Recurrence, weekday: string): string {
  switch (kind) {
    case 'daily': return 'FREQ=DAILY'
    case 'weekly': return `FREQ=WEEKLY;BYDAY=${weekday}`
    case 'biweekly': return `FREQ=WEEKLY;INTERVAL=2;BYDAY=${weekday}`
    case 'monthly': return 'FREQ=MONTHLY'
    default: return ''
  }
}

export interface GuestInput {
  name: string
  email?: string
  company?: string
}

/** One guest per line: "Name, email, company" (email and company are optional). */
export function parseGuests(input: string): GuestInput[] {
  return input
    .split('\n')
    .map((line) => line.split(',').map((p) => p.trim()))
    .filter((parts) => parts[0])
    .map(([name, email, company]) => ({
      name: name.slice(0, 160),
      ...(email && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email) ? { email } : {}),
      ...(company ? { company: company.slice(0, 160) } : {}),
    }))
}

export function describeRrule(rrule: string): string {
  if (rrule.includes('INTERVAL=2')) return 'Every two weeks'
  if (rrule.includes('FREQ=WEEKLY')) return 'Weekly'
  if (rrule.includes('FREQ=DAILY')) return 'Daily'
  if (rrule.includes('FREQ=MONTHLY')) return 'Monthly'
  return rrule
}
