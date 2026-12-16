import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { OutcomeType } from '@/lib/meetings-types'
import type { PersonRow, Structure } from '@/lib/types'

export interface OutcomePreset {
  type: OutcomeType
  title?: string
  projectId?: string
  metricId?: string
  agendaItemId?: string | null
}

const CHOICES: [OutcomeType, string][] = [
  ['task', 'Task'], ['decision', 'Decision'], ['risk', 'Risk'], ['tension', 'Tension'], ['project', 'Project'], ['request', 'Request to a role'], ['note', 'Note'],
]
const NONE = 'none'

interface Result {
  outcome_type: string
  requested: boolean
}

export function OutcomeDialog({ meetingId, circleId, preset, onClose }: Readonly<{ meetingId: string; circleId: string; preset: OutcomePreset | null; onClose: () => void }>) {
  if (!preset) return null
  return <Form key={`${preset.type}-${preset.projectId ?? ''}-${preset.metricId ?? ''}`} meetingId={meetingId} circleId={circleId} preset={preset} onClose={onClose} />
}

function Form({ meetingId, circleId, preset, onClose }: Readonly<{ meetingId: string; circleId: string; preset: OutcomePreset; onClose: () => void }>) {
  const { t } = useT()
  const act = useAct()
  const { data: people } = useGet<PersonRow[]>('/people')
  const { data: structure } = useGet<Structure>('/structure')
  const [type, setType] = useState<OutcomeType>(preset.type)
  const [title, setTitle] = useState(preset.title ?? '')
  const [detail, setDetail] = useState('')
  const [who, setWho] = useState(NONE)
  const [role, setRole] = useState(NONE)
  const [due, setDue] = useState('')
  const [value, setValue] = useState('')
  const roles = (structure?.roles ?? []).filter((r) => r.circle_id === circleId)
  const isValue = type === 'metric_value'
  const valid = isValue ? value.trim() !== '' && Number.isFinite(Number(value)) : title.trim().length >= 2

  const save = async () => {
    const res = await act<Result>('post', `/meetings/${meetingId}/outcomes`, {
      outcome_type: type, title: title.trim() || t('Update KPI value'), detail, agenda_item_id: preset.agendaItemId ?? undefined, project_id: preset.projectId, metric_id: preset.metricId,
      value: isValue ? Number(value) : undefined, assignee_id: who === NONE ? undefined : who, role_id: role === NONE ? undefined : role, due_date: due || undefined,
    })
    if (!res) return
    if (res.requested) toast.info(t('You may not change this directly. A request was sent to the responsible role instead.'))
    onClose()
  }

  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">{t('Record an outcome')}</DialogTitle>
          <DialogDescription>{t('It is created with your rights. If you may not change something, the responsible role receives a request.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          {!preset.metricId && (
            <div className="grid gap-1.5">
              <Label>{t('Type')}</Label>
              <Select value={type} onValueChange={(v) => setType(v as OutcomeType)}>
                <SelectTrigger aria-label={t('Type')}><SelectValue /></SelectTrigger>
                <SelectContent>{CHOICES.map(([k, l]) => <SelectItem key={k} value={k}>{t(l)}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          )}
          {isValue ? (
            <div className="grid gap-1.5"><Label htmlFor="o-value">{t('New value')}</Label><Input id="o-value" type="number" step="any" value={value} onChange={(e) => setValue(e.target.value)} /></div>
          ) : (
            <div className="grid gap-1.5"><Label htmlFor="o-title">{t('Title')}</Label><Input id="o-title" maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} /></div>
          )}
          <div className="grid gap-1.5"><Label htmlFor="o-detail">{t('Details')}</Label><Textarea id="o-detail" rows={3} maxLength={4000} value={detail} onChange={(e) => setDetail(e.target.value)} /></div>
          {['task', 'risk', 'request'].includes(type) && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label>{t('Assignee')}</Label>
                <Select value={who} onValueChange={setWho}>
                  <SelectTrigger aria-label={t('Assignee')}><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value={NONE}>{t('Nobody yet')}</SelectItem>{(people ?? []).map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              {type !== 'risk' && <div className="grid gap-1.5"><Label htmlFor="o-due">{t('Due date')}</Label><Input id="o-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} /></div>}
            </div>
          )}
          {['task', 'project', 'request'].includes(type) && (
            <div className="grid gap-1.5">
              <Label>{t('Accountable role')}</Label>
              <Select value={role} onValueChange={setRole}>
                <SelectTrigger aria-label={t('Accountable role')}><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value={NONE}>{t('No role')}</SelectItem>{roles.map((r) => <SelectItem key={r.id} value={r.id}>{r.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          )}
        </div>
        <DialogFooter><Button variant="outline" onClick={onClose}>{t('Cancel')}</Button><Button onClick={save} disabled={!valid}>{t('Save')}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
