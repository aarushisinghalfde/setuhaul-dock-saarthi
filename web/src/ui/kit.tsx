// PayNest patterns (Page/Card/Note, Tile/StatStrip/Panel/Bars/Table), ported to TSX and restyled for DockSaarthi.
import { ReactNode, useEffect } from 'react'

export function Band({ children, sub }: { children?: ReactNode; sub?: ReactNode }) {
  return (
    <header className="band">
      <div className="inner">
        <div className="row">
          <div className="brand">
            <img src="/favicon.svg" alt="" width={26} height={26} />
            DockSaarthi {sub && <small>· {sub}</small>}
          </div>
          {children}
        </div>
      </div>
    </header>
  )
}

export function Tabs<T extends string>({ tabs, value, onChange }: {
  tabs: { id: T; label: string; count?: number }[]; value: T; onChange: (t: T) => void
}) {
  return (
    <nav className="tabs" role="tablist">
      {tabs.map(t => (
        <button key={t.id} role="tab" aria-selected={t.id === value} onClick={() => onChange(t.id)}>
          {t.label}{t.count ? <span className="count">{t.count}</span> : null}
        </button>
      ))}
    </nav>
  )
}

export const Card = ({ children, title, right }: { children: ReactNode; title?: ReactNode; right?: ReactNode }) => (
  <section className="card">
    {(title || right) && <div className="row" style={{ marginBottom: '.5rem' }}><h2 style={{ margin: 0 }}>{title}</h2><span className="spacer" />{right}</div>}
    {children}
  </section>
)

export const Note = ({ children, kind }: { children: ReactNode; kind?: 'warn' | 'bad' }) =>
  <div className={`note ${kind ?? ''}`} role={kind === 'bad' ? 'alert' : undefined}>{children}</div>

export const Tile = ({ k, v, alert, onClick }: { k: string; v: ReactNode; alert?: boolean; onClick?: () => void }) =>
  <div className={`tile ${alert ? 'alert' : ''}`} onClick={onClick} role={onClick ? 'button' : undefined} tabIndex={onClick ? 0 : undefined}
    onKeyDown={onClick ? e => { if (e.key === 'Enter') onClick() } : undefined}
    style={onClick ? { cursor: 'pointer' } : undefined} title={onClick ? 'Open' : undefined}>
    <div className="v">{v}</div><div className="k">{k}</div></div>

export const StatStrip = ({ children }: { children: ReactNode }) => <div className="stats">{children}</div>

export const TierChip = ({ tier }: { tier: number }) => {
  const label = ['T0 normal', 'T1 book & inform', 'T2 needs approval', 'T3 human'][tier] ?? `T${tier}`
  return <span className={`chip t${tier}`}>{label}</span>
}

export const LangChip = ({ lang }: { lang: string }) => <span className="chip lang">{lang}</span>

export function Bars({ rows }: { rows: { label: string; value: number }[] }) {
  const max = Math.max(1, ...rows.map(r => r.value))
  return (
    <div className="bars">
      {rows.map(r => (
        <div className="bar" key={r.label}>
          <span className="small">{r.label}</span>
          <div className="track"><div className="fill" style={{ width: `${(100 * r.value) / max}%` }} /></div>
          <span className="small num">{r.value}</span>
        </div>
      ))}
    </div>
  )
}

export function Table<T>({ rows, cols, onRow, empty }: {
  rows: T[]; cols: { h: string; c: (r: T) => ReactNode; num?: boolean }[]; onRow?: (r: T) => void; empty?: string
}) {
  if (!rows.length) return <p className="muted small">{empty ?? 'Nothing here.'}</p>
  return (
    <table>
      <thead><tr>{cols.map(c => <th key={c.h}>{c.h}</th>)}</tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} className={onRow ? 'clickable' : ''} onClick={onRow ? () => onRow(r) : undefined}
            tabIndex={onRow ? 0 : undefined} onKeyDown={onRow ? e => { if (e.key === 'Enter') onRow(r) } : undefined}>
            {cols.map(c => <td key={c.h} className={c.num ? 'num' : ''}>{c.c(r)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function Panel({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  if (!open) return null
  return (
    <>
      <div className="drawer-back" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={typeof title === 'string' ? title : 'Details'}>
        <div className="row"><h2 style={{ margin: 0 }}>{title}</h2><span className="spacer" /><button className="ghost" onClick={onClose} aria-label="Close">✕</button></div>
        <div style={{ marginTop: '.8rem' }}>{children}</div>
      </aside>
    </>
  )
}

export const ErrorNote = ({ error }: { error?: string | null }) => (error ? <Note kind="bad">{error}</Note> : null)
