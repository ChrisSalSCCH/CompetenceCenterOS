import { useState } from 'react'
import { Link } from 'react-router'
import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { AgendaEditor } from '@/components/meetings/AgendaEditor'
import { AssistantPanel } from '@/components/meetings/AssistantPanel'
import { ContextEditor } from '@/components/meetings/ContextEditor'
import { RefsPanel } from '@/components/meetings/RefsPanel'
import { Pill, Section, StatusPill } from '@/components/kit'
import { fmtDate, fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { EntityHit, MeetingFull, PreparationData } from '@/lib/meetings-types'

const QUERIES: [string, string][] = [
  ['active_projects', 'Active projects of the circle'],
  ['critical_projects', 'Critical projects'],
  ['overdue_milestones', 'Overdue milestones'],
  ['open_actions', 'Open follow-up actions'],
  ['critical_metrics', 'KPIs far from target'],
  ['open_risks', 'Open risks'],
  ['upcoming_opportunities', 'Opportunities closing within 120 days'],
]

function QueryAdder({ meeting }: Readonly<{ meeting: MeetingFull }>) {
  const { t } = useT()
  const act = useAct()
  const [name, setName] = useState('active_projects')
  const { data } = useGet<EntityHit[]>(`/meetings/queries/${name}`, { circle_id: meeting.circle_id })
  const addAll = async () => {
    for (const hit of data ?? []) {
      await act('post', `/meetings/${meeting.id}/refs`, { entity_type: hit.entity_type, entity_id: hit.entity_id })
    }
  }
  return (
    <div className="grid gap-2 rounded-lg border p-3">
      <div className="font-mono-label text-muted-foreground">{t('Add from a query')}</div>
      <div className="flex flex-wrap gap-2">
        <Select value={name} onValueChange={setName}>
          <SelectTrigger className="w-72" aria-label={t('Query')}><SelectValue /></SelectTrigger>
          <SelectContent>{QUERIES.map(([k, l]) => <SelectItem key={k} value={k}>{t(l)}</SelectItem>)}</SelectContent>
        </Select>
        <Button size="sm" variant="outline" disabled={!data || data.length === 0} onClick={addAll}><Plus className="mr-1 h-4 w-4" />{t('Add all')} ({data?.length ?? 0})</Button>
      </div>
      <ul className="max-h-40 overflow-y-auto text-sm">
        {(data ?? []).map((h) => <li key={`${h.entity_id}-${h.subtitle}`} className="flex items-center justify-between gap-2 py-0.5"><span className="truncate">{h.title}</span><span className="truncate text-xs text-muted-foreground">{h.subtitle}</span></li>)}
      </ul>
    </div>
  )
}

function SinceLast({ meetingId }: Readonly<{ meetingId: string }>) {
  const { t, lang } = useT()
  const { data } = useGet<PreparationData>(`/meetings/${meetingId}/preparation`)
  if (!data) return null
  return (
    <div className="grid gap-3 text-sm">
      {data.previous && <p className="text-xs text-muted-foreground">{t('Previous meeting')}: <Link className="text-primary hover:underline" to={`/meetings/${data.previous.id}`}>{data.previous.title}</Link> · {fmtDateTime(data.previous.scheduled_at, lang)}</p>}
      <div>
        <div className="font-mono-label mb-1 text-muted-foreground">{t('Open follow-up actions')} ({data.open_actions.length})</div>
        {data.open_actions.length === 0 && <p className="text-muted-foreground">–</p>}
        <ul className="grid gap-1">
          {data.open_actions.slice(0, 8).map((a) => (
            <li key={a.id} className="flex items-center justify-between gap-2"><span className="truncate">{a.title}</span><span className="flex shrink-0 items-center gap-1 text-xs text-muted-foreground">{a.assignee_name ?? t('unassigned')} · {fmtDate(a.due_date, lang)}{a.overdue && <Pill tone="danger">{t('overdue')}</Pill>}</span></li>
          ))}
        </ul>
      </div>
      {data.carried.length > 0 && (
        <div>
          <div className="font-mono-label mb-1 text-muted-foreground">{t('Carried over from the last meeting')}</div>
          <ul className="grid gap-1">{data.carried.map((c) => <li key={c.id}>{c.title}</li>)}</ul>
        </div>
      )}
      {data.last_decisions.length > 0 && (
        <div>
          <div className="font-mono-label mb-1 text-muted-foreground">{t('Decisions of the last meeting')}</div>
          <ul className="grid gap-1">{data.last_decisions.map((d) => <li key={d.id} className="flex items-center justify-between gap-2"><span>{d.title}</span><StatusPill status={d.outcome} /></li>)}</ul>
        </div>
      )}
    </div>
  )
}

export function PrepWorkspace({ meeting, editable }: Readonly<{ meeting: MeetingFull; editable: boolean }>) {
  const { t } = useT()
  const freeContext = ['sync', 'custom', 'general'].includes(meeting.meeting_type)
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Section title={t('Agenda')} index={1}><AgendaEditor meeting={meeting} editable={editable} /></Section>
        <Section title={t('Data and documents for this meeting')} index={2}>
          <div className="grid gap-4">
            <RefsPanel meetingId={meeting.id} circleId={meeting.circle_id} readOnly={!editable} />
            {editable && <QueryAdder meeting={meeting} />}
          </div>
        </Section>
      </div>
      <div className="space-y-4">
        <Section title={t('Since the last meeting')} index={1}><SinceLast meetingId={meeting.id} /></Section>
        {editable && <Section title={t('Suggestions for the preparation')} index={2}><AssistantPanel meetingId={meeting.id} agent="preparation" /></Section>}
        {freeContext && <Section title={t('What this meeting is about')} index={3}><ContextEditor meetingId={meeting.id} editable={editable} /></Section>}
      </div>
    </div>
  )
}
