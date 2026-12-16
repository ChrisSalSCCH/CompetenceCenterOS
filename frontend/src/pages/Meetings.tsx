import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { CalendarDays, Plus, Repeat, Video } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { CalendarView } from '@/components/meetings/CalendarView'
import { ScheduleDialog } from '@/components/meetings/ScheduleDialog'
import { SeriesPanel } from '@/components/meetings/SeriesPanel'
import { TemplatesPanel } from '@/components/meetings/TemplatesPanel'
import { EmptyState, ErrorBlock, LoadingBlock, PageHeader, Pill, StatusPill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { fmtDateTime, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { typeLabel } from '@/lib/meetings'
import type { MeetingRow } from '@/lib/meetings-types'
import type { Structure } from '@/lib/types'

const ALL = 'all'
const LIST_TABS = ['upcoming', 'mine', 'past']

function MeetingCard({ m, index }: Readonly<{ m: MeetingRow; index: number }>) {
  const { t, lang } = useT()
  return (
    <Link to={`/meetings/${m.id}`} className="paper-card interactive reveal block p-4" style={{ ['--i' as string]: index }}>
      <div className="flex items-start justify-between gap-2">
        <div className="font-display text-lg font-semibold leading-tight">{m.title}</div>
        <StatusPill status={m.status} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <CalendarDays className="h-3.5 w-3.5" aria-hidden />{fmtDateTime(m.scheduled_at, lang)} · {m.duration_min} min
        <Pill>{t(typeLabel(m.meeting_type))}</Pill><Pill>{m.circle_name}</Pill>
        {m.series_id && <Repeat className="h-3.5 w-3.5" aria-label={t('Recurring')} />}
        {m.teams_link && <Video className="h-3.5 w-3.5" aria-label="Teams" />}
      </div>
      <div className="mt-1 text-xs text-muted-foreground">{t('Facilitator')}: {m.facilitator_name ?? '–'} · {m.participant_count} {t('participants')}</div>
    </Link>
  )
}

function MeetingList({ scope, circleId, term }: Readonly<{ scope: string; circleId: string; term: string }>) {
  const { t } = useT()
  const { data, isLoading, error } = useGet<MeetingRow[]>('/meetings', { scope: scope === 'calendar' ? 'all' : scope, circle_id: circleId === ALL ? undefined : circleId })
  if (isLoading) return <LoadingBlock />
  if (error) return <ErrorBlock message={error.message} />
  const needle = term.trim().toLowerCase()
  const rows = (data ?? []).filter((m) => !needle || m.title.toLowerCase().includes(needle) || m.circle_name.toLowerCase().includes(needle))
  if (scope === 'calendar') return <CalendarView meetings={rows} />
  if (rows.length === 0) return <EmptyState title={t('No meetings here')} />
  return <div className="grid gap-3 md:grid-cols-2">{rows.map((m, i) => <MeetingCard key={m.id} m={m} index={i} />)}</div>
}

export default function Meetings() {
  const { t } = useT()
  const { isObserver } = useSession()
  const [params, setParams] = useSearchParams()
  const [dialog, setDialog] = useState(false)
  const [circleId, setCircleId] = useState(ALL)
  const [term, setTerm] = useState('')
  const newCircle = params.get('new') ?? undefined
  const newProject = params.get('project') ?? undefined
  const tab = params.get('tab') ?? 'upcoming'
  const { data: structure } = useGet<Structure>('/structure')

  useEffect(() => {
    if (newCircle) setDialog(true)
  }, [newCircle])

  const setTab = (value: string) => setParams((prev) => { const next = new URLSearchParams(prev); next.set('tab', value); return next })
  const showFilters = LIST_TABS.includes(tab) || tab === 'calendar'

  return (
    <>
      <PageHeader
        title={t('Meetings')}
        subtitle={t('Plan, run and document tactical, governance, strategy and retrospective meetings with the data of the organization.')}
        actions={!isObserver ? <Button onClick={() => setDialog(true)}><Plus className="mr-1 h-4 w-4" />{t('Schedule meeting')}</Button> : undefined}
      />
      <Tabs value={tab} onValueChange={setTab} className="mb-4">
        <TabsList className="flex-wrap">
          <TabsTrigger value="upcoming">{t('Upcoming')}</TabsTrigger>
          <TabsTrigger value="mine">{t('My meetings')}</TabsTrigger>
          <TabsTrigger value="past">{t('Past')}</TabsTrigger>
          <TabsTrigger value="calendar">{t('Calendar')}</TabsTrigger>
          <TabsTrigger value="series">{t('Series')}</TabsTrigger>
          <TabsTrigger value="templates">{t('Templates')}</TabsTrigger>
        </TabsList>
      </Tabs>
      {showFilters && (
        <div className="mb-4 flex flex-wrap gap-2">
          <Select value={circleId} onValueChange={setCircleId}>
            <SelectTrigger className="w-56" aria-label={t('Circle')}><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>{t('All circles')}</SelectItem>
              {(structure?.circles ?? []).map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
            </SelectContent>
          </Select>
          <Input className="w-56" value={term} maxLength={100} onChange={(e) => setTerm(e.target.value)} placeholder={t('Filter by title')} aria-label={t('Filter by title')} />
        </div>
      )}
      {showFilters && <MeetingList scope={tab} circleId={circleId} term={term} />}
      {tab === 'series' && <SeriesPanel />}
      {tab === 'templates' && <TemplatesPanel />}
      <ScheduleDialog open={dialog} onOpenChange={(v) => { setDialog(v); if (!v && (newCircle || newProject)) setParams({ tab }) }} circleId={newCircle} projectId={newProject} />
    </>
  )
}
