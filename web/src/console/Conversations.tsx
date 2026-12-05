// Conversations: every driver chat, and for one chat the full trail per turn: what the driver wrote (masked) and
// its English, what the system understood and who understood it (model or rules), the decision, the options with
// their full reasons, the reply, and where the time went. For coordinators, shift managers and FDE/admin.
import { useEffect, useState } from 'react'
import { get } from '../lib/api'
import { Card, Note, Panel, StatStrip, Table, Tile } from '../ui/kit'

const hm = (ts?: string) => (ts ? ts.slice(11, 16) : '-')
const pct = (x?: number | null) => (x == null ? '-' : `${Math.round(x * 100)}%`)

export default function Conversations({ tier, onClearTier }: { tier?: number | null; onClearTier?: () => void }) {
  const [rows, setRows] = useState<any[]>([])
  const [stats, setStats] = useState<any>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const match = (r: any) => !q.trim() || JSON.stringify(r).toLowerCase().includes(q.trim().toLowerCase())
  useEffect(() => {
    get('/api/console/conversations').then(setRows).catch(() => {})
    get('/api/console/turns').then(r => setStats(r.stats)).catch(() => {})
  }, [])
  const byTier = rows.reduce((acc: Record<string, number>, r: any) => {
    const t = `T${r.max_tier ?? 0}`
    acc[t] = (acc[t] ?? 0) + 1
    return acc
  }, {})
  const filtered = (tier == null ? rows : rows.filter(r => (r.max_tier ?? 0) === tier)).filter(match)
  return (
    <div className="grid">
      {stats && (
        <StatStrip>
          <Tile k="Turns" v={stats.n} />
          <Tile k="Turn time p50 / p95" v={stats.p50_ms != null ? `${(stats.p50_ms / 1000).toFixed(1)} / ${(stats.p95_ms / 1000).toFixed(1)} s` : '-'} />
          <Tile k="Understood by the model" v={pct(stats.llm_share)} />
          <Tile k="Model cost" v={`$${stats.cost_usd ?? 0}`} />
        </StatStrip>
      )}
      {tier != null && <Note>Showing only <b>Tier T{tier}</b> conversations. {onClearTier && <button style={{ marginLeft: 8 }} onClick={onClearTier}>Clear filter</button>}</Note>}
      <Card title={tier == null ? 'Driver conversations' : `Driver conversations · tier T${tier}`}
        right={<div className="row"><span className="small muted">{Object.entries(byTier).map(([k, v]) => `${k} ${v}`).join(' · ') || '-'}</span>
          <input className="search" placeholder="Search driver, trip, text…" value={q} onChange={e => setQ(e.target.value)} /></div>}>
        <Table rows={filtered} empty={tier == null ? "No conversations yet." : `No conversations in tier T${tier}.`} onRow={(r: any) => setOpen(r.session_key)}
          cols={[{ h: 'Driver', c: (r: any) => r.driver_id }, { h: 'Trip', c: (r: any) => r.shipment_id },
            { h: 'Facility', c: (r: any) => r.facility_id }, { h: 'Priority', c: (r: any) => r.priority_code },
            { h: 'Lang', c: (r: any) => <span className="chip lang">{r.lang}</span> },
            { h: 'Stage', c: (r: any) => r.stage }, { h: 'Turns', c: (r: any) => r.turns, num: true },
            { h: 'Tier', c: (r: any) => (r.max_tier == null ? '-' : <span className={`chip t${r.max_tier}`}>T{r.max_tier}</span>) },
            { h: 'Updated', c: (r: any) => hm(r.updated_at) }]} />
      </Card>
      <Panel open={!!open} onClose={() => setOpen(null)} title={open ?? ''}>
        {open && <Trail sessionKey={open} />}
      </Panel>
    </div>
  )
}

function Trail({ sessionKey }: { sessionKey: string }) {
  const [d, setD] = useState<any>(null)
  useEffect(() => { get('/api/console/conversations/' + encodeURIComponent(sessionKey)).then(setD) }, [sessionKey])
  if (!d) return <p className="muted">Loading…</p>
  // pair each driver message with the turn the agent recorded for it (same order), and the agent reply after it
  const msgs: any[] = d.messages
  const turns: any[] = d.turns
  let ti = 0
  const items: any[] = []
  msgs.forEach((m, i) => {
    if (m.sender === 'driver') items.push({ driver: m, reply: msgs[i + 1]?.sender === 'agent' ? msgs[i + 1] : null, turn: turns[ti++] })
    else if (m.sender !== 'agent' || msgs[i - 1]?.sender !== 'driver') items.push({ other: m })
  })
  const c = d.conversation
  return (
    <div className="grid">
      <p className="small muted">{c.driver_id} · {c.shipment_id} · {c.facility_id} · language {c.lang} · stage {c.stage} · {c.mode}</p>
      {items.map((it, i) => it.other ? (
        <Note key={i}><b>{it.other.sender}</b> {hm(it.other.at)}: {it.other.text}</Note>
      ) : <TurnView key={i} it={it} />)}
    </div>
  )
}

function TurnView({ it }: { it: any }) {
  const { driver, reply, turn: t } = it
  const u = t?.understood ?? {}
  const steps: any[] = t?.steps ?? []
  const total = steps.reduce((a, s) => a + (s.ms ?? 0), 0) || 1
  const calls: any[] = t?.llm_calls ?? []
  return (
    <div className="card" style={{ padding: '.8rem' }}>
      <div className="row"><b>Driver</b><span className="small muted">{hm(driver.at)}</span><span className="spacer" />
        {t?.confidence && <span className={`chip ${({ auto: 'ok', inform: 't1', approve: 't2', human: 't3' } as any)[t.confidence.band]}`}
          title={(t.confidence.reasons ?? []).map((r: any) => `-${r.minus} ${r.why}`).join('\n') || 'no doubts'}>confidence {t.confidence.score}</span>}
        {t && <span className={`chip t${t.tier ?? 0}`}>T{t.tier ?? 0} · {t.branch}</span>}</div>
      {t?.confidence?.reasons?.length > 0 && <p className="small muted" style={{ margin: '.2rem 0' }}>
        Confidence {t.confidence.score}/100 → {t.confidence.band}: {t.confidence.reasons.map((r: any) => `${r.why} (−${r.minus})`).join(' · ')}</p>}
      <p style={{ margin: '.3rem 0' }}>{driver.text}</p>
      {driver.text_en && driver.lang !== 'en' && <p className="small muted" style={{ margin: 0 }}>EN: {driver.text_en}</p>}
      {t && (
        <div className="small" style={{ margin: '.5rem 0' }}>
          <b>Understood</b> ({t.understand_source === 'llm' ? `model ${calls.find(x => x.ok)?.model ?? ''}` : 'rules'}):{' '}
          {[u.intent, u.eta_hhmm && `ETA ${u.eta_hhmm}`, u.confidence && `confidence ${u.confidence}`,
            u.latest_finish_hhmm && `leave by ${u.latest_finish_hhmm}`, u.after_hhmm && `after ${u.after_hhmm}`, u.reason]
            .filter(Boolean).join(' · ')}
          {t.pii_found?.length > 0 && <> · <span className="chip">masked {t.pii_found.join(', ')}</span></>}
          {t.injection ? <> · <span className="chip bad">injection flagged</span></> : null}
          {t.signals?.length > 0 && <> · signals {t.signals.join(', ')}</>}
          {calls.some(x => !x.ok) && <> · <span className="chip bad">model error {calls.filter(x => !x.ok).map(x => x.error?.split(':')[0]).join(', ')}</span></>}
          {t.cost_usd ? <> · ${Number(t.cost_usd).toFixed(5)}</> : null}
          {u.reasoning && <div className="muted">Model's reason: {u.reasoning}{u.intent_confidence != null && <> · intent confidence {Number(u.intent_confidence).toFixed(2)}</>}</div>}
        </div>
      )}
      {t?.tool_loop && (
        <div className="small" style={{ margin: '.3rem 0' }}>
          <b>Tool loop</b> <span className={`chip ${t.tool_loop.outcome === 'answered' ? 'ok' : 't2'}`}>{t.tool_loop.outcome.replace('_', ' ')}</span>
          {' '}{t.tool_loop.rounds} model round(s)
          {(t.tool_loop.tool_calls ?? []).length > 0 && <Table rows={t.tool_loop.tool_calls}
            cols={[{ h: 'Tool', c: (c: any) => <code>{c.tool}</code> },
              { h: 'Arguments', c: (c: any) => <code className="small">{JSON.stringify(c.args ?? {})}</code> },
              { h: '', c: (c: any) => <span className={`chip ${c.ok ? 'ok' : 'bad'}`} title={c.error ?? ''}>{c.ok ? 'ok' : 'rejected'}</span> },
              { h: 'ms', c: (c: any) => c.ms, num: true }]} />}
        </div>
      )}
      {reply?.offers?.length > 0 && (
        <Table rows={reply.offers} cols={[{ h: 'Option', c: (o: any) => `${o.dock_code} ${hm(o.start)}–${hm(o.unload_end ?? o.end)}` },
          { h: 'Wait', c: (o: any) => (o.wait_min != null ? `${Math.round(o.wait_min)} min` : '-'), num: true },
          { h: 'Why', c: (o: any) => <span className="small">{o.reason}</span> }]} />
      )}
      {reply && (
        <div style={{ marginTop: '.5rem' }}>
          <b>Reply</b> <span className="small muted">{hm(reply.at)}</span>
          <p style={{ margin: '.3rem 0' }}>{reply.text}</p>
          {reply.text_en && reply.lang !== 'en' && <p className="small muted" style={{ margin: 0 }}>EN: {reply.text_en}</p>}
        </div>
      )}
      {steps.length > 0 && (
        <div style={{ marginTop: '.5rem' }}>
          <div style={{ display: 'flex', height: 8, borderRadius: 4, overflow: 'hidden', background: 'var(--line)' }}>
            {steps.map((s, i) => <div key={i} title={`${s.node} ${s.ms} ms`}
              style={{ width: `${(100 * (s.ms ?? 0)) / total}%`, background: `hsl(${(i * 47) % 360} 45% 55%)` }} />)}
          </div>
          <p className="small muted" style={{ margin: '.25rem 0 0' }}>
            {(t.turn_ms / 1000).toFixed(1)} s · {steps.filter(s => s.ms >= 1).map(s => `${s.node} ${Math.round(s.ms)} ms`).join(' · ')}
          </p>
        </div>
      )}
      {t.links && (
        <p className="small muted" style={{ margin: '.35rem 0 0' }}>
          Trace{' '}
          {t.links.langsmith ? <a href={t.links.langsmith} target="_blank" rel="noreferrer">LangSmith ↗</a> : 'LangSmith -'}
          {' · '}
          {t.links.cloudwatch ? <a href={t.links.cloudwatch} target="_blank" rel="noreferrer">CloudWatch logs ↗</a> : 'logs -'}
          {t.links.request_id && <> · request <code>{t.links.request_id.slice(0, 12)}</code></>}
        </p>
      )}
    </div>
  )
}
