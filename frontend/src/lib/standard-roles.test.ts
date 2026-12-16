import { describe, expect, it } from 'vitest'
import { daysUntil, electionStep, groupRolesByKind, roleKind, tallyNominations, termEndsSoon, type RoleType } from '@/lib/standard-roles'

const role = (role_type: RoleType, project_id: string | null = null) => ({ role_type, project_id })

describe('role kinds', () => {
  it('tells standard, project and functional roles apart', () => {
    expect(roleKind(role('FACILITATOR'))).toBe('standard')
    expect(roleKind(role('CUSTOM', 'p1'))).toBe('project')
    expect(roleKind(role('CUSTOM'))).toBe('functional')
  })

  it('groups roles and orders standard roles canonically', () => {
    const groups = groupRolesByKind([role('SECRETARY'), role('CUSTOM'), role('CIRCLE_LEAD'), role('CUSTOM', 'p1')])
    expect(groups.standard.map((r) => r.role_type)).toEqual(['CIRCLE_LEAD', 'SECRETARY'])
    expect(groups.functional).toHaveLength(1)
    expect(groups.project).toHaveLength(1)
  })
})

describe('terms', () => {
  const now = new Date('2025-06-10T09:00:00')
  it('counts the days until the last day of a term', () => {
    expect(daysUntil('2025-06-10', now)).toBe(0)
    expect(daysUntil('2025-06-20', now)).toBe(10)
    expect(daysUntil('2025-06-01', now)).toBeLessThan(0)
    expect(daysUntil(null, now)).toBeNull()
  })

  it('warns shortly before a term ends but not for ended or unlimited terms', () => {
    expect(termEndsSoon('2025-06-25', now)).toBe(true)
    expect(termEndsSoon('2025-09-25', now)).toBe(false)
    expect(termEndsSoon('2025-06-01', now)).toBe(false)
    expect(termEndsSoon(null, now)).toBe(false)
  })
})

describe('election progress', () => {
  it('follows the status, the nominations and open objections', () => {
    expect(electionStep('nominating', 0, 0)).toBe(1)
    expect(electionStep('nominating', 2, 0)).toBe(2)
    expect(electionStep('proposed', 2, 1)).toBe(3)
    expect(electionStep('proposed', 2, 0)).toBe(4)
    expect(electionStep('confirmed', 2, 0)).toBe(5)
    expect(electionStep('cancelled', 2, 0)).toBe(0)
  })

  it('counts nominations per person, most nominated first', () => {
    const tally = tallyNominations([
      { nominee_id: 'b', nominee_name: 'Ben' },
      { nominee_id: 'a', nominee_name: 'Ann' },
      { nominee_id: 'b', nominee_name: 'Ben' },
    ])
    expect(tally).toEqual([
      { nominee_id: 'b', nominee_name: 'Ben', count: 2 },
      { nominee_id: 'a', nominee_name: 'Ann', count: 1 },
    ])
  })
})
