import { useState } from 'react'
import { Check, ChevronRight, Pencil, ShieldAlert, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { OutcomeDialog } from '@/components/meetings/OutcomeDialog'
import { LoadingBlock, Pill, StatusPill } from '@/components/kit'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { nextPhaseKey } from '@/lib/meetings'
import type { AgendaItem, FieldDiff, MeetingFull, ProposalComment, ProposalProcess } from '@/lib/meetings-types'

const KINDS_BY_PHASE: Record<string, ProposalComment['kind'][]> = {
  presentation: ['comment'],
  clarifying: ['question', 'answer', 'comment'],
  reactions: ['reaction', 'comment'],
  amendment: ['reaction', 'comment'],
  objections: ['objection', 'comment'],
  integration: ['objection', 'integration', 'comment'],
  decision: ['comment'],
  implementation: ['comment'],
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '–'
  return String(value)
}

function FieldRow({ f }: Readonly<{ f: FieldDiff }>) {
  const { t } = useT()
  const isList = Array.isArray(f.before) && Array.isArray(f.after)
  return (
    <tr className="border-t align-top">
      <td className="w-32 py-1.5 pr-2 text-xs font-medium text-muted-foreground">{t(f.key)}</td>
      <td className="py-1.5 pr-2 text-sm text-muted-foreground line-through decoration-[hsl(var(--ochre)/0.6)]">
        {isList ? (f.before as string[]).map((b) => <div key={b} className={f.removed.includes(b) ? '' : 'no-underline'}>{b}</div>) : show(f.before)}
      </td>
      <td className="py-1.5 text-sm">
        {isList ? (f.after as string[]).map((a) => <div key={a} className={f.added.includes(a) ? 'font-medium text-[hsl(var(--forest))]' : ''}>{f.added.includes(a) ? '+ ' : ''}{a}</div>) : <span className="font-medium">{show(f.after)}</span>}
      </td>
    </tr>
  )
}

function Comparison({ data }: Readonly<{ data: ProposalProcess }>) {
  const { t } = useT()
  return (
    <div className="grid gap-3">
      {data.comparison.map((c) => {
        const changed = c.fields.filter((f) => f.changed)
        return (
          <div key={`${c.op}-${c.id ?? c.name}`} className="rounded-lg border p-3">
            <div className="mb-1 flex items-center gap-2 text-sm font-medium"><Pill tone="primary">{t(c.op)}</Pill>{c.name}</div>
            <table className="w-full text-left">
              <thead><tr className="text-xs text-muted-foreground"><th className="py-1 font-normal">{t('Field')}</th><th className="py-1 font-normal">{t('Before')}</th><th className="py-1 font-normal">{t('After')}</th></tr></thead>
              <tbody>{changed.map((f) => <FieldRow key={f.key} f={f} />)}</tbody>
            </table>
            {changed.length === 0 && <p className="text-xs text-muted-foreground">{t('No visible change in these fields.')}</p>}
          </div>
        )
      })}
    </div>
  )
}

function NoteDialog({ title, description, label, required, onSubmit, onClose }: Readonly<{ title: string; description: string; label: string; required: boolean; onSubmit: (note: string) => Promise<unknown>; onClose: () => void }>) {
  const { t } = useT()
  const [note, setNote] = useState('')
  const submit = async () => {
    const res = await onSubmit(note.trim())
    if (res) onClose()
  }
  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader><DialogTitle className="font-display text-xl">{title}</DialogTitle><DialogDescription>{description}</DialogDescription></DialogHeader>
        <div className="grid gap-1.5"><Label htmlFor="g-note">{label}</Label><Textarea id="g-note" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></div>
        <DialogFooter><Button variant="outline" onClick={onClose}>{t('Cancel')}</Button><Button onClick={submit} disabled={required && !note.trim()}>{t('Confirm')}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function AmendDialog({ meetingId, data, onClose }: Readonly<{ meetingId: string; data: ProposalProcess; onClose: () => void }>) {
  const { t } = useT()
  const act = useAct()
  const p = data.proposal
  const [title, setTitle] = useState(p.title)
  const [description, setDescription] = useState(p.description)
  const [reason, setReason] = useState(p.reason)
  const [impact, setImpact] = useState(p.expected_impact)
  const [changes, setChanges] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const { data: raw } = useGet<{ changes: unknown[] }>(`/proposals/${p.id}`)
  const shownChanges = changes || JSON.stringify(raw?.changes ?? [], null, 2)
  const save = async () => {
    let parsed: unknown
    try {
      parsed = JSON.parse(shownChanges)
    } catch {
      setProblem(t('The modifications are not valid JSON.'))
      return
    }
    const res = await act('post', `/meetings/${meetingId}/proposals/${p.id}/amend`, { title, description, reason, expected_impact: impact, changes: parsed })
    if (res) onClose()
  }
  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader><DialogTitle className="font-display text-xl">{t('Amend the proposal')}</DialogTitle><DialogDescription>{t('The change is noted in the discussion of the proposal.')}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          <Input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} aria-label={t('Title')} />
          <Textarea rows={3} value={description} maxLength={10000} onChange={(e) => setDescription(e.target.value)} aria-label={t('Description')} />
          <Textarea rows={2} value={reason} maxLength={5000} onChange={(e) => setReason(e.target.value)} aria-label={t('Reason')} />
          <Textarea rows={2} value={impact} maxLength={5000} onChange={(e) => setImpact(e.target.value)} aria-label={t('Expected impact')} />
          <div className="grid gap-1.5">
            <Label htmlFor="g-changes">{t('Proposed modifications (advanced)')}</Label>
            <Textarea id="g-changes" rows={8} className="font-mono text-xs" value={shownChanges} onChange={(e) => setChanges(e.target.value)} />
            {problem && <p className="text-xs text-destructive">{problem}</p>}
          </div>
        </div>
        <DialogFooter><Button variant="outline" onClick={onClose}>{t('Cancel')}</Button><Button onClick={save} disabled={title.trim().length < 3}>{t('Save amendment')}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function Objection({ c, meetingId, canRun, final }: Readonly<{ c: ProposalComment; meetingId: string; canRun: boolean; final: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const [dialog, setDialog] = useState<'invalid' | 'integrate' | null>(null)
  const open = c.status === 'open'
  let state = t('open')
  if (c.status !== 'open') state = c.resolution_note ?? t(c.status)
  else if (c.valid) state = t('valid')
  return (
    <li className="rounded-lg border border-[hsl(var(--ochre)/0.4)] p-2 text-sm">
      <div className="flex items-center gap-2"><ShieldAlert className="h-4 w-4 text-[hsl(var(--ochre))]" aria-hidden /><span className="font-medium">{c.author_name}</span><Pill tone={open ? 'ochre' : 'neutral'}>{state}</Pill></div>
      <p className="mt-1">{c.body}</p>
      {open && canRun && !final && (
        <div className="mt-2 flex flex-wrap gap-2">
          {c.valid === null && <Button size="sm" variant="outline" onClick={() => act('post', `/meetings/${meetingId}/objections/${c.id}/test`, { valid: true })}><Check className="mr-1 h-4 w-4" />{t('Valid')}</Button>}
          {c.valid === null && <Button size="sm" variant="outline" onClick={() => setDialog('invalid')}><X className="mr-1 h-4 w-4" />{t('Not valid')}</Button>}
          {c.valid && <Button size="sm" onClick={() => setDialog('integrate')}>{t('Integrated')}</Button>}
        </div>
      )}
      {dialog === 'invalid' && <NoteDialog title={t('Objection is not valid')} description={t('It does not describe harm or a limitation for the circle. The reason is recorded.')} label={t('Reason')} required onSubmit={(note) => act('post', `/meetings/${meetingId}/objections/${c.id}/test`, { valid: false, note })} onClose={() => setDialog(null)} />}
      {dialog === 'integrate' && <NoteDialog title={t('Objection integrated')} description={t('Describe how the proposal was changed so the objection is resolved.')} label={t('What changed')} required onSubmit={(note) => act('post', `/meetings/${meetingId}/objections/${c.id}/integrate`, { note })} onClose={() => setDialog(null)} />}
    </li>
  )
}

export function GovernancePanel({ meeting, item, readOnly }: Readonly<{ meeting: MeetingFull; item: AgendaItem | undefined; readOnly: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const { data } = useGet<ProposalProcess>(item?.proposal_id ? `/meetings/${meeting.id}/proposals/${item.proposal_id}/process` : null)
  const [kind, setKind] = useState<ProposalComment['kind']>('comment')
  const [body, setBody] = useState('')
  const [dialog, setDialog] = useState<'amend' | 'accept' | 'reject' | 'follow' | null>(null)
  if (!item?.proposal_id) return <p className="text-muted-foreground">{t('Put a proposal of this circle on the agenda to process it.')}</p>
  if (!data) return <LoadingBlock rows={4} />

  const p = data.proposal
  const phases = meeting.phases_snapshot.filter((ph) => ph.scope === 'item')
  const phase = data.phase_key ?? 'presentation'
  const kinds = KINDS_BY_PHASE[phase] ?? ['comment']
  const effectiveKind = kinds.includes(kind) ? kind : kinds[0]
  const next = nextPhaseKey(meeting.phases_snapshot, phase, 'item')
  const canRun = data.can_run && !readOnly
  const go = (key: string) => act('post', `/meetings/${meeting.id}/proposals/${p.id}/phase`, { phase_key: key })
  const send = async () => {
    const res = await act('post', `/proposals/${p.id}/comments`, { kind: effectiveKind, body: body.trim() })
    if (res) setBody('')
  }
  const objections = data.comments.filter((c) => c.kind === 'objection')
  const others = data.comments.filter((c) => c.kind !== 'objection')

  return (
    <div className="grid gap-4">
      <ol className="flex flex-wrap gap-1.5" aria-label={t('Process')}>
        {phases.map((ph, i) => (
          <li key={ph.key}>
            <button type="button" disabled={!canRun || data.final} onClick={() => go(ph.key)} className={`rounded-full border px-3 py-1 text-xs font-medium ${ph.key === phase ? 'border-primary bg-primary text-primary-foreground' : 'hover:bg-muted'}`}>{i + 1}. {t(ph.title)}</button>
          </li>
        ))}
      </ol>
      <div className="rounded-lg border p-4">
        <div className="flex flex-wrap items-center gap-2"><span className="font-display text-xl font-semibold">{p.title}</span><StatusPill status={p.status} /><Pill>{t(p.workflow)}</Pill><span className="text-xs text-muted-foreground">{p.initiator_name}</span></div>
        {p.description && <p className="mt-2 whitespace-pre-line text-sm">{p.description}</p>}
        {p.reason && <p className="mt-1 text-sm text-muted-foreground">{t('Reason')}: {p.reason}</p>}
        {p.expected_impact && <p className="text-sm text-muted-foreground">{t('Expected impact')}: {p.expected_impact}</p>}
        {data.can_amend && !readOnly && <Button size="sm" variant="outline" className="mt-2" onClick={() => setDialog('amend')}><Pencil className="mr-1 h-4 w-4" />{t('Amend')}</Button>}
      </div>
      <Comparison data={data} />

      {objections.length > 0 && (
        <div>
          <div className="font-mono-label mb-1 text-muted-foreground">{t('Objections')} ({p.open_objections} {t('open')})</div>
          <ul className="grid gap-2">{objections.map((c) => <Objection key={c.id} c={c} meetingId={meeting.id} canRun={canRun} final={data.final} />)}</ul>
        </div>
      )}
      {others.length > 0 && (
        <ul className="grid gap-1 text-sm">{others.map((c) => <li key={c.id}><Pill>{t(c.kind)}</Pill> <span className="font-medium">{c.author_name}</span>: {c.body}</li>)}</ul>
      )}
      {!data.final && !readOnly && (
        <div className="grid gap-2 rounded-lg border p-3">
          <div className="flex flex-wrap gap-2">
            <Select value={effectiveKind} onValueChange={(v) => setKind(v as ProposalComment['kind'])}>
              <SelectTrigger className="w-44" aria-label={t('Kind')}><SelectValue /></SelectTrigger>
              <SelectContent>{kinds.map((k) => <SelectItem key={k} value={k}>{t(k)}</SelectItem>)}</SelectContent>
            </Select>
            <Input className="min-w-48 flex-1" value={body} maxLength={4000} onChange={(e) => setBody(e.target.value)} placeholder={effectiveKind === 'objection' ? t('Explain what harm or limitation the proposal causes') : t('Your contribution')} aria-label={t('Your contribution')} />
            <Button onClick={send} disabled={!body.trim() || (effectiveKind === 'objection' && body.trim().length < 10)}>{t('Send')}</Button>
          </div>
        </div>
      )}

      {canRun && !data.final && (
        <div className="flex flex-wrap items-center gap-2 border-t pt-3">
          {next && <Button variant="outline" onClick={() => go(next)}>{t('Next phase')}<ChevronRight className="ml-1 h-4 w-4" /></Button>}
          <Button disabled={p.open_objections > 0} onClick={() => setDialog('accept')}><Check className="mr-1 h-4 w-4" />{t('Accept proposal')}</Button>
          <Button variant="outline" onClick={() => setDialog('reject')}>{t('Reject proposal')}</Button>
          {p.open_objections > 0 && <span className="text-xs text-muted-foreground">{t('Open objections must be tested and integrated first.')}</span>}
        </div>
      )}
      {data.final && (
        <div className="flex flex-wrap items-center gap-2 border-t pt-3 text-sm">
          <Pill tone={p.status === 'accepted' ? 'forest' : 'neutral'}>{t(p.status)}</Pill>
          {p.status === 'accepted' && <span className="text-muted-foreground">{t('The structure was changed. It is recorded in the history of the circle.')}</span>}
          {canRun && phase !== 'implementation' && <Button size="sm" variant="outline" onClick={() => go('implementation')}>{t('Go to implementation')}</Button>}
          {!readOnly && <Button size="sm" variant="outline" onClick={() => setDialog('follow')}>{t('Add a follow-up action')}</Button>}
        </div>
      )}

      {dialog === 'amend' && <AmendDialog meetingId={meeting.id} data={data} onClose={() => setDialog(null)} />}
      {dialog === 'accept' && <NoteDialog title={t('Accept the proposal?')} description={t('The modifications are applied to the structure in one step.')} label={t('Rationale (optional)')} required={false} onSubmit={(rationale) => act('post', `/meetings/${meeting.id}/proposals/${p.id}/decide`, { outcome: 'accepted', rationale })} onClose={() => setDialog(null)} />}
      {dialog === 'reject' && <NoteDialog title={t('Reject the proposal?')} description={t('Nothing changes. The decision is recorded.')} label={t('Rationale')} required onSubmit={(rationale) => act('post', `/meetings/${meeting.id}/proposals/${p.id}/decide`, { outcome: 'rejected', rationale })} onClose={() => setDialog(null)} />}
      <OutcomeDialog meetingId={meeting.id} circleId={meeting.circle_id} preset={dialog === 'follow' ? { type: 'task', agendaItemId: item.id } : null} onClose={() => setDialog(null)} />
    </div>
  )
}
