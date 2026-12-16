import { useState } from 'react'
import { ArrowDown, ArrowUp, Pencil, Plus, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { RefsPanel } from '@/components/meetings/RefsPanel'
import { Pill, StatusPill } from '@/components/kit'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { AgendaItem, MeetingFull } from '@/lib/meetings-types'
import type { Structure } from '@/lib/types'

const NO_ROLE = 'none'
const KINDS = ['custom', 'checklist', 'metrics', 'projects', 'tension', 'risk', 'opportunity', 'document']
const QUIET = ['checkin', 'closing']

interface ProposalOption {
  id: string
  title: string
  status: string
  circle_id: string
}

function ItemDialog({ meeting, item, onClose }: Readonly<{ meeting: MeetingFull; item: AgendaItem; onClose: () => void }>) {
  const { t } = useT()
  const act = useAct()
  const { data: structure } = useGet<Structure>('/structure')
  const [title, setTitle] = useState(item.title)
  const [description, setDescription] = useState(item.description)
  const [outcome, setOutcome] = useState(item.desired_outcome)
  const [timebox, setTimebox] = useState(item.timebox_min ? String(item.timebox_min) : '')
  const [role, setRole] = useState(NO_ROLE)
  const roles = (structure?.roles ?? []).filter((r) => r.circle_id === meeting.circle_id)
  const save = async () => {
    const res = await act('patch', `/agenda/${item.id}`, { title, description, desired_outcome: outcome, timebox_min: timebox ? Number(timebox) : null, role_id: role === NO_ROLE ? null : role })
    if (res) onClose()
  }
  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader><DialogTitle className="font-display text-xl">{t('Agenda item')}</DialogTitle></DialogHeader>
        <div className="grid gap-3">
          <div className="grid gap-1.5"><Label htmlFor="a-title">{t('Title')}</Label><Input id="a-title" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} /></div>
          <div className="grid gap-1.5"><Label htmlFor="a-desc">{t('Description')}</Label><Textarea id="a-desc" rows={3} maxLength={4000} value={description} onChange={(e) => setDescription(e.target.value)} /></div>
          <div className="grid gap-1.5"><Label htmlFor="a-out">{t('Desired outcome')}</Label><Input id="a-out" maxLength={500} value={outcome} onChange={(e) => setOutcome(e.target.value)} /></div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5"><Label htmlFor="a-box">{t('Timebox (min)')}</Label><Input id="a-box" type="number" min={1} max={480} value={timebox} onChange={(e) => setTimebox(e.target.value)} /></div>
            <div className="grid gap-1.5">
              <Label>{t('Brought in for role')}</Label>
              <Select value={role} onValueChange={setRole}>
                <SelectTrigger aria-label={t('Brought in for role')}><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value={NO_ROLE}>{t('No role')}</SelectItem>{roles.map((r) => <SelectItem key={r.id} value={r.id}>{r.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          </div>
          <div>
            <div className="font-mono-label mb-1 text-muted-foreground">{t('Attached data')}</div>
            <RefsPanel meetingId={meeting.id} agendaItemId={item.id} circleId={meeting.circle_id} />
          </div>
        </div>
        <DialogFooter><Button variant="outline" onClick={onClose}>{t('Cancel')}</Button><Button onClick={save} disabled={!title.trim()}>{t('Save')}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function AgendaEditor({ meeting, editable }: Readonly<{ meeting: MeetingFull; editable: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const [title, setTitle] = useState('')
  const [kind, setKind] = useState('custom')
  const [editing, setEditing] = useState<AgendaItem | null>(null)
  const isGovernance = meeting.meeting_type === 'governance'
  const { data: proposals } = useGet<ProposalOption[]>(isGovernance && editable ? '/proposals' : null, { circle_id: meeting.circle_id })
  const onAgenda = new Set(meeting.agenda.map((a) => a.proposal_id).filter(Boolean))
  const candidates = (proposals ?? []).filter((p) => p.circle_id === meeting.circle_id && !['accepted', 'rejected', 'withdrawn'].includes(p.status) && !onAgenda.has(p.id))
  const ids = meeting.agenda.map((a) => a.id)
  const move = (i: number, d: number) => {
    const next = [...ids]
    const [id] = next.splice(i, 1)
    next.splice(i + d, 0, id)
    return act('post', `/meetings/${meeting.id}/agenda/reorder`, { ids: next })
  }
  const add = async () => {
    const res = await act('post', `/meetings/${meeting.id}/agenda`, { title: title.trim(), kind })
    if (res) setTitle('')
  }

  return (
    <div className="grid gap-3">
      <ol className="grid gap-2">
        {meeting.agenda.map((a, i) => (
          <li key={a.id} className="rounded-lg border p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium">
                <span className="font-mono text-xs text-muted-foreground">{i + 1}</span>{a.title}
                <Pill>{t(a.kind)}</Pill>{a.timebox_min && <Pill>{a.timebox_min} min</Pill>}{a.tension_priority && <Pill tone="ochre">{t(a.tension_priority)}</Pill>}
                {a.carried_from_id && <Pill tone="ochre">{t('carried over')}</Pill>}
              </span>
              <span className="flex shrink-0 items-center gap-0.5">
                <StatusPill status={a.status === 'done' ? 'done' : 'todo'} />
                {editable && (
                  <>
                    <Button variant="ghost" size="icon" className="h-7 w-7" disabled={i === 0} aria-label={t('Move up')} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></Button>
                    <Button variant="ghost" size="icon" className="h-7 w-7" disabled={i === ids.length - 1} aria-label={t('Move down')} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></Button>
                    {!QUIET.includes(a.kind) && <Button variant="ghost" size="icon" className="h-7 w-7" aria-label={t('Edit')} onClick={() => setEditing(a)}><Pencil className="h-4 w-4" /></Button>}
                    <Button variant="ghost" size="icon" className="h-7 w-7" aria-label={t('Remove')} onClick={() => act('delete', `/agenda/${a.id}`)}><X className="h-4 w-4" /></Button>
                  </>
                )}
              </span>
            </div>
            {(a.description || a.desired_outcome) && (
              <div className="mt-1 text-xs text-muted-foreground">{a.description}{a.desired_outcome && <span className="block">{t('Desired outcome')}: {a.desired_outcome}</span>}</div>
            )}
          </li>
        ))}
      </ol>
      {editable && (
        <div className="grid gap-3 border-t pt-3">
          <div className="flex flex-wrap gap-2">
            <Input className="min-w-48 flex-1" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder={t('Add an agenda item')} aria-label={t('Add an agenda item')} onKeyDown={(e) => { if (e.key === 'Enter' && title.trim()) add() }} />
            <Select value={kind} onValueChange={setKind}>
              <SelectTrigger className="w-40" aria-label={t('Kind')}><SelectValue /></SelectTrigger>
              <SelectContent>{KINDS.map((k) => <SelectItem key={k} value={k}>{t(k)}</SelectItem>)}</SelectContent>
            </Select>
            <Button variant="outline" onClick={add} disabled={!title.trim()}><Plus className="mr-1 h-4 w-4" />{t('Add')}</Button>
          </div>
          {meeting.open_tensions.length > 0 && (
            <div>
              <div className="font-mono-label mb-1 text-muted-foreground">{t('Open tensions of this circle')}</div>
              <div className="flex flex-wrap gap-2">
                {meeting.open_tensions.map((x) => <Button key={x.id} size="sm" variant="secondary" onClick={() => act('post', `/meetings/${meeting.id}/agenda`, { title: x.title, kind: 'tension', tension_id: x.id })}><Plus className="mr-1 h-3.5 w-3.5" />{x.title}</Button>)}
              </div>
            </div>
          )}
          {isGovernance && (
            <div>
              <div className="font-mono-label mb-1 text-muted-foreground">{t('Proposals of this circle')}</div>
              {candidates.length === 0 && <p className="text-xs text-muted-foreground">{t('No open proposals. Create one in Governance, then add it here.')}</p>}
              <div className="flex flex-wrap gap-2">
                {candidates.map((p) => <Button key={p.id} size="sm" variant="secondary" onClick={() => act('post', `/meetings/${meeting.id}/proposals`, { proposal_id: p.id })}><Plus className="mr-1 h-3.5 w-3.5" />{p.title}</Button>)}
              </div>
            </div>
          )}
        </div>
      )}
      {editing && <ItemDialog key={editing.id} meeting={meeting} item={editing} onClose={() => setEditing(null)} />}
    </div>
  )
}
