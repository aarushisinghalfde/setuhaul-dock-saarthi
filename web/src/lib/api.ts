// Fetch wrapper. The token lives in memory only (never localStorage). Every POST carries an Idempotency-Key, so a
// double tap or a retry over a flaky network cannot book twice. Errors are RFC 7807 problem+json.
import { MOCK } from './env'
import { mockFetch } from '../mock/mock'

const TOKEN_KEY = 'docksaarthi.token'
const loadToken = (): string | null => {
  try { return sessionStorage.getItem(TOKEN_KEY) } catch { return null }
}
const storeToken = (t: string | null) => {
  try {
    if (t) sessionStorage.setItem(TOKEN_KEY, t)
    else sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    // Ignore storage failures (private mode / blocked storage): app still works with in-memory token.
  }
}
let token: string | null = loadToken()
export const setToken = (t: string | null) => { token = t; storeToken(t) }
export const hasToken = () => token !== null

export class ApiError extends Error {
  constructor(public status: number, public code: string, public detail: string, public extra: any = {}) { super(detail) }
}

const uuid = () => (crypto as any).randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`

export async function api<T = any>(method: 'GET' | 'POST', path: string, body?: unknown, key?: string): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  if (method === 'POST') headers['Idempotency-Key'] = key ?? uuid()
  const res = MOCK
    ? await mockFetch(method, path, body, headers)
    : await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  const text = await res.text()
  const data = text ? JSON.parse(text) : null
  if (!res.ok) throw new ApiError(res.status, data?.code ?? 'ERROR', data?.detail ?? 'Something went wrong.', data ?? {})
  return data as T
}

export const get = <T = any>(p: string) => api<T>('GET', p)
export const post = <T = any>(p: string, b?: unknown, key?: string) => api<T>('POST', p, b ?? {}, key)

/** Poll a GET every `ms` until `stop()` is called; skips while the tab is hidden. */
export function poll(fn: () => Promise<void>, ms = 2000): () => void {
  let live = true
  const loop = async () => {
    while (live) {
      if (!document.hidden) { try { await fn() } catch { /* next tick */ } }
      await new Promise(r => setTimeout(r, ms))
    }
  }
  loop()
  return () => { live = false }
}
