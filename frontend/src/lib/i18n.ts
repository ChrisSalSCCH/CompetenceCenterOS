import { useCallback } from 'react'
import { DE } from '@/lib/i18n-de'
import { DE_COMMERCIAL } from '@/lib/i18n-de-commercial'
import { DE_LOGIN } from '@/lib/i18n-de-login'
import { DE_MANAGEMENT } from '@/lib/i18n-de-management'
import { DE_MEETINGS } from '@/lib/i18n-de-meetings'
import { DE_PORTFOLIO } from '@/lib/i18n-de-portfolio'
import { DE_SALES } from '@/lib/i18n-de-sales'
import { DE_STANDARD_ROLES } from '@/lib/i18n-de-standard-roles'
import { DE_STRUCTURE } from '@/lib/i18n-de-structure'
import { usePrefs, type Lang } from '@/lib/prefs'

const DICTIONARY: Record<string, string> = { ...DE, ...DE_PORTFOLIO, ...DE_SALES, ...DE_COMMERCIAL, ...DE_MANAGEMENT, ...DE_LOGIN, ...DE_STRUCTURE, ...DE_STANDARD_ROLES, ...DE_MEETINGS }

/** Translate an English source string. Missing German entries fall back to English. */
export function translate(lang: Lang, text: string): string {
  if (lang === 'en') return text
  return DICTIONARY[text] ?? text
}

export function useT(): { t: (text: string) => string; lang: Lang } {
  const { lang } = usePrefs()
  const t = useCallback((text: string) => translate(lang, text), [lang])
  return { t, lang }
}
