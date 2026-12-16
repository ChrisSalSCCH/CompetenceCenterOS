import { Camera, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { EntityCard } from '@/components/meetings/EntityCard'
import { EntityPicker } from '@/components/meetings/EntityPicker'
import { Pill } from '@/components/kit'
import { fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { EntityHit, EntityType, MeetingRef } from '@/lib/meetings-types'

interface Props {
  meetingId: string
  agendaItemId?: string | null
  circleId?: string
  types?: EntityType[]
  readOnly?: boolean
}

export function RefsPanel({ meetingId, agendaItemId = null, circleId, types, readOnly = false }: Readonly<Props>) {
  const { t, lang } = useT()
  const act = useAct()
  const { data } = useGet<MeetingRef[]>(`/meetings/${meetingId}/refs`)
  const refs = (data ?? []).filter((r) => (agendaItemId ? r.agenda_item_id === agendaItemId : r.agenda_item_id === null))
  const add = (hit: EntityHit, mode: 'live' | 'snapshot' = 'live') => act('post', `/meetings/${meetingId}/refs`, { entity_type: hit.entity_type, entity_id: hit.entity_id, agenda_item_id: agendaItemId ?? undefined, mode })

  return (
    <div className="grid gap-3">
      {!readOnly && <EntityPicker onPick={(h) => add(h)} circleId={circleId} types={types} />}
      {refs.length === 0 && <p className="text-sm text-muted-foreground">{t('No data attached yet.')}</p>}
      <ul className="grid gap-2">
        {refs.map((r) => {
          const frozen = r.mode === 'snapshot' && r.snapshot
          const card = frozen ? r.snapshot : r.live
          return (
            <li key={r.id} className="grid gap-1">
              {r.hidden || !card ? (
                <div className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">{t('You are not allowed to see this entry.')}</div>
              ) : <EntityCard card={card} />}
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                {frozen ? <Pill tone="ochre">{t('Snapshot')} {fmtDateTime(r.snapshot_at, lang)}</Pill> : <Pill tone="forest">{t('Live')}</Pill>}
                {frozen && r.live && r.live.status !== card?.status && <span>{t('Now')}: {r.live.status}</span>}
                {!readOnly && (
                  <>
                    <Button size="sm" variant="ghost" className="h-7" onClick={() => act('post', `/meetings/refs/${r.id}/snapshot`)}><Camera className="mr-1 h-3.5 w-3.5" />{frozen ? t('Update snapshot') : t('Freeze snapshot')}</Button>
                    <Button size="sm" variant="ghost" className="h-7" aria-label={t('Remove')} onClick={() => act('delete', `/meetings/refs/${r.id}`)}><Trash2 className="h-3.5 w-3.5" /></Button>
                  </>
                )}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
