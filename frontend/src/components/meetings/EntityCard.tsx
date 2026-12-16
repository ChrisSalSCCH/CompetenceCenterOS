import { Link } from 'react-router'
import { ExternalLink } from 'lucide-react'
import { Pill, ProgressBar, StatusPill } from '@/components/kit'
import { fmtDate } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { num, text } from '@/lib/meetings'
import type { EntityCardData } from '@/lib/meetings-types'

interface Fact {
  label: string
  value: string
}

function facts(card: EntityCardData, lang: string): Fact[] {
  const s = card.summary
  const out: Fact[] = []
  const add = (label: string, value: string | number | null) => {
    if (value !== null && value !== '') out.push({ label, value: String(value) })
  }
  switch (card.entity_type) {
    case 'metric':
      add('Current', `${text(s, 'current_value')} ${text(s, 'unit')}`.trim())
      add('Target', `${text(s, 'target_value')} ${text(s, 'unit')}`.trim())
      add('Deviation', num(s, 'deviation'))
      add('Trend', num(s, 'trend'))
      add('Since last meeting', num(s, 'change_since_last'))
      break
    case 'project':
      add('Manager', text(s, 'manager'))
      add('Due', s.due_date ? fmtDate(text(s, 'due_date'), lang) : '')
      add('Open tasks', num(s, 'open_tasks'))
      add('Overdue milestones', num(s, 'overdue_milestones'))
      add('Open risks', num(s, 'open_risks'))
      break
    case 'opportunity':
      add('Customer', text(s, 'customer'))
      add('Owner', text(s, 'owner'))
      add('Expected close', s.expected_close ? fmtDate(text(s, 'expected_close'), lang) : '')
      add('Probability', num(s, 'probability') === null ? '' : `${num(s, 'probability')} %`)
      add('Value', num(s, 'value_amount') === null ? '' : `${num(s, 'value_amount')} ${text(s, 'currency')}`)
      break
    case 'finance':
      add('Budget', num(s, 'budget_total'))
      add('Costs to date', num(s, 'costs_to_date'))
      add('Expected revenue', num(s, 'revenue_expected'))
      break
    case 'task':
      add('Assignee', text(s, 'assignee'))
      add('Due', s.due_date ? fmtDate(text(s, 'due_date'), lang) : '')
      break
    case 'risk':
      add('Probability', text(s, 'probability'))
      add('Impact', text(s, 'impact'))
      add('Owner', text(s, 'owner'))
      break
    case 'role':
      add('Circle', text(s, 'circle'))
      add('Holders', Array.isArray(s.holders) ? (s.holders as string[]).join(', ') : '')
      break
    default:
      add('Circle', text(s, 'circle'))
      break
  }
  return out
}

export function EntityCard({ card, compact = false }: Readonly<{ card: EntityCardData; compact?: boolean }>) {
  const { t, lang } = useT()
  const progress = num(card.summary, 'progress')
  return (
    <div className="rounded-lg border bg-card p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill>{t(card.entity_type)}</Pill>
            <span className="font-medium">{card.title}</span>
          </div>
          {card.subtitle && <div className="text-xs text-muted-foreground">{card.subtitle}</div>}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {card.status && <StatusPill status={card.status} />}
          {card.url && <Link to={card.url} aria-label={t('Open')} className="text-muted-foreground hover:text-primary"><ExternalLink className="h-4 w-4" /></Link>}
        </div>
      </div>
      {progress !== null && <div className="mt-2"><ProgressBar value={progress} tone={progress >= 0.8 ? 'forest' : 'primary'} /></div>}
      {!compact && (
        <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
          {facts(card, lang).map((f) => (
            <div key={f.label} className="flex justify-between gap-2"><dt className="text-muted-foreground">{t(f.label)}</dt><dd className="font-mono">{f.value}</dd></div>
          ))}
        </dl>
      )}
    </div>
  )
}
