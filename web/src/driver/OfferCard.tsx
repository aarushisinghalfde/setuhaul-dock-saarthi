import { useEffect, useState } from 'react'
import { t } from '../lib/i18n'
import { hhmm } from '../lib/time'
import type { Hold, Lang, Offer } from '../lib/types'

export function OfferCard({ o, lang, hold, pendingUntil, disabled, onHold, onConfirm, onRelease }: {
  o: Offer; lang: Lang; hold: Hold | null; pendingUntil: string | null; disabled: boolean
  onHold: () => void; onConfirm: () => void; onRelease: () => void
}) {
  return (
    <div className={`offer ${hold ? 'held' : ''}`} data-testid="offer">
      <div className="row">
        <span className="title">{o.title ?? `Dock ${o.dock_code}, ${hhmm(o.start)}–${hhmm(o.end)}`}</span>
        <span className="spacer" />
        {o.lane && <span className="chip t1">{t(lang, 'lane')}</span>}
        {(o.needs_approval || o.buffer_min != null) && <span className={`chip ${o.needs_approval ? 't2' : 't1'}`}>{o.note ?? 'approval'}</span>}
      </div>
      <span className="small muted">{o.reason}</span>
      {!hold ? (
        <div className="row"><button className="primary" disabled={disabled} onClick={onHold}>{t(lang, 'hold')}</button></div>
      ) : (
        <div className="row">
          <Ring until={pendingUntil ?? hold.expires_at} total={pendingUntil ? 600 : 180} />
          <span className="small">{t(lang, 'held_until')} {hhmm(pendingUntil ?? hold.expires_at)}</span>
          <span className="spacer" />
          {!pendingUntil && <button className="primary" onClick={onConfirm}>{t(lang, 'confirm')}</button>}
          {!pendingUntil && <button className="ghost" onClick={onRelease}>{t(lang, 'release')}</button>}
        </div>
      )}
    </div>
  )
}

function Ring({ until, total }: { until: string; total: number }) {
  // The scenario clock is pinned (4 Aug 2026), so count down from the moment the hold appeared, not the wall clock.
  const [left, setLeft] = useState(total)
  useEffect(() => {
    const start = Date.now()
    const id = setInterval(() => setLeft(Math.max(0, total - Math.round((Date.now() - start) / 1000))), 1000)
    return () => clearInterval(id)
  }, [until, total])
  const p = left / total
  return (
    <div className="ring" style={{ ['--p' as any]: p }} role="timer" aria-label={`${left} seconds left`}>
      <span className="num">{Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}</span>
    </div>
  )
}
