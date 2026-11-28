import { useEffect, useState } from 'react'
import { get, poll } from '../lib/api'
import { hhmm, mins } from '../lib/time'
import type { Timeline, TimelineBlock } from '../lib/types'
import { Card, Panel, StatStrip, Tile } from '../ui/kit'

const H0 = 6 * 60, H1 = 22 * 60, ROW = 34, LEFT = 96, W = 980
const STYLE: Record<string, { fill: string; stroke?: string; dash?: string; hatch?: string; label: string; z: number }> = {
  OPEN: { fill: 'transparent', stroke: 'var(--line)', label: 'Open slot', z: 0 },
  COMPLETED: { fill: '#4B5B58', label: 'Completed', z: 2 },
  IN_PROGRESS: { fill: '#22302E', label: 'In progress', z: 2 },
  CONFIRMED: { fill: 'var(--accent)', label: 'Confirmed', z: 3 },
  PENDING: { fill: 'var(--warn)', label: 'Pending confirmation', z: 3 },
  HELD: { fill: 'transparent', stroke: 'var(--accent)', label: 'Held (driver tap)', z: 4 },
  CANCELLED: { fill: 'transparent', stroke: 'var(--muted)', dash: '4 3', label: 'Cancelled', z: 1 },
  NO_SHOW: { fill: '#B7C2BF', label: 'No-show', z: 1 },
  BLOCKED: { fill: 'url(#hatch-grey)', label: 'Blocked', z: 1 },
  BREAKDOWN: { fill: 'url(#hatch-red)', label: 'Breakdown', z: 5 },
  MAINTENANCE: { fill: 'url(#hatch-navy)', label: 'Maintenance', z: 5 },
  REDUCED: { fill: 'rgba(201,138,27,.22)', label: 'Reduced capacity', z: 1 },
  LEGACY_CONFLICT: { fill: 'url(#hatch-red)', stroke: 'var(--bad)', label: 'Legacy overrun conflict', z: 6 },
}
const x = (ts: string) => LEFT + ((Math.min(Math.max(mins(ts), H0), H1) - H0) / (H1 - H0)) * (W - LEFT - 8)

export default function ControlRoom({ facility, onNav }: { facility: string; onNav?: (tab: string, tier?: number) => void }) {
  const [ov, setOv] = useState<any>(null)
  const [tl, setTl] = useState<Timeline | null>(null)
  const [pick, setPick] = useState<TimelineBlock | null>(null)
  useEffect(() => poll(async () => {
    const [o, t] = await Promise.all([get('/api/console/overview?facility=' + facility), get<Timeline>('/api/console/timeline?facility=' + facility)])
    setOv(o); setTl(t)
  }, 4000), [facility])
  if (!ov || !tl) return <p className="muted">Loading…</p>
  const s = ov.stats
  return (
    <div className="grid">
      <StatStrip>
        <Tile k="Conversations" onClick={() => onNav?.('conversations')} v={s.conversations} />
        <Tile k="Live holds" onClick={() => onNav?.('conversations')} v={s.holds_live} />
        <Tile k="Approvals waiting" onClick={() => onNav?.('approvals')} v={s.approvals_waiting} alert={s.approvals_waiting > 0} />
        <Tile k="FYI to read" onClick={() => onNav?.('fyi')} v={s.fyi_open} />
        <Tile k="Tier-3 tickets" onClick={() => onNav?.('tickets')} v={s.tickets_open} alert={s.tickets_open > 0} />
        <Tile k="Data alerts" onClick={() => onNav?.('alerts')} v={s.alerts_open} />
      </StatStrip>
      <Card title="Exception tiers" right={<span className="small muted">clock {hhmm(ov.now)} IST (scenario)</span>}>
        <div className="river">
          {['Normal', 'Book & inform', 'Needs approval', 'Human'].map((l, i) => (
            <div key={l} className={`lane l${i}`} role="button" style={{ cursor: 'pointer' }} title="Open these conversations"
              onClick={() => onNav?.(i === 2 ? 'approvals' : i === 3 ? 'tickets' : 'conversations', i)}><div className="n num">{ov.river[i]?.count ?? 0}</div><div className="small">T{i} · {l}</div></div>
          ))}
        </div>
      </Card>
      <Card title="Dock timeline" right={<span className="small muted">D4 = long-load lane (90-min slots)</span>}>
        <DockTimeline tl={tl} onPick={setPick} />
      </Card>
      <Panel open={!!pick} onClose={() => setPick(null)} title={pick ? `${pick.dock_code} · ${hhmm(pick.start)}–${hhmm(pick.end)}` : ''}>
        {pick && (
          <div className="grid">
            <div><span className="chip t1">{STYLE[pick.kind]?.label ?? pick.kind}</span></div>
            {pick.shipment_id && <p><b>{pick.shipment_id}</b> {pick.source && <span className="muted small">· {pick.source}</span>}</p>}
            {pick.label && <p className="small">{pick.label}</p>}
          </div>
        )}
      </Panel>
    </div>
  )
}

export function DockTimeline({ tl, onPick }: { tl: Timeline; onPick: (b: TimelineBlock) => void }) {
  const rows = tl.docks
  const h = 26 + rows.length * ROW
  const blocks = [...tl.blocks].sort((a, b) => (STYLE[a.kind]?.z ?? 0) - (STYLE[b.kind]?.z ?? 0))
  return (
    <div className="gantt">
      <svg viewBox={`0 0 ${W} ${h}`} role="img" aria-label="Dock timeline">
        <defs>
          {[['grey', '#9AA6A3'], ['red', '#C2453D'], ['navy', '#2F4A6D']].map(([n, c]) => (
            <pattern key={n} id={`hatch-${n}`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" fill={`${c}22`} /><line x1="0" y1="0" x2="0" y2="6" stroke={c} strokeWidth="2" />
            </pattern>
          ))}
        </defs>
        {Array.from({ length: 17 }, (_, i) => 6 + i).map(hr => {
          const xx = LEFT + ((hr * 60 - H0) / (H1 - H0)) * (W - LEFT - 8)
          return <g key={hr}><line x1={xx} x2={xx} y1={18} y2={h} stroke="var(--line)" /><text x={xx} y={12} fontSize="10" textAnchor="middle" fill="var(--muted)">{String(hr).padStart(2, '0')}</text></g>
        })}
        {rows.map((d, i) => (
          <g key={d.dock_id} transform={`translate(0 ${22 + i * ROW})`}>
            {d.lane && <rect x={LEFT} y={0} width={W - LEFT - 8} height={ROW - 4} fill="var(--accent-soft)" />}
            <text x={6} y={ROW / 2 + 2} fontSize="12" fill="var(--ink)" fontWeight={600}>{d.dock_code}</text>
            <text x={30} y={ROW / 2 + 2} fontSize="10" fill="var(--muted)">{d.dock_type.slice(0, 5)} {Math.round(d.max_kg / 1000)}t</text>
          </g>
        ))}
        {blocks.map((b, j) => {
          const i = rows.findIndex(d => d.dock_code === b.dock_code)
          if (i < 0) return null
          const st = STYLE[b.kind] ?? STYLE.CONFIRMED
          const x0 = x(b.start), x1 = Math.max(x(b.end), x0 + 3)
          const y = 22 + i * ROW + (b.kind === 'OPEN' ? 6 : 3)
          const hh = b.kind === 'OPEN' ? ROW - 16 : ROW - 10
          return (
            <g key={j} onClick={() => b.kind !== 'OPEN' && onPick(b)} style={{ cursor: b.kind === 'OPEN' ? 'default' : 'pointer' }}
              className={b.kind === 'HELD' ? 'held-block' : undefined}>
              <rect x={x0} y={y} width={x1 - x0} height={hh} rx={4} fill={st.fill} stroke={st.stroke ?? 'none'}
                strokeDasharray={st.dash} strokeWidth={b.kind === 'HELD' ? 2 : 1}>
                <title>{`${st.label} ${hhmm(b.start)}–${hhmm(b.end)} ${b.label ?? ''}`}</title>
              </rect>
              {b.shipment_id && x1 - x0 > 48 && ['CONFIRMED', 'PENDING', 'IN_PROGRESS', 'COMPLETED'].includes(b.kind) &&
                <text x={x0 + 5} y={y + hh / 2 + 4} fontSize="10" fill="#fff">{b.shipment_id}</text>}
            </g>
          )
        })}
        {(() => { const nx = x(tl.now); return <g><line x1={nx} x2={nx} y1={16} y2={h} stroke="var(--bad)" strokeWidth={1.5} /><text x={nx + 3} y={24} fontSize="10" fill="var(--bad)">now</text></g> })()}
      </svg>
      <div className="legend">
        {Object.entries(STYLE).filter(([k]) => k !== 'OPEN').map(([k, v]) => (
          <span key={k}><i style={{ background: v.fill.startsWith('url') ? (k === 'MAINTENANCE' ? '#2F4A6D' : k === 'BLOCKED' ? '#9AA6A3' : '#C2453D') : v.fill === 'transparent' ? 'none' : v.fill, border: v.stroke ? `1px ${v.dash ? 'dashed' : 'solid'} ${v.stroke}` : undefined }} />{v.label}</span>
        ))}
      </div>
    </div>
  )
}
