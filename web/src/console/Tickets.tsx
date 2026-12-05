// Tier-3 tickets: hand-off record, live thread (English for staff + original + language badge), staff reply with a
// two-language preview, and assisted booking (form -> engine top 3 -> explanation -> book with override reason).
import { useEffect, useState } from 'react'
import { ApiError, get, poll, post } from '../lib/api'
import { hhmm } from '../lib/time'
import type { Offer, Ticket } from '../lib/types'
import { Card, ErrorNote, LangChip, Note, Panel, Table } from '../ui/kit'

export default function Tickets({ shipmentFilter }: { shipmentFilter?: string | null }) {
  const [rows, setRows] = useState<Ticket[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const match = (r: any) => (!q.trim() || JSON.stringify(r).toLowerCase().includes(q.trim().toLowerCase()))
    && (!shipmentFilter || r.shipment_id === shipmentFilter)
  useEffect(() => poll(() => get<Ticket[]>('/api/console/tickets').then(setRows), 3000), [])
  return (
    <>
      {shipmentFilter && <Note>Showing tickets for shipment <b>{shipmentFilter}</b>.</Note>}
      <Card title="Tickets" right={<input className="search" placeholder="Search ticket, trip, reason…" value={q} onChange={e => setQ(e.target.value)} />}>
        <Table rows={rows.filter(match)} onRow={r => setOpen(r.ticket_id)} empty="No tickets." cols={[
          { h: 'Priority', c: r => <span className={`chip ${r.priority === 'URGENT' || r.priority === 'HIGH' ? 'bad' : r.priority === 'LOW' ? 't0' : 't2'}`}>{r.priority}</span> },
          { h: 'Reason', c: r => r.reason_code.replace(/_/g, ' ') }, { h: 'Shipment', c: r => r.shipment_id },
          { h: 'Lang', c: r => <LangChip lang={r.driver_lang} /> }, { h: 'Status', c: r => r.status },
          { h: 'SLA', c: r => r.overdue_escalated_at
            ? <span className="chip bad" title={'Escalated at ' + hhmm(r.overdue_escalated_at)}>{hhmm(r.sla_due)} · overdue</span>
            : hhmm(r.sla_due), num: true }, { h: 'Owner', c: r => r.owner ?? '-' }]} />
      </Card>
      <Panel open={!!open} onClose={() => setOpen(null)} title={open ?? ''}>{open && <TicketDetail id={open} />}</Panel>
    </>
  )
}

function TicketDetail({ id }: { id: string }) {
  const [t, setT] = useState<Ticket | null>(null)
  const [loading, setLoading] = useState(true)
  const [reply, setReply] = useState('')
  const [preview, setPreview] = useState<any>(null)
  const [decisionReason, setDecisionReason] = useState('')
  const [cancelReason, setCancelReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const load = async () => {
    setErr(null)
    try {
      setLoading(true)
      setT(await get<Ticket>('/api/console/tickets/' + id))
    } catch (e) {
      setErr((e as ApiError).detail)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    setT(null)
    setLoading(true)
    return poll(load, 3000)
  }, [id])
  if (loading && !t) return <p className="muted">Loading ticket…</p>
  if (!t) return <div className="grid"><Note kind="bad">Ticket details could not be loaded.</Note><button onClick={load}>Retry</button></div>
  const h = t.handoff ?? {}
  const act = (a: string) => post(`/api/console/tickets/${id}/${a}`).then(load).catch(e => setErr((e as ApiError).detail))
  const decide = (decision: 'approve' | 'callback' | 'reject') =>
    post(`/api/console/tickets/${id}/decision`, { decision, reason: decisionReason }).then(load).catch(e => setErr((e as ApiError).detail))
  const cancelShipment = () =>
    post(`/api/console/shipments/${t!.shipment_id}/cancel`, { reason: cancelReason }).then(() => {
      setCancelReason('')
      load()
    }).catch(e => setErr((e as ApiError).detail))
  return (
    <div className="grid">
      <div className="row">
        <span className="chip bad">{t.reason_code.replace(/_/g, ' ')}</span><LangChip lang={t.driver_lang} />
        <span className="small muted">SLA {hhmm(t.sla_due)}</span><span className="spacer" />
        {t.status !== 'TAKEN' && <button className="primary" onClick={() => act('take')}>Take</button>}
        {t.status === 'TAKEN' && <button onClick={() => act('handback')}>Hand back to agent</button>}
        <button onClick={() => act('close')}>Close</button>
      </div>
      <Card title="Agent analysis">
        <div className="small grid">
          <span><b>Source:</b> {t.analysis?.source ?? 'llm+rules+engine'}</span>
          {t.analysis?.intent && <span><b>Intent:</b> {t.analysis.intent}</span>}
          {t.analysis?.eta_hhmm && <span><b>ETA understood:</b> {t.analysis.eta_hhmm}</span>}
          {t.analysis?.confidence && <span><b>Confidence:</b> {t.analysis.confidence}</span>}
          <span><b>Recommendation:</b> {t.analysis?.recommendation_note ?? 'Review hand-off and decide.'}</span>
          {t.analysis?.reason_lines?.length ? <span><b>Why:</b> {t.analysis.reason_lines.join('; ')}</span> : null}
          {t.analysis?.top_options?.length ? <span><b>Top options:</b> {t.analysis.top_options
            .map(o => `${o.dock_code} ${hhmm(o.start ?? '')}${o.approval_kind ? ` (${o.approval_kind})` : ''}`)
            .join(' · ')}</span> : null}
        </div>
      </Card>
      <Card title="Decision flow" right={<span className="small muted">take ownership, then decide</span>}>
        <label htmlFor="decision-note">Decision note (audit trail)</label>
        <input id="decision-note" value={decisionReason} onChange={e => setDecisionReason(e.target.value)}
          placeholder="Reason for approval/callback/reject decision" />
        <div className="row" style={{ marginTop: '.6rem' }}>
          <button className="primary" disabled={!decisionReason.trim()} onClick={() => decide('approve')}>
            Approve and book suggested option
          </button>
          <button disabled={!decisionReason.trim()} onClick={() => decide('callback')}>Mark callback required</button>
          <button className="danger" disabled={!decisionReason.trim()} onClick={() => decide('reject')}>
            Reject and send back to agent
          </button>
        </div>
      </Card>
      <Card title="Shipment actions">
        <label htmlFor="cancel-note">Cancel shipment (on behalf of driver)</label>
        <input id="cancel-note" value={cancelReason} onChange={e => setCancelReason(e.target.value)}
          placeholder="Cancellation reason (required for audit)" />
        <div className="row" style={{ marginTop: '.6rem' }}>
          <button className="danger" disabled={!cancelReason.trim()} onClick={cancelShipment}>
            Cancel shipment
          </button>
          <span className="small muted">This revokes trip access, closes open tickets, and releases active holds/slots.</span>
        </div>
      </Card>
      <Card title="Hand-off record">
        <div className="small grid">
          <span><b>Current slot:</b> {h.current_slot}</span>
          <span><b>ETA:</b> {hhmm(h.eta?.at)} ({h.eta?.confidence}, {h.eta?.source})</span>
          <span><b>Load:</b> {h.load?.kg} kg · {h.load?.dock_type} · {h.load?.unload_min} min · {h.priority}</span>
          {h.contradictory?.length > 0 && <Note kind="warn">Contradictory data: {h.contradictory.join(', ')}</Note>}
          {h.rejected_docks && <span><b>Docks ruled out:</b> {Object.entries(h.rejected_docks).map(([d, w]) => `${d} (${w})`).join('; ')}</span>}
          {h.options?.length > 0 && <span><b>Engine options:</b> {h.options.map((o: any) => `${o.dock_code} ${hhmm(o.start)}`).join(', ')}</span>}
        </div>
      </Card>
      <Card title="Conversation">
        <div className="thread">
          {(t.thread ?? []).map((m, i) => (
            <div key={i} className={`msg ${m.sender}`}>
              <div className="row small muted"><b>{m.sender}</b><LangChip lang={m.lang} /><span>{hhmm(m.at)}</span>
                {m.machine_translation && <span className="chip t0">machine translation</span>}</div>
              <div dir="auto">{m.text_en ?? m.text}</div>
              {m.text_en && m.text_en !== m.text && <div className="orig" dir="auto">Original: {m.text}</div>}
            </div>
          ))}
        </div>
        <label htmlFor="reply">Reply in English (the driver receives it in {t.driver_lang})</label>
        <textarea id="reply" rows={2} value={reply} onChange={e => { setReply(e.target.value); setPreview(null) }} />
        <div className="row" style={{ marginTop: '.5rem' }}>
          <button disabled={!reply.trim()} onClick={() => post(`/api/console/threads/${id}/messages`, { text_en: reply }).then(setPreview).catch(e => setErr((e as ApiError).detail))}>Preview</button>
          {preview && <button className="primary" disabled={!preview.facts_match}
            onClick={() => post(`/api/console/threads/${id}/send`, { preview_id: preview.preview_id }).then(() => { setReply(''); setPreview(null); load() })}>Send</button>}
        </div>
        {preview && (
          <div className="grid two" style={{ marginTop: '.5rem' }}>
            <div className="note"><b>English</b><br />{preview.en}</div>
            <div className="note" dir="auto"><b>{preview.driver_lang}</b> <span className="small muted">({preview.translation_source})</span><br />{preview.text_translated}</div>
            {!preview.facts_match && <Note kind="bad">Times or numbers differ between the two versions. Edit and preview again.</Note>}
          </div>
        )}
      </Card>
      <Assist id={id} />
      <ErrorNote error={err} />
    </div>
  )
}

function Assist({ id }: { id: string }) {
  const [form, setForm] = useState<any>(null)
  const [opts, setOpts] = useState<Offer[]>([])
  const [expl, setExpl] = useState<any>(null)
  const [pick, setPick] = useState<Offer | null>(null)
  const [why, setWhy] = useState('')
  const [done, setDone] = useState<any>(null)
  const [err, setErr] = useState<string | null>(null)
  const run = async <T,>(f: () => Promise<T>) => { setErr(null); try { return await f() } catch (e) { setErr((e as ApiError).detail) } }
  return (
    <Card title="Assisted booking" right={<span className="small muted">engine ranks · you decide</span>}>
      {!form ? <button onClick={() => run(async () => setForm((await post(`/api/console/assist/${id}/extract`)).form))}>Start from this conversation</button> : (
        <div className="cols3">
          <div>
            <h3>1 · Details</h3>
            <label htmlFor="eta">Arrival (ETA)</label>
            <input id="eta" value={form.eta?.slice(11, 16) ?? ''} onChange={e => setForm({ ...form, eta: form.eta ? form.eta.slice(0, 11) + e.target.value + form.eta.slice(16) : form.eta })} />
            <label htmlFor="conf">Confidence</label>
            <select id="conf" value={form.confidence} onChange={e => setForm({ ...form, confidence: e.target.value })}>
              <option>HIGH</option><option>MEDIUM</option><option>LOW</option></select>
            <label htmlFor="lf">Must leave by (optional)</label>
            <input id="lf" placeholder="13:30" value={form.latest_finish?.slice(11, 16) ?? ''}
              onChange={e => setForm({ ...form, latest_finish: e.target.value ? (form.eta ?? '').slice(0, 11) + e.target.value + ':00+05:30' : null })} />
            <div style={{ marginTop: '.6rem' }}><button className="primary" onClick={() => run(async () => { const r = await post(`/api/console/assist/${id}/recommend`, form); setOpts(r.options); setExpl(null); setPick(null) })}>Get options</button></div>
          </div>
          <div>
            <h3>2 · Engine options</h3>
            {!opts.length && <p className="small muted">No options yet.</p>}
            {opts.map((o, i) => (
              <label key={o.offer_id} className="offer" style={{ marginBottom: '.4rem', cursor: 'pointer', color: 'var(--ink)' }}>
                <span className="row"><input type="radio" name="opt" style={{ width: 'auto', minHeight: 0 }} checked={pick?.offer_id === o.offer_id}
                  onChange={() => { setPick(o); run(async () => setExpl(await post(`/api/console/assist/${id}/explain`, { offer_ids: [o.offer_id] }))) }} />
                  <b className="num">#{i + 1} Dock {o.dock_code} {hhmm(o.start)}–{hhmm(o.end)}</b>{o.needs_approval && <span className="chip t2">{o.approval_kind}</span>}</span>
                <span className="small muted">{o.reason}</span>
              </label>
            ))}
          </div>
          <div>
            <h3>3 · Explain & book</h3>
            {expl && pick && <p className="small">{expl.explanations?.[pick.offer_id]}</p>}
            {expl?.driver_message && <div className="note small" dir="auto">{expl.driver_message.translated}</div>}
            {pick && opts[0]?.offer_id !== pick.offer_id && (<>
              <label htmlFor="why">Why not the top option? (required)</label>
              <input id="why" value={why} onChange={e => setWhy(e.target.value)} /></>)}
            <div style={{ marginTop: '.6rem' }}>
              <button className="primary" disabled={!pick || (opts[0]?.offer_id !== pick?.offer_id && !why.trim())}
                onClick={() => run(async () => setDone(await post(`/api/console/assist/${id}/book`, { offer_id: pick!.offer_id, override_reason: why || null })))}>Book</button>
            </div>
            {done && <Note>Booked {done.appointment.appointment_id}: {hhmm(done.appointment.start)}–{hhmm(done.appointment.end)} (manual override, audited)</Note>}
          </div>
        </div>
      )}
      <ErrorNote error={err} />
    </Card>
  )
}
