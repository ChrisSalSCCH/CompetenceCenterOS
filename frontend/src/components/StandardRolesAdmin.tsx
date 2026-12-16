import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { ErrorBlock, LoadingBlock, Pill, Section } from '@/components/kit'
import { fmtDate, fmtDateTime, useAct, useGet } from '@/lib/hooks'
import { useT } from '@/lib/i18n'
import { ASSIGNMENT_LABEL, ROLE_TYPE_LABEL, termEndsSoon, type OverviewRow, type RoleTemplate, type TemplateHistoryRow } from '@/lib/standard-roles'

const NO_LIMIT = 'none'

function TemplateCard({ tpl }: Readonly<{ tpl: RoleTemplate }>) {
  const { t } = useT()
  const act = useAct()
  const [name, setName] = useState(tpl.display_name)
  const [purpose, setPurpose] = useState(tpl.purpose)
  const [items, setItems] = useState(tpl.accountabilities.join('\n'))
  const [method, setMethod] = useState(tpl.appointment_method)
  const [term, setTerm] = useState(tpl.term_months ? String(tpl.term_months) : '')
  const lines = items.split('\n').map((l) => l.trim()).filter(Boolean)
  const termNumber = term === '' ? null : Number(term)
  const valid = name.trim().length > 0 && lines.every((l) => l.length <= 600) && (termNumber === null || (Number.isInteger(termNumber) && termNumber >= 1 && termNumber <= 120))
  const save = async () => {
    const res = await act('put', `/standard-roles/config/${tpl.role_type}`, { display_name: name.trim(), purpose, accountabilities: lines, appointment_method: method, term_months: termNumber })
    if (res) toast.success(t('Template saved as a new version.'))
  }
  const apply = async () => {
    const res = await act<{ changed: number }>('post', `/standard-roles/config/${tpl.role_type}/apply`)
    if (res) toast.success(`${res.changed} ${t('role(s) updated.')}`)
  }
  return (
    <Section title={t(ROLE_TYPE_LABEL[tpl.role_type])} action={<Pill>{t('Version')} {tpl.version}</Pill>}>
      <div className="grid max-w-2xl gap-3">
        <div className="grid gap-1.5"><Label htmlFor={`n-${tpl.role_type}`}>{t('Display name')}</Label><Input id={`n-${tpl.role_type}`} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></div>
        <div className="grid gap-1.5"><Label htmlFor={`p-${tpl.role_type}`}>{t('Purpose')}</Label><Textarea id={`p-${tpl.role_type}`} rows={2} maxLength={2000} value={purpose} onChange={(e) => setPurpose(e.target.value)} /></div>
        <div className="grid gap-1.5"><Label htmlFor={`a-${tpl.role_type}`}>{t('Accountabilities (one per line)')}</Label><Textarea id={`a-${tpl.role_type}`} rows={4} value={items} onChange={(e) => setItems(e.target.value)} /></div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="grid gap-1.5">
            <Label>{t('Filled by')}</Label>
            <Select value={method} onValueChange={(v) => setMethod(v as 'appointment' | 'election')}>
              <SelectTrigger aria-label={t('Filled by')}><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="appointment">{t('Appointment')}</SelectItem>
                <SelectItem value="election">{t('Election')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`t-${tpl.role_type}`}>{t('Term in months (empty = no limit)')}</Label>
            <Input id={`t-${tpl.role_type}`} type="number" min={1} max={120} value={term} placeholder={NO_LIMIT} onChange={(e) => setTerm(e.target.value)} />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={save} disabled={!valid}>{t('Save as new version')}</Button>
          <ConfirmDialog
            trigger={<Button variant="outline">{t('Apply to circles')}</Button>}
            title={t('Apply this template to the circles?')}
            description={t('Name, purpose and accountabilities of roles that were not customised are replaced. Role holders are not touched.')}
            onConfirm={apply}
          />
          <span className="text-xs text-muted-foreground">{tpl.roles} {t('roles')}, {tpl.customized} {t('customised')}</span>
        </div>
      </div>
    </Section>
  )
}

function OverviewTable() {
  const { t, lang } = useT()
  const { data, isLoading, error } = useGet<{ roles: OverviewRow[]; needs_review: { id: string; name: string; circle_id: string; circle_name: string; review_note: string | null }[] }>('/standard-roles/overview')
  if (isLoading) return <LoadingBlock rows={3} />
  if (error || !data) return <ErrorBlock message={error?.message} />
  const unfilled = data.roles.filter((r) => !r.user_id).length
  return (
    <Section title={t('Overview')} action={<span className="flex gap-2"><Pill tone={unfilled > 0 ? 'danger' : 'forest'}>{unfilled} {t('unfilled')}</Pill>{data.needs_review.length > 0 && <Pill tone="ochre">{data.needs_review.length} {t('to review')}</Pill>}</span>}>
      {data.needs_review.length > 0 && (
        <ul className="mb-4 space-y-1 rounded-lg border border-[hsl(var(--ochre)/0.4)] bg-[hsl(var(--ochre)/0.07)] p-3 text-sm">
          {data.needs_review.map((r) => <li key={r.id}><Link className="font-medium hover:text-primary" to={`/organization/circles/${r.circle_id}?tab=standard`}>{r.circle_name}: {r.name}</Link></li>)}
        </ul>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b text-left text-xs text-muted-foreground"><th className="py-2">{t('Circle')}</th><th>{t('Role')}</th><th>{t('Holder')}</th><th>{t('Filled by')}</th><th>{t('Term until')}</th></tr></thead>
          <tbody>
            {data.roles.map((r) => (
              <tr key={r.id} className="border-b last:border-0">
                <td className="py-1.5 pr-3"><Link className="hover:text-primary" to={`/organization/circles/${r.circle_id}?tab=standard`}>{r.circle_name}</Link></td>
                <td className="pr-3"><Link className="hover:text-primary" to={`/organization/roles/${r.id}`}>{r.name}</Link></td>
                <td className="pr-3">{r.holder_name ?? <Pill tone="danger">{t('Unfilled')}</Pill>}{r.election_id && <Link className="ml-2 text-xs text-primary hover:underline" to={`/organization/elections/${r.election_id}`}>{t('Election running')}</Link>}</td>
                <td className="pr-3">{r.assignment_type ? t(ASSIGNMENT_LABEL[r.assignment_type]) : '–'}</td>
                <td className={termEndsSoon(r.valid_to) ? 'font-medium text-[hsl(var(--ochre))]' : ''}>{r.valid_to ? fmtDate(r.valid_to, lang) : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  )
}

function TemplateHistory() {
  const { t, lang } = useT()
  const { data } = useGet<TemplateHistoryRow[]>('/standard-roles/config/history')
  return (
    <Section title={t('Template history')}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b text-left text-xs text-muted-foreground"><th className="py-2">{t('When')}</th><th>{t('Role')}</th><th>{t('Version')}</th><th>{t('Who')}</th><th>{t('Details')}</th></tr></thead>
          <tbody>
            {data?.map((h) => (
              <tr key={h.id} className="border-b last:border-0">
                <td className="py-1.5 pr-3 whitespace-nowrap text-xs text-muted-foreground">{fmtDateTime(h.created_at, lang)}</td>
                <td className="pr-3">{t(ROLE_TYPE_LABEL[h.role_type])}</td>
                <td className="pr-3">{h.version}</td>
                <td className="pr-3">{h.changed_by_name ?? '–'}</td>
                <td className="text-xs text-muted-foreground">{h.snapshot.display_name} · {h.snapshot.appointment_method} · {h.snapshot.term_months ? `${h.snapshot.term_months} ${t('months')}` : t('no term limit')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  )
}

export function StandardRolesAdmin() {
  const { data, isLoading, error } = useGet<RoleTemplate[]>('/standard-roles/config')
  if (isLoading) return <LoadingBlock rows={3} />
  if (error || !data) return <ErrorBlock message={error?.message} />
  return (
    <div className="space-y-4">
      <OverviewTable />
      {data.map((tpl) => <TemplateCard key={`${tpl.role_type}-${tpl.version}`} tpl={tpl} />)}
      <TemplateHistory />
    </div>
  )
}
