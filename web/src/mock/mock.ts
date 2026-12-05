// Demo mode (VITE_MOCK=1): an in-browser stand-in for the gateway that replays responses recorded from the real
// engine (scripts/export_mock_fixtures.py). Small state machine so taps behave: hold -> confirm, approve, take.
import fx from './fixtures.json'

const F: any = fx
const S = {
  driverIn: false, confirmed: false, held: false, approved: {} as Record<string, string>, taken: {} as Record<string, string>,
  sent: [] as any[], kill: false, staffRole: 'coordinator', fyiRead: new Set<string>(), alertAck: new Set<string>(),
  booked: false, events: [] as any[], seq: 0,
}

const ok = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const problem = (status: number, code: string, detail: string, extra: object = {}) => ok({ type: 'about:blank', status, code, detail, ...extra }, status)
const delay = (ms: number) => new Promise(r => setTimeout(r, ms))

export async function mockFetch(method: string, path: string, body: any, _headers: Record<string, string>): Promise<Response> {
  await delay(120)
  const [p, q] = path.split('?')
  const qs = new URLSearchParams(q ?? '')
  const d = F.driver, c = F.console, a = F.assist

  // ---------------------------------------------------------------- auth
  if (p === '/api/auth/driver/signin') {
    const code = String(body.booking_code ?? '').toUpperCase()
    if (body.driver_id !== d.driver_id || (code !== d.booking_code && code !== d.trip_before.order_reference))
      return problem(401, 'UNAUTHORIZED', 'Sign-in failed. Check your driver ID and booking code.')
    S.driverIn = true
    return ok({ access_token: 'mock-driver', role: 'driver', driver_id: d.driver_id, trip_id: d.trip_before.trip_id, lang: 'en' })
  }
  if (p === '/api/auth/driver/start') {
    const code = String(body.booking_code ?? '').toUpperCase()
    if (body.driver_id !== d.driver_id || (code && code !== d.booking_code && code !== d.trip_before.order_reference))
      return problem(401, 'UNAUTHORIZED', 'Sign-in failed. Check your driver ID and booking code.')
    return ok({ challenge: body.method === 'PASSWORD' ? 'PASSWORD' : 'OTP', session: 'mock', masked_phone: d.masked_phone, dev_otp: body.method === 'PASSWORD' ? undefined : '123456' })
  }
  if (p === '/api/auth/driver/verify') {
    if (body.otp !== '123456' && body.password !== 'change-me-driver') return problem(401, 'UNAUTHORIZED', 'Wrong code.')
    S.driverIn = true
    return ok({ access_token: 'mock-driver', role: 'driver', driver_id: d.driver_id, trip_id: d.trip_before.trip_id, lang: 'en' })
  }
  if (p === '/api/auth/admin/login') {
    if (body.username !== 'admin' || body.password !== 'change-me-staff') return problem(401, 'UNAUTHORIZED', 'Sign-in failed.')
    S.staffRole = 'admin'
    return ok({ challenge: 'TOTP', session: 'mock-admin' })
  }
  if (p === '/api/auth/admin/verify') return body.code === '246810' ? ok({ access_token: 'mock-admin', role: 'admin' }) : problem(401, 'UNAUTHORIZED', 'Wrong or expired code.')
  if (p === '/api/auth/staff/login') {
    if (body.username === 'admin') return problem(403, 'FORBIDDEN', 'Admins sign in at /admin.')
    if (!['neha', 'anita', 'rohit'].includes(body.username) || body.password !== 'change-me-staff') return problem(401, 'UNAUTHORIZED', 'Sign-in failed.')
    S.staffRole = body.username === 'admin' ? 'admin' : body.username === 'anita' ? 'shift_manager' : 'coordinator'
    return ok({ challenge: 'SMS_MFA', session: 'mock', dev_otp: '654321' })
  }
  if (p === '/api/auth/staff/verify') return body.otp === '654321' ? ok({ access_token: 'mock-staff', role: S.staffRole }) : problem(401, 'UNAUTHORIZED', 'Wrong or expired code.')
  if (p === '/api/me') return ok({ ...c.me, role: S.staffRole, facility_ids: S.staffRole === 'admin' ? ['*'] : c.me.facility_ids, name: { coordinator: 'Neha Bansal', shift_manager: 'Anita Joshi', admin: 'DockSaarthi Admin' }[S.staffRole] })

  // ---------------------------------------------------------------- driver
  if (p === '/api/driver/trip') return ok(S.confirmed ? d.trip_after : d.trip_before)
  if (p === '/api/driver/messages' && method === 'GET') return ok([])
  if (p === '/api/driver/offers') return ok({ offers: [] })
  if (p === '/api/driver/messages') {
    if (S.kill) return ok({ messages: [{ sender: 'agent', text: 'Automatic rescheduling is paused right now. A coordinator will handle your request.', lang: 'en', at: F.now }], offers: [], tier: 3, state: 'escalate' })
    const t = String(body.text ?? '')
    const r = /\d{1,2}[:.]\d{2}|late|lait|लेट|ਲੇਟ|traffic|slot|option/i.test(t) ? d.message_reply : d.generic_reply
    return ok(r)
  }
  if (p === '/api/driver/events') {
    const since = Number(qs.get('since') ?? 0)
    return ok({ events: S.events.filter(e => e.seq > since), cursor: S.seq })
  }
  if (/^\/api\/driver\/offers\/[^/]+\/hold$/.test(p)) { S.held = true; return ok(d.hold) }
  if (/^\/api\/driver\/holds\/[^/]+\/confirm$/.test(p)) {
    if (!S.held) return problem(410, 'HOLD_EXPIRED', 'this hold has expired; please pick an option again')
    S.confirmed = true; S.held = false
    S.events.push({ id: 'EVT-MOCK-' + (++S.seq), seq: S.seq, kind: 'CONFIRMED', at: F.now, payload: d.confirm.appointment })
    return ok(d.confirm)
  }
  if (/^\/api\/driver\/holds\/[^/]+\/release$/.test(p)) { S.held = false; return ok({ ok: true, status: 'RELEASED' }) }
  if (p === '/api/driver/callback') return ok({ ticket_id: 'TKT-DEMO-CALL' })
  if (p === '/api/driver/feedback') return ok({ ok: true })

  // ---------------------------------------------------------------- console
  if (p === '/api/console/overview') {
    const pend = c.approvals.filter((x: any) => !S.approved[x.approval_id]).length
    return ok({ ...c.overview, stats: { ...c.overview.stats, approvals_waiting: pend, fyi_open: c.fyi.filter((f: any) => !S.fyiRead.has(f.id)).length } })
  }
  if (p === '/api/console/timeline') return ok(c.timeline)
  if (p === '/api/console/approvals') return ok(c.approvals.map((x: any) => S.approved[x.approval_id]
    ? { ...x, status: S.approved[x.approval_id] === 'approve' ? 'APPROVED' : 'REJECTED', decided_by: 'neha' } : x))
  const dec = p.match(/^\/api\/console\/approvals\/([^/]+)\/decide$/)
  if (dec) {
    const ap = c.approvals.find((x: any) => x.approval_id === dec[1])
    const rank: Record<string, number> = { coordinator: 1, shift_manager: 2, admin: 3 }
    if (ap && rank[S.staffRole] < rank[ap.min_role]) return problem(403, 'FORBIDDEN_SCOPE', `${ap.kind} needs ${ap.min_role} or above`)
    if (!String(body.reason ?? '').trim()) return problem(422, 'VALIDATION', 'a reason is required')
    S.approved[dec[1]] = body.decision; return ok({ ok: true })
  }
  if (p === '/api/console/fyi') return ok(c.fyi.map((f: any) => ({ ...f, acknowledged: S.fyiRead.has(f.id) })))
  const fyiAck = p.match(/^\/api\/console\/fyi\/([^/]+)\/ack$/)
  if (fyiAck) { S.fyiRead.add(fyiAck[1]); return ok({ ok: true }) }
  if (p === '/api/console/tickets') return ok(c.tickets.map((t: any) => ({ ...t, status: S.taken[t.ticket_id] ?? (t.ticket_id === a.ticket_id && S.booked ? 'RESOLVED' : t.status) })))
  const tk = p.match(/^\/api\/console\/tickets\/([^/]+)$/)
  if (tk) {
    const t = c.ticket_detail[tk[1]]
    if (!t) return problem(404, 'NOT_FOUND', 'ticket not found')
    return ok({ ...t, status: S.taken[t.ticket_id] ?? t.status, thread: [...t.thread, ...S.sent.filter(s => s.ticket === t.ticket_id)] })
  }
  const act = p.match(/^\/api\/console\/tickets\/([^/]+)\/(take|close|handback)$/)
  if (act) { S.taken[act[1]] = { take: 'TAKEN', close: 'RESOLVED', handback: 'OPEN' }[act[2]]!; return ok({ ticket_id: act[1], status: S.taken[act[1]] }) }
  const deci = p.match(/^\/api\/console\/tickets\/([^/]+)\/decision$/)
  if (deci) {
    if (!String(body.reason ?? '').trim()) return problem(422, 'VALIDATION', 'a reason is required')
    if (body.decision === 'approve') { S.booked = true; S.taken[deci[1]] = 'RESOLVED'; return ok({ ticket_id: deci[1], status: 'RESOLVED', decision: 'APPROVED', appointment: a.book.appointment }) }
    if (body.decision === 'callback') { S.taken[deci[1]] = 'CALLBACK'; return ok({ ticket_id: deci[1], status: 'CALLBACK', decision: 'CALLBACK' }) }
    if (body.decision === 'reject') { S.taken[deci[1]] = 'CLOSED'; return ok({ ticket_id: deci[1], status: 'CLOSED', decision: 'REJECT' }) }
    if (body.decision === 'close') { S.taken[deci[1]] = 'RESOLVED'; return ok({ ticket_id: deci[1], status: 'RESOLVED', decision: 'CLOSE' }) }
    return problem(422, 'VALIDATION', 'decision must be approve, callback or reject')
  }
  const pv = p.match(/^\/api\/console\/threads\/([^/]+)\/messages$/)
  if (pv) {
    const t = c.ticket_detail[pv[1]]
    return ok({ preview_id: 'PRV-MOCK', en: body.text_en, driver_lang: t?.driver_lang ?? 'en', text_translated: body.text_en,
      translation_source: 'demo mode: translation needs the live model', facts_match: true })
  }
  const sd = p.match(/^\/api\/console\/threads\/([^/]+)\/send$/)
  if (sd) { S.sent.push({ ticket: sd[1], sender: 'staff', text: 'Coordinator message sent', text_en: 'Coordinator message sent', lang: 'en', at: F.now }); return ok({ ok: true }) }
  if (/\/assist\/[^/]+\/extract$/.test(p)) return ok(a.extract)
  if (/\/assist\/[^/]+\/recommend$/.test(p)) return ok(a.recommend)
  if (/\/assist\/[^/]+\/explain$/.test(p)) return ok(a.explain)
  if (/\/assist\/[^/]+\/book$/.test(p)) {
    if (body.offer_id !== a.recommend.options[0].offer_id && !String(body.override_reason ?? '').trim())
      return problem(422, 'VALIDATION', 'an override reason is required when not booking the top-ranked option')
    S.booked = true; return ok(a.book)
  }
  if (p === '/api/console/alerts') return ok(c.alerts.map((x: any) => ({ ...x, status: S.alertAck.has(x.id) ? 'ACKNOWLEDGED' : x.status })))
  const al = p.match(/^\/api\/console\/alerts\/([^/]+)\/ack$/)
  if (al) { S.alertAck.add(al[1]); return ok({ ok: true }) }
  if (p === '/api/console/metrics') return ok(c.metrics)
  if (p === '/api/console/notifications') return ok([])
  if (p === '/api/admin/killswitch') { S.kill = !!body.on; return ok({ on: S.kill }) }
  if (p.startsWith('/api/admin/scenario/')) return ok({ note: 'demo mode: scenarios run against the real backend only', name: p.split('/').pop() })
  if (p === '/api/health') return ok({ ok: true, mode: 'mock' })
  return problem(404, 'NOT_FOUND', `mock has no route for ${method} ${p}`)
}
