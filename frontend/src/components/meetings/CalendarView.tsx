import { useState } from 'react'
import { Link } from 'react-router'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useT } from '@/lib/i18n'
import { dayKey, groupByDay, monthGrid } from '@/lib/meetings'
import type { MeetingRow } from '@/lib/meetings-types'

const DAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function tone(status: MeetingRow['status']): string {
  if (status === 'completed') return 'bg-muted text-muted-foreground'
  if (status === 'in_progress') return 'bg-[hsl(var(--forest)/0.18)]'
  if (status === 'cancelled') return 'bg-muted text-muted-foreground line-through'
  return 'bg-primary/10'
}

export function CalendarView({ meetings }: Readonly<{ meetings: MeetingRow[] }>) {
  const { t, lang } = useT()
  const [cursor, setCursor] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1) })
  const days = monthGrid(cursor.getFullYear(), cursor.getMonth())
  const byDay = groupByDay(meetings)
  const today = dayKey(new Date().toISOString())
  const shift = (n: number) => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + n, 1))
  const label = cursor.toLocaleDateString(lang === 'de' ? 'de-AT' : 'en-GB', { month: 'long', year: 'numeric' })

  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <div className="font-display text-lg font-semibold">{label}</div>
        <div className="flex gap-1">
          <Button variant="outline" size="icon" aria-label={t('Previous month')} onClick={() => shift(-1)}><ChevronLeft className="h-4 w-4" /></Button>
          <Button variant="outline" size="icon" aria-label={t('Next month')} onClick={() => shift(1)}><ChevronRight className="h-4 w-4" /></Button>
        </div>
      </div>
      <div className="grid grid-cols-7 gap-px overflow-hidden rounded-lg border bg-border text-xs">
        {DAY_LABELS.map((d) => <div key={d} className="bg-muted px-2 py-1 font-medium text-muted-foreground">{t(d)}</div>)}
        {days.map((d) => {
          const key = dayKey(d.toISOString())
          const items = byDay.get(key) ?? []
          const outside = d.getMonth() !== cursor.getMonth()
          return (
            <div key={key} className={`min-h-24 bg-card p-1 ${outside ? 'opacity-50' : ''}`}>
              <div className={`mb-1 text-right ${key === today ? 'font-bold text-primary' : 'text-muted-foreground'}`}>{d.getDate()}</div>
              <div className="grid gap-1">
                {items.map((m) => (
                  <Link key={m.id} to={`/meetings/${m.id}`} className={`truncate rounded px-1 py-0.5 ${tone(m.status)}`} title={`${m.title} · ${m.circle_name}`}>
                    {new Date(m.scheduled_at).toLocaleTimeString(lang === 'de' ? 'de-AT' : 'en-GB', { hour: '2-digit', minute: '2-digit' })} {m.title}
                  </Link>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
