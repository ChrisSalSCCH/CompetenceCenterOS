import { Link } from 'react-router'
import { Section, StatusPill } from '@/components/kit'
import { fmtDate, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { typeLabel } from '@/lib/meetings'
import type { BacklinkRow, EntityType } from '@/lib/meetings-types'

/** "Meetings and decisions": where this project, role, KPI, opportunity ... was discussed. */
export function MeetingBacklinks({ entityType, entityId, index = 9, compact = false }: Readonly<{ entityType: EntityType; entityId: string; index?: number; compact?: boolean }>) {
  const { t, lang } = useT()
  const { data } = useGet<BacklinkRow[]>('/meetings/backlinks', { entity_type: entityType, entity_id: entityId })
  if (!data || data.length === 0) return null
  if (compact) {
    return (
      <div className="mt-3 border-t pt-2 text-xs">
        <div className="font-mono-label mb-1 text-muted-foreground">{t('Meetings and decisions')}</div>
        <ul className="grid gap-0.5">{data.slice(0, 3).map((m) => <li key={m.meeting_id}><Link className="text-primary hover:underline" to={`/meetings/${m.meeting_id}`}>{m.title}</Link> <span className="text-muted-foreground">{fmtDate(m.scheduled_at, lang)}</span></li>)}</ul>
      </div>
    )
  }
  return (
    <Section title={t('Meetings and decisions')} index={index}>
      <ul className="grid gap-2">
        {data.map((m) => (
          <li key={m.meeting_id} className="text-sm">
            <Link className="font-medium text-primary hover:underline" to={`/meetings/${m.meeting_id}`}>{m.title}</Link>
            <span className="ml-2 text-xs text-muted-foreground">{fmtDate(m.scheduled_at, lang)} · {t(typeLabel(m.meeting_type))} · {m.circle_name}</span>
            {m.decisions.length > 0 && (
              <ul className="mt-1 grid gap-0.5 border-l-2 pl-3">{m.decisions.map((d) => <li key={d.id} className="flex items-center gap-2 text-xs"><StatusPill status="done" />{d.title}</li>)}</ul>
            )}
          </li>
        ))}
      </ul>
    </Section>
  )
}
