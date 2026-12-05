// Work queues: approvals (tier 2), FYI feed (tier 1), data alerts (planted defects found -> guarded).
import { useEffect, useState } from 'react'
import { ApiError, get, poll, post } from '../lib/api'
import { hhmm } from '../lib/time'
import type { Approval, DataAlert, Fyi, Role } from '../lib/types'
import { Card, ErrorNote, Note, Table } from '../ui/kit'

const RANK: Record<string, number> = { coordinator: 1, shift_manager: 2, admin: 3 }

export function Approvals({ role, shipmentFilter }: { role: Role; shipmentFilter?: string | null }) {
  const [rows, setRows] = useState<Approval[]>([])
  const [reason, setReason] = useState<Record<string, string>>({})
  const [err, setErr] = useState<string | null>(null)
  const load = () => get<Approval[]>('/api/console/approvals').then(setRows)
  useEffect(() => poll(load, 3000), [])
  const decide = async (a: Approval, decision: 'approve' | 'reject') => {
    setErr(null)
    try { await post(`/api/console/approvals/${a.approval_id}/decide`, { decision, reason: reason[a.approval_id] ?? '' }); load() }
    catch (e) { setErr((e as ApiError).detail) }
  }
  const scoped = shipmentFilter ? rows.filter(r => r.shipment_id === shipmentFilter) : rows
  const open = scoped.filter(r => r.status === 'PENDING')
  return (
    <div className="grid">
      <ErrorNote error={err} />
      {shipmentFilter && <Note>Showing approvals for shipment <b>{shipmentFilter}</b>.</Note>}
      <ProposeSwap onDone={load} />
      {!open.length && <Note>No approvals waiting. Tier-2 requests (after 21:00, swaps, customer commitments) appear here.</Note>}
      {open.map(a => (
        <Card key={a.approval_id} title={<>{a.summary}</>} right={<span className="chip t2">{a.kind} · until {hhmm(a.expires_at)}</span>}>
          <div className="grid two">
            <div className="note"><b>Before</b><br />{a.before ? `${a.before.dock_id ?? ''} ${hhmm(a.before.start)}–${hhmm(a.before.end)} (${a.before.status ?? ''})` : 'no booking'}</div>
            <div className="note"><b>After</b><br />{a.after ? `${a.after.dock_id} ${hhmm(a.after.start)}–${hhmm(a.after.end)}` : '-'}</div>
          </div>
          {a.reason?.text && <p className="small muted">{(a.reason.text as string[]).join('; ')}</p>}
          <label htmlFor={`r-${a.approval_id}`}>Reason (required, goes to the audit log)</label>
          <input id={`r-${a.approval_id}`} value={reason[a.approval_id] ?? ''} onChange={e => setReason({ ...reason, [a.approval_id]: e.target.value })} />
          <div className="row" style={{ marginTop: '.6rem' }}>
            <button className="primary" disabled={!reason[a.approval_id] || (RANK[role] ?? 0) < (RANK[a.min_role] ?? 1)} onClick={() => decide(a, 'approve')}>Approve</button>
            <button className="danger" disabled={!reason[a.approval_id]} onClick={() => decide(a, 'reject')}>Reject</button>
            {(RANK[role] ?? 0) < (RANK[a.min_role] ?? 1) && <span className="small muted">needs {a.min_role.replace('_', ' ')}</span>}
          </div>
        </Card>
      ))}
      {scoped.length > open.length && (
        <Card title="Decided">
          <Table rows={scoped.filter(r => r.status !== 'PENDING')} cols={[
            { h: 'When', c: r => hhmm(r.requested_at), num: true }, { h: 'Kind', c: r => r.kind }, { h: 'Shipment', c: r => r.shipment_id },
            { h: 'Result', c: r => <span className={`chip ${r.status === 'APPROVED' ? 'ok' : 'bad'}`}>{r.status}</span> },
            { h: 'By', c: r => r.decided_by ?? '-' }]} />
        </Card>
      )}
    </div>
  )
}

export function FyiFeed() {
  const [rows, setRows] = useState<Fyi[]>([])
  const load = () => get<Fyi[]>('/api/console/fyi').then(setRows)
  useEffect(() => poll(load, 4000), [])
  return (
    <Card title="Booked & informed (tier 1)">
      <Table rows={rows} empty="Nothing to read." cols={[
        { h: 'When', c: r => hhmm(r.at), num: true }, { h: 'Shipment', c: r => r.shipment_id },
        { h: 'Why', c: r => r.reason.split(',').map(x => <span key={x} className="chip t1" style={{ marginRight: 4 }}>{x.replace(/_/g, ' ')}</span>) },
        { h: 'Booking', c: r => r.detail?.dock_id ? `${r.detail.dock_id.replace('DOCK-JAI-', '')} ${hhmm(r.detail.start)}–${hhmm(r.detail.end)}` : '' },
        { h: '', c: r => r.acknowledged ? <span className="small muted">read</span> : <button onClick={() => post(`/api/console/fyi/${r.id}/ack`).then(load)}>Mark read</button> }]} />
    </Card>
  )
}

const NEEDS_PERSON = ['OPEN', 'ESCALATED']
const ALERT_LABEL: Record<string, string> = { OPEN: 'needs a person', ESCALATED: 'ticket raised', AGENT_HANDLING: 'agent re-planning',
  HANDLED: 'handled by rule', RESOLVED: 'resolved', ACKNOWLEDGED: 'acknowledged' }
const ALERT_CHIP: Record<string, string> = { OPEN: 'bad', ESCALATED: 'bad', AGENT_HANDLING: 't2', HANDLED: 'ok', RESOLVED: 'ok' }

export function Alerts() {
  const [rows, setRows] = useState<DataAlert[]>([])
  const load = () => get<DataAlert[]>('/api/console/alerts').then(setRows)
  useEffect(() => { load() }, [])
  return (
    <Card title="Data alerts" right={<span className="small muted">
      {rows.filter(r => NEEDS_PERSON.includes(r.status)).length} need a person · {rows.filter(r => r.status === 'AGENT_HANDLING').length} agent re-planning · {rows.filter(r => ['HANDLED', 'RESOLVED'].includes(r.status)).length} handled by rules</span>}>
      <Table rows={rows} cols={[
        { h: 'Status', c: r => <span className={`chip ${ALERT_CHIP[r.status] ?? 't0'}`}>{ALERT_LABEL[r.status] ?? r.status}</span> },
        { h: 'Severity', c: r => <span className={`chip ${r.severity === 'HIGH' ? 'bad' : r.severity === 'MEDIUM' ? 't2' : 't0'}`}>{r.severity}</span> },
        { h: 'Code', c: r => <span className="small">{r.code}</span> }, { h: 'What we found', c: r => r.detail },
        { h: 'What the agent did', c: r => <span className="small muted">{r.handled ?? r.action}{r.ticket_id ? ` (${r.ticket_id})` : ''}</span> },
        { h: '', c: r => r.status === 'OPEN' ? <button onClick={() => post(`/api/console/alerts/${r.id}/ack`).then(load)}>Ack</button> : null }]} />
    </Card>
  )
}

export function Notifications() {
  const [fyi, setFyi] = useState<Fyi[]>([])
  const [alerts, setAlerts] = useState<DataAlert[]>([])
  const load = async () => {
    const [f, a] = await Promise.all([get<Fyi[]>('/api/console/fyi'), get<DataAlert[]>('/api/console/alerts')])
    setFyi(f); setAlerts(a)
  }
  useEffect(() => poll(load, 4000), [])
  const unreadFyi = fyi.filter(x => !x.acknowledged)
  const openAlerts = alerts.filter(x => NEEDS_PERSON.includes(x.status))
  return (
    <div className="grid">
      <Card title="Notifications" right={<span className="small muted">{unreadFyi.length + openAlerts.length} pending</span>}>
        <div className="grid two">
          <div className="note"><b>FYI updates</b><br />{unreadFyi.length} unread updates from tier-1 auto-bookings.</div>
          <div className="note"><b>Data alerts</b><br />{openAlerts.length} data alerts need a person (the agent handled the rest).</div>
        </div>
      </Card>
      <FyiFeed />
      <Alerts />
    </div>
  )
}


// Propose a swap of two confirmed bookings (e.g. a CRITICAL load into a NORMAL load's earlier slot). The engine checks
// both trucks fit the other's dock and time; nothing moves until the approval below is granted.
function ProposeSwap({ onDone }: { onDone: () => void }) {
  const [a, setA] = useState('')
  const [b, setB] = useState('')
  const [why, setWhy] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const submit = async () => {
    setErr(null); setMsg(null)
    try {
      const r = await post<any>('/api/console/swaps', { shipment_a: a.trim().toUpperCase(), shipment_b: b.trim().toUpperCase(), why })
      setMsg(`${r.summary}: waiting for approval below.`); setA(''); setB(''); setWhy(''); onDone()
    } catch (e) { setErr((e as ApiError).detail) }
  }
  return (
    <Card title="Propose a swap" right={<span className="small muted">two confirmed bookings, same facility</span>}>
      <ErrorNote error={err} />
      {msg && <Note>{msg}</Note>}
      <div className="row" style={{ gap: '.5rem', flexWrap: 'wrap', alignItems: 'flex-end' }}>
        <div><label htmlFor="sw-a">Trip A</label><input id="sw-a" placeholder="SHP1014" value={a} onChange={e => setA(e.target.value)} /></div>
        <div><label htmlFor="sw-b">Trip B</label><input id="sw-b" placeholder="SHP1013" value={b} onChange={e => setB(e.target.value)} /></div>
        <div style={{ flex: 1, minWidth: 220 }}><label htmlFor="sw-why">Reason</label>
          <input id="sw-why" placeholder="CRITICAL load needs the earlier slot" value={why} onChange={e => setWhy(e.target.value)} /></div>
        <button className="primary" disabled={!a || !b || !why.trim()} onClick={submit}>Propose swap</button>
      </div>
    </Card>
  )
}
