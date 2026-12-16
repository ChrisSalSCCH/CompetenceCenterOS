import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { Camera, Check, Minus, Plus, Trash2, X } from 'lucide-react'
import { Line, LineChart, ResponsiveContainer, YAxis } from 'recharts'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { EntityCard } from '@/components/meetings/EntityCard'
import { EntityPicker } from '@/components/meetings/EntityPicker'
import { RefsPanel } from '@/components/meetings/RefsPanel'
import type { OutcomePreset } from '@/components/meetings/OutcomeDialog'
import { TensionConvertDialog, type ConvertTarget } from '@/components/TensionConvert'
import { EmptyState, LoadingBlock, Pill } from '@/components/kit'
import { fmtDate, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { num } from '@/lib/meetings'
import type { AgendaItem, ChecklistRow, EntityCardData, EntityHit, EntityType, MeetingFull, MeetingRef, ReviewData } from '@/lib/meetings-types'

const PROJECT_STATUSES = ['planned', 'active', 'on_hold', 'done', 'cancelled']

export function NotesField({ item, readOnly }: Readonly<{ item: AgendaItem; readOnly: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const [notes, setNotes] = useState(item.notes)
  const [outcome, setOutcome] = useState(item.outcome)
  useEffect(() => { setNotes(item.notes); setOutcome(item.outcome) }, [item.id, item.notes, item.outcome])
  const save = () => {
    if (notes !== item.notes || outcome !== item.outcome) act('patch', `/agenda/${item.id}`, { notes, outcome })
  }
  return (
    <div className="grid gap-3">
      <Textarea rows={4} value={notes} readOnly={readOnly} onChange={(e) => setNotes(e.target.value)} onBlur={save} placeholder={t('Notes')} aria-label={t('Notes')} />
      <Textarea rows={2} value={outcome} readOnly={readOnly} onChange={(e) => setOutcome(e.target.value)} onBlur={save} placeholder={t('Outcome')} aria-label={t('Outcome')} />
    </div>
  )
}

// ------------------------------------------------------------------ checklist

const STATUS_MARK: Record<string, string> = { done: '✓', not_done: '✕', not_relevant: '–' }
const STATUS_STYLE: Record<string, string> = { done: 'bg-[hsl(var(--forest)/0.18)]', not_done: 'bg-[hsl(var(--ochre)/0.25)]', not_relevant: 'bg-muted' }

export function ChecklistPanel({ meeting, readOnly }: Readonly<{ meeting: MeetingFull; readOnly: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const { data, isLoading } = useGet<ChecklistRow[]>(`/meetings/${meeting.id}/checklist`)
  const [text, setText] = useState('')
  if (isLoading) return <LoadingBlock rows={3} />
  const set = (id: string, status: string, comment?: string | null) => act('put', `/meetings/${meeting.id}/checklist/${id}`, { status, comment })
  const add = async () => {
    const res = await act('post', `/circles/${meeting.circle_id}/checklist`, { text: text.trim(), frequency: 'weekly' })
    if (res) setText('')
  }
  return (
    <div className="grid gap-3">
      {(data ?? []).length === 0 && <EmptyState title={t('No recurring checklist items')} hint={t('Add the items this circle checks every meeting.')} />}
      <ul className="grid gap-2">
        {(data ?? []).map((i) => (
          <li key={i.id} className={`rounded-lg border p-3 ${i.due ? '' : 'opacity-60'}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium">{i.text}{i.role_name && <span className="ml-2 text-xs text-muted-foreground">{i.role_name}</span>}{!i.due && <Pill className="ml-2">{t('not due')}</Pill>}</span>
              {!readOnly && (
                <span className="flex gap-1">
                  <Button size="sm" variant={i.result?.status === 'done' ? 'default' : 'outline'} onClick={() => set(i.id, 'done', i.result?.comment)}><Check className="mr-1 h-4 w-4" />{t('Done')}</Button>
                  <Button size="sm" variant={i.result?.status === 'not_done' ? 'default' : 'outline'} onClick={() => set(i.id, 'not_done', i.result?.comment)}><X className="mr-1 h-4 w-4" />{t('Not done')}</Button>
                  <Button size="sm" variant={i.result?.status === 'not_relevant' ? 'default' : 'outline'} onClick={() => set(i.id, 'not_relevant', i.result?.comment)}><Minus className="mr-1 h-4 w-4" />{t('Not relevant')}</Button>
                </span>
              )}
            </div>
            {i.result && !readOnly && <Input className="mt-2" defaultValue={i.result.comment ?? ''} maxLength={1000} placeholder={t('Comment')} aria-label={t('Comment')} onBlur={(e) => { if (e.target.value !== (i.result?.comment ?? '')) set(i.id, i.result?.status ?? 'done', e.target.value) }} />}
            {i.result && readOnly && <p className="mt-1 text-xs">{t(i.result.status)}{i.result.comment ? `: ${i.result.comment}` : ''}</p>}
            {i.history.length > 0 && (
              <div className="mt-2 flex items-center gap-1 text-xs text-muted-foreground" aria-label={t('History')}>
                {t('History')}:
                {i.history.map((h) => <span key={h.at} className={`rounded px-1.5 py-0.5 ${STATUS_STYLE[h.status] ?? ''}`} title={`${fmtDate(h.at)}${h.comment ? `: ${h.comment}` : ''}`}>{STATUS_MARK[h.status] ?? '–'}</span>)}
              </div>
            )}
          </li>
        ))}
      </ul>
      {!readOnly && (
        <div className="flex gap-2 border-t pt-3">
          <Input value={text} maxLength={300} onChange={(e) => setText(e.target.value)} placeholder={t('New recurring item')} aria-label={t('New recurring item')} onKeyDown={(e) => { if (e.key === 'Enter' && text.trim().length > 1) add() }} />
          <Button variant="outline" onClick={add} disabled={text.trim().length < 2}><Plus className="mr-1 h-4 w-4" />{t('Add')}</Button>
        </div>
      )}
    </div>
  )
}

// --------------------------------------------------------------------- review

function Sparkline({ card }: Readonly<{ card: EntityCardData }>) {
  const raw = card.summary.series
  const series = Array.isArray(raw) ? (raw as { value: string | number }[]).map((p) => ({ v: Number(p.value) })) : []
  if (series.length < 2) return null
  return (
    <div className="h-14" aria-hidden>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={series}><YAxis hide domain={['auto', 'auto']} /><Line type="monotone" dataKey="v" stroke="hsl(var(--primary))" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart>
      </ResponsiveContainer>
    </div>
  )
}

interface ReviewProps {
  meeting: MeetingFull
  kind: 'metrics' | 'projects' | 'risks' | 'opportunities' | 'objectives' | 'finance'
  readOnly: boolean
  onOutcome: (p: OutcomePreset) => void
}

const REVIEW_ENTITY: Record<ReviewProps['kind'], EntityType> = {
  metrics: 'metric', projects: 'project', risks: 'risk', opportunities: 'opportunity', objectives: 'objective', finance: 'finance',
}

interface ReviewCardProps {
  meetingId: string
  card: EntityCardData
  readOnly: boolean
  onOutcome: (p: OutcomePreset) => void
  extra?: { refId: string; frozen: boolean; snapshotAt: string | null }
}

function ReviewCard({ meetingId, card: c, readOnly, onOutcome, extra }: Readonly<ReviewCardProps>) {
  const { t, lang } = useT()
  const act = useAct()
  const setStatus = (status: string) => act('post', `/meetings/${meetingId}/outcomes`, { outcome_type: 'project_update', title: `${c.title}: ${status}`, project_id: c.entity_id, project_status: status })
  const changes = typeof c.summary.changes === 'object' ? (c.summary.changes as Record<string, unknown>) : null
  return (
    <li className="grid gap-2">
      <EntityCard card={c} />
      {c.entity_type === 'metric' && <Sparkline card={c} />}
      {c.entity_type === 'project' && changes && (
        <p className="text-xs text-muted-foreground">{t('Since the last meeting')}: {num(changes, 'tasks_done') ?? 0} {t('tasks done')}, {num(changes, 'tasks_new') ?? 0} {t('new tasks')}, {num(changes, 'risks_new') ?? 0} {t('new risks')}</p>
      )}
      {extra && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <Pill tone={extra.frozen ? 'ochre' : 'primary'}>{extra.frozen ? `${t('Snapshot')} ${fmtDate(extra.snapshotAt, lang)}` : t('Added to this meeting')}</Pill>
          {!readOnly && !extra.frozen && <Button size="sm" variant="ghost" className="h-7" onClick={() => act('post', `/meetings/refs/${extra.refId}/snapshot`)}><Camera className="mr-1 h-3.5 w-3.5" />{t('Freeze snapshot')}</Button>}
          {!readOnly && <Button size="sm" variant="ghost" className="h-7" aria-label={t('Remove')} onClick={() => act('delete', `/meetings/refs/${extra.refId}`)}><Trash2 className="h-3.5 w-3.5" /></Button>}
        </div>
      )}
      {!readOnly && c.entity_type === 'metric' && <Button size="sm" variant="outline" className="w-fit" onClick={() => onOutcome({ type: 'metric_value', metricId: c.entity_id, title: c.title })}>{t('Report a new value')}</Button>}
      {!readOnly && c.entity_type === 'project' && (
        <div className="flex flex-wrap items-center gap-2">
          <Select value={c.status} onValueChange={setStatus}>
            <SelectTrigger className="h-8 w-36 text-xs" aria-label={t('Status')}><SelectValue /></SelectTrigger>
            <SelectContent>{PROJECT_STATUSES.map((s) => <SelectItem key={s} value={s}>{t(s)}</SelectItem>)}</SelectContent>
          </Select>
          <Button size="sm" variant="outline" onClick={() => onOutcome({ type: 'task', projectId: c.entity_id })}>{t('Task')}</Button>
          <Button size="sm" variant="outline" onClick={() => onOutcome({ type: 'risk', projectId: c.entity_id })}>{t('Risk')}</Button>
        </div>
      )}
    </li>
  )
}

export function ReviewPanel({ meeting, kind, readOnly, onOutcome }: Readonly<ReviewProps>) {
  const { t, lang } = useT()
  const act = useAct()
  const entityType = REVIEW_ENTITY[kind]
  const { data, isLoading } = useGet<ReviewData>(`/meetings/${meeting.id}/review/${kind}`)
  const { data: refs } = useGet<MeetingRef[]>(`/meetings/${meeting.id}/refs`)
  if (isLoading) return <LoadingBlock rows={3} />
  const cards = data?.cards ?? []
  const own = new Set(cards.map((c) => c.entity_id))
  // Entities of the same type that were added to this meeting (also from other circles), shown next to the circle's own ones.
  const extras = (refs ?? [])
    .filter((r) => r.entity_type === entityType && !r.hidden && !own.has(r.entity_id))
    .map((r) => {
      const frozen = r.mode === 'snapshot' && !!r.snapshot
      return { ref: r, card: frozen ? r.snapshot : r.live, frozen }
    })
    .filter((x): x is { ref: MeetingRef; card: EntityCardData; frozen: boolean } => x.card !== null)
  const add = (hit: EntityHit) => act('post', `/meetings/${meeting.id}/refs`, { entity_type: hit.entity_type, entity_id: hit.entity_id })
  return (
    <div className="grid gap-3">
      {data && <p className="text-xs text-muted-foreground">{t('Changes since')} {fmtDate(data.since, lang)}</p>}
      {cards.length === 0 && extras.length === 0 && <EmptyState title={t('Nothing to review here')} />}
      <ul className="grid gap-3 md:grid-cols-2">
        {cards.map((c) => <ReviewCard key={c.entity_id} meetingId={meeting.id} card={c} readOnly={readOnly} onOutcome={onOutcome} />)}
        {extras.map((x) => <ReviewCard key={x.ref.id} meetingId={meeting.id} card={x.card} readOnly={readOnly} onOutcome={onOutcome} extra={{ refId: x.ref.id, frozen: x.frozen, snapshotAt: x.ref.snapshot_at }} />)}
      </ul>
      {!readOnly && meeting.can_run && (
        <div className="grid gap-1 border-t pt-3">
          <p className="text-xs font-medium text-muted-foreground">{t('Add existing entry to this review')}</p>
          <EntityPicker types={[entityType]} onPick={add} placeholder={t('Search by name to add an existing entry ...')} />
        </div>
      )}
    </div>
  )
}

// -------------------------------------------------------------------- tensions

export function TensionPanel({ meeting, item, readOnly }: Readonly<{ meeting: MeetingFull; item: AgendaItem | undefined; readOnly: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const [convert, setConvert] = useState<ConvertTarget | null>(null)
  const [note, setNote] = useState('')
  if (!item?.tension_id) {
    return (
      <div className="grid gap-2">
        <p className="text-muted-foreground">{t('Process the circle\'s tensions one by one. Add tensions to the agenda before or during the meeting.')}</p>
        {!readOnly && meeting.open_tensions.length > 0 && (
          <div className="flex flex-wrap gap-2">{meeting.open_tensions.map((x) => <Button key={x.id} size="sm" variant="secondary" onClick={() => act('post', `/meetings/${meeting.id}/agenda`, { title: x.title, kind: 'tension', tension_id: x.id, phase_key: 'triage' })}><Plus className="mr-1 h-3.5 w-3.5" />{x.title}</Button>)}</div>
        )}
      </div>
    )
  }
  return (
    <div className="grid gap-3">
      <div className="rounded-lg border p-4">
        <p className="text-sm text-muted-foreground">{item.tension_creator}{item.tension_priority && <Pill tone="ochre" className="ml-2">{t(item.tension_priority)}</Pill>}</p>
        <p className="mt-1">{item.tension_description || t('No description.')}</p>
      </div>
      {!readOnly && (
        <>
          <div className="flex flex-wrap gap-2">
            {(['task', 'project', 'proposal', 'decision', 'resolution'] as ConvertTarget[]).map((tg) => <Button key={tg} size="sm" variant="outline" onClick={() => setConvert(tg)}>{t(`Create ${tg}`)}</Button>)}
          </div>
          <div className="flex flex-wrap gap-2">
            <Input className="min-w-48 flex-1" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} placeholder={t('How was the tension resolved?')} aria-label={t('Resolution note')} />
            <Button variant="outline" onClick={() => act('post', `/meetings/${meeting.id}/agenda/${item.id}/resolve-tension`, { status: 'resolved', note })}>{t('Mark resolved')}</Button>
            <Button variant="ghost" onClick={() => act('post', `/meetings/${meeting.id}/agenda/${item.id}/resolve-tension`, { status: 'dropped', note })}>{t('Drop')}</Button>
          </div>
        </>
      )}
      <TensionConvertDialog tension={convert && item.tension_id ? { id: item.tension_id, title: item.title, description: item.tension_description ?? '', circle_id: meeting.circle_id } : null} target={convert ?? 'task'} onClose={() => setConvert(null)} meetingId={meeting.id} />
    </div>
  )
}

// ------------------------------------------------------------ free items etc.

export function GenericPanel({ meeting, item, readOnly }: Readonly<{ meeting: MeetingFull; item: AgendaItem | undefined; readOnly: boolean }>) {
  const { t } = useT()
  if (!item) return <p className="text-muted-foreground">{t('Add an agenda item to start.')}</p>
  return (
    <div className="grid gap-4">
      {item.description && <p className="whitespace-pre-line">{item.description}</p>}
      {item.desired_outcome && <p className="text-sm text-muted-foreground">{t('Desired outcome')}: {item.desired_outcome}</p>}
      <RefsPanel meetingId={meeting.id} agendaItemId={item.id} circleId={meeting.circle_id} readOnly={readOnly} />
      <NotesField item={item} readOnly={readOnly} />
    </div>
  )
}

export function ElectionPanel({ item }: Readonly<{ item: AgendaItem }>) {
  const { t } = useT()
  const { data } = useGet<EntityCardData>(item.election_id ? `/meetings/entities/election/${item.election_id}` : null)
  return (
    <div className="grid gap-3">
      {data && <EntityCard card={data} />}
      <p className="text-sm text-muted-foreground">{t('Nominate, propose and confirm in the election itself. The result is recorded in this meeting.')}</p>
      {item.election_id && <Link className="w-fit text-sm text-primary hover:underline" to={`/organization/elections/${item.election_id}`}>{t('Open the election')}</Link>}
    </div>
  )
}
