import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { CalendarPlus, Play, Video } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { LiveWorkspace } from '@/components/meetings/LiveWorkspace'
import { MinutesView } from '@/components/meetings/MinutesView'
import { PrepWorkspace } from '@/components/meetings/PrepWorkspace'
import { Avatar, ErrorBlock, LoadingBlock, PageHeader, Pill, Section, StatusPill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { downloadFile, typeLabel } from '@/lib/meetings'
import type { MeetingFull } from '@/lib/meetings-types'

interface Conflict {
  user_id: string
  name: string
  meeting_id: string
  title: string
  scheduled_at: string
}

function MeetingRoles({ m, canChange }: Readonly<{ m: MeetingFull; canChange: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const { data: people } = useGet<{ id: string; name: string }[]>(canChange ? '/people' : null)
  const rows = [
    { field: 'facilitator_id', label: 'Facilitator', value: m.facilitator_id, name: m.facilitator_name, substitute: m.facilitator_is_substitute },
    { field: 'secretary_id', label: 'Secretary', value: m.secretary_id, name: m.secretary_name, substitute: m.secretary_is_substitute },
  ]
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.field} className="text-sm">
          <div className="font-mono-label mb-1 flex items-center gap-2 text-muted-foreground">{t(r.label)}{r.substitute && <Pill tone="ochre">{t('Substitute')}</Pill>}</div>
          {canChange ? (
            <Select value={r.value ?? ''} onValueChange={(v) => act('patch', `/meetings/${m.id}`, { [r.field]: v })}>
              <SelectTrigger aria-label={t(r.label)}><SelectValue placeholder={t('Not assigned')} /></SelectTrigger>
              <SelectContent>{(people ?? []).map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
            </Select>
          ) : <span>{r.name ?? '–'}</span>}
        </li>
      ))}
    </ul>
  )
}

function MeetingNotes({ id, notes, disabled }: Readonly<{ id: string; notes: string; disabled: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const [value, setValue] = useState(notes)
  useEffect(() => setValue(notes), [notes])
  return (
    <div className="grid gap-2">
      <Textarea rows={5} value={value} disabled={disabled} onChange={(e) => setValue(e.target.value)} aria-label={t('Meeting notes')} placeholder={t('Capture notes, agreements and open questions...')} />
      {!disabled && <Button className="w-fit" size="sm" variant="outline" disabled={value === notes} onClick={() => act('patch', `/meetings/${id}`, { notes: value })}>{t('Save notes')}</Button>}
    </div>
  )
}

function Details({ data, editable }: Readonly<{ data: MeetingFull; editable: boolean }>) {
  const { t, lang } = useT()
  const act = useAct()
  const { isObserver } = useSession()
  const { data: conflicts } = useGet<Conflict[]>(data.status === 'scheduled' ? `/meetings/${data.id}/conflicts` : null)
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Section title={t('Meeting notes')} index={1}><MeetingNotes id={data.id} notes={data.notes} disabled={isObserver} /></Section>
        <Section title={t('Outcomes')} index={2}>
          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <div className="font-mono-label mb-2 text-muted-foreground">{t('Decisions')}</div>
              {data.decisions.length === 0 && <p className="text-sm text-muted-foreground">{t('No decisions recorded.')}</p>}
              <ul className="space-y-2">{data.decisions.map((d) => <li key={d.id} className="text-sm"><span className="font-medium">{d.title}</span>{d.rationale && <span className="block text-xs text-muted-foreground">{d.rationale}</span>}</li>)}</ul>
            </div>
            <div>
              <div className="font-mono-label mb-2 text-muted-foreground">{t('Follow-up tasks')}</div>
              {data.tasks.length === 0 && <p className="text-sm text-muted-foreground">{t('No tasks created.')}</p>}
              <ul className="space-y-2">{data.tasks.map((x) => <li key={x.id} className="flex items-center justify-between gap-2 text-sm"><span>{x.title}<span className="block text-xs text-muted-foreground">{x.assignee_name ?? t('unassigned')}</span></span><StatusPill status={x.status} /></li>)}</ul>
            </div>
          </div>
          {data.proposals.length > 0 && (
            <div className="mt-5">
              <div className="font-mono-label mb-2 text-muted-foreground">{t('Governance proposals from this meeting')}</div>
              <ul className="space-y-1">{data.proposals.map((p) => <li key={p.id}><Link className="text-sm text-primary hover:underline" to={`/governance/proposals/${p.id}`}>{p.title}</Link> <StatusPill status={p.status} /></li>)}</ul>
            </div>
          )}
        </Section>
      </div>
      <div className="space-y-4">
        <Section title={t('Meeting roles')} index={1}>
          <MeetingRoles m={data} canChange={data.can_run && data.status === 'scheduled' && !isObserver} />
          {data.running_elections.length > 0 && (
            <div className="mt-3 border-t pt-3 text-xs">
              <div className="font-mono-label mb-1 text-muted-foreground">{t('Running elections of this circle')}</div>
              <ul className="space-y-1">{data.running_elections.map((x) => <li key={x.id}><Link className="text-primary hover:underline" to={`/organization/elections/${x.id}`}>{x.role_name}</Link></li>)}</ul>
            </div>
          )}
        </Section>
        <Section title={t('Participants')} index={2}>
          <ul className="space-y-2">
            {data.participants.map((p) => (
              <li key={p.user_id} className="flex items-center gap-2">
                <Avatar name={p.name} color={p.avatar_color} size={26} />
                <span className="flex-1 text-sm">{p.name}{p.participation === 'voting' && <Pill className="ml-1">{t('votes')}</Pill>}</span>
                {data.can_run && data.status !== 'cancelled' && <label className="flex items-center gap-1 text-xs text-muted-foreground"><Checkbox checked={p.attended} onCheckedChange={(v) => act('post', `/meetings/${data.id}/attendance`, { user_id: p.user_id, attended: Boolean(v) })} aria-label={`${t('Attended')}: ${p.name}`} />{t('present')}</label>}
              </li>
            ))}
          </ul>
        </Section>
        <Section title={t('Calendar')} index={3}>
          <div className="grid gap-2 text-sm">
            {data.teams_link && <a className="flex items-center gap-2 text-primary hover:underline" href={data.teams_link} target="_blank" rel="noreferrer"><Video className="h-4 w-4" />{t('Join in Teams')}</a>}
            <Button size="sm" variant="outline" className="w-fit" onClick={() => downloadFile(`/meetings/${data.id}/calendar.ics`, 'meeting.ics')}><CalendarPlus className="mr-1 h-4 w-4" />{t('Add to calendar (.ics)')}</Button>
            {(conflicts ?? []).length > 0 && (
              <div className="rounded-lg border border-[hsl(var(--ochre)/0.5)] bg-[hsl(var(--ochre)/0.1)] p-2 text-xs">
                <div className="font-medium">{t('Schedule conflicts')}</div>
                <ul>{(conflicts ?? []).map((c) => <li key={`${c.user_id}-${c.meeting_id}`}>{c.name}: <Link className="text-primary hover:underline" to={`/meetings/${c.meeting_id}`}>{c.title}</Link> ({fmtDateTime(c.scheduled_at, lang)})</li>)}</ul>
              </div>
            )}
            {data.series_id && <p className="text-xs text-muted-foreground">{t('Part of a recurring series.')}</p>}
          </div>
        </Section>
        {editable && data.can_run && data.status === 'scheduled' && (
          <ConfirmDialog
            trigger={<Button variant="ghost" className="text-destructive">{t('Cancel meeting')}</Button>}
            title={t('Cancel this meeting?')}
            description={t('Participants will see the meeting as cancelled and their calendar entry is updated.')}
            onConfirm={() => act('patch', `/meetings/${data.id}`, { status: 'cancelled' })}
          />
        )}
      </div>
    </div>
  )
}

function initialTab(status: string): string {
  if (status === 'in_progress') return 'live'
  if (status === 'completed') return 'minutes'
  return status === 'scheduled' ? 'prepare' : 'details'
}

export default function MeetingDetail() {
  const { id } = useParams()
  const { t, lang } = useT()
  const act = useAct()
  const { isObserver } = useSession()
  const [params, setParams] = useSearchParams()
  const { data, isLoading, error } = useGet<MeetingFull>(id ? `/meetings/${id}` : null)
  if (isLoading) return <LoadingBlock rows={5} />
  if (error || !data) return <ErrorBlock message={error?.message} />

  const editable = data.status !== 'completed' && data.status !== 'cancelled' && !isObserver
  const running = data.status === 'in_progress'
  const defaultTab = initialTab(data.status)
  const requested = params.get('tab')
  const tab = requested === 'live' && !running ? defaultTab : (requested ?? defaultTab)
  const setTab = (value: string) => setParams({ tab: value }, { replace: true })
  const start = async () => {
    const res = await act('post', `/meetings/${data.id}/start`)
    if (res) setTab('live')
  }

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/meetings" className="hover:text-primary">{t('Meetings')}</Link>}
        title={data.title}
        subtitle={`${fmtDateTime(data.scheduled_at, lang)} · ${data.duration_min} min · ${data.circle_name} · ${t('Facilitator')}: ${data.facilitator_name ?? '–'} · ${t('Secretary')}: ${data.secretary_name ?? '–'}`}
        actions={
          <>
            <Pill>{t(typeLabel(data.meeting_type))}</Pill>
            <StatusPill status={data.status} />
            {data.can_run && data.status === 'scheduled' && <Button onClick={start}><Play className="mr-1 h-4 w-4" />{t('Start meeting')}</Button>}
          </>
        }
      />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-4">
          {running && <TabsTrigger value="live">{t('Workspace')}</TabsTrigger>}
          <TabsTrigger value="prepare">{t('Preparation')}</TabsTrigger>
          <TabsTrigger value="details">{t('Details')}</TabsTrigger>
          {data.status !== 'cancelled' && <TabsTrigger value="minutes">{t('Minutes')}</TabsTrigger>}
        </TabsList>
        {running && <TabsContent value="live"><LiveWorkspace meetingId={data.id} onFinished={() => setTab('minutes')} /></TabsContent>}
        <TabsContent value="prepare"><PrepWorkspace meeting={data} editable={editable} /></TabsContent>
        <TabsContent value="details"><Details data={data} editable={editable} /></TabsContent>
        <TabsContent value="minutes"><MinutesView meetingId={data.id} canDocument={data.can_document} finished={data.status === 'completed'} /></TabsContent>
      </Tabs>
    </>
  )
}
