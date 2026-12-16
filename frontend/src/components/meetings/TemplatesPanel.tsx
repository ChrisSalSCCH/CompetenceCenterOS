import { useState } from 'react'
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { ErrorBlock, LoadingBlock, Pill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { typeLabel } from '@/lib/meetings'
import type { MeetingTemplate, Phase, TemplatesResponse } from '@/lib/meetings-types'

const KINDS = ['custom', 'checkin', 'checklist', 'metrics', 'projects', 'tension', 'proposal', 'election', 'opportunity', 'risk', 'retro', 'closing']

function slug(title: string, existing: Phase[]): string {
  const base = title.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 30) || 'phase'
  const start = /^[a-z]/.test(base) ? base : `p_${base}`
  let key = start
  for (let i = 2; existing.some((p) => p.key === key); i += 1) key = `${start}_${i}`
  return key
}

function EditDialog({ template, onClose }: Readonly<{ template: MeetingTemplate; onClose: () => void }>) {
  const { t } = useT()
  const act = useAct()
  const [name, setName] = useState(template.name)
  const [description, setDescription] = useState(template.description)
  const [phases, setPhases] = useState<Phase[]>(template.phases)
  const patch = (i: number, change: Partial<Phase>) => setPhases(phases.map((p, idx) => (idx === i ? { ...p, ...change } : p)))
  const move = (i: number, d: number) => {
    const next = [...phases]
    const [item] = next.splice(i, 1)
    next.splice(i + d, 0, item)
    setPhases(next)
  }
  const save = async () => {
    const res = await act('patch', `/meeting-templates/${template.key}`, { name, description, phases })
    if (res) onClose()
  }
  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">{t(template.name)}</DialogTitle>
          <DialogDescription>{t('A change creates a new version. Meetings that already exist keep the version they were created with.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <Input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} aria-label={t('Name')} />
          <Textarea rows={2} value={description} maxLength={1000} onChange={(e) => setDescription(e.target.value)} aria-label={t('Description')} />
          <ol className="grid gap-2">
            {phases.map((p, i) => (
              <li key={p.key} className="grid gap-2 rounded-lg border p-2 sm:grid-cols-[1fr_7rem_9rem_auto]">
                <Input value={p.title} maxLength={120} onChange={(e) => patch(i, { title: e.target.value })} aria-label={t('Phase title')} />
                <Input type="number" min={1} max={480} value={p.timebox_min ?? ''} onChange={(e) => patch(i, { timebox_min: e.target.value ? Number(e.target.value) : null })} aria-label={t('Timebox (min)')} placeholder={t('min')} />
                <select className="h-9 rounded-md border bg-background px-2 text-sm" value={p.kind} onChange={(e) => patch(i, { kind: e.target.value })} aria-label={t('Kind')}>{KINDS.map((k) => <option key={k} value={k}>{t(k)}</option>)}</select>
                <div className="flex items-center gap-1">
                  <Button variant="ghost" size="icon" disabled={i === 0} aria-label={t('Move up')} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></Button>
                  <Button variant="ghost" size="icon" disabled={i === phases.length - 1} aria-label={t('Move down')} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></Button>
                  <Button variant="ghost" size="icon" aria-label={t('Remove')} onClick={() => setPhases(phases.filter((_, idx) => idx !== i))}><Trash2 className="h-4 w-4" /></Button>
                </div>
                <div className="flex flex-wrap gap-4 text-xs sm:col-span-4">
                  <label className="flex items-center gap-1.5"><Checkbox checked={p.agenda} onCheckedChange={(v) => patch(i, { agenda: Boolean(v) })} />{t('Creates an agenda item')}</label>
                  <label className="flex items-center gap-1.5"><Checkbox checked={p.logged} onCheckedChange={(v) => patch(i, { logged: Boolean(v) })} />{t('Appears in the minutes')}</label>
                  {p.scope === 'item' && <Pill>{t('per agenda item')}</Pill>}
                </div>
              </li>
            ))}
          </ol>
          <Button variant="outline" className="w-fit" onClick={() => setPhases([...phases, { key: slug('Phase', phases), title: t('New phase'), kind: 'custom', timebox_min: 10, agenda: true, logged: true, scope: 'meeting', description: '' }])}><Plus className="mr-1 h-4 w-4" />{t('Add phase')}</Button>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t('Cancel')}</Button>
          <Button onClick={save} disabled={name.trim().length < 2}>{t('Save as new version')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function TemplatesPanel() {
  const { t } = useT()
  const { isAdmin } = useSession()
  const { data, isLoading, error } = useGet<TemplatesResponse>('/meeting-templates')
  const [editing, setEditing] = useState<MeetingTemplate | null>(null)
  if (isLoading) return <LoadingBlock />
  if (error || !data) return <ErrorBlock message={error?.message} />
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2">
        {data.templates.map((tpl) => (
          <div key={tpl.id} className="paper-card p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="font-display text-lg font-semibold leading-tight">{t(tpl.name)}</div>
              <Pill>v{tpl.version}</Pill>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">{t(tpl.description)}</p>
            <ol className="mt-2 flex flex-wrap gap-1">
              {tpl.phases.map((p) => <li key={p.key}><Pill tone={p.agenda ? 'primary' : 'neutral'}>{t(p.title)}{p.timebox_min ? ` · ${p.timebox_min}'` : ''}</Pill></li>)}
              {tpl.phases.length === 0 && <li className="text-xs text-muted-foreground">{t('Free agenda')}</li>}
            </ol>
            <div className="mt-3 flex items-center gap-2 text-xs text-muted-foreground">{t(typeLabel(tpl.meeting_type))}{isAdmin && <Button size="sm" variant="outline" className="ml-auto" onClick={() => setEditing(tpl)}>{t('Edit')}</Button>}</div>
          </div>
        ))}
      </div>
      {editing && <EditDialog key={editing.key} template={editing} onClose={() => setEditing(null)} />}
    </>
  )
}
