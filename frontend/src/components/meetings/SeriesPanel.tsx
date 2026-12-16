import { useState } from 'react'
import { Link } from 'react-router'
import { CalendarSync, Download, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { EmptyState, ErrorBlock, LoadingBlock, Pill, StatusPill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { describeRrule, downloadFile } from '@/lib/meetings'
import type { SeriesDetail, SeriesRow } from '@/lib/meetings-types'

function EditDialog({ id, onClose }: Readonly<{ id: string | null; onClose: () => void }>) {
  const { t, lang } = useT()
  const act = useAct()
  const { data } = useGet<SeriesDetail>(id ? `/meeting-series/${id}` : null)
  const [title, setTitle] = useState<string | null>(null)
  const [duration, setDuration] = useState<number | null>(null)
  const [teams, setTeams] = useState<string | null>(null)
  if (!id) return null
  const save = async () => {
    const body: Record<string, unknown> = {}
    if (title !== null) body.title = title
    if (duration !== null) body.duration_min = duration
    if (teams !== null) body.teams_link = teams || null
    const res = await act('patch', `/meeting-series/${id}`, body)
    if (res) onClose()
  }
  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">{data?.title ?? t('Series')}</DialogTitle>
          <DialogDescription>{t('Changes apply to upcoming meetings that were not edited on their own. Past meetings stay as they are.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <div className="grid gap-1.5"><Label htmlFor="s-title">{t('Title')}</Label><Input id="s-title" maxLength={200} value={title ?? data?.title ?? ''} onChange={(e) => setTitle(e.target.value)} /></div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5"><Label htmlFor="s-dur">{t('Duration (min)')}</Label><Input id="s-dur" type="number" min={5} max={600} value={duration ?? data?.duration_min ?? 60} onChange={(e) => setDuration(Number(e.target.value))} /></div>
            <div className="grid gap-1.5"><Label htmlFor="s-teams">{t('Teams link (optional)')}</Label><Input id="s-teams" type="url" maxLength={1000} value={teams ?? data?.teams_link ?? ''} onChange={(e) => setTeams(e.target.value)} /></div>
          </div>
          <div>
            <div className="font-mono-label mb-1 text-muted-foreground">{t('Meetings of this series')}</div>
            <ul className="max-h-48 divide-y overflow-y-auto rounded-lg border text-sm">
              {(data?.instances ?? []).map((m) => (
                <li key={m.id} className="flex items-center justify-between gap-2 px-3 py-1.5">
                  <Link to={`/meetings/${m.id}`} className="hover:text-primary">{fmtDateTime(m.scheduled_at, lang)}</Link>
                  <span className="flex items-center gap-1">{m.series_detached && <Pill tone="ochre">{t('edited on its own')}</Pill>}<StatusPill status={m.status} /></span>
                </li>
              ))}
            </ul>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t('Cancel')}</Button>
          <Button onClick={save}>{t('Save')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function SeriesPanel() {
  const { t, lang } = useT()
  const act = useAct()
  const { isObserver } = useSession()
  const { data, isLoading, error } = useGet<SeriesRow[]>('/meeting-series')
  const [editing, setEditing] = useState<string | null>(null)
  if (isLoading) return <LoadingBlock />
  if (error) return <ErrorBlock message={error.message} />
  if (!data || data.length === 0) return <EmptyState title={t('No recurring meetings')} hint={t('Choose a repetition when scheduling a meeting.')} />
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2">
        {data.map((s) => (
          <div key={s.id} className="paper-card p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="font-display text-lg font-semibold leading-tight">{s.title}</div>
              <Pill>{t(describeRrule(s.rrule))}</Pill>
            </div>
            <div className="mt-1 text-xs text-muted-foreground">{s.circle_name} · {s.duration_min} min · {s.instance_count} {t('meetings')}</div>
            <div className="mt-1 text-xs">{t('Next')}: {s.next_at ? fmtDateTime(s.next_at, lang) : '–'}</div>
            <div className="mt-3 flex flex-wrap gap-2">
              {!isObserver && <Button size="sm" variant="outline" onClick={() => setEditing(s.id)}>{t('Edit')}</Button>}
              {!isObserver && <Button size="sm" variant="outline" onClick={() => act('post', `/meeting-series/${s.id}/extend`)}><CalendarSync className="mr-1 h-4 w-4" />{t('Generate more')}</Button>}
              <Button size="sm" variant="outline" onClick={() => downloadFile(`/meeting-series/${s.id}/calendar.ics`, 'series.ics')}><Download className="mr-1 h-4 w-4" />{t('Calendar file')}</Button>
              {!isObserver && (
                <ConfirmDialog
                  trigger={<Button size="sm" variant="ghost" className="text-destructive"><Trash2 className="mr-1 h-4 w-4" />{t('End series')}</Button>}
                  title={t('End this series?')}
                  description={t('Upcoming meetings that were not edited on their own are removed. Past meetings stay.')}
                  onConfirm={() => act('delete', `/meeting-series/${s.id}`)}
                />
              )}
            </div>
          </div>
        ))}
      </div>
      <EditDialog key={editing ?? 'none'} id={editing} onClose={() => setEditing(null)} />
    </>
  )
}
