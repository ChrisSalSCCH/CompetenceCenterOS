import { X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PhaseContent } from '@/components/meetings/PhaseContent'
import { Pill } from '@/components/kit'
import { useT } from '@/lib/i18n'
import { formatClock, timeState } from '@/lib/meetings'
import type { MeetingFull } from '@/lib/meetings-types'

const NOOP = () => undefined

/** A clean screen for the room: the current topic and its data, a timer, no administrative controls. */
export function PresentationMode({ meeting, elapsed, timebox, onExit }: Readonly<{ meeting: MeetingFull; elapsed: number; timebox: number | null; onExit: () => void }>) {
  const { t } = useT()
  const phase = meeting.phases_snapshot.find((p) => p.key === meeting.phase_key)
  const item = meeting.agenda[Math.min(meeting.current_step, Math.max(meeting.agenda.length - 1, 0))]
  const state = timeState(elapsed, timebox)
  const tone = { ok: 'forest', warning: 'ochre', over: 'danger', none: 'neutral' }[state] as 'forest' | 'ochre' | 'danger' | 'neutral'
  return (
    <div className="fixed inset-0 z-50 flex flex-col overflow-y-auto bg-background" role="dialog" aria-label={t('Presentation')}>
      <div className="flex items-center gap-3 border-b bg-sidebar px-6 py-3 text-sidebar-foreground">
        <span className="font-display text-lg font-semibold">{meeting.title}</span>
        {meeting.paused && <Pill tone="ochre">{t('Paused')}</Pill>}
        <Button variant="ghost" size="sm" className="ml-auto text-sidebar-foreground hover:bg-sidebar-accent" onClick={onExit}><X className="mr-1 h-4 w-4" />{t('Leave presentation')}</Button>
      </div>
      <div className="mx-auto w-full max-w-5xl flex-1 px-6 py-8">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="font-mono-label text-primary">{phase ? t(phase.title) : ''}</div>
            <h2 className="mt-1 font-display text-5xl font-semibold leading-tight">{item && item.kind !== 'checkin' && item.kind !== 'closing' ? item.title : t(phase?.title ?? '')}</h2>
          </div>
          <Pill tone={tone} className="text-2xl">{formatClock(elapsed)}{timebox ? ` / ${timebox}:00` : ''}</Pill>
        </div>
        <div className="mt-8 text-lg"><PhaseContent meeting={meeting} readOnly onOutcome={NOOP} /></div>
      </div>
    </div>
  )
}
