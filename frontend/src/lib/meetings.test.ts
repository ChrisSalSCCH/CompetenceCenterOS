import { describe, expect, it } from 'vitest'
import { buildRrule, formatClock, groupByDay, monthGrid, nextPhaseKey, nextTarget, num, parseGuests, timeState } from '@/lib/meetings'
import { currentTimebox, phaseElapsed } from '@/lib/meetings-live'
import type { LiveState, MeetingRow, Phase } from '@/lib/meetings-types'

const phase = (key: string, kind: string, scope: Phase['scope'] = 'meeting', timebox: number | null = 5): Phase => ({ key, title: key, kind, timebox_min: timebox, agenda: true, logged: true, scope, description: '' })

const TACTICAL = [phase('checkin', 'checkin'), phase('triage', 'tension'), phase('closing', 'closing')]
const GOVERNANCE = [phase('checkin', 'checkin'), phase('agenda_building', 'custom'), phase('presentation', 'proposal', 'item'), phase('decision', 'proposal', 'item'), phase('closing', 'closing')]

describe('nextTarget', () => {
  it('goes through the topics of a phase before the next phase', () => {
    const agenda = [{ phase_key: 'checkin', kind: 'checkin' }, { phase_key: 'triage', kind: 'tension' }, { phase_key: 'triage', kind: 'tension' }, { phase_key: 'closing', kind: 'closing' }]
    expect(nextTarget(TACTICAL, 'checkin', agenda, 0)).toEqual({ kind: 'phase', key: 'triage' })
    expect(nextTarget(TACTICAL, 'triage', agenda, 1)).toEqual({ kind: 'step', index: 2 })
    expect(nextTarget(TACTICAL, 'triage', agenda, 2)).toEqual({ kind: 'phase', key: 'closing' })
    expect(nextTarget(TACTICAL, 'closing', agenda, 3)).toBeNull()
  })

  it('enters the proposal process through the first proposal and moves on proposal by proposal', () => {
    const agenda = [{ phase_key: 'checkin', kind: 'checkin' }, { phase_key: 'presentation', kind: 'proposal' }, { phase_key: 'presentation', kind: 'proposal' }, { phase_key: 'closing', kind: 'closing' }]
    expect(nextTarget(GOVERNANCE, 'agenda_building', agenda, 0)).toEqual({ kind: 'step', index: 1 })
    expect(nextTarget(GOVERNANCE, 'decision', [{ ...agenda[0] }, { phase_key: 'decision', kind: 'proposal' }, { phase_key: 'presentation', kind: 'proposal' }], 1)).toEqual({ kind: 'step', index: 2 })
    // after the last proposal the flow continues with the closing round
    expect(nextTarget(GOVERNANCE, 'decision', agenda, 2)).toEqual({ kind: 'phase', key: 'closing' })
  })

  it('skips process phases when there is no proposal on the agenda', () => {
    const agenda = [{ phase_key: 'checkin', kind: 'checkin' }, { phase_key: 'closing', kind: 'closing' }]
    expect(nextTarget(GOVERNANCE, 'agenda_building', agenda, 0)).toEqual({ kind: 'phase', key: 'closing' })
  })
})

describe('nextPhaseKey', () => {
  it('returns the following phase of the same scope', () => {
    expect(nextPhaseKey(GOVERNANCE, 'presentation', 'item')).toBe('decision')
    expect(nextPhaseKey(GOVERNANCE, 'decision', 'item')).toBeNull()
    expect(nextPhaseKey(TACTICAL, null)).toBe('checkin')
  })
})

describe('timers', () => {
  it('warns at 80 percent of the timebox and signals when it is over', () => {
    expect(timeState(100, null)).toBe('none')
    expect(timeState(60, 5)).toBe('ok')
    expect(timeState(240, 5)).toBe('warning')
    expect(timeState(300, 5)).toBe('over')
  })

  it('formats the clock with hours only when needed', () => {
    expect(formatClock(65)).toBe('01:05')
    expect(formatClock(-3)).toBe('00:00')
    expect(formatClock(3725)).toBe('1:02:05')
  })

  it('prefers the timebox of the topic over the one of the phase', () => {
    expect(currentTimebox(TACTICAL, 'triage', 12)).toBe(12)
    expect(currentTimebox(TACTICAL, 'triage', null)).toBe(5)
    expect(currentTimebox(TACTICAL, 'unknown', null)).toBeNull()
  })

  it('keeps counting between server updates, but not while paused', () => {
    const base = { phase_elapsed_s: 100, received_at: 1_000_000, meeting: { paused: false, status: 'in_progress' } } as unknown as LiveState
    expect(phaseElapsed(base, 1_030_000)).toBe(130)
    const paused = { ...base, meeting: { paused: true, status: 'in_progress' } } as unknown as LiveState
    expect(phaseElapsed(paused, 1_030_000)).toBe(100)
  })
})

describe('calendar', () => {
  it('builds month grids of full weeks starting on Monday', () => {
    const grid = monthGrid(2026, 1) // February 2026 starts on a Sunday
    expect(grid.length % 7).toBe(0)
    expect(grid[0].getDay()).toBe(1)
    expect(grid.some((d) => d.getMonth() === 1 && d.getDate() === 28)).toBe(true)
  })

  it('groups meetings by their local day', () => {
    const rows = [{ id: 'a', scheduled_at: '2026-05-04T08:00:00Z' }, { id: 'b', scheduled_at: '2026-05-04T09:00:00Z' }, { id: 'c', scheduled_at: '2026-05-06T09:00:00Z' }] as MeetingRow[]
    const groups = groupByDay(rows)
    expect(groups.size).toBe(2)
    expect([...groups.values()][0].map((m) => m.id)).toEqual(['a', 'b'])
  })
})

describe('inputs', () => {
  it('builds the recurrence rules of the dialog', () => {
    expect(buildRrule('none', 'TU')).toBe('')
    expect(buildRrule('weekly', 'TU')).toBe('FREQ=WEEKLY;BYDAY=TU')
    expect(buildRrule('biweekly', 'FR')).toBe('FREQ=WEEKLY;INTERVAL=2;BYDAY=FR')
  })

  it('parses guests line by line and drops invalid emails', () => {
    const guests = parseGuests('Eva Kunz, eva@kunz.at, Kunz GmbH\n\nMax Muster, not-an-email\nSolo')
    expect(guests).toEqual([{ name: 'Eva Kunz', email: 'eva@kunz.at', company: 'Kunz GmbH' }, { name: 'Max Muster' }, { name: 'Solo' }])
  })

  it('reads numbers from untyped summaries', () => {
    expect(num({ a: '12.5' }, 'a')).toBe(12.5)
    expect(num({ a: '' }, 'a')).toBeNull()
    expect(num({}, 'a')).toBeNull()
  })
})
