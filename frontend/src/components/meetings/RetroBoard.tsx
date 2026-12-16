import { useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { OutcomeDialog, type OutcomePreset } from '@/components/meetings/OutcomeDialog'
import { EmptyState, Pill, StatusPill } from '@/components/kit'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { MeetingFull, RetroBoardData, RetroItem } from '@/lib/meetings-types'

const NONE = 'none'

interface PreviousAction {
  id: string
  title: string
  status: string
  assignee_name: string | null
  meeting_title: string
}

function Note({ item, board, meetingId, children }: Readonly<{ item: RetroItem; board: RetroBoardData; meetingId: string; children?: RetroItem[] }>) {
  const { t } = useT()
  const act = useAct()
  const phase = board.phase_key
  const heads = board.items.filter((i) => i.group_id === null && i.id !== item.id)
  return (
    <div className="rounded-lg border bg-card p-2 text-sm">
      <div className="flex items-start justify-between gap-2">
        <span>{item.body}</span>
        {item.mine && phase === 'collect' && <Button variant="ghost" size="icon" className="h-6 w-6" aria-label={t('Remove')} onClick={() => act('delete', `/meetings/${meetingId}/retro/items/${item.id}`)}><Trash2 className="h-3.5 w-3.5" /></Button>}
      </div>
      {item.author_name && <div className="text-xs text-muted-foreground">{item.author_name}</div>}
      {(children ?? []).map((c) => <div key={c.id} className="mt-1 border-l-2 pl-2 text-xs text-muted-foreground">{c.body}</div>)}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {phase === 'group' && board.revealed && (
          <Select value={item.group_id ?? NONE} onValueChange={(v) => act('put', `/meetings/${meetingId}/retro/items/${item.id}/group`, { group_id: v === NONE ? null : v })}>
            <SelectTrigger className="h-7 w-40 text-xs" aria-label={t('Group under')}><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value={NONE}>{t('Own theme')}</SelectItem>{heads.map((h) => <SelectItem key={h.id} value={h.id}>{h.body.slice(0, 40)}</SelectItem>)}</SelectContent>
          </Select>
        )}
        {board.revealed && <Pill tone={item.votes > 0 ? 'primary' : 'neutral'}>{item.votes} {t('dots')}</Pill>}
        {phase === 'vote' && (
          <>
            <Button size="sm" variant="outline" className="h-7" disabled={board.votes_left <= 0} onClick={() => act('post', `/meetings/${meetingId}/retro/items/${item.id}/vote`)}>+ {t('Dot')}</Button>
            {item.my_vote && <Button size="sm" variant="ghost" className="h-7" onClick={() => act('delete', `/meetings/${meetingId}/retro/items/${item.id}/vote`)}>−</Button>}
          </>
        )}
      </div>
    </div>
  )
}

export function RetroBoard({ meeting, canRun }: Readonly<{ meeting: MeetingFull; canRun: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const { data: board } = useGet<RetroBoardData>(`/meetings/${meeting.id}/retro`)
  const { data: previous } = useGet<PreviousAction[]>(meeting.phase_key === 'actions' ? `/meetings/${meeting.id}/retro/previous-actions` : null)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [anonymous, setAnonymous] = useState(true)
  const [preset, setPreset] = useState<OutcomePreset | null>(null)
  if (!board) return null
  const collecting = board.phase_key === 'collect'
  const heads = board.items.filter((i) => i.group_id === null)
  const sorted = ['discuss', 'actions'].includes(board.phase_key ?? '') ? [...heads].sort((a, b) => totalVotes(b, board.items) - totalVotes(a, board.items)) : heads

  const add = async (column: string) => {
    const body = (drafts[column] ?? '').trim()
    if (!body) return
    const res = await act('post', `/meetings/${meeting.id}/retro/items`, { column_key: column, body, anonymous })
    if (res) setDrafts({ ...drafts, [column]: '' })
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Pill tone="primary">{t(board.method_name)}</Pill>
        {collecting && <span className="text-muted-foreground">{t('Your notes stay private until the collecting phase ends.')}</span>}
        {board.phase_key === 'vote' && <span className="text-muted-foreground">{board.votes_left} / {board.max_votes} {t('dots left')}</span>}
        {!board.revealed && board.hidden_count > 0 && <span className="text-muted-foreground">{board.hidden_count} {t('notes of others are hidden')}</span>}
        {collecting && <label className="ml-auto flex items-center gap-1.5 text-xs"><input type="checkbox" checked={anonymous} onChange={(e) => setAnonymous(e.target.checked)} />{t('Anonymous')}</label>}
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        {board.columns.map(([key, label]) => (
          <div key={key} className="rounded-xl border bg-muted/30 p-3">
            <div className="font-mono-label mb-2">{t(label)}</div>
            <div className="grid gap-2">
              {sorted.filter((i) => i.column_key === key).map((i) => <Note key={i.id} item={i} board={board} meetingId={meeting.id}>{board.items.filter((c) => c.group_id === i.id)}</Note>)}
            </div>
            {(collecting || canRun) && (
              <div className="mt-2 flex gap-1">
                <Input value={drafts[key] ?? ''} maxLength={1000} onChange={(e) => setDrafts({ ...drafts, [key]: e.target.value })} onKeyDown={(e) => { if (e.key === 'Enter') add(key) }} placeholder={t('Add a note')} aria-label={`${t('Add a note')}: ${t(label)}`} />
                <Button size="icon" variant="outline" aria-label={t('Add')} onClick={() => add(key)}><Plus className="h-4 w-4" /></Button>
              </div>
            )}
          </div>
        ))}
      </div>
      {board.phase_key === 'actions' && (
        <div className="grid gap-3 md:grid-cols-2">
          <div className="rounded-xl border p-3">
            <div className="font-mono-label mb-2">{t('Agree on actions')}</div>
            <p className="mb-2 text-xs text-muted-foreground">{t('Every action becomes a regular task with a person and a date.')}</p>
            <Button size="sm" onClick={() => setPreset({ type: 'task' })}><Plus className="mr-1 h-4 w-4" />{t('New action')}</Button>
            <ul className="mt-2 grid gap-1 text-sm">{meeting.tasks.map((x) => <li key={x.id} className="flex items-center justify-between gap-2"><span>{x.title}</span><StatusPill status={x.status} /></li>)}</ul>
          </div>
          <div className="rounded-xl border p-3">
            <div className="font-mono-label mb-2">{t('Actions of earlier retrospectives')}</div>
            {(previous ?? []).length === 0 && <EmptyState title={t('None yet')} />}
            <ul className="grid gap-1 text-sm">{(previous ?? []).map((a) => <li key={a.id} className="flex items-center justify-between gap-2"><span>{a.title}<span className="block text-xs text-muted-foreground">{a.assignee_name ?? t('unassigned')} · {a.meeting_title}</span></span><StatusPill status={a.status} /></li>)}</ul>
          </div>
        </div>
      )}
      <OutcomeDialog meetingId={meeting.id} circleId={meeting.circle_id} preset={preset} onClose={() => setPreset(null)} />
    </div>
  )
}

function totalVotes(head: RetroItem, all: RetroItem[]): number {
  return head.votes + all.filter((c) => c.group_id === head.id).reduce((sum, c) => sum + c.votes, 0)
}
