import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Download, FileCheck2, Printer, RefreshCw, Send } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { EmptyState, LoadingBlock, Pill, Section, StatusPill } from '@/components/kit'
import { fmtDate, fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { downloadFile } from '@/lib/meetings'
import type { MinutesRecord } from '@/lib/meetings-types'

interface VersionRow {
  version: number
  change_note: string | null
  created_at: string
  changed_by_name: string | null
}

const QUIET = ['checkin', 'closing']

function List({ title, items }: Readonly<{ title: string; items: { key: string; node: ReactNode }[] }>) {
  const { t } = useT()
  if (items.length === 0) return null
  return (
    <section className="break-inside-avoid">
      <h3 className="font-mono-label mb-1 text-muted-foreground">{t(title)}</h3>
      <ul className="grid gap-1 text-sm">{items.map((i) => <li key={i.key}>{i.node}</li>)}</ul>
    </section>
  )
}

export function MinutesView({ meetingId, canDocument, finished }: Readonly<{ meetingId: string; canDocument: boolean; finished: boolean }>) {
  const { t, lang } = useT()
  const act = useAct()
  const { data, isLoading, error } = useGet<MinutesRecord>(`/meetings/${meetingId}/minutes`)
  const [editing, setEditing] = useState(false)
  const [summary, setSummary] = useState('')
  const [notes, setNotes] = useState<Record<string, { notes: string; outcome: string }>>({})
  const [reason, setReason] = useState('')
  const [showVersions, setShowVersions] = useState(false)
  const { data: versions } = useGet<VersionRow[]>(showVersions ? `/meetings/${meetingId}/minutes/versions` : null)

  if (isLoading) return <LoadingBlock rows={4} />
  if (error?.status === 404 || !data) {
    return (
      <EmptyState
        title={t('No minutes yet')}
        hint={finished ? t('The draft is built from the agenda, decisions, tasks and KPIs of the meeting.') : t('Minutes are drafted when the meeting ends.')}
        action={canDocument && finished ? <Button onClick={() => act('post', `/meetings/${meetingId}/minutes/generate`)}><RefreshCw className="mr-1 h-4 w-4" />{t('Create the draft')}</Button> : undefined}
      />
    )
  }

  const c = data.content
  const published = data.status === 'published'
  const startEdit = () => {
    setSummary(c.summary)
    setNotes(Object.fromEntries(c.agenda.map((a) => [a.id, { notes: a.notes, outcome: a.outcome }])))
    setReason('')
    setEditing(true)
  }
  const save = async () => {
    const changed = Object.fromEntries(Object.entries(notes).filter(([id, v]) => { const a = c.agenda.find((x) => x.id === id); return a && (a.notes !== v.notes || a.outcome !== v.outcome) }))
    const res = await act('patch', `/meetings/${meetingId}/minutes`, { summary, agenda_notes: changed, change_note: reason || undefined })
    if (res) setEditing(false)
  }
  const when = fmtDateTime(c.meeting.scheduled_at, lang)

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <StatusPill status={data.status} /><Pill>{t('Version')} {data.version}</Pill>
        {data.published_at && <span className="text-xs text-muted-foreground">{t('Published')} {fmtDate(data.published_at, lang)}</span>}
        <span className="ml-auto flex flex-wrap gap-2">
          {data.can_edit && !editing && <Button size="sm" variant="outline" onClick={startEdit}>{published ? t('Correct') : t('Edit')}</Button>}
          {data.can_edit && !published && !editing && <Button size="sm" variant="outline" onClick={() => act('post', `/meetings/${meetingId}/minutes/generate`)}><RefreshCw className="mr-1 h-4 w-4" />{t('Rebuild draft')}</Button>}
          {data.can_edit && data.status === 'draft' && <Button size="sm" onClick={() => act('post', `/meetings/${meetingId}/minutes/review`)}><FileCheck2 className="mr-1 h-4 w-4" />{t('Mark as checked')}</Button>}
          {data.can_edit && data.status === 'reviewed' && <Button size="sm" onClick={() => act('post', `/meetings/${meetingId}/minutes/publish`)}><Send className="mr-1 h-4 w-4" />{t('Publish')}</Button>}
          <Button size="sm" variant="outline" onClick={() => window.print()}><Printer className="mr-1 h-4 w-4" />{t('Print')}</Button>
          <Button size="sm" variant="outline" onClick={() => downloadFile(`/meetings/${meetingId}/minutes.pdf?lang=${lang}`, 'minutes.pdf')}><Download className="mr-1 h-4 w-4" />PDF</Button>
          <Button size="sm" variant="ghost" onClick={() => setShowVersions(!showVersions)}>{t('Versions')}</Button>
        </span>
      </div>
      {showVersions && (
        <ul className="rounded-lg border p-3 text-sm print:hidden">
          {(versions ?? []).map((v) => <li key={v.version}><span className="font-mono">v{v.version}</span> · {fmtDateTime(v.created_at, lang)} · {v.changed_by_name ?? '–'}{v.change_note ? ` · ${v.change_note}` : ''}</li>)}
        </ul>
      )}

      <Section title={`${t('Minutes')}: ${c.meeting.title}`} index={1}>
        <div className="grid gap-5">
          <p className="text-sm text-muted-foreground">{c.meeting.circle} · {when} · {c.meeting.actual_min ?? c.meeting.planned_min} min · {t('Facilitator')}: {c.facilitator ?? '–'} · {t('Secretary')}: {c.secretary ?? '–'}</p>
          <p className="text-sm">{c.participants.map((p) => p.name + (p.attended ? '' : ` (${t('absent')})`)).join(', ')}{c.guests.length > 0 && ` · ${t('Guests')}: ${c.guests.map((g) => g.name).join(', ')}`}</p>
          {editing ? (
            <div className="grid gap-2">
              <Textarea rows={4} value={summary} maxLength={10000} onChange={(e) => setSummary(e.target.value)} placeholder={t('Summary')} aria-label={t('Summary')} />
              {published && <Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder={t('Why is this corrected? (required)')} aria-label={t('Reason for the correction')} />}
            </div>
          ) : c.summary && <p className="whitespace-pre-line text-sm">{c.summary}</p>}

          <section>
            <h3 className="font-mono-label mb-1 text-muted-foreground">{t('Agenda')}</h3>
            <ol className="grid gap-2">
              {c.agenda.map((a) => {
                const current = notes[a.id] ?? { notes: a.notes, outcome: a.outcome }
                return (
                  <li key={a.id} className="text-sm">
                    <div className="font-medium">{a.position + 1}. {a.title} {a.status !== 'done' && !QUIET.includes(a.kind) && <Pill tone="ochre">{t('not finished')}</Pill>}</div>
                    {editing && !QUIET.includes(a.kind) ? (
                      <div className="mt-1 grid gap-1">
                        <Textarea rows={2} value={current.notes} onChange={(e) => setNotes({ ...notes, [a.id]: { ...current, notes: e.target.value } })} aria-label={`${t('Notes')}: ${a.title}`} />
                        <Input value={current.outcome} onChange={(e) => setNotes({ ...notes, [a.id]: { ...current, outcome: e.target.value } })} aria-label={`${t('Outcome')}: ${a.title}`} />
                      </div>
                    ) : (
                      <>{a.notes && <p className="whitespace-pre-line text-muted-foreground">{a.notes}</p>}{a.outcome && <p className="text-[hsl(var(--forest))]">→ {a.outcome}</p>}</>
                    )}
                  </li>
                )
              })}
            </ol>
          </section>

          <List title="KPIs" items={c.kpis.map((k) => ({ key: k.id, node: <>{k.name}: <span className="font-mono">{k.current_value} {k.unit}</span> ({t('Target')} {k.target_value})</> }))} />
          <List title="Projects" items={c.projects.map((p) => ({ key: p.id, node: <>{p.name} <StatusPill status={p.status} /></> }))} />
          <List title="Decisions" items={c.decisions.map((d) => ({ key: d.id, node: <><span className="font-medium">{d.title}</span>{d.rationale && ` – ${d.rationale}`}</> }))} />
          <List title="Governance changes" items={c.governance_changes.map((g) => ({ key: g.id, node: g.summary }))} />
          <List title="Follow-up actions" items={c.tasks.map((x) => ({ key: x.id, node: <><Link className="text-primary hover:underline print:text-foreground" to={`/work?task=${x.id}`}>{x.title}</Link>{x.assignee && ` (${x.assignee})`}{x.due_date && `, ${fmtDate(x.due_date, lang)}`} {x.current_status && <StatusPill status={x.current_status} />}</> }))} />
          <List title="Other outcomes" items={c.outcomes.map((o) => ({ key: o.id, node: <>{o.title} <Pill>{t(o.type)}</Pill></> }))} />
          <List title="Themes of the retrospective" items={c.retro.map((r) => ({ key: r.title, node: <>{r.title} <Pill>{r.votes} {t('dots')}</Pill></> }))} />
          <List title="Open tensions" items={c.open_tensions.map((x) => ({ key: x.id, node: `${x.title} (${t(x.priority)})` }))} />
          <List title="Deferred topics" items={c.deferred.map((d) => ({ key: d.id, node: d.title }))} />
        </div>
        {editing && (
          <div className="mt-4 flex gap-2 border-t pt-3 print:hidden">
            <Button onClick={save} disabled={published && !reason.trim()}>{t('Save')}</Button>
            <Button variant="outline" onClick={() => setEditing(false)}>{t('Cancel')}</Button>
          </div>
        )}
      </Section>
    </div>
  )
}
