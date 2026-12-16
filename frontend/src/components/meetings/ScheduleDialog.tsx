import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useSession } from '@/contexts/SessionContext'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { buildRrule, parseGuests, typeLabel, WEEKDAYS, type Recurrence } from '@/lib/meetings'
import type { MeetingType, TemplatesResponse } from '@/lib/meetings-types'
import type { CircleStandardRoles } from '@/lib/standard-roles'
import type { PersonRow, Structure, TensionRow } from '@/lib/types'

const DEFAULT_SECRETARY = 'default'
const WEEKDAY_CODES = ['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA']

function defaultStart(): string {
  const d = new Date(Date.now() + 2 * 24 * 3600 * 1000)
  d.setMinutes(0, 0, 0)
  d.setHours(10)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`
}

interface Props {
  open: boolean
  onOpenChange: (v: boolean) => void
  circleId?: string
  projectId?: string
}

export function ScheduleDialog({ open, onOpenChange, circleId, projectId }: Readonly<Props>) {
  const { t } = useT()
  const act = useAct()
  const navigate = useNavigate()
  const { session } = useSession()
  const { data: structure } = useGet<Structure>(open ? '/structure' : null)
  const { data: people } = useGet<PersonRow[]>(open ? '/people' : null)
  const { data: templates } = useGet<TemplatesResponse>(open ? '/meeting-templates' : null)
  const [circle, setCircle] = useState('')
  const [templateKey, setTemplateKey] = useState('tactical')
  const [title, setTitle] = useState('')
  const [start, setStart] = useState(defaultStart())
  const [duration, setDuration] = useState(60)
  const [recurrence, setRecurrence] = useState<Recurrence>('none')
  const [facilitator, setFacilitator] = useState('')
  const [secretary, setSecretary] = useState(DEFAULT_SECRETARY)
  const [teamsLink, setTeamsLink] = useState('')
  const [circleMembers, setCircleMembers] = useState(true)
  const [projectTeam, setProjectTeam] = useState(false)
  const [extra, setExtra] = useState<string[]>([])
  const [guests, setGuests] = useState('')
  const [retroMethod, setRetroMethod] = useState('ssc')
  const [picked, setPicked] = useState<string[]>([])
  const { data: standard } = useGet<CircleStandardRoles>(open && circle ? `/circles/${circle}/standard-roles` : null)
  const standardFacilitator = standard?.roles.find((r) => r.role_type === 'FACILITATOR')?.holder
  const standardSecretary = standard?.roles.find((r) => r.role_type === 'SECRETARY')?.holder
  const { data: tensions } = useGet<TensionRow[]>(open && circle ? '/tensions' : null, { scope: 'circle', circle_id: circle, status: 'open' })

  const template = templates?.templates.find((x) => x.key === templateKey)
  const type: MeetingType = template?.meeting_type ?? 'tactical'

  useEffect(() => {
    if (open) {
      setCircle(circleId ?? structure?.circles[0]?.id ?? '')
      setTitle('')
      setPicked([])
      setExtra([])
      setGuests('')
      setRecurrence('none')
      setProjectTeam(Boolean(projectId))
    }
  }, [open, circleId, projectId, structure])

  // The circle's Facilitator and Secretary run its meetings; anyone else chosen here acts as a substitute.
  useEffect(() => {
    setFacilitator(standardFacilitator?.user_id ?? session?.user.id ?? '')
    setSecretary(DEFAULT_SECRETARY)
  }, [circle, standardFacilitator?.user_id, session])

  useEffect(() => {
    if (template) setDuration(Math.max(15, template.phases.reduce((sum, p) => sum + (p.timebox_min ?? 0), 0)))
  }, [template])

  const circleName = structure?.circles.find((c) => c.id === circle)?.name ?? ''
  const weekday = WEEKDAY_CODES[new Date(start).getDay()]
  const recurringWeekday = useMemo(() => WEEKDAYS.some((w) => w.code === weekday) ? weekday : 'MO', [weekday])

  const save = async () => {
    const heading = title.trim() || `${circleName} – ${t(template?.name ?? typeLabel(type))}`
    const startIso = new Date(start).toISOString()
    const rules = { circle_members: circleMembers, project_team: projectTeam, user_ids: extra }
    const teams = teamsLink.trim() || undefined
    if (recurrence !== 'none') {
      const res = await act<{ id: string; created: number }>('post', '/meeting-series', {
        circle_id: circle, project_id: projectId, title: heading, template_key: templateKey, rrule: buildRrule(recurrence, recurringWeekday), first_start: startIso, duration_min: duration,
        teams_link: teams, facilitator_id: facilitator || undefined, secretary_id: secretary === DEFAULT_SECRETARY ? undefined : secretary, participant_rules: rules,
      })
      if (res) {
        toast.success(`${res.created} ${t('meetings scheduled')}`)
        onOpenChange(false)
        navigate('/meetings?tab=series')
      }
      return
    }
    const res = await act<{ id: string; conflicts: { name: string; title: string }[] }>('post', '/meetings', {
      circle_id: circle, project_id: projectId, title: heading, meeting_type: type, template_key: templateKey, scheduled_at: startIso, duration_min: duration, facilitator_id: facilitator || undefined,
      secretary_id: secretary === DEFAULT_SECRETARY ? undefined : secretary, tension_ids: picked, teams_link: teams, participant_rules: rules, guests: parseGuests(guests),
      retro_method: type === 'retrospective' ? retroMethod : undefined,
    })
    if (res) {
      if (res.conflicts.length > 0) toast.warning(`${t('Schedule conflict')}: ${res.conflicts.map((c) => `${c.name} (${c.title})`).join(', ')}`)
      onOpenChange(false)
      navigate(`/meetings/${res.id}`)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">{t('Schedule meeting')}</DialogTitle>
          <DialogDescription>{t('The template creates the agenda and the flow. Participants default to the members of the circle, including the representatives of its subcircles.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label>{t('Circle')}</Label>
              <Select value={circle} onValueChange={setCircle}>
                <SelectTrigger aria-label={t('Circle')}><SelectValue /></SelectTrigger>
                <SelectContent>{(structure?.circles ?? []).map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label>{t('Meeting template')}</Label>
              <Select value={templateKey} onValueChange={setTemplateKey}>
                <SelectTrigger aria-label={t('Meeting template')}><SelectValue /></SelectTrigger>
                <SelectContent>{(templates?.templates ?? []).map((x) => <SelectItem key={x.key} value={x.key}>{t(x.name)}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          </div>
          {template && <p className="text-xs text-muted-foreground">{t(template.description)}</p>}
          <div className="grid gap-1.5"><Label htmlFor="m-title">{t('Title')}</Label><Input id="m-title" value={title} maxLength={200} placeholder={circleName} onChange={(e) => setTitle(e.target.value)} /></div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="grid gap-1.5"><Label htmlFor="m-start">{t('Start')}</Label><Input id="m-start" type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></div>
            <div className="grid gap-1.5"><Label htmlFor="m-dur">{t('Duration (min)')}</Label><Input id="m-dur" type="number" min={5} max={600} value={duration} onChange={(e) => setDuration(Number(e.target.value))} /></div>
            <div className="grid gap-1.5">
              <Label>{t('Repeats')}</Label>
              <Select value={recurrence} onValueChange={(v) => setRecurrence(v as Recurrence)}>
                <SelectTrigger aria-label={t('Repeats')}><SelectValue /></SelectTrigger>
                <SelectContent>
                  {([['none', 'Does not repeat'], ['daily', 'Daily'], ['weekly', 'Weekly'], ['biweekly', 'Every two weeks'], ['monthly', 'Monthly']] as [Recurrence, string][]).map(([k, l]) => <SelectItem key={k} value={k}>{t(l)}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label>{t('Facilitator')}</Label>
              <Select value={facilitator} onValueChange={setFacilitator}>
                <SelectTrigger aria-label={t('Facilitator')}><SelectValue /></SelectTrigger>
                <SelectContent>{(people ?? []).map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
              </Select>
              {standardFacilitator && facilitator !== standardFacilitator.user_id && <p className="text-xs text-[hsl(var(--ochre))]">{t('Substitute for the Facilitator')} {standardFacilitator.name}</p>}
            </div>
            <div className="grid gap-1.5">
              <Label>{t('Secretary')}</Label>
              <Select value={secretary} onValueChange={setSecretary}>
                <SelectTrigger aria-label={t('Secretary')}><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={DEFAULT_SECRETARY}>{standardSecretary ? `${standardSecretary.name} (${t('Secretary of the circle')})` : t('No secretary')}</SelectItem>
                  {(people ?? []).filter((p) => p.id !== standardSecretary?.user_id).map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}
                </SelectContent>
              </Select>
              {standardSecretary && secretary !== DEFAULT_SECRETARY && <p className="text-xs text-[hsl(var(--ochre))]">{t('Substitute for the Secretary')} {standardSecretary.name}</p>}
            </div>
          </div>
          <div className="grid gap-1.5"><Label htmlFor="m-teams">{t('Teams link (optional)')}</Label><Input id="m-teams" type="url" value={teamsLink} maxLength={1000} placeholder="https://teams.microsoft.com/..." onChange={(e) => setTeamsLink(e.target.value)} /></div>

          <fieldset className="grid gap-2 rounded-lg border p-3">
            <legend className="px-1 text-xs font-medium text-muted-foreground">{t('Participants')}</legend>
            <label className="flex items-center gap-2 text-sm"><Checkbox checked={circleMembers} onCheckedChange={(v) => setCircleMembers(Boolean(v))} />{t('All members of the circle (incl. representatives of subcircles)')}</label>
            {projectId && <label className="flex items-center gap-2 text-sm"><Checkbox checked={projectTeam} onCheckedChange={(v) => setProjectTeam(Boolean(v))} />{t('Project team')}</label>}
            <details>
              <summary className="cursor-pointer text-sm text-primary">{t('Add individual people')} ({extra.length})</summary>
              <div className="mt-2 grid max-h-40 gap-1 overflow-y-auto sm:grid-cols-2">
                {(people ?? []).map((p) => (
                  <label key={p.id} className="flex items-center gap-2 text-sm"><Checkbox checked={extra.includes(p.id)} onCheckedChange={(v) => setExtra(v ? [...extra, p.id] : extra.filter((i) => i !== p.id))} />{p.name}</label>
                ))}
              </div>
            </details>
            {type !== 'retrospective' && <div className="grid gap-1.5"><Label htmlFor="m-guests">{t('External guests (one per line: name, email, company)')}</Label><Textarea id="m-guests" rows={2} value={guests} onChange={(e) => setGuests(e.target.value)} /></div>}
          </fieldset>

          {type === 'retrospective' && (
            <div className="grid gap-1.5">
              <Label>{t('Retrospective method')}</Label>
              <Select value={retroMethod} onValueChange={setRetroMethod}>
                <SelectTrigger aria-label={t('Retrospective method')}><SelectValue /></SelectTrigger>
                <SelectContent>{Object.entries(templates?.retro_methods ?? {}).map(([k, m]) => <SelectItem key={k} value={k}>{t(m.name)}</SelectItem>)}</SelectContent>
              </Select>
            </div>
          )}
          {type === 'tactical' && recurrence === 'none' && (tensions ?? []).length > 0 && (
            <fieldset className="grid gap-2 rounded-lg border p-3">
              <legend className="px-1 text-xs font-medium text-muted-foreground">{t('Add open tensions to the agenda')}</legend>
              {tensions?.map((x) => (
                <label key={x.id} className="flex items-center gap-2 text-sm">
                  <Checkbox checked={picked.includes(x.id)} onCheckedChange={(v) => setPicked(v ? [...picked, x.id] : picked.filter((p) => p !== x.id))} />
                  {x.title}
                </label>
              ))}
            </fieldset>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t('Cancel')}</Button>
          <Button onClick={save} disabled={!circle || duration < 5}>{recurrence === 'none' ? t('Schedule') : t('Schedule series')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
