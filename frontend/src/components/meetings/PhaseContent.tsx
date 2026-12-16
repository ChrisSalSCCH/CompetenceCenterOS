import { AgendaEditor } from '@/components/meetings/AgendaEditor'
import { ChecklistPanel, ElectionPanel, GenericPanel, ReviewPanel, TensionPanel } from '@/components/meetings/LivePanels'
import { GovernancePanel } from '@/components/meetings/GovernancePanel'
import { RefsPanel } from '@/components/meetings/RefsPanel'
import { RetroBoard } from '@/components/meetings/RetroBoard'
import type { OutcomePreset } from '@/components/meetings/OutcomeDialog'
import { useT } from '@/lib/i18n'
import type { MeetingFull } from '@/lib/meetings-types'

interface Props {
  meeting: MeetingFull
  readOnly: boolean
  onOutcome: (p: OutcomePreset) => void
}

function Attached({ meeting, itemId, readOnly }: Readonly<{ meeting: MeetingFull; itemId: string; readOnly: boolean }>) {
  const { t } = useT()
  return (
    <section className="grid gap-2 border-t pt-4" aria-label={t('Supporting data')}>
      <h3 className="font-mono-label text-muted-foreground">{t('Supporting data')}</h3>
      <RefsPanel meetingId={meeting.id} agendaItemId={itemId} circleId={undefined} readOnly={readOnly || !meeting.can_run} />
    </section>
  )
}

export function PhaseContent({ meeting, readOnly, onOutcome }: Readonly<Props>) {
  const { t } = useT()
  const phase = meeting.phases_snapshot.find((p) => p.key === meeting.phase_key)
  const step = Math.min(meeting.current_step, Math.max(meeting.agenda.length - 1, 0))
  const item = meeting.agenda[step]
  const canEditAgenda = meeting.can_run && !readOnly
  const kind = phase?.kind ?? item?.kind ?? 'custom'

  if (item?.kind === 'election' && (phase?.scope === 'item' || !phase)) return <ElectionPanel item={item} />
  if (meeting.meeting_type === 'retrospective' && kind === 'retro') return <RetroBoard meeting={meeting} canRun={canEditAgenda} />

  switch (kind) {
    case 'checkin':
      return <p className="text-muted-foreground">{t('Each participant shares in one sentence how they arrive. No discussion. This round is not minuted.')}</p>
    case 'closing':
      return <p className="text-muted-foreground">{t('Closing round: each participant shares a final reflection on the meeting.')}</p>
    case 'checklist':
      return <ChecklistPanel meeting={meeting} readOnly={readOnly} />
    case 'metrics':
      return (
        <div className="grid gap-6">
          <ReviewPanel meeting={meeting} kind="metrics" readOnly={readOnly} onOutcome={onOutcome} />
          {meeting.meeting_type === 'strategy' && <ReviewPanel meeting={meeting} kind="finance" readOnly={readOnly} onOutcome={onOutcome} />}
        </div>
      )
    case 'projects':
      return <ReviewPanel meeting={meeting} kind="projects" readOnly={readOnly} onOutcome={onOutcome} />
    case 'opportunity':
      return <ReviewPanel meeting={meeting} kind="opportunities" readOnly={readOnly} onOutcome={onOutcome} />
    case 'risk':
      return <ReviewPanel meeting={meeting} kind="risks" readOnly={readOnly} onOutcome={onOutcome} />
    case 'tension':
      return (
        <div className="grid gap-6">
          <TensionPanel meeting={meeting} item={item?.kind === 'tension' ? item : undefined} readOnly={readOnly} />
          {item?.kind === 'tension' && <Attached meeting={meeting} itemId={item.id} readOnly={readOnly} />}
        </div>
      )
    case 'proposal':
      return (
        <div className="grid gap-6">
          <GovernancePanel meeting={meeting} item={item?.kind === 'proposal' ? item : undefined} readOnly={readOnly} />
          {item?.kind === 'proposal' && <Attached meeting={meeting} itemId={item.id} readOnly={readOnly} />}
        </div>
      )
    default:
      break
  }
  if (phase?.key === 'agenda_building') return <AgendaEditor meeting={meeting} editable={canEditAgenda} />
  return (
    <div className="grid gap-6">
      {phase?.key === 'goals' && <ReviewPanel meeting={meeting} kind="objectives" readOnly={readOnly} onOutcome={onOutcome} />}
      <GenericPanel meeting={meeting} item={item} readOnly={readOnly} />
    </div>
  )
}
