import { useState } from 'react'
import { X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { EntityPicker } from '@/components/meetings/EntityPicker'
import { Pill } from '@/components/kit'
import { useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import type { PersonRow } from '@/lib/types'

interface Named {
  id: string
  name: string
}

interface ContextView {
  circles: Named[]
  projects: Named[]
  opportunities: Named[]
  customers: Named[]
  people: Named[]
  product: string
  initiative: string
}

function Chips({ label, items, onRemove }: Readonly<{ label: string; items: Named[]; onRemove?: (id: string) => void }>) {
  const { t } = useT()
  if (items.length === 0) return null
  return (
    <div>
      <div className="font-mono-label mb-1 text-muted-foreground">{t(label)}</div>
      <div className="flex flex-wrap gap-1">
        {items.map((i) => (
          <Pill key={i.id}>{i.name}{onRemove && <button type="button" aria-label={t('Remove')} className="ml-1" onClick={() => onRemove(i.id)}><X className="h-3 w-3" /></button>}</Pill>
        ))}
      </div>
    </div>
  )
}

export function ContextEditor({ meetingId, editable }: Readonly<{ meetingId: string; editable: boolean }>) {
  const { t } = useT()
  const act = useAct()
  const { data } = useGet<ContextView>(`/meetings/${meetingId}/context`)
  const { data: people } = useGet<PersonRow[]>(editable ? '/people' : null)
  const { data: customers } = useGet<Named[]>(editable ? '/crm/organizations' : null)
  const [product, setProduct] = useState<string | null>(null)
  const [initiative, setInitiative] = useState<string | null>(null)
  if (!data) return null

  const ids = (items: Named[]) => items.map((i) => i.id)
  const save = (change: Partial<{ circle_ids: string[]; project_ids: string[]; opportunity_ids: string[]; crm_org_ids: string[]; person_ids: string[]; product: string; initiative: string }>) =>
    act('put', `/meetings/${meetingId}/context`, {
      circle_ids: ids(data.circles), project_ids: ids(data.projects), opportunity_ids: ids(data.opportunities), crm_org_ids: ids(data.customers), person_ids: ids(data.people),
      product: product ?? data.product, initiative: initiative ?? data.initiative, ...change,
    })
  const remove = (items: Named[], id: string) => ids(items).filter((i) => i !== id)

  return (
    <div className="grid gap-3 text-sm">
      <Chips label="Circles" items={data.circles} onRemove={editable ? (id) => save({ circle_ids: remove(data.circles, id) }) : undefined} />
      <Chips label="Projects" items={data.projects} onRemove={editable ? (id) => save({ project_ids: remove(data.projects, id) }) : undefined} />
      <Chips label="Opportunities" items={data.opportunities} onRemove={editable ? (id) => save({ opportunity_ids: remove(data.opportunities, id) }) : undefined} />
      <Chips label="Customers" items={data.customers} onRemove={editable ? (id) => save({ crm_org_ids: remove(data.customers, id) }) : undefined} />
      <Chips label="People" items={data.people} onRemove={editable ? (id) => save({ person_ids: remove(data.people, id) }) : undefined} />
      {!editable && data.product && <p>{t('Product')}: {data.product}</p>}
      {!editable && data.initiative && <p>{t('Initiative')}: {data.initiative}</p>}
      {editable && (
        <>
          <EntityPicker types={['project', 'opportunity', 'circle']} placeholder={t('Add a project, opportunity or circle ...')} onPick={(h) => {
            if (h.entity_type === 'project') save({ project_ids: [...ids(data.projects), h.entity_id] })
            else if (h.entity_type === 'opportunity') save({ opportunity_ids: [...ids(data.opportunities), h.entity_id] })
            else save({ circle_ids: [...ids(data.circles), h.entity_id] })
          }} />
          <div className="grid gap-1.5 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor="c-customer">{t('Add a customer')}</Label>
              <select id="c-customer" className="h-9 rounded-md border bg-background px-2 text-sm" value="" onChange={(e) => { if (e.target.value) save({ crm_org_ids: [...ids(data.customers), e.target.value] }) }}>
                <option value="">{t('Choose ...')}</option>
                {(Array.isArray(customers) ? customers : []).filter((c) => !ids(data.customers).includes(c.id)).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </div>
            <div className="grid gap-1.5">
              <Label>{t('People')}</Label>
              <details>
                <summary className="cursor-pointer text-primary">{t('Choose')} ({data.people.length})</summary>
                <div className="mt-1 grid max-h-36 gap-1 overflow-y-auto">
                  {(people ?? []).map((p) => (
                    <label key={p.id} className="flex items-center gap-2"><Checkbox checked={ids(data.people).includes(p.id)} onCheckedChange={(v) => save({ person_ids: v ? [...ids(data.people), p.id] : remove(data.people, p.id) })} />{p.name}</label>
                  ))}
                </div>
              </details>
            </div>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="grid gap-1.5"><Label htmlFor="c-product">{t('Product')}</Label><Input id="c-product" maxLength={160} value={product ?? data.product} onChange={(e) => setProduct(e.target.value)} onBlur={() => save({})} /></div>
            <div className="grid gap-1.5"><Label htmlFor="c-init">{t('Initiative')}</Label><Input id="c-init" maxLength={160} value={initiative ?? data.initiative} onChange={(e) => setInitiative(e.target.value)} onBlur={() => save({})} /></div>
          </div>
          <Button variant="ghost" size="sm" className="w-fit" onClick={() => save({})}>{t('Save')}</Button>
        </>
      )}
    </div>
  )
}
