// Metrics: the brief's 9 measures, pass/fail gates, scheduling-tool replay, our own models. Engineering (admin).
import { useEffect, useState } from 'react'
import { ApiError, get, post } from '../lib/api'
import { Bars, Card, ErrorNote, Note, StatStrip, Table, Tile } from '../ui/kit'

export default function Metrics() {
  const [m, setM] = useState<any>(null)
  const [q, setQ] = useState<any>(null)
  const [err, setErr] = useState<string | null>(null)
  const [retryAt, setRetryAt] = useState<number | null>(null)
  const [deep, setDeep] = useState(false)
  const [deepLoaded, setDeepLoaded] = useState(false)
  const [tick, setTick] = useState(0)
  const load = async (detail = false) => {
    setErr(null)
    try {
      const [metrics, turns] = await Promise.all([
        get(`/api/console/metrics?detail=${detail ? 1 : 0}`),
        get('/api/console/turns').then(r => r.stats).catch(() => null),
      ])
      setM((prev: any) => detail && prev ? { ...prev, ...metrics } : metrics)
      setQ(turns)
      if (detail) setDeepLoaded(true)
      setRetryAt(null)
    } catch (e) {
      const a = e as ApiError
      setErr(a.detail ?? 'Metrics could not load.')
      if (a.status === 429) setRetryAt(Date.now() + 60000)
    }
  }
  useEffect(() => {
    load(false)
  }, [])
  useEffect(() => {
    if (deep && !deepLoaded) load(true)
  }, [deep, deepLoaded])
  useEffect(() => {
    if (!retryAt) return
    const id = setInterval(() => setTick(x => x + 1), 1000)
    return () => clearInterval(id)
  }, [retryAt])
  useEffect(() => {
    if (retryAt && Date.now() >= retryAt) setRetryAt(null)
  }, [retryAt, tick])
  const wait = retryAt ? Math.max(0, Math.ceil((retryAt - Date.now()) / 1000)) : 0
  if (!m && !err) return <p className="muted">Loading…</p>
  if (!m && err) return (
    <Card title="Metrics">
      <Note kind="bad">{err}</Note>
      <div className="row">
        <button className="primary" disabled={wait > 0} onClick={() => load(false)}>
          {wait > 0 ? `Retry in ${wait}s` : 'Retry now'}
        </button>
      </div>
    </Card>
  )
  const ms = m.measures ?? {}
  const rp = m.replay ?? {}
  const t1 = ms['1_time_to_usable_outcome'] ?? {}
  const qa = q?.quality ?? {}
  const renderPairs = (o: any, opts?: { nonZeroOnly?: boolean }) => {
    const entries = Object.entries(o ?? {})
      .filter(([, v]) => !(opts?.nonZeroOnly && Number(v ?? 0) === 0))
      .sort((a: any, b: any) => Number(b[1] ?? 0) - Number(a[1] ?? 0))
    if (!entries.length) return '-'
    return (
      <div className="kv-stack">
        {entries.map(([k, v]) => <span key={k} className="kv-pill">{k}: {String(v)}</span>)}
      </div>
    )
  }
  const fmtGateValue = (v: any): any => {
    if (v == null) return '-'
    if (Array.isArray(v)) return v.map((x, i) => <span key={i} className="kv-pill">{typeof x === 'object' ? JSON.stringify(x) : String(x)}</span>)
    if (typeof v === 'object') return renderPairs(v)
    return String(v)
  }
  const branches = qa.branches ?? {}
  const turnsTotal = Number(q?.n ?? ms.turns ?? 0)
  const noCoordinator = Math.round(Number(ms['2_share_resolved_without_takeover'] ?? 0) * 100)
  const hasTraffic = ms['2_share_resolved_without_takeover'] != null
  const flowRows = [  // shares in %, only once there is traffic (no conversations = nothing to split)
    { label: 'No coordinator', value: hasTraffic ? noCoordinator : 0 },
    { label: 'Needs coordinator', value: hasTraffic ? Math.max(0, 100 - noCoordinator) : 0 },
    { label: 'Offer path', value: Number(branches.offer ?? 0) },
    { label: 'Approval path', value: Number(branches.approve ?? 0) },
    { label: 'Human/ticket path', value: Number(branches.human ?? 0) + Number(branches.escalate ?? 0) },
  ]
  return (
    <div className="grid">
      {Object.keys(m.section_errors ?? {}).length > 0 &&
        <p className="small muted">Some sections could not load: {Object.entries(m.section_errors).map(([k, v]) => `${k} (${v})`).join('; ')}</p>}
      <h2 style={{ margin: 0 }}>Live operations</h2>
      <StatStrip>
        <Tile k="Conversations" v={ms.conversations ?? 0} />
        <Tile k="Handled without a coordinator" v={ms['2_share_resolved_without_takeover'] == null ? '-' : `${Math.round(ms['2_share_resolved_without_takeover'] * 100)}%`} />
        <Tile k="Avg wait after booking (min)" v={ms['6_driver_waiting_min']?.avg ?? '-'} />
        <Tile k="Turn time p95" v={t1.p95_ms != null ? `${(t1.p95_ms / 1000).toFixed(1)} s` : '-'} />
        <Tile k="Cost per conversation" v={ms.cost_usd_per_conversation != null ? `$${ms.cost_usd_per_conversation}` : '-'} />
        <Tile k={m.clock?.mode === 'real' ? 'Clock (live)' : 'Clock (pinned test time)'} v={m.clock?.now ? m.clock.now.slice(11, 16) : '-'} />
      </StatStrip>
      <div className="grid two">
        <Card title="Targets (live database + offline reference)">
          <PagedTable rows={m.gates ?? []} pageSize={6}
            cols={[{ h: 'Measure', c: (g: any) => g.name }, { h: 'Target', c: (g: any) => g.target },
            { h: 'Value', c: (g: any) => fmtGateValue(g.value) },
            { h: '', c: (g: any) => g.pass == null ? <span className="chip">no data</span>
              : <span className={`chip ${g.pass ? 'ok' : 'bad'}`}>{g.pass ? 'pass' : 'fail'}</span> }]} />
        </Card>
        <Card title="Agent quality (recent turns)">
          <Table rows={[
            { k: 'Languages', v: renderPairs(qa.languages) },
            { k: 'Understood by', v: renderPairs(qa.understood_by) },
            { k: 'Outcome', v: renderPairs(qa.branches) },
            { k: 'Tiers', v: renderPairs(qa.tiers) },
            { k: 'Model errors', v: renderPairs(qa.model_errors) },
            { k: 'Injection attempts flagged', v: qa.injection_flagged ?? '-' },
            { k: 'Turns with personal data masked', v: qa.pii_masked_turns ?? '-' },
            { k: 'Questions answered with tools', v: qa.tool_loop?.turns ? `${qa.tool_loop.outcomes?.answered ?? 0}/${qa.tool_loop.turns} (${Math.round((qa.tool_loop.answered_share ?? 0) * 100)}%)` : '-' },
            { k: 'Tool calls per tool-loop turn', v: qa.tool_loop?.tool_calls_per_turn ?? '-' },
            { k: 'Model rounds per tool-loop turn', v: qa.tool_loop?.model_rounds_per_turn ?? '-' },
            { k: 'Tool usage', v: renderPairs(qa.tool_loop?.per_tool) },
            { k: 'Tool loop fell back to rules', v: renderPairs(Object.fromEntries(Object.entries(qa.tool_loop?.outcomes ?? {}).filter(([k]) => k !== 'answered')), { nonZeroOnly: true }) },
            { k: 'Tool calls rejected (bad arguments / errors)', v: qa.tool_loop?.tool_errors ?? '-' },
          ]} cols={[{ h: '', c: (r: any) => r.k }, { h: '', c: (r: any) => r.v }]} />
        </Card>
      </div>
      <div className="grid two">
        <Card title="Request stream (recent turns)" right={<span className="small muted">{turnsTotal} turns analysed</span>}>
          <div className="small muted" style={{ marginBottom: '.5rem' }}>
            Driver requests to deterministic routing to outcome branch (agent-only vs coordinator path).
          </div>
          <Bars rows={flowRows} />
          <div className="small muted" style={{ marginTop: '.5rem' }}>
            Outcome counts: {renderPairs(branches, { nonZeroOnly: true })}
          </div>
        </Card>
        <Card title="Who decided">
          <Table rows={[
            { k: 'Booked by the system (driver taps)', v: m.ops?.decided_by?.system_booked ?? 0 },
            { k: 'Approvals', v: renderPairs(m.ops?.decided_by?.approvals, { nonZeroOnly: true }) },
            { k: 'Tickets', v: renderPairs(m.ops?.decided_by?.tickets, { nonZeroOnly: true }) },
            { k: 'Approval decided in (median)', v: m.ops?.approval_decision_min_median != null ? `${m.ops.approval_decision_min_median} min` : '-' },
            { k: 'Ticket resolved in (median)', v: m.ops?.ticket_resolve_min_median != null ? `${m.ops.ticket_resolve_min_median} min` : '-' },
            { k: 'Open tickets past their callback time', v: m.ops?.tickets_past_sla_open ?? 0 },
            { k: 'Slots kept for a higher-priority load', v: m.ops?.priority_protections ?? 0 },
            { k: 'People in the loop', v: (m.ops?.people ?? []).filter((p: any) => (p.decisions ?? 0) > 0).map((p: any) => `${p.who} ${p.decisions}`).join(' · ') || '-' },
            { k: 'Escalations by reason', v: renderPairs(m.ops?.escalations_by_reason, { nonZeroOnly: true }) },
          ]} cols={[{ h: '', c: (r: any) => r.k }, { h: '', c: (r: any) => r.v }]} />
        </Card>
        <Card title="Model calls">
          <PagedTable rows={m.ops?.model_calls ?? []} pageSize={5} empty="No model calls yet (rules only)."
            cols={[{ h: 'Model', c: (r: any) => r.model }, { h: 'Calls', c: (r: any) => r.calls, num: true },
              { h: 'Succeeded', c: (r: any) => `${Math.round(r.ok_share * 100)}%`, num: true },
              { h: 'p50', c: (r: any) => (r.p50_ms != null ? `${r.p50_ms} ms` : '-'), num: true },
              { h: 'Tokens in / out', c: (r: any) => `${r.tokens_in} / ${r.tokens_out}`, num: true },
              { h: 'Cost', c: (r: any) => `$${r.cost_usd}`, num: true }]} />
          <p className="small muted" style={{ marginBottom: 0 }}>Slowest turns: {(m.ops?.slowest_turns ?? []).map((t: any) =>
            `${t.session_key.split(':')[0]} ${(t.turn_ms / 1000).toFixed(1)} s (${t.branch})`).join(' · ') || '-'}</p>
        </Card>
      </div>
      <Card title="LLM judge on live replies (online evals)" right={<span className="small muted">sampled every 15 min</span>}>
        {!m.online_judge?.judged ? <p className="small muted">No live replies judged yet. The judge scores a sample of real driver turns
          against the rubric (accuracy, no over-promising, clarity, language).</p> : (<>
          <StatStrip>
            <Tile k="Replies judged" v={m.online_judge.judged} />
            <Tile k="Acceptable" v={`${Math.round(m.online_judge.acceptable_share * 100)}%`} />
            <Tile k="Avg score (1-10)" v={m.online_judge.avg_score} />
            <Tile k="Not acceptable" v={m.online_judge.labels?.not_acceptable ?? 0} />
            <Tile k="Insufficient evidence" v={m.online_judge.labels?.insufficient_evidence ?? 0} />
          </StatStrip>
          <PagedTable rows={m.online_judge.worst ?? []} pageSize={5} empty="-"
            cols={[{ h: 'Lowest scored', c: (r: any) => r.session_key }, { h: 'Score', c: (r: any) => r.score, num: true },
              { h: 'Label', c: (r: any) => <span className={`chip ${r.label === 'acceptable' ? 'ok' : 'bad'}`}>{r.label.replace('_', ' ')}</span> },
              { h: 'Judge notes', c: (r: any) => <span className="small">{r.notes}</span> }]} />
        </>)}
      </Card>
      {!deep && (
        <Card title="Detailed analytics" right={<span className="small muted">lazy loaded section</span>}>
          <p className="small muted">Load testing history, replay policy and model-evaluation details only when needed.</p>
          <button className="primary" onClick={() => setDeep(true)}>
            {deepLoaded ? 'Detailed analytics loaded' : 'Load detailed analytics'}
          </button>
        </Card>
      )}
      {deep && (
        <>
          <h2 style={{ margin: '.5rem 0 0' }}>Testing and evaluation</h2>
          <Testing t={m.testing} />
          <div className="grid two">
            <Card title="Scheduling policy: replay on the seed contention">
              <Table rows={Object.entries(rp)} cols={[{ h: 'Policy', c: ([k]: any) => k },
                { h: 'Served', c: ([, v]: any) => `${v.served}/${v.requests}`, num: true },
                { h: 'Critical wait', c: ([, v]: any) => v.critical_wait_min, num: true },
                { h: 'Priority-weighted wait', c: ([, v]: any) => v.priority_weighted_wait, num: true },
                { h: 'Idle dock min', c: ([, v]: any) => v.idle_dock_min, num: true }]} />
            </Card>
            <Card title="Our models">
              <Table rows={[
                { n: 'Language ID (char n-gram LR)', v: m.models?.langid ? `${(m.models.langid.heldout_template_accuracy_mean * 100).toFixed(1)}% on unseen phrasings` : '-' },
                { n: 'English vs Hinglish', v: m.models?.langid ? `${(m.models.langid.latin_en_vs_hinglish_accuracy_mean * 100).toFixed(1)}%` : '-' },
                { n: 'ETA-slip risk (LR, synthetic)', v: m.models?.eta_slip ? `AUC ${m.models.eta_slip.auc_model} vs ${m.models.eta_slip.auc_confidence_only} baseline` : '-' },
              ]} cols={[{ h: 'Model', c: (r: any) => r.n }, { h: 'Held-out result', c: (r: any) => r.v }]} />
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

function PagedTable({ rows, cols, empty, onRow, pageSize = 8 }: {
  rows: any[]; cols: any[]; empty?: string; onRow?: (r: any) => void; pageSize?: number
}) {
  const [page, setPage] = useState(0)
  const pages = Math.max(1, Math.ceil((rows?.length ?? 0) / pageSize))
  const safe = Math.min(page, pages - 1)
  const start = safe * pageSize
  const view = (rows ?? []).slice(start, start + pageSize)
  return (
    <>
      <Table rows={view} cols={cols} empty={empty} onRow={onRow} />
      {(rows?.length ?? 0) > pageSize && (
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <button onClick={() => setPage(safe - 1)} disabled={safe === 0}>Prev</button>
          <span className="small muted">Page {safe + 1} / {pages}</span>
          <button onClick={() => setPage(safe + 1)} disabled={safe >= pages - 1}>Next</button>
        </div>
      )}
    </>
  )
}

export function Engineering() {
  const [out, setOut] = useState<any>(null)
  const [kill, setKill] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const run = (name: string) => post('/api/admin/scenario/' + name).then(setOut).catch(e => setErr((e as ApiError).detail))
  return (
    <div className="grid">
      <Card title="Kill switch" right={<span className={`chip ${kill ? 'bad' : 'ok'}`}>{kill ? 'automation paused' : 'automation on'}</span>}>
        <p className="small muted">When on, every driver message goes to a coordinator; nothing is offered automatically.</p>
        <button className={kill ? 'primary' : 'danger'} onClick={() => post('/api/admin/killswitch', { on: !kill }).then(r => setKill(r.on))}>{kill ? 'Resume automation' : 'Pause automation'}</button>
      </Card>
      <TestRuns />
      <Card title="Scenario runner (local/demo only)">
        <div className="row">
          {['delay_shp1006', 'no_slot_shp1015', 'breakdown_d3', 'advance_clock_5m', 'replay'].map(n => <button key={n} onClick={() => run(n)}>{n}</button>)}
        </div>
        <ErrorNote error={err} />
        {out && <pre className="small" style={{ whiteSpace: 'pre-wrap', maxHeight: 320, overflow: 'auto' }}>{JSON.stringify(out, null, 2)}</pre>}
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------------------------------------- testing
const when = (at?: string) => (at ? new Date(at).toLocaleString() : '-')
const score = (r: any) => (r && r.total != null ? `${r.passed}/${r.total}` : '-')
const ok = (r: any) => (r && r.total != null ? (r.passed === r.total ? 'ok' : 'bad') : '')

function Testing({ t }: { t: any }) {
  const L = t?.latest ?? {}
  if (!Object.keys(L).length)
    return (
      <Note>
        No test or evaluation runs published yet. Run any of them with <code>PUBLISH_DATABASE_URL</code> set (see the
        README): <code>pytest</code>, <code>python -m evals.run</code>, <code>--compare</code>, <code>evals.judge</code>,
        <code>scripts.live_check</code>, <code>scripts.e2e_live</code>.
      </Note>
    )
  const lc = L.live_check?.summary ?? {}
  const cmp = L.model_comparison?.summary?.table ?? []
  const js = L.judge?.summary
  const gs = L.golden_set?.summary ?? {}
  const latest = ['tests', 'e2e', 'live_feed', 'portal_test', 'golden_set', 'model_comparison', 'judge', 'live_check'].filter(k => L[k]).map(k => L[k])
  const days = [['Normal day', lc.normal_day], ['Stress day', lc.spike]].filter(([, d]) => d)
  const edges = lc.edges ?? []
  return (
    <>
      <div className="grid two">
        {latest.length > 0 && <Card title="Latest runs" right={<span className="small muted">published runs, newest first</span>}>
          <Table rows={latest}
            cols={[{ h: 'Run', c: (r: any) => r.kind.replace('_', ' ') }, { h: 'Variant', c: (r: any) => r.label },
              { h: 'Result', c: (r: any) => <span className={`chip ${ok(r)}`}>{score(r)}</span> },
              { h: 'Version', c: (r: any) => <code>{r.version ?? '-'}</code> }, { h: 'When', c: (r: any) => when(r.at) }]} />
        </Card>}
        {cmp.length > 0 && <Card title="Model comparison (same test messages, one model at a time)">
          <Table rows={cmp} empty="Run python -m evals.run --compare gemini_flash,haiku_openrouter"
            cols={[{ h: 'Model', c: (r: any) => r.model }, { h: 'Pass', c: (r: any) => r.pass },
              { h: 'Core / hard', c: (r: any) => Object.entries(r.by_set ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ') },
              { h: 'Model answered', c: (r: any) => r.model_answered },
              { h: 'p50 / p95 ms', c: (r: any) => (r.model_ms_p50 ? `${r.model_ms_p50} / ${r.model_ms_p95}` : '-') },
              { h: 'Cost', c: (r: any) => `$${r.cost_usd ?? 0}` },
              { h: 'Errors', c: (r: any) => (r.errors?.length ? r.errors.join('; ') : '-') }]} />
        </Card>}
      </div>
      <div className="grid two">
        {days.length > 0 && <Card title="System check on dummy data (normal day / stress day)">
          <Table rows={days}
            cols={[{ h: '', c: ([n]: any) => n }, { h: 'Late trucks', c: ([, d]: any) => d.trucks, num: true },
              { h: 'No coordinator', c: ([, d]: any) => `${Math.round((d.handled_without_coordinator ?? 0) * 100)}%`, num: true },
              { h: 'One-tap approval', c: ([, d]: any) => `${Math.round((d.handled_with_one_tap_approval ?? 0) * 100)}%`, num: true },
              { h: 'Wait median / max (min)', c: ([, d]: any) => `${d.wait_min?.median ?? '-'} / ${d.wait_min?.max ?? '-'}` },
              { h: 'Language', c: ([, d]: any) => d.language_detected_correctly }]} />
          <Table rows={lc.gates ?? []} cols={[{ h: 'Gate', c: (g: any) => g.gate },
            { h: '', c: (g: any) => <span className={`chip ${g.pass ? 'ok' : 'bad'}`}>{g.pass ? 'pass' : 'fail'}</span> }]} />
        </Card>}
        {(edges.length > 0 || js) && <Card title="Edge cases and reply quality">
          {edges.length > 0 && <Table rows={edges}
            cols={[{ h: 'Edge case', c: (e: any) => e.case },
              { h: '', c: (e: any) => <span className={`chip ${e.pass ? 'ok' : 'bad'}`}>{e.pass ? 'pass' : 'fail'}</span> }]} />}
          {js && <p className="small">LLM judge on the golden-set replies (1-10): accuracy <b>{js.avg_accuracy}</b>, no
            over-promising <b>{js.avg_no_overpromise}</b>, clarity <b>{js.avg_clarity}</b>, language <b>{js.avg_language ?? '-'}</b>;
            {' '}{js.passed ?? js.pass_all_three_ge_8}/{js.judged} acceptable with a weighted score of 8+
            {js.labels && <> ({Object.entries(js.labels).map(([k, v]) => `${k.replace('_', ' ')} ${v}`).join(' · ')})</>}.</p>}
        </Card>}
      </div>
      {gs.mistakes && <div className="grid two">
        <Card title="Golden set: mistakes by type" right={<span className="small muted">accuracy hides the ones that matter</span>}>
          <Table rows={[
            { k: 'Safety misses (not handed to a person)', v: gs.mistakes.counts?.safety_miss, bad: true },
            { k: 'Wrongful approvals (acted where a person must decide)', v: gs.mistakes.counts?.wrongful_approval, bad: true },
            { k: 'Wrongful denials (no options when there should be)', v: gs.mistakes.counts?.wrongful_denial, bad: true },
            { k: 'Over-escalations (sent to a person unnecessarily)', v: gs.mistakes.counts?.over_escalation },
            { k: 'Unneeded questions (asked to clarify)', v: gs.mistakes.counts?.unneeded_question },
          ]} cols={[{ h: 'Mistake', c: (r: any) => r.k }, { h: 'Cases', c: (r: any) =>
            <span className={`chip ${r.v ? (r.bad ? 'bad' : 't2') : 'ok'}`}>{r.v ?? 0}</span>, num: true }]} />
        </Card>
        {gs.threshold_sweep && <Card title="Confidence cut-off sweep" right={<span className="small muted">
          recommended {gs.threshold_sweep.recommended_cut ?? '-'} (floor {gs.threshold_sweep.floor})</span>}>
          <PagedTable rows={gs.threshold_sweep.rows ?? []} pageSize={11}
            cols={[{ h: 'Send to a person below', c: (r: any) => r.cut, num: true },
              { h: 'Harmful mistakes', c: (r: any) => r.harmful, num: true },
              { h: 'Over-escalations', c: (r: any) => r.over_escalation, num: true },
              { h: 'Unneeded questions', c: (r: any) => r.unneeded_question, num: true }]} />
        </Card>}
      </div>}
      <Card title="Run history">
          <PagedTable rows={t.history ?? []} pageSize={8} cols={[{ h: 'When', c: (r: any) => when(r.at) }, { h: 'Run', c: (r: any) => r.kind.replace('_', ' ') },
          { h: 'Variant', c: (r: any) => r.label }, { h: 'Result', c: (r: any) => score(r) },
          { h: 'Version', c: (r: any) => <code>{r.version ?? '-'}</code> }]} />
      </Card>
    </>
  )
}

// ---------------------------------------------------------------------------------------------- uploaded test runs
const SAMPLE = `type,driver_id,shipment_id,facility_id,eta,priority,dock_type,unload_min,message,action,expect
existing,DRV006,SHP1006,,,,,,Traffic after Shahpura. Reaching around 11:20. Any slot after 12?,book,booked
synthetic,,,FAC-JAI-01,11:45,NORMAL,STANDARD,45,"jam me fasa hu, {eta} tak aaunga",book,booked
synthetic,,,FAC-JAI-01,21:15,LOW,STANDARD,45,Reaching at {eta} tonight,book,approval
`

const ROUTE: Record<string, string> = { auto: 'auto-booked', inform: 'booked + FYI', approve: 'coordinator approves', human: 'human takes over' }
const OUT = (o?: string) => !o ? '…' : o.startsWith('booked') ? `booked (${o.replace('booked_', '').toUpperCase()})` :
  ({ awaiting_approval: 'waiting for coordinator', ticket: 'ticket to a person', held_and_released: 'held, released' } as any)[o] ?? o

function TestRuns() {
  const [runs, setRuns] = useState<any[]>([])
  const [open, setOpen] = useState<any>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = () => get('/api/admin/test-runs').then(setRuns).catch(() => {})
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (!open || open.status === 'DONE') return
    const t = setTimeout(() => get('/api/admin/test-runs/' + open.run_id).then(r => { setOpen(r); load() }), 2500)
    return () => clearTimeout(t)
  }, [open])
  const upload = async (f: File) => {
    setErr(null)
    try { setOpen(await post('/api/admin/test-runs', { file_name: f.name, csv: await f.text() })); load() }
    catch (e) { setErr((e as ApiError).detail) }
  }
  const sample = () => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([SAMPLE], { type: 'text/csv' })); a.download = 'test-run-sample.csv'; a.click()
  }
  return (
    <Card title="Test runs (upload a CSV; every row goes through the real system)"
      right={<button onClick={sample}>Download sample CSV</button>}>
      <p className="small muted">Columns: type (existing | synthetic), driver_id, shipment_id, facility_id, eta (HH:MM), priority,
        dock_type, unload_min, message ({'{eta}'} is filled in), action (book | hold | ask), expect (booked | approval | ticket |
        a branch such as ack or clarify | any). Up to 100 rows. Synthetic rows create test trucks in the live database.</p>
      <input type="file" accept=".csv,text/csv" onChange={e => e.target.files?.[0] && upload(e.target.files[0])} />
      <ErrorNote error={err} />
      <Table rows={runs} empty="No test runs yet." onRow={(r: any) => get('/api/admin/test-runs/' + r.run_id).then(setOpen)}
        cols={[{ h: 'Run', c: (r: any) => r.run_id }, { h: 'File', c: (r: any) => r.file_name },
          { h: 'Status', c: (r: any) => <span className={`chip ${r.status === 'DONE' ? 'ok' : ''}`}>{r.status} {r.rows_done}/{r.rows_total}</span> },
          { h: 'Matched expected', c: (r: any) => r.summary?.expectations_met ?? '-' },
          { h: 'No coordinator', c: (r: any) => (r.summary ? `${Math.round(r.summary.no_coordinator * 100)}%` : '-') }]} />
      {open && (
        <>
          <p className="small"><b>{open.run_id}</b> · {open.status} {open.rows_done}/{open.rows_total}
            {open.summary && <> · outcomes {Object.entries(open.summary.outcomes).map(([k, v]) => `${k} ${v}`).join(', ')}
              · typical turn {open.summary.turn_ms_p50} ms</>}</p>
          <Table rows={open.rows} cols={[{ h: '#', c: (r: any) => r.row_no, num: true },
            { h: 'Truck', c: (r: any) => r.shipment_id ?? r.input.shipment_id ?? '-' },
            { h: 'Message', c: (r: any) => r.input.message.replace('{eta}', r.input.eta) },
            { h: 'Confidence', c: (r: any) => { const m = /^confidence (\d+) \((\w+)/.exec(r.detail ?? ''); return m
              ? <span className={`chip ${({ auto: 'ok', inform: 't1', approve: 't2', human: 't3' } as any)[m[2]]}`}>{m[1]} · {ROUTE[m[2]]}</span> : '-' } },
            { h: 'What happened', c: (r: any) => OUT(r.outcome) },
            { h: 'Expected', c: (r: any) => r.expected == null ? '-' : <span className="small muted">{r.expected}{r.passed === 0 ? ' (differs)' : ''}</span> },
            { h: 'Why', c: (r: any) => <span className="small">{(r.detail ?? '').replace(/^confidence \d+ \(\w+: /, '').split(') | ')[0]}</span> }]} />
        </>
      )}
    </Card>
  )
}
