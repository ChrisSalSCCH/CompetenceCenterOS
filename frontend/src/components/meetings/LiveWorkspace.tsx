import { useState } from 'react'
import { ArrowLeft, ArrowRight, Flag, MonitorPlay, Pause, Play, WifiOff } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { AssistantPanel } from '@/components/meetings/AssistantPanel'
import { OutcomeDialog, type OutcomePreset } from '@/components/meetings/OutcomeDialog'
import { PhaseContent } from '@/components/meetings/PhaseContent'
import { PresentationMode } from '@/components/meetings/PresentationMode'
import { RefsPanel } from '@/components/meetings/RefsPanel'
import { Avatar, LoadingBlock, Pill, ProgressBar, StatusPill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { useAct } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { currentTimebox, meetingElapsed, phaseElapsed, useLiveMeeting, useNow } from '@/lib/meetings-live'
import { formatClock, nextTarget, timeState } from '@/lib/meetings'
import type { LiveState, MeetingFull, Outcome } from '@/lib/meetings-types'

const QUICK: [OutcomePreset['type'], string][] = [['task', 'Task'], ['decision', 'Decision'], ['risk', 'Risk'], ['tension', 'Tension'], ['project', 'Project'], ['request', 'Request']]
const TONES = { ok: 'forest', warning: 'ochre', over: 'danger', none: 'neutral' } as const

function Rail({ meeting, canRun }: Readonly<{ meeting: MeetingFull; canRun: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const phases = meeting.phases_snapshot.filter((p) => p.scope === 'meeting')
  const index = phases.findIndex((p) => p.key === meeting.phase_key)
  const step = Math.min(meeting.current_step, Math.max(meeting.agenda.length - 1, 0))
  const planned = meeting.agenda.filter((a) => a.status === 'done').length
  return (
    <div className="grid gap-5">
      {phases.length > 0 && (
        <div>
          <div className="font-mono-label mb-2 text-muted-foreground">{t('Flow')}</div>
          <ol className="grid gap-1">
            {phases.map((p, i) => {
              const current = p.key === meeting.phase_key || (index < 0 && i === 0)
              return (
                <li key={p.key}>
                  <button type="button" disabled={!canRun} onClick={() => act('post', `/meetings/${meeting.id}/phase`, { phase_key: p.key })} className={`flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm ${current ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'} ${i < index ? 'text-muted-foreground' : ''}`}>
                    <span>{i < index ? '✓ ' : ''}{t(p.title)}</span>{p.timebox_min && <span className="text-xs opacity-70">{p.timebox_min}'</span>}
                  </button>
                </li>
              )
            })}
          </ol>
        </div>
      )}
      <div>
        <div className="font-mono-label mb-2 text-muted-foreground">{t('Agenda')} ({planned}/{meeting.agenda.length})</div>
        <ProgressBar value={meeting.agenda.length ? planned / meeting.agenda.length : 0} tone="forest" />
        <ol className="mt-2 grid gap-1">
          {meeting.agenda.map((a, i) => (
            <li key={a.id}>
              <button type="button" disabled={!canRun} onClick={() => act('post', `/meetings/${meeting.id}/step`, { step: i })} className={`flex w-full items-center justify-between gap-2 rounded-md border px-2 py-1 text-left text-xs ${i === step ? 'border-primary bg-primary/10' : 'hover:bg-muted'}`}>
                <span className="truncate">{i + 1}. {a.title}</span>
                <input type="checkbox" readOnly checked={a.status === 'done'} aria-label={t('Done')} tabIndex={-1} />
              </button>
            </li>
          ))}
        </ol>
      </div>
    </div>
  )
}

function SidePanels({ live, canRun, canWrite, onOutcome }: Readonly<{ live: LiveState; canRun: boolean; canWrite: boolean; onOutcome: (p: OutcomePreset) => void }>) {
  const { t } = useT()
  const act = useAct()
  const m = live.meeting
  const [notes, setNotes] = useState<string | null>(null)
  const item = m.agenda[Math.min(m.current_step, Math.max(m.agenda.length - 1, 0))]
  return (
    <Tabs defaultValue="capture">
      <TabsList className="w-full">
        <TabsTrigger value="capture">{t('Capture')}</TabsTrigger>
        <TabsTrigger value="people">{t('People')}</TabsTrigger>
        <TabsTrigger value="data">{t('Data')}</TabsTrigger>
        <TabsTrigger value="assist">{t('Assistant')}</TabsTrigger>
      </TabsList>
      <TabsContent value="capture" className="grid gap-4">
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            {QUICK.map(([type, label]) => <Button key={type} size="sm" variant="outline" onClick={() => onOutcome({ type, agendaItemId: item?.id })}>{t(label)}</Button>)}
          </div>
        )}
        <OutcomeList outcomes={live.outcomes} />
        <div className="grid gap-2">
          <div className="font-mono-label text-muted-foreground">{t('Meeting notes')}</div>
          <Textarea rows={5} value={notes ?? m.notes} readOnly={!canWrite} onChange={(e) => setNotes(e.target.value)} aria-label={t('Meeting notes')} placeholder={t('Capture notes, agreements and open questions...')} />
          {canWrite && notes !== null && notes !== m.notes && <Button size="sm" variant="outline" className="w-fit" onClick={async () => { const res = await act('patch', `/meetings/${m.id}`, { notes }); if (res) setNotes(null) }}>{t('Save notes')}</Button>}
        </div>
      </TabsContent>
      <TabsContent value="people" className="grid gap-2">
        <ul className="grid gap-2">
          {m.participants.map((p) => (
            <li key={p.user_id} className="flex items-center gap-2">
              <Avatar name={p.name} color={p.avatar_color} size={24} /><span className="flex-1 text-sm">{p.name}</span>
              {canRun && <Checkbox checked={p.attended} onCheckedChange={(v) => act('post', `/meetings/${m.id}/attendance`, { user_id: p.user_id, attended: Boolean(v) })} aria-label={`${t('Attended')}: ${p.name}`} />}
              {!canRun && p.attended && <Pill tone="forest">{t('present')}</Pill>}
            </li>
          ))}
        </ul>
        {m.open_tensions.length > 0 && <p className="mt-2 text-xs text-muted-foreground">{m.open_tensions.length} {t('open tensions in this circle')}</p>}
      </TabsContent>
      <TabsContent value="data"><RefsPanel meetingId={m.id} agendaItemId={item?.id ?? null} circleId={m.circle_id} readOnly={!canWrite} /></TabsContent>
      <TabsContent value="assist">{canWrite ? <AssistantPanel meetingId={m.id} agent="assistant" /> : <p className="text-sm text-muted-foreground">{t('No open suggestions.')}</p>}</TabsContent>
    </Tabs>
  )
}

function OutcomeList({ outcomes }: Readonly<{ outcomes: Outcome[] }>) {
  const { t } = useT()
  const act = useAct()
  if (outcomes.length === 0) return <p className="text-sm text-muted-foreground">{t('Nothing recorded yet.')}</p>
  return (
    <ul className="grid gap-1.5">
      {outcomes.map((o) => (
        <li key={o.id} className="flex items-start justify-between gap-2 rounded-md border px-2 py-1.5 text-sm">
          <span><Pill>{t(o.outcome_type)}</Pill> {o.title}{o.role_name && <span className="block text-xs text-muted-foreground">{t('Request to')} {o.role_name}</span>}</span>
          <StatusPill status={o.status === 'open' ? 'todo' : 'done'} />
          <span className="sr-only">{o.status}</span>
          {o.outcome_type === 'request' && o.status === 'open' && <Button size="sm" variant="ghost" className="h-6" onClick={() => act('patch', `/meetings/outcomes/${o.id}?status=implemented`)}>{t('Done')}</Button>}
        </li>
      ))}
    </ul>
  )
}

export function LiveWorkspace({ meetingId, onFinished }: Readonly<{ meetingId: string; onFinished: () => void }>) {
  const { t } = useT()
  const act = useAct()
  const { isObserver } = useSession()
  const { live, connectionLost } = useLiveMeeting(meetingId, true)
  const now = useNow(true)
  const [presenting, setPresenting] = useState(false)
  const [preset, setPreset] = useState<OutcomePreset | null>(null)
  if (!live) return <LoadingBlock rows={5} />

  const m = live.meeting
  const canRun = m.can_run && !isObserver
  const canWrite = !isObserver && m.status === 'in_progress'
  const step = Math.min(m.current_step, Math.max(m.agenda.length - 1, 0))
  const item = m.agenda[step]
  const phase = m.phases_snapshot.find((p) => p.key === m.phase_key)
  const elapsed = phaseElapsed(live, now)
  const timebox = currentTimebox(m.phases_snapshot, m.phase_key, item?.timebox_min ?? null)
  const state = timeState(elapsed, timebox)
  const target = nextTarget(m.phases_snapshot, m.phase_key, m.agenda, step)
  const goNext = () => {
    if (!target) return undefined
    if (target.kind === 'step') return act('post', `/meetings/${m.id}/step`, { step: target.index })
    return act('post', `/meetings/${m.id}/phase`, { phase_key: target.key })
  }
  const finish = async () => {
    const res = await act('post', `/meetings/${m.id}/finish`)
    if (res) onFinished()
  }

  return (
    <>
      {connectionLost && <div role="status" className="mb-3 flex items-center gap-2 rounded-lg border border-[hsl(var(--ochre)/0.5)] bg-[hsl(var(--ochre)/0.1)] px-3 py-2 text-sm"><WifiOff className="h-4 w-4" aria-hidden />{t('Connection lost. Trying to reconnect; nothing you see is lost.')}</div>}
      <div className="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)_21rem]">
        <aside aria-label={t('Flow and agenda')}><Rail meeting={m} canRun={canRun} /></aside>
        <section className="min-w-0" aria-label={t('Current topic')}>
          <div className="paper-card p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-mono-label text-primary">{phase ? t(phase.title) : t('Meeting')}</div>
                <h2 className="font-display text-2xl font-semibold leading-tight">{item && !['checkin', 'closing'].includes(item.kind) ? item.title : t(phase?.title ?? 'Meeting')}</h2>
              </div>
              <div className="flex items-center gap-2">
                {m.paused && <Pill tone="ochre">{t('Paused')}</Pill>}
                <Pill tone={TONES[state]} className="text-base">{formatClock(elapsed)}{timebox ? ` / ${timebox}:00` : ''}</Pill>
                <span className="text-xs text-muted-foreground">{t('Total')} {formatClock(meetingElapsed(live, now))} / {m.duration_min}:00</span>
              </div>
            </div>
            {canRun && (
              <div className="mt-3 flex flex-wrap items-center gap-2 border-t pt-3">
                <Button size="sm" variant="outline" disabled={step === 0} onClick={() => act('post', `/meetings/${m.id}/step`, { step: step - 1 })}><ArrowLeft className="mr-1 h-4 w-4" />{t('Back')}</Button>
                <Button size="sm" onClick={async () => { if (item) await act('patch', `/agenda/${item.id}`, { status: 'done' }); await goNext() }} disabled={!target}>{t('Done, next')}<ArrowRight className="ml-1 h-4 w-4" /></Button>
                <Button size="sm" variant="outline" onClick={() => act('post', `/meetings/${m.id}/${m.paused ? 'resume' : 'pause'}`)}>{m.paused ? <Play className="mr-1 h-4 w-4" /> : <Pause className="mr-1 h-4 w-4" />}{m.paused ? t('Resume') : t('Pause')}</Button>
                {item && <Button size="sm" variant="ghost" onClick={() => act('patch', `/agenda/${item.id}`, { deferred: !item.deferred })}>{item.deferred ? t('Do not defer') : t('Defer to next meeting')}</Button>}
                <span className="ml-auto flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => setPresenting(true)}><MonitorPlay className="mr-1 h-4 w-4" />{t('Presentation')}</Button>
                  <Button size="sm" onClick={finish}><Flag className="mr-1 h-4 w-4" />{t('Finish meeting')}</Button>
                </span>
              </div>
            )}
            {!canRun && <div className="mt-3 flex justify-end border-t pt-3"><Button size="sm" variant="outline" onClick={() => setPresenting(true)}><MonitorPlay className="mr-1 h-4 w-4" />{t('Presentation')}</Button></div>}
          </div>
          <div className="mt-4"><PhaseContent meeting={m} readOnly={!canWrite} onOutcome={setPreset} /></div>
        </section>
        <aside aria-label={t('Capture and context')}><SidePanels live={live} canRun={canRun} canWrite={canWrite} onOutcome={setPreset} /></aside>
      </div>
      {presenting && <PresentationMode meeting={m} elapsed={elapsed} timebox={timebox} onExit={() => setPresenting(false)} />}
      <OutcomeDialog meetingId={m.id} circleId={m.circle_id} preset={preset} onClose={() => setPreset(null)} />
    </>
  )
}
