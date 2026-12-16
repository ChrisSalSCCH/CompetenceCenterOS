import { useEffect, useState } from 'react'
import { Search } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Pill, StatusPill } from '@/components/kit'
import { useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { EntityHit, EntityType } from '@/lib/meetings-types'

export function EntityPicker({ onPick, types, circleId, placeholder }: Readonly<{ onPick: (hit: EntityHit) => void; types?: EntityType[]; circleId?: string; placeholder?: string }>) {
  const { t } = useT()
  const [term, setTerm] = useState('')
  const [debounced, setDebounced] = useState('')
  useEffect(() => {
    const id = setTimeout(() => setDebounced(term.trim()), 250)
    return () => clearTimeout(id)
  }, [term])
  const { data } = useGet<EntityHit[]>(debounced.length >= 1 ? '/meetings/entities/search' : null, { q: debounced, types: types?.join(','), circle_id: circleId })

  return (
    <div className="grid gap-2">
      <div className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
        <Input className="pl-8" value={term} maxLength={100} onChange={(e) => setTerm(e.target.value)} placeholder={placeholder ?? t('Search KPIs, projects, tensions, proposals, documents ...')} aria-label={t('Search entities')} />
      </div>
      {debounced && data && data.length === 0 && <p className="text-xs text-muted-foreground">{t('Nothing found.')}</p>}
      {data && data.length > 0 && (
        <ul className="max-h-64 divide-y overflow-y-auto rounded-lg border">
          {data.map((h) => (
            <li key={`${h.entity_type}-${h.entity_id}`}>
              <button type="button" className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm hover:bg-muted" onClick={() => { onPick(h); setTerm('') }}>
                <span className="flex min-w-0 items-center gap-2"><Pill>{t(h.entity_type)}</Pill><span className="truncate">{h.title}</span><span className="truncate text-xs text-muted-foreground">{h.subtitle}</span></span>
                {h.status && <StatusPill status={h.status} />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
