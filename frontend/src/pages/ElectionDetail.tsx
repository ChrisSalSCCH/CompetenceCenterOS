import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { Check, CircleDot, Gavel, Undo2, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Avatar, EmptyState, ErrorBlock, InfoNotice, LoadingBlock, PageHeader, Pill, Section, StatusPill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { cn } from '@/lib/utils'
import { fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { ELECTION_STEPS, ROLE_TYPE_LABEL, electionStep, tallyNominations, type ElectionFull } from '@/lib/standard-roles'
import type { PersonRow } from '@/lib/types'

function StepBar({ step }: Readonly<{ step: number }>) {
  const { t } = useT()
  return (
    <ol className="mb-6 grid gap-2 sm:grid-cols-4" aria-label={t('Election process')}>
      {ELECTION_STEPS.map((label, i) => {
        const n = i + 1
        const done = step > n
        const current = step === n
        let box = 'border-border text-muted-foreground'
        if (done) box = 'border-[hsl(var(--forest)/0.4)] bg-[hsl(var(--forest)/0.08)] text-[hsl(var(--forest))]'
        if (current) box = 'border-primary bg-primary/10 text-primary'
        return (
          <li key={label} aria-current={current ? 'step' : undefined} className={cn('flex items-center gap-2 rounded-xl border px-3 py-2 text-sm font-medium', box)}>
            {done ? <Check className="h-4 w-4" aria-hidden /> : <CircleDot className="h-4 w-4" aria-hidden />}
            {n}. {t(label)}
          </li>
        )
      })}
    </ol>
  )
}

function NominationSection({ e }: Readonly<{ e: ElectionFull }>) {
  const { t } = useT()
  const act = useAct()
  const { session } = useSession()
  const { data: people } = useGet<PersonRow[]>(e.can_nominate ? '/people' : null)
  const mine = e.nominations.find((n) => n.nominated_by === session?.user.id)
  const [nominee, setNominee] = useState('')
  const [reason, setReason] = useState('')
  const [rationale, setRationale] = useState('')
  const [proposeFor, setProposeFor] = useState('')
  const tally = tallyNominations(e.nominations)
  const candidates = (people ?? []).filter((p) => p.access_level !== 'observer')
  const nominate = async () => {
    if (await act('put', `/elections/${e.id}/nomination`, { nominee_id: nominee, reason: reason.trim() })) {
      setNominee('')
      setReason('')
    }
  }
  const propose = async () => {
    if (await act('post', `/elections/${e.id}/propose`, { user_id: proposeFor, rationale: rationale.trim() })) setRationale('')
  }
  return (
    <Section title={t('Nominations')} index={2}>
      {tally.length === 0 ? <EmptyState title={t('Nobody has been nominated yet')} /> : (
        <ul className="divide-y">
          {tally.map((n) => (
            <li key={n.nominee_id} className="py-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">{n.nominee_name}</span>
                <Pill tone="primary">{n.count}× {t('nominated')}</Pill>
              </div>
              <ul className="mt-1 space-y-0.5 text-xs text-muted-foreground">
                {e.nominations.filter((x) => x.nominee_id === n.nominee_id).map((x) => <li key={x.id}>{x.nominated_by_name}{x.reason ? `: ${x.reason}` : ''}</li>)}
              </ul>
            </li>
          ))}
        </ul>
      )}
      {e.status === 'nominating' && e.can_nominate && (
        <div className="mt-4 grid gap-3 rounded-xl border bg-muted/30 p-3">
          <div className="font-mono-label text-muted-foreground">{mine ? t('Change your nomination') : t('Your nomination')}</div>
          <div className="grid gap-1.5">
            <Label>{t('Person')}</Label>
            <Select value={nominee} onValueChange={setNominee}>
              <SelectTrigger aria-label={t('Person')}><SelectValue placeholder={mine ? mine.nominee_name : t('Choose a person')} /></SelectTrigger>
              <SelectContent>{candidates.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="nom-reason">{t('Reason (optional)')}</Label>
            <Textarea id="nom-reason" rows={2} maxLength={1000} value={reason} onChange={(ev) => setReason(ev.target.value)} />
          </div>
          <div className="flex gap-2">
            <Button size="sm" onClick={nominate} disabled={!nominee}>{t('Nominate')}</Button>
            {mine && <Button size="sm" variant="ghost" onClick={() => act('delete', `/elections/${e.id}/nomination`)}>{t('Withdraw nomination')}</Button>}
          </div>
        </div>
      )}
      {e.status === 'nominating' && e.can_moderate && tally.length > 0 && (
        <div className="mt-4 grid gap-3 rounded-xl border border-primary/30 bg-primary/5 p-3">
          <div className="font-mono-label text-primary">{t('Proposal of the moderation')}</div>
          <div className="grid gap-1.5">
            <Label>{t('Proposed person')}</Label>
            <Select value={proposeFor} onValueChange={setProposeFor}>
              <SelectTrigger aria-label={t('Proposed person')}><SelectValue placeholder={t('Choose a nominated person')} /></SelectTrigger>
              <SelectContent>{tally.map((n) => <SelectItem key={n.nominee_id} value={n.nominee_id}>{n.nominee_name} ({n.count})</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="prop-rationale">{t('Rationale')}</Label>
            <Textarea id="prop-rationale" rows={2} maxLength={2000} value={rationale} onChange={(ev) => setRationale(ev.target.value)} />
          </div>
          <div><Button size="sm" onClick={propose} disabled={!proposeFor || rationale.trim().length < 3}><Gavel className="mr-1 h-4 w-4" />{t('Propose')}</Button></div>
        </div>
      )}
    </Section>
  )
}

function ObjectionSection({ e }: Readonly<{ e: ElectionFull }>) {
  const { t, lang } = useT()
  const act = useAct()
  const { session } = useSession()
  const [body, setBody] = useState('')
  const [note, setNote] = useState('')
  const add = async () => {
    if (await act('post', `/elections/${e.id}/objections`, { body: body.trim() })) setBody('')
  }
  return (
    <Section title={t('Objections')} index={3}>
      {e.proposed_name && (
        <p className="mb-3 text-sm">{t('Proposed')}: <span className="font-medium">{e.proposed_name}</span>{e.proposal_rationale ? ` – ${e.proposal_rationale}` : ''}</p>
      )}
      {e.objections.length === 0 ? <p className="text-sm text-muted-foreground">{t('No objections.')}</p> : (
        <ul className="space-y-2">
          {e.objections.map((o) => (
            <li key={o.id} className="rounded-lg border p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">{o.author_name}</span>
                <span className="flex items-center gap-2"><span className="text-xs text-muted-foreground">{fmtDateTime(o.created_at, lang)}</span><StatusPill status={o.status} /></span>
              </div>
              <p className="mt-1">{o.body}</p>
              {o.resolution_note && <p className="mt-1 text-xs text-muted-foreground">{o.resolution_note}</p>}
              {o.status === 'open' && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {e.can_moderate && (
                    <>
                      <input aria-label={t('Resolution note')} className="h-8 min-w-48 flex-1 rounded-md border bg-background px-2 text-xs" placeholder={t('How was it integrated?')} value={note} maxLength={2000} onChange={(ev) => setNote(ev.target.value)} />
                      <Button size="sm" variant="outline" onClick={() => act('patch', `/elections/${e.id}/objections/${o.id}`, { status: 'resolved', resolution_note: note.trim() || null })}><Check className="mr-1 h-4 w-4" />{t('Resolved')}</Button>
                    </>
                  )}
                  {o.author_id === session?.user.id && <Button size="sm" variant="ghost" onClick={() => act('patch', `/elections/${e.id}/objections/${o.id}`, { status: 'withdrawn' })}><X className="mr-1 h-4 w-4" />{t('Withdraw')}</Button>}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {e.can_object && (
        <div className="mt-4 grid gap-2">
          <Label htmlFor="obj-body">{t('Raise a reasoned objection')}</Label>
          <Textarea id="obj-body" rows={3} maxLength={2000} value={body} onChange={(ev) => setBody(ev.target.value)} />
          <div><Button size="sm" variant="outline" onClick={add} disabled={body.trim().length < 3}>{t('Object')}</Button></div>
        </div>
      )}
    </Section>
  )
}

function ConfirmSection({ e }: Readonly<{ e: ElectionFull }>) {
  const { t } = useT()
  const act = useAct()
  const [note, setNote] = useState('')
  const open = e.objections.filter((o) => o.status === 'open').length
  return (
    <Section title={t('Confirmation')} index={4}>
      {open > 0 && <p className="mb-3 text-sm text-destructive">{open} {t('objection(s) are still open and must be resolved or withdrawn.')}</p>}
      {e.can_document ? (
        <div className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="confirm-note">{t('Result note (optional)')}</Label>
            <Textarea id="confirm-note" rows={2} maxLength={2000} value={note} onChange={(ev) => setNote(ev.target.value)} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => act('post', `/elections/${e.id}/confirm`, { note: note.trim() })} disabled={open > 0}><Check className="mr-1 h-4 w-4" />{t('Confirm result')}</Button>
            {e.can_moderate && <Button variant="outline" onClick={() => act('post', `/elections/${e.id}/reopen`)}><Undo2 className="mr-1 h-4 w-4" />{t('Withdraw proposal')}</Button>}
          </div>
        </div>
      ) : <p className="text-sm text-muted-foreground">{t('The moderation or the secretary of the circle records the result.')}</p>}
    </Section>
  )
}

export default function ElectionDetail() {
  const { id } = useParams()
  const { t, lang } = useT()
  const act = useAct()
  const { data: e, isLoading, error } = useGet<ElectionFull>(id ? `/elections/${id}` : null)
  if (isLoading) return <LoadingBlock rows={5} />
  if (error || !e) return <ErrorBlock message={error?.message} />
  const openObjections = e.objections.filter((o) => o.status === 'open').length
  const step = electionStep(e.status, e.nominations.length, openObjections)
  const running = e.status === 'nominating' || e.status === 'proposed'
  return (
    <>
      <PageHeader
        eyebrow={<span className="flex flex-wrap items-center gap-1"><Link to={`/organization/circles/${e.circle_id}?tab=standard`} className="hover:text-primary">{e.circle_name}</Link> / {t(ROLE_TYPE_LABEL[e.role.role_type])}</span>}
        title={`${t('Election')}: ${e.role_name}`}
        subtitle={`${t('Moderation')}: ${e.moderator_name ?? '–'} · ${t('Eligible members')}: ${e.voter_count}${e.term_months ? ` · ${t('Term')}: ${e.term_months} ${t('months')}` : ''}`}
        actions={
          <>
            <StatusPill status={e.status} />
            {running && e.can_moderate && (
              <ConfirmDialog
                trigger={<Button variant="ghost" size="sm" className="text-destructive">{t('Cancel election')}</Button>}
                title={t('Cancel this election?')}
                description={t('Nominations and objections stay documented. The role keeps its current holder.')}
                onConfirm={async () => { await act('post', `/elections/${e.id}/cancel`, {}) }}
              />
            )}
          </>
        }
      />
      {step > 0 && <StepBar step={step} />}
      {e.status === 'confirmed' && (
        <InfoNotice>
          {t('Result')}: <span className="font-medium">{e.proposed_name}</span> {t('was elected')} ({fmtDateTime(e.confirmed_at, lang)}{e.confirmed_by_name ? `, ${e.confirmed_by_name}` : ''}). {e.result_note}
        </InfoNotice>
      )}
      {e.status === 'cancelled' && <InfoNotice>{t('This election was cancelled.')} {e.result_note}</InfoNotice>}
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <NominationSection e={e} />
          {(e.status !== 'nominating' || e.objections.length > 0) && <ObjectionSection e={e} />}
          {e.status === 'proposed' && <ConfirmSection e={e} />}
        </div>
        <Section title={t('Current holder')} index={2}>
          {e.current_holders.length === 0 ? <Pill tone="danger">{t('Unfilled')}</Pill> : (
            <ul className="space-y-2">{e.current_holders.map((h) => <li key={h.user_id} className="flex items-center gap-2 text-sm"><Avatar name={h.name} size={28} />{h.name}</li>)}</ul>
          )}
          <p className="mt-3 text-xs text-muted-foreground">{t('Eligible are the members of the circle and the representatives of its subcircles. Observers cannot vote.')}</p>
        </Section>
      </div>
    </>
  )
}
