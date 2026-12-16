import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { Section, StatusPill } from '@/components/kit'
import { fmtDate, fmtDateTime, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'

interface Overview {
  to_prepare: { id: string; title: string; meeting_id: string; meeting_title: string; scheduled_at: string }[]
  actions: { id: string; title: string; status: string; due_date: string | null; overdue: boolean | null; meeting_id: string; meeting_title: string }[]
  requests: { id: string; title: string; role_name: string; meeting_id: string; meeting_title: string }[]
  decisions: { id: string; title: string; outcome: string; created_at: string; meeting_id: string; circle_name: string | null }[]
}

function Block({ title, empty, children }: Readonly<{ title: string; empty: boolean; children: ReactNode }>) {
  const { t } = useT()
  if (empty) return null
  return (
    <div>
      <div className="font-mono-label mb-1 text-muted-foreground">{t(title)}</div>
      <ul className="grid gap-1 text-sm">{children}</ul>
    </div>
  )
}

/** Topics to prepare, follow-up actions, requests to my roles and recent decisions that come from meetings. */
export function MeetingAttention({ index }: Readonly<{ index: number }>) {
  const { t, lang } = useT()
  const { data } = useGet<Overview>('/meetings/my-overview')
  if (!data) return null
  const nothing = data.to_prepare.length + data.actions.length + data.requests.length + data.decisions.length === 0
  if (nothing) return null
  return (
    <Section title={t('From your meetings')} index={index}>
      <div className="grid gap-4">
        <Block title="Topics you brought in" empty={data.to_prepare.length === 0}>
          {data.to_prepare.map((p) => <li key={p.id}><Link className="hover:text-primary" to={`/meetings/${p.meeting_id}?tab=prepare`}>{p.title}</Link><span className="ml-2 text-xs text-muted-foreground">{p.meeting_title} · {fmtDateTime(p.scheduled_at, lang)}</span></li>)}
        </Block>
        <Block title="Follow-up actions from meetings" empty={data.actions.length === 0}>
          {data.actions.map((a) => <li key={a.id} className="flex items-center justify-between gap-2"><Link className="truncate hover:text-primary" to={`/work?task=${a.id}`}>{a.title}</Link><span className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">{fmtDate(a.due_date, lang)}<StatusPill status={a.overdue ? 'blocked' : a.status} /></span></li>)}
        </Block>
        <Block title="Requests to your roles" empty={data.requests.length === 0}>
          {data.requests.map((r) => <li key={r.id}><Link className="hover:text-primary" to={`/meetings/${r.meeting_id}`}>{r.title}</Link><span className="ml-2 text-xs text-muted-foreground">{r.role_name} · {r.meeting_title}</span></li>)}
        </Block>
        <Block title="Recent decisions" empty={data.decisions.length === 0}>
          {data.decisions.map((d) => <li key={d.id}><Link className="hover:text-primary" to={`/meetings/${d.meeting_id}`}>{d.title}</Link><span className="ml-2 text-xs text-muted-foreground">{d.circle_name} · {fmtDate(d.created_at, lang)}</span></li>)}
        </Block>
      </div>
    </Section>
  )
}
