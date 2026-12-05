// Engineering console (/admin): admin accounts only, password + authenticator-app code. Metrics, traces and
// engineering tools; no operations (approvals, tickets, bookings) - those are the staff console's (/staff).
import { useState } from 'react'
import { ApiError, get, post, setToken } from '../lib/api'
import type { Me } from '../lib/types'
import { Band, ErrorNote, Tabs } from '../ui/kit'
import Conversations from './Conversations'
import Metrics, { Engineering } from './Metrics'

type Tab = 'metrics' | 'traces' | 'eng'

export default function AdminApp() {
  const [me, setMe] = useState<Me | null>(null)
  if (!me) return <AdminLogin onIn={setMe} />
  if (me.role !== 'admin') return <Refused onOut={() => { setToken(null); setMe(null) }} />
  return <Shell me={me} onOut={() => { setToken(null); setMe(null) }} />
}

function AdminLogin({ onIn }: { onIn: (m: Me) => void }) {
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [session, setSession] = useState<string | null>(null)
  const [setup, setSetup] = useState<{ key: string; link: string } | null>(null)
  const [code, setCode] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const login = async () => {
    setErr(null)
    try {
      const r = await post('/api/auth/admin/login', { username: u, password: p })
      setSetup(r.challenge === 'TOTP_SETUP' ? { key: r.setup_key, link: r.otpauth } : null)
      setSession(r.session)
    }
    catch (e) { setErr((e as ApiError).detail) }
  }
  const verify = async () => {
    setErr(null)
    try {
      const r = await post('/api/auth/admin/verify', { session, code })
      setToken(r.access_token)
      onIn(await get<Me>('/api/me'))
    } catch (e) { setErr((e as ApiError).detail) }
  }
  return (
    <>
      <Band sub="engineering console" />
      <main className="content">
        <div className="card center-card">
          <h1>Admin sign-in</h1>
          {!session ? (
            <form onSubmit={e => { e.preventDefault(); login() }}>
              <label htmlFor="u">Username</label><input id="u" value={u} autoComplete="username" onChange={e => setU(e.target.value)} />
              <label htmlFor="p">Password</label><input id="p" type="password" value={p} autoComplete="current-password" onChange={e => setP(e.target.value)} />
              <div style={{ marginTop: '1rem' }}><button className="primary" disabled={!u || !p}>Continue</button></div>
            </form>
          ) : (
            <form onSubmit={e => { e.preventDefault(); verify() }}>
              {setup && (
                <div className="card" style={{ marginBottom: '1rem' }}>
                  <b>First sign-in: set up your authenticator (once)</b>
                  <p className="small">In Google or Microsoft Authenticator tap <b>+</b> → <b>Enter a setup key</b>, account
                    {' '}<i>DockSaarthi admin</i>, type <i>Time-based</i>, and enter this key. On a phone you can tap
                    {' '}<a href={setup.link}>open in authenticator</a> instead. It is shown only until you confirm it.</p>
                  <code className="num" style={{ fontSize: '1.05rem', wordBreak: 'break-all' }}>{setup.key.match(/.{1,4}/g)?.join(' ')}</code>
                </div>
              )}
              <label htmlFor="code">Code from your authenticator app</label>
              <input id="code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
                onChange={e => setCode(e.target.value.replace(/\D/g, ''))} />
              <div style={{ marginTop: '1rem' }}><button className="primary" disabled={code.length !== 6}>Verify</button></div>
            </form>
          )}
          <div style={{ marginTop: '.8rem' }}><ErrorNote error={err} /></div>
          <p className="small muted" style={{ marginTop: '.8rem' }}>Coordinators and shift managers sign in at <a href="/staff">/staff</a>.</p>
        </div>
      </main>
    </>
  )
}

function Refused({ onOut }: { onOut: () => void }) {
  return (
    <main className="content"><div className="card center-card">
      <h1>Not available</h1><p>This console is for administrators only.</p>
      <button onClick={onOut}>Sign out</button>
    </div></main>
  )
}

function Shell({ me, onOut }: { me: Me; onOut: () => void }) {
  const [tab, setTab] = useState<Tab>('metrics')
  const tabs: { id: Tab; label: string }[] = [
    { id: 'metrics', label: 'Metrics' }, { id: 'traces', label: 'Traces' }, { id: 'eng', label: 'Engineering' }]
  return (
    <>
      <header className="band">
        <div className="inner">
          <div className="row">
            <div className="brand"><img src="/favicon.svg" alt="" width={26} height={26} />DockSaarthi <small>· engineering</small></div>
            <div className="who">{me.name} · admin<button onClick={onOut}>Sign out</button></div>
          </div>
          <Tabs tabs={tabs} value={tab} onChange={setTab} />
        </div>
      </header>
      <main className="content">
        {tab === 'metrics' && <Metrics />}
        {tab === 'traces' && <Conversations />}
        {tab === 'eng' && <Engineering />}
      </main>
    </>
  )
}
