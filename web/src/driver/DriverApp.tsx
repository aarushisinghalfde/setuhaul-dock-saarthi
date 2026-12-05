// Driver app (mobile first). Sign in with driver ID + booking code -> OTP (or password), then chat with cards.
// Nothing is booked until the driver taps Hold and then Confirm; the server decides everything.
import { useEffect, useRef, useState } from 'react'
import { ApiError, get, poll, post, setToken } from '../lib/api'
import { LANG_NAMES, t } from '../lib/i18n'
import { hhmm } from '../lib/time'
import type { DriverEvent, Hold, Lang, Message, Offer, Trip } from '../lib/types'
import { Band, ErrorNote, Note } from '../ui/kit'
import { OfferCard } from './OfferCard'

const LANGS: Lang[] = ['en', 'hi', 'hi-Latn', 'pa']
const CODE_RX = /[^A-Z0-9]/g // the trip's booking code (letters and digits)

export default function DriverApp() {
  const [lang, setLang] = useState<Lang>('en')
  const [trip, setTrip] = useState<Trip | null>(null)
  if (!trip) return <Login lang={lang} setLang={setLang} onIn={(tr, l) => { setTrip(tr); setLang(l) }} />
  return <Chat lang={lang} setLang={setLang} trip={trip} setTrip={setTrip} onOut={() => { setToken(null); setTrip(null) }} />
}

function Login({ lang, setLang, onIn }: { lang: Lang; setLang: (l: Lang) => void; onIn: (t: Trip, l: Lang) => void }) {
  const [driverId, setDriverId] = useState('')
  const [code, setCode] = useState('')
  const [step, setStep] = useState<{ session: string; phone: string; challenge: string; choices?: { shipment_id: string; destination: string }[] } | null>(null)
  const [pick, setPick] = useState('')
  const [otp, setOtp] = useState('')
  const [pw, setPw] = useState('')
  const [usePw, setUsePw] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const finish = async (r: any) => {
    setToken(r.access_token)
    const tr = await get<Trip>('/api/driver/trip')
    onIn(tr, (r.lang as Lang) || lang)
  }
  // Sign-in order (5 Dec): 1) driver ID + booking code; 2) without a booking code, their password;
  // 3) if that fails too, a one-time passcode by SMS to the phone on file. No code is ever shown on screen.
  const signIn = async () => {
    setErr(null); setBusy(true)
    try { await finish(await post('/api/auth/driver/signin', { driver_id: driverId.trim(), booking_code: code.trim() })) }
    catch (e) { setErr((e as ApiError).detail) } finally { setBusy(false) }
  }
  const start = async (method: 'OTP' | 'PASSWORD') => {
    setErr(null); setBusy(true)
    try {
      const r = await post('/api/auth/driver/start', { driver_id: driverId.trim(), booking_code: code.trim(), method })
      setOtp(''); setPw('')
      setStep({ session: r.session, phone: r.masked_phone, challenge: r.challenge, choices: r.trip_choices })
      setPick(r.trip_choices?.[0]?.shipment_id ?? '')
      setUsePw(method === 'PASSWORD')
    } catch (e) { setErr((e as ApiError).detail) } finally { setBusy(false) }
  }
  const verify = async () => {
    setErr(null); setBusy(true)
    try {
      const choice = step?.choices ? { shipment_id: pick } : {}
      await finish(await post('/api/auth/driver/verify',
        usePw ? { session: step!.session, password: pw, ...choice } : { session: step!.session, otp, ...choice }))
    } catch (e) { setErr((e as ApiError).detail) } finally { setBusy(false) }
  }

  return (
    <div className="phone">
      <Band sub={t(lang, 'app_tag')} />
      <main className="content">
        <div className="card">
          <div className="langs" aria-label="Language">
            {LANGS.map(l => <button key={l} aria-pressed={l === lang} onClick={() => setLang(l)}>{LANG_NAMES[l]}</button>)}
          </div>
          <h1 style={{ marginTop: '1rem' }}>{t(lang, 'login_title')}</h1>
          {!step ? (
            <form onSubmit={e => { e.preventDefault(); signIn() }}>
              <label htmlFor="drv">{t(lang, 'driver_id')}</label>
              <input id="drv" value={driverId} autoComplete="username" inputMode="text" placeholder="DRV006"
                onChange={e => setDriverId(e.target.value.toUpperCase())} />
              <label htmlFor="code">{t(lang, 'booking_code')}</label>
              <input id="code" value={code} autoComplete="one-time-code" placeholder="AB3K7Q" maxLength={16}
                onChange={e => setCode(e.target.value.toUpperCase().replace(CODE_RX, ''))} />
              <div className="row" style={{ marginTop: '1rem' }}>
                <button className="primary" type="submit" disabled={busy || !driverId || !code}>{t(lang, 'sign_in')}</button>
              </div>
              <div style={{ marginTop: '.6rem' }}>
                <button type="button" className="ghost" disabled={busy || !driverId} onClick={() => { setCode(''); start('PASSWORD') }}>{t(lang, 'no_code')}</button>
              </div>
            </form>
          ) : (
            <form onSubmit={e => { e.preventDefault(); verify() }}>
              {step.choices && (<>
                <label htmlFor="trip">{t(lang, 'choose_trip')}</label>
                <select id="trip" value={pick} onChange={e => setPick(e.target.value)}>
                  {step.choices.map(c => <option key={c.shipment_id} value={c.shipment_id}>{c.shipment_id} → {c.destination}</option>)}
                </select>
              </>)}
              {usePw ? (<>
                <label htmlFor="pw">{t(lang, 'password')}</label>
                <input id="pw" type="password" value={pw} autoComplete="current-password" onChange={e => setPw(e.target.value)} />
              </>) : (<>
                <label htmlFor="otp">{t(lang, 'enter_code', { phone: step.phone })}</label>
                <input id="otp" value={otp} inputMode="numeric" autoComplete="one-time-code" maxLength={6}
                  onChange={e => setOtp(e.target.value.replace(/\D/g, ''))} style={{ letterSpacing: '.5em', textAlign: 'center', fontSize: '1.3rem' }} />
              </>)}
              <div className="row" style={{ marginTop: '1rem' }}>
                <button className="primary" type="submit" disabled={busy || (usePw ? !pw : otp.length !== 6)}>{t(lang, 'verify')}</button>
                {usePw
                  ? <button type="button" className="ghost" disabled={busy} onClick={() => start('OTP')}>{t(lang, 'text_me_code')}</button>
                  : <button type="button" className="ghost" disabled={busy} onClick={() => start('PASSWORD')}>{t(lang, 'use_password')}</button>}
              </div>
            </form>
          )}
          <div style={{ marginTop: '.8rem' }}><ErrorNote error={err} /></div>
        </div>
      </main>
    </div>
  )
}

interface Shown extends Message { local?: boolean }

function Chat({ lang, setLang, trip, setTrip, onOut }: {
  lang: Lang; setLang: (l: Lang) => void; trip: Trip; setTrip: (t: Trip) => void; onOut: () => void
}) {
  const [msgs, setMsgs] = useState<Shown[]>([])
  const [offers, setOffers] = useState<Offer[]>([])
  const [askLoc, setAskLoc] = useState(false)
  const [hold, setHold] = useState<Hold | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const [events, setEvents] = useState<DriverEvent[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<'ask' | 'done' | null>(null)
  const cursor = useRef(0)
  const end = useRef<HTMLDivElement>(null)

  // Cards still valid on the server (not expired, superseded or already held) — reloaded on open, after a reply
  // without options and after a timeout, so a valid card never vanishes because another message arrived.
  const loadOffers = () => get<{ offers: Offer[] }>('/api/driver/offers').then(r => setOffers(r.offers ?? [])).catch(() => {})
  useEffect(() => {
    get<Message[]>('/api/driver/messages').then(m => setMsgs(m.map(x => ({ ...x })))).catch(() => {})
    loadOffers()
  }, [])
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs, offers])
  useEffect(() => poll(async () => {
    const r = await get<{ events: DriverEvent[]; cursor: number }>(`/api/driver/events?since=${cursor.current}`)
    cursor.current = r.cursor
    if (!r.events.length) return
    setEvents(e => [...e, ...r.events].slice(-6))
    for (const ev of r.events) {
      if (ev.kind === 'APPROVAL_RESULT' || ev.kind === 'CONFIRMED') { setPending(null); setHold(null); refreshTrip() }
      if (ev.kind === 'HOLD_EXPIRED') setHold(null)
      if (ev.kind === 'CALLBACK_OVERDUE') refreshTrip()
      if (ev.kind === 'SLOT_AT_RISK' && ev.payload?.offers) setOffers(ev.payload.offers)
      if (ev.kind === 'STAFF_MESSAGE') setMsgs(m => [...m, { sender: 'staff', text: ev.payload.text, lang, at: ev.at }])
    }
  }), [])

  const refreshTrip = () => get<Trip>('/api/driver/trip').then(setTrip).catch(() => {})
  useEffect(() => {
    if (!trip?.callback || trip.callback.overdue) return
    const id = setInterval(refreshTrip, 20000)
    return () => clearInterval(id)
  }, [trip?.callback?.ticket_id, trip?.callback?.overdue])

  const send = async (body: string) => {
    if (!body.trim()) return
    setErr(null); setBusy(true)
    setMsgs(m => [...m, { sender: 'driver', text: body, lang, at: '', local: true }])
    setText('')
    try {
      const r = await post('/api/driver/messages', { text: body })
      setMsgs(m => [...m, ...r.messages.map((x: Message) => ({ ...x, offers: undefined }))])
      if (r.offers?.length) setOffers(r.offers)
      else if (!hold) loadOffers()
      setAskLoc(r.client_action === 'REQUEST_BROWSER_LOCATION')
      refreshTrip()                                    // the trip card shows the ETA the plan now uses
      if (r.messages[0]?.lang && r.messages[0].lang !== lang) setLang(r.messages[0].lang)
    } catch (e) {
      const a = e as ApiError
      if (a.status >= 500 || a.status === 0) {
        // The gateway may have timed out after the agent saved its reply: fetch the conversation instead of failing.
        await new Promise(res => setTimeout(res, 2500))
        try { const all = await get<Message[]>('/api/driver/messages'); setMsgs(all.map(x => ({ ...x }))); loadOffers(); return }
        catch { /* fall through to the error */ }
      }
      setErr(a.detail)
    } finally { setBusy(false) }
  }

  const onHold = async (o: Offer) => {
    setErr(null)
    try {
      const r = await post('/api/driver/offers/' + o.offer_id + '/hold')
      setHold(r.hold); say(r.text)
    } catch (e) {
      const a = e as ApiError
      if (a.code === 'SLOT_TAKEN') { setOffers(a.extra.offers ?? []); say(a.extra.text ?? a.detail) } else setErr(a.detail)
    }
  }
  const onConfirm = async () => {
    if (!hold) return
    try {
      const r = await post('/api/driver/holds/' + hold.hold_id + '/confirm')
      say(r.text)
      if (r.pending_approval) setPending(r.pending_approval.expires_at)
      else { setHold(null); setOffers([]); setFeedback('ask'); refreshTrip() }
    } catch (e) { const a = e as ApiError; setErr(a.detail); setHold(null) }
  }
  const onRelease = async () => {
    if (!hold) return
    await post('/api/driver/holds/' + hold.hold_id + '/release').catch(() => {})
    setHold(null)
  }
  const callMe = async () => {
    try {
      const r = await post('/api/driver/callback', {})
      say(r.text ?? t(lang, 'call_requested', { ref: r.ticket_id }))
      refreshTrip()
    }
    catch (e) { setErr((e as ApiError).detail) }
  }
  // One-time location snapshot: the browser prompt opens only from the driver's tap (never automatically).
  const shareLocation = (share: boolean) => {
    setAskLoc(false)
    const done = async (body: object) => {
      setBusy(true)
      try {
        const r = await post('/api/driver/location', body)
        setMsgs(m => [...m, ...r.messages.map((x: Message) => ({ ...x, offers: undefined }))])
        if (r.offers?.length) { setOffers(r.offers); setHold(null) }
      } catch (e) { setErr((e as ApiError).detail) } finally { setBusy(false) }
    }
    if (!share) return done({ status: 'denied' })
    if (!navigator.geolocation) return done({ status: 'unavailable' })
    navigator.geolocation.getCurrentPosition(
      p => done({ status: 'ok', lat: p.coords.latitude, lon: p.coords.longitude, accuracy_m: p.coords.accuracy,
        captured_at: new Date(p.timestamp).toISOString() }),
      err => done({ status: err.code === err.PERMISSION_DENIED ? 'denied' : 'unavailable' }),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 })
  }
  const say = (s: string) => setMsgs(m => [...m, { sender: 'agent', text: s, lang, at: '' }])

  const slot = trip.current_slot
  return (
    <div className="phone">
      <Band sub={trip.facility.name}>
        <div className="who"><button onClick={onOut}>{t(lang, 'sign_out')}</button></div>
      </Band>
      <div className="content" style={{ paddingBottom: 0 }}>
        <div className="card trip" data-testid="trip">
          <strong>{trip.order_reference} · {trip.vehicle_label}</strong>
          <span>{t(lang, 'your_slot')}: {slot ? <b className="num">Dock {slot.dock_code}, {hhmm(slot.start)}–{hhmm(slot.end)} ({slot.status})</b> : t(lang, 'no_slot')}</span>
          {trip.eta && <span className="muted small">ETA {hhmm(trip.eta.at)} · {trip.eta.confidence}</span>}
          {trip.callback && !trip.callback.overdue && (
            <span className="small" data-testid="callback-pending">{t(lang, 'callback_pending', { time: hhmm(trip.callback.sla_due) })}</span>
          )}
          {trip.callback?.overdue && trip.callback.desk?.phone && (
            <span className="small" data-testid="callback-overdue">
              {t(lang, 'callback_overdue_call')}{' '}
              <a href={'tel:' + (trip.callback.desk.tel ?? trip.callback.desk.phone)}><b className="num">{trip.callback.desk.phone}</b></a>
            </span>
          )}
        </div>
      </div>
      {events.length > 0 && (
        <div className="events" aria-live="polite">
          {events.slice(-3).map(e => <span key={e.id} className="chip t1">{t(lang, 'ev_' + e.kind)} {hhmm(e.at)}</span>)}
        </div>
      )}
      <main className="chat" aria-live="polite">
        {msgs.map((m, i) => (
          <div key={m.id ?? i} className={`bubble ${m.sender === 'driver' ? 'me' : m.sender}`} dir="auto">
            {m.text}{m.at && <span className="meta">{hhmm(m.at)}</span>}
          </div>
        ))}
        {offers.length > 0 && (
          <div className="grid" data-testid="offers">
            {offers.map(o => (
              <OfferCard key={o.offer_id} o={o} lang={lang} hold={hold?.offer_id === o.offer_id ? hold : null}
                pendingUntil={hold?.offer_id === o.offer_id ? pending : null}
                disabled={!!hold && hold.offer_id !== o.offer_id}
                onHold={() => onHold(o)} onConfirm={onConfirm} onRelease={onRelease} />
            ))}
          </div>
        )}
        {askLoc && !hold && (
          <div className="row card" data-testid="ask-location">
            <span>{t(lang, 'share_location_ask')}</span><span className="spacer" />
            <button className="primary" onClick={() => shareLocation(true)}>{t(lang, 'share_location')}</button>
            <button className="ghost" onClick={() => shareLocation(false)}>{t(lang, 'not_now')}</button>
          </div>
        )}
        {pending && <Note kind="warn">{t(lang, 'waiting_approval')} · {hhmm(pending)}</Note>}
        {feedback === 'ask' && (
          <div className="row card">
            <span>{t(lang, 'was_helpful')}</span><span className="spacer" />
            <button onClick={() => { post('/api/driver/feedback', { solved: true }); setFeedback('done') }}>{t(lang, 'yes')}</button>
            <button onClick={() => { post('/api/driver/feedback', { solved: false }); setFeedback('done') }}>{t(lang, 'no')}</button>
          </div>
        )}
        {feedback === 'done' && <p className="small muted">{t(lang, 'thanks')}</p>}
        {busy && <p className="small muted" role="status" aria-live="polite">{t(lang, 'working')}</p>}
        <ErrorNote error={err} />
        <div ref={end} />
      </main>
      <div className="composer">
        <div className="quick">
          <button onClick={() => send(t(lang, 'q_late'))} disabled={busy}>{t(lang, 'q_late')}</button>
          <button onClick={() => send(t(lang, 'q_ontime'))} disabled={busy}>{t(lang, 'q_ontime')}</button>
          <button onClick={() => send(t(lang, 'q_status'))} disabled={busy}>{t(lang, 'q_status')}</button>
          <button onClick={callMe}>{t(lang, 'request_call')}</button>
        </div>
        <form className="row" onSubmit={e => { e.preventDefault(); send(text) }}>
          <input aria-label={t(lang, 'type_here')} placeholder={t(lang, 'type_here')} value={text} dir="auto"
            maxLength={1000} onChange={e => setText(e.target.value)} style={{ flex: 1, width: 'auto' }} />
          <button className="primary" type="submit" disabled={busy || !text.trim()}>{t(lang, 'send')}</button>
        </form>
      </div>
    </div>
  )
}
