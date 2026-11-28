export const hhmm = (ts?: string | null) => (ts ? ts.slice(11, 16) : '')
export const mins = (ts: string) => { const [h, m] = ts.slice(11, 16).split(':').map(Number); return h * 60 + m }
export const secondsLeft = (expires: string, now = Date.now()) => Math.max(0, Math.round((Date.parse(expires) - now) / 1000))
