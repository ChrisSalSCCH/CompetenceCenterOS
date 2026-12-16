import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { AlertTriangle, CalendarClock, History, UserCheck, Vote } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Avatar, EmptyState, ErrorBlock, InfoNotice, ItemList, LoadingBlock, Pill, Section } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { fmtDate, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import {
  ASSIGNMENT_LABEL,
  ROLE_TYPE_LABEL,
  STANDARD_TYPES,
  roleKind,
  termEndsSoon,
  type CircleStandardRoles,
  type RoleKindSource,
  type StandardRoleCard,
  type StandardType,
} from '@/lib/standard-roles'
import type { PersonRow } from '@/lib/types'

/** Marks standard roles and project roles; ordinary functional roles get a neutral pill. */
export function RoleKindPill({ role }: Readonly<{ role: RoleKindSource }>) {
  const { t } = useT()
  const kind = roleKind(role)
  if (kind === 'standard') return <Pill tone="ink">{t('Standard role')}</Pill>
  if (kind === 'project') return <Pill tone="forest">{t('Project role')}</Pill>
  return <Pill>{t('Functional role')}</Pill>
}

function AppointDialog({ role, open, onOpenChange }: Readonly<{ role: StandardRoleCard; open: boolean; onOpenChange: (v: boolean) => void }>) {
  const { t } = useT()
  const act = useAct()
  const { data: people } = useGet<PersonRow[]>(open ? '/people' : null)
  const [person, setPerson] = useState('')
  const [note, setNote] = useState('')
  const candidates = (people ?? []).filter((p) => p.access_level !== 'observer' && p.id !== role.holder?.user_id)
  const submit = async () => {
    const res = await act('post', `/roles/${role.id}/appoint`, { user_id: person, note: note.trim() })
    if (res) {
      onOpenChange(false)
      setPerson('')
      setNote('')
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="font-display text-xl">{t('Appoint')}: {role.name}</DialogTitle>
          <DialogDescription>{t('The decision is documented with the assignment. A previous holder stays in the history.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <div className="grid gap-1.5">
            <Label>{t('Person')}</Label>
            <Select value={person} onValueChange={setPerson}>
              <SelectTrigger aria-label={t('Person')}><SelectValue placeholder={t('Choose a person')} /></SelectTrigger>
              <SelectContent>{candidates.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="appoint-note">{t('Reason for the decision')}</Label>
            <Textarea id="appoint-note" value={note} maxLength={2000} rows={3} onChange={(e) => setNote(e.target.value)} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t('Cancel')}</Button>
          <Button onClick={submit} disabled={!person || note.trim().length < 3}>{t('Appoint')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function HolderLine({ role }: Readonly<{ role: StandardRoleCard }>) {
  const { t, lang } = useT()
  const h = role.holder
  if (!h) return <Pill tone="danger"><AlertTriangle className="h-3 w-3" aria-hidden />{t('Unfilled')}</Pill>
  const soon = termEndsSoon(h.valid_to)
  return (
    <div className="flex items-start gap-2">
      <Avatar name={h.name} color={h.avatar_color} size={34} />
      <div className="min-w-0 text-sm">
        <Link to={`/people/${h.user_id}`} className="font-medium hover:text-primary">{h.name}</Link>
        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
          <Pill>{t(ASSIGNMENT_LABEL[h.assignment_type])}</Pill>
          <span>{t('since')} {fmtDate(h.valid_from, lang)}</span>
          <span className={soon ? 'inline-flex items-center gap-1 font-medium text-[hsl(var(--ochre))]' : 'inline-flex items-center gap-1'}>
            <CalendarClock className="h-3 w-3" aria-hidden />
            {h.valid_to ? `${t('until')} ${fmtDate(h.valid_to, lang)}` : t('no term limit')}
          </span>
        </div>
      </div>
    </div>
  )
}

function RoleCard({ role, canAct }: Readonly<{ role: StandardRoleCard; canAct: boolean }>) {
  const { t, lang } = useT()
  const act = useAct()
  const navigate = useNavigate()
  const [appointOpen, setAppointOpen] = useState(false)
  const startElection = async () => {
    const res = await act<{ id: string }>('post', `/roles/${role.id}/elections`, {})
    if (res) navigate(`/organization/elections/${res.id}`)
  }
  const showElection = canAct && role.appointment_method === 'election' && role.can_moderate && !role.election
  return (
    <article className="paper-card flex flex-col gap-3 p-4" aria-label={role.name}>
      <header className="flex items-start justify-between gap-2">
        <div>
          <h3 className="font-display text-lg font-semibold leading-tight"><Link to={`/organization/roles/${role.id}`} className="hover:text-primary">{role.name}</Link></h3>
          <div className="font-mono-label mt-0.5 text-muted-foreground">{t(ROLE_TYPE_LABEL[role.role_type])}</div>
        </div>
        <Pill tone="ink">{t('Standard role')}</Pill>
      </header>
      <p className="text-sm text-muted-foreground">{role.purpose}</p>
      <ItemList items={role.accountabilities.slice(0, 4)} empty={t('None defined')} />
      <div className="rounded-lg border bg-muted/30 p-3"><HolderLine role={role} /></div>
      {role.election && (
        <Link to={`/organization/elections/${role.election.id}`} className="flex items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 p-2 text-sm text-primary hover:underline">
          <Vote className="h-4 w-4" aria-hidden />
          {t('Election running')}{role.election.proposed_name ? `: ${role.election.proposed_name}` : ''}
        </Link>
      )}
      <div className="mt-auto flex flex-wrap gap-2">
        {canAct && role.can_appoint && !role.election && <Button size="sm" variant="outline" onClick={() => setAppointOpen(true)}><UserCheck className="mr-1 h-4 w-4" />{t('Appoint')}</Button>}
        {showElection && <Button size="sm" onClick={startElection}><Vote className="mr-1 h-4 w-4" />{t('Start election')}</Button>}
      </div>
      {role.history.length > 0 && (
        <details className="text-xs">
          <summary className="flex cursor-pointer items-center gap-1 text-muted-foreground hover:text-foreground"><History className="h-3.5 w-3.5" aria-hidden />{t('Previous holders')} ({role.history.length})</summary>
          <ul className="mt-2 space-y-1.5">
            {role.history.map((h) => (
              <li key={h.id} className="rounded-md bg-muted/40 p-2">
                <span className="font-medium">{h.name}</span> · {t(ASSIGNMENT_LABEL[h.assignment_type])}
                <span className="block text-muted-foreground">{fmtDate(h.valid_from, lang)} – {fmtDate(h.valid_to, lang)}{h.ended_reason ? ` · ${t(h.ended_reason.replaceAll('_', ' '))}` : ''}</span>
                {h.decision_note && <span className="block text-muted-foreground">{h.decision_note}</span>}
                {h.election_id && <Link to={`/organization/elections/${h.election_id}`} className="text-primary hover:underline">{t('Election')}</Link>}
              </li>
            ))}
          </ul>
        </details>
      )}
      <AppointDialog role={role} open={appointOpen} onOpenChange={setAppointOpen} />
    </article>
  )
}

function ReviewDialog({ item, open, onOpenChange }: Readonly<{ item: CircleStandardRoles['needs_review'][number]; open: boolean; onOpenChange: (v: boolean) => void }>) {
  const { t } = useT()
  const act = useAct()
  const [choice, setChoice] = useState<StandardType | 'keep'>('keep')
  const submit = async () => {
    const body = choice === 'keep' ? { action: 'keep_custom' } : { action: 'assign', role_type: choice }
    if (await act('post', `/roles/${item.id}/resolve-standard`, body)) onOpenChange(false)
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="font-display text-xl">{item.name}</DialogTitle>
          <DialogDescription>{t('This role looks like a standard role, but it could not be assigned automatically. Nothing was changed. Decide what it is.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-1.5">
          <Label>{t('This role is')}</Label>
          <Select value={choice} onValueChange={(v) => setChoice(v as StandardType | 'keep')}>
            <SelectTrigger aria-label={t('This role is')}><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="keep">{t('An ordinary functional role')}</SelectItem>
              {STANDARD_TYPES.map((s) => <SelectItem key={s} value={s}>{t(ROLE_TYPE_LABEL[s])}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t('Cancel')}</Button>
          <Button onClick={submit}>{t('Confirm')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function ReviewRow({ item }: Readonly<{ item: CircleStandardRoles['needs_review'][number] }>) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
      <span><Link to={`/organization/roles/${item.id}`} className="font-medium hover:text-primary">{item.name}</Link>{item.holders.length > 0 && <span className="text-muted-foreground"> · {item.holders.join(', ')}</span>}</span>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>{t('Decide')}</Button>
      <ReviewDialog item={item} open={open} onOpenChange={setOpen} />
    </li>
  )
}

export function StandardRolesPanel({ circleId }: Readonly<{ circleId: string }>) {
  const { t } = useT()
  const { isObserver, isAdmin } = useSession()
  const { data, isLoading, error } = useGet<CircleStandardRoles>(`/circles/${circleId}/standard-roles`)
  if (isLoading) return <LoadingBlock rows={3} />
  if (error || !data) return <ErrorBlock message={error?.message} />
  const derived = data.members.filter((m) => m.derived.length > 0)
  return (
    <div className="space-y-4">
      <InfoNotice>
        {t('Every circle has these standard roles. They cannot be removed or moved and may be unfilled. A Circle Lead is appointed by the lead of the parent circle; the other roles are filled by a moderated election of the circle members.')}
        {!data.has_parent && <> {t('A top-level circle has no Circle Representative.')}</>}
      </InfoNotice>
      {isAdmin && data.needs_review.length > 0 && (
        <Section title={t('Roles to review')}>
          <ul className="divide-y">{data.needs_review.map((r) => <ReviewRow key={r.id} item={r} />)}</ul>
        </Section>
      )}
      {data.roles.length === 0 ? <EmptyState title={t('No standard roles yet')} /> : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.roles.map((r) => <RoleCard key={r.id} role={r} canAct={!isObserver} />)}
        </div>
      )}
      {derived.length > 0 && (
        <Section title={t('Members through a Circle Representative')}>
          <ul className="grid gap-2 md:grid-cols-2">
            {derived.map((m) => (
              <li key={m.user_id} className="flex items-center gap-2 text-sm">
                <Avatar name={m.name} color={m.avatar_color} size={28} />
                <span><Link to={`/people/${m.user_id}`} className="font-medium hover:text-primary">{m.name}</Link><span className="block text-xs text-muted-foreground">{t('Represents')} {m.derived.map((d) => d.circle_name).join(', ')}</span></span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  )
}
