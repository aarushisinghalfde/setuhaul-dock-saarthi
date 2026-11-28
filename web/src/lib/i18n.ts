import en from '../i18n/en.json'
import hi from '../i18n/hi.json'
import hiLatn from '../i18n/hi-Latn.json'
import pa from '../i18n/pa.json'
import type { Lang } from './types'

const T: Record<Lang, Record<string, string>> = { en, hi, 'hi-Latn': hiLatn, pa }
export const LANG_NAMES: Record<Lang, string> = { en: 'English', hi: 'हिंदी', 'hi-Latn': 'Hinglish', pa: 'ਪੰਜਾਬੀ' }
export function t(lang: Lang, key: string, vars: Record<string, string | number> = {}): string {
  const s = T[lang]?.[key] ?? T.en[key] ?? key
  return s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? ''))
}
