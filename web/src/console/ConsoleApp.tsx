// Operations console (/staff): coordinators and shift managers. Admins sign in at /admin, which shows these same
// tabs plus the engineering ones (OpsShell with extra tabs).
import { useEffect, useState, type ReactNode } from 'react'
import { ApiError, get, poll, post, setToken } from '../lib/api'
import type { Me } from '../lib/types'
import { Band, ErrorNote, Tabs } from '../ui/kit'
import ControlRoom from './ControlRoom'
import Metrics from './Metrics'
import Tickets from './Tickets'
import Conversations from './Conversations'
import { Approvals, Notifications } from './Work'

type Tab = string
export interface ExtraTab { id: string; label: string; render: () => ReactNode }

export default function ConsoleApp() {
  const [me, setMe] = useState<Me | null>(null)
  if (!me) return <StaffLogin onIn={setMe} />
  if (me.role === 'admin' || me.role === 'driver') return (
    <main className="content"><div className="card center-card">
      <h1>Not available</h1><p>This console is for coordinators and shift managers. Admins use <a href="/admin">/admin</a>.</p>
      <button onClick={() => { setToken(null); setMe(null) }}>Sign out</button>
    </div></main>)
  return <OpsShell me={me} onOut={() => { setToken(null); setMe(null) }} />
}

function StaffLogin({ onIn }: { onIn: (m: Me) => void }) {
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [step, setStep] = useState<{ session: string } | null>(null)
  const [otp, setOtp] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const login = async () => {
    setErr(null)
    try {
      const r = await post('/api/auth/staff/login', { username: u, password: p })
      if (r.access_token) { setToken(r.access_token); onIn(await get<Me>('/api/me')); return }  // cloud pilot: no SMS step
      setStep({ session: r.session })
    }
    catch (e) { setErr((e as ApiError).detail) }
  }
  const verify = async () => {
    setErr(null)
    try {
      const r = await post('/api/auth/staff/verify', { session: step!.session, otp })
      setToken(r.access_token)
      onIn(await get<Me>('/api/me'))
    } catch (e) { setErr((e as ApiError).detail) }
  }
  return (
    <>
      <Band sub="operations console" />
      <main className="content">
        <div className="card center-card">
          <h1>Staff sign-in</h1>
          {!step ? (
            <form onSubmit={e => { e.preventDefault(); login() }}>
              <label htmlFor="u">Username</label><input id="u" value={u} autoComplete="username" onChange={e => setU(e.target.value)} />
              <label htmlFor="p">Password</label><input id="p" type="password" value={p} autoComplete="current-password" onChange={e => setP(e.target.value)} />
              <div style={{ marginTop: '1rem' }}><button className="primary" disabled={!u || !p}>Continue</button></div>
            </form>
          ) : (
            <form onSubmit={e => { e.preventDefault(); verify() }}>
              <label htmlFor="otp">SMS code</label>
              <input id="otp" inputMode="numeric" maxLength={6} value={otp} onChange={e => setOtp(e.target.value.replace(/\D/g, ''))} />
              <div style={{ marginTop: '1rem' }}><button className="primary" disabled={otp.length !== 6}>Verify</button></div>
            </form>
          )}
          <div style={{ marginTop: '.8rem' }}><ErrorNote error={err} /></div>
        </div>
      </main>
    </>
  )
}

export function OpsShell({ me, onOut, extra = [], sub }: { me: Me; onOut: () => void; extra?: ExtraTab[]; sub?: string }) {
  const [tab, setTab] = useState<Tab>('control')
  const [tierFilter, setTierFilter] = useState<number | null>(null)
  const [shipmentFilter, setShipmentFilter] = useState<string | null>(null)
  const [counts, setCounts] = useState<Record<string, number>>({})
  const facility = me.facility_ids?.[0] === '*' ? 'FAC-JAI-01' : me.facility_ids?.[0] ?? 'FAC-JAI-01'
  useEffect(() => poll(async () => {
    const o = await get('/api/console/overview?facility=' + facility)
    setCounts({ approvals: o.stats.approvals_waiting, fyi: o.stats.fyi_open, tickets: o.stats.tickets_open, alerts: o.stats.alerts_open })
  }, tab === 'metrics' ? 15000 : 8000), [facility, tab])
  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: 'control', label: 'Control room' },
    { id: 'approvals', label: 'Approvals', count: counts.approvals },
    { id: 'tickets', label: 'Tickets', count: counts.tickets },
    { id: 'conversations', label: 'Conversations' },
    { id: 'notifications', label: 'Notifications', count: (counts.fyi ?? 0) + (counts.alerts ?? 0) },
    { id: 'metrics', label: 'Metrics' },
    ...extra.map(x => ({ id: x.id, label: x.label })),
  ]
  return (
    <>
      <header className="band">
        <div className="inner">
          <div className="row">
            <div className="brand"><img src="/favicon.svg" alt="" width={26} height={26} />DockSaarthi <small>· {sub ?? (facility === 'FAC-JAI-01' ? 'Jaipur DC' : facility)}</small></div>
            <div className="who">{me.name} · {me.role.replace('_', ' ')}<button onClick={onOut}>Sign out</button></div>
          </div>
          <Tabs tabs={tabs} value={tab} onChange={setTab} />
        </div>
      </header>
      <main className="content">
        {tab === 'control' && <ControlRoom role={me.role} facility={facility} onNav={(t, tier, shipment) => {
          setTierFilter(tier ?? null)
          setShipmentFilter(shipment ?? null)
          setTab(t as Tab)
        }} />}
        {tab === 'approvals' && <Approvals role={me.role} shipmentFilter={shipmentFilter} />}
        {tab === 'tickets' && <Tickets shipmentFilter={shipmentFilter} />}
        {tab === 'conversations' && <Conversations tier={tierFilter} onClearTier={() => setTierFilter(null)} />}
        {tab === 'notifications' && <Notifications />}
        {tab === 'metrics' && <Metrics />}
        {extra.map(x => tab === x.id ? <div key={x.id}>{x.render()}</div> : null)}
      </main>
    </>
  )
}
