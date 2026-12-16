import { useState } from 'react'
import { Bot, Check, Sparkles, X } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Pill } from '@/components/kit'
import { useSession } from '@/contexts/SessionContext'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { Suggestion } from '@/lib/meetings-types'
import type { PersonRow } from '@/lib/types'

type Agent = Suggestion['agent']
const NO_ONE = 'none'

function Row({ s, meetingId, people }: Readonly<{ s: Suggestion; meetingId: string; people: PersonRow[] }>) {
  const { t } = useT()
  const act = useAct()
  const [who, setWho] = useState(NO_ONE)
  return (
    <li className="rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-1.5"><Pill>{t(s.kind)}</Pill>{s.source === 'llm' && <Pill tone="ochre">AI</Pill>}<span className="font-medium">{s.title}</span></div>
      {s.detail && <p className="mt-1 whitespace-pre-line text-xs text-muted-foreground">{s.detail}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {s.kind === 'task' && (
          <Select value={who} onValueChange={setWho}>
            <SelectTrigger className="h-8 w-44" aria-label={t('Assignee')}><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value={NO_ONE}>{t('Nobody yet')}</SelectItem>{people.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
          </Select>
        )}
        <Button size="sm" onClick={() => act('post', `/meetings/${meetingId}/suggestions/${s.id}/accept`, { assignee_id: who === NO_ONE ? undefined : who })}><Check className="mr-1 h-4 w-4" />{t('Accept')}</Button>
        <Button size="sm" variant="ghost" onClick={() => act('post', `/meetings/${meetingId}/suggestions/${s.id}/dismiss`)}><X className="mr-1 h-4 w-4" />{t('Dismiss')}</Button>
      </div>
    </li>
  )
}

export function AssistantPanel({ meetingId, agent }: Readonly<{ meetingId: string; agent: Agent }>) {
  const { t } = useT()
  const act = useAct()
  const { session, isObserver } = useSession()
  const { data } = useGet<Suggestion[]>(`/meetings/${meetingId}/suggestions`, { status: 'proposed' })
  const { data: people } = useGet<PersonRow[]>('/people')
  const shown = (data ?? []).filter((s) => s.agent === agent)
  const run = async (useLlm: boolean) => {
    const res = await act<{ created: number; llm_problem: string | null }>('post', `/meetings/${meetingId}/suggestions/generate`, { agent, use_llm: useLlm })
    if (!res) return
    if (res.llm_problem && useLlm) toast.warning(res.llm_problem)
    if (res.created === 0) toast.info(t('Nothing new to suggest.'))
  }

  return (
    <div className="grid gap-3">
      <p className="text-xs text-muted-foreground">{t('Suggestions are only proposals. Nothing changes until a person accepts; the assistant never changes governance or assigns people.')}</p>
      {!isObserver && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => run(false)}><Bot className="mr-1 h-4 w-4" />{t('Look for suggestions')}</Button>
          {session?.ai_enabled && <Button size="sm" variant="outline" onClick={() => run(true)}><Sparkles className="mr-1 h-4 w-4" />{t('Also ask the AI provider')}</Button>}
        </div>
      )}
      {shown.length === 0 && <p className="text-sm text-muted-foreground">{t('No open suggestions.')}</p>}
      <ul className="grid gap-2">{shown.map((s) => <Row key={s.id} s={s} meetingId={meetingId} people={people ?? []} />)}</ul>
    </div>
  )
}
