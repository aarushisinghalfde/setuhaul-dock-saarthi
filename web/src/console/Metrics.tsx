// Metrics: the brief's 9 measures, pass/fail gates, scheduling-tool replay, our own models. Engineering (admin).
import { useEffect, useState } from 'react'
import { ApiError, get, post } from '../lib/api'
import { Bars, Card, ErrorNote, Note, StatStrip, Table, Tile } from '../ui/kit'

export default function Metrics() {
  const [m, setM] = useState<any>(null)
  useEffect(() => { get('/api/console/metrics').then(setM) }, [])
  if (!m) return <p className="muted">Loading…</p>
  const ms = m.measures ?? {}
  const rp = m.replay ?? {}
  return (
    <div className="grid">
      <Testing t={m.testing} />
      <StatStrip>
        <Tile k="Conflicting allocations" v={ms['3_conflicting_allocations']} />
        <Tile k="Resolved without takeover" v={`${Math.round((ms['2_share_resolved_without_takeover'] ?? 0) * 100)}%`} />
        <Tile k="Avg driver wait (min)" v={ms['6_driver_waiting_min']?.avg} />
        <Tile k="Priority violations" v={ms['8_priority_policy_violations']?.count} />
        <Tile k="Max clarifications" v={ms['9_clarification_turns']?.max} />
        <Tile k="Options later infeasible" v={ms['4_options_later_found_infeasible']?.count} />
      </StatStrip>
      <div className="grid two">
        <Card title="Gates">
          <Table rows={m.gates} cols={[{ h: 'Gate', c: (g: any) => g.name }, { h: 'Target', c: (g: any) => g.target },
            { h: 'Value', c: (g: any) => typeof g.value === 'object' ? JSON.stringify(g.value) : String(g.value ?? '-') },
            { h: '', c: (g: any) => <span className={`chip ${g.pass ? 'ok' : 'bad'}`}>{g.pass ? 'pass' : 'fail'}</span> }]} />
        </Card>
        <Card title="Scheduling tool: replay on the seed contention">
          <Table rows={Object.entries(rp)} cols={[{ h: 'Policy', c: ([k]: any) => k },
            { h: 'Served', c: ([, v]: any) => `${v.served}/${v.requests}`, num: true },
            { h: 'Critical wait', c: ([, v]: any) => v.critical_wait_min, num: true },
            { h: 'Priority-weighted wait', c: ([, v]: any) => v.priority_weighted_wait, num: true },
            { h: 'Idle dock min', c: ([, v]: any) => v.idle_dock_min, num: true }]} />
        </Card>
      </div>
      <div className="grid two">
        <Card title="Driver waiting after rescheduling (min)">
          <Bars rows={Object.entries(ms['6_driver_waiting_min']?.per_shipment ?? {}).map(([k, v]) => ({ label: k, value: Number(v) }))} />
        </Card>
        <Card title="Our models">
          <Table rows={[
            { n: 'Language ID (char n-gram LR)', v: m.models?.langid ? `${(m.models.langid.heldout_template_accuracy_mean * 100).toFixed(1)}% on unseen phrasings` : '-' },
            { n: 'English vs Hinglish', v: m.models?.langid ? `${(m.models.langid.latin_en_vs_hinglish_accuracy_mean * 100).toFixed(1)}%` : '-' },
            { n: 'ETA-slip risk (LR, synthetic)', v: m.models?.eta_slip ? `AUC ${m.models.eta_slip.auc_model} vs ${m.models.eta_slip.auc_confidence_only} baseline` : '-' },
          ]} cols={[{ h: 'Model', c: (r: any) => r.n }, { h: 'Held-out result', c: (r: any) => r.v }]} />
        </Card>
      </div>
    </div>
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
  return (
    <>
      <StatStrip>
        <Tile k="Automated tests" v={score(L.tests)} />
        <Tile k="Live end-to-end checks" v={score(L.e2e)} />
        <Tile k="Golden set" v={score(L.golden_set)} />
        <Tile k="System check gates" v={score(L.live_check)} />
        <Tile k="Judge: replies scoring 8+" v={score(L.judge)} />
      </StatStrip>
      <div className="grid two">
        <Card title="Latest runs" right={<span className="small muted">published runs, newest first</span>}>
          <Table rows={['tests', 'e2e', 'live_feed', 'golden_set', 'model_comparison', 'judge', 'live_check'].filter(k => L[k]).map(k => L[k])}
            cols={[{ h: 'Run', c: (r: any) => r.kind.replace('_', ' ') }, { h: 'Variant', c: (r: any) => r.label },
              { h: 'Result', c: (r: any) => <span className={`chip ${ok(r)}`}>{score(r)}</span> },
              { h: 'Version', c: (r: any) => <code>{r.version ?? '-'}</code> }, { h: 'When', c: (r: any) => when(r.at) }]} />
        </Card>
        <Card title="Model comparison (same test messages, one model at a time)">
          <Table rows={cmp} empty="Run python -m evals.run --compare gemini_flash,haiku_openrouter"
            cols={[{ h: 'Model', c: (r: any) => r.model }, { h: 'Pass', c: (r: any) => r.pass },
              { h: 'Core / hard', c: (r: any) => Object.entries(r.by_set ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ') },
              { h: 'Model answered', c: (r: any) => r.model_answered },
              { h: 'p50 / p95 ms', c: (r: any) => (r.model_ms_p50 ? `${r.model_ms_p50} / ${r.model_ms_p95}` : '-') },
              { h: 'Cost', c: (r: any) => `$${r.cost_usd ?? 0}` },
              { h: 'Errors', c: (r: any) => (r.errors?.length ? r.errors.join('; ').slice(0, 80) : '-') }]} />
        </Card>
      </div>
      <div className="grid two">
        <Card title="System check on dummy data (normal day / stress day)">
          <Table rows={[['Normal day', lc.normal_day], ['Stress day', lc.spike]].filter(([, d]) => d)}
            cols={[{ h: '', c: ([n]: any) => n }, { h: 'Late trucks', c: ([, d]: any) => d.trucks, num: true },
              { h: 'No coordinator', c: ([, d]: any) => `${Math.round((d.handled_without_coordinator ?? 0) * 100)}%`, num: true },
              { h: 'One-tap approval', c: ([, d]: any) => `${Math.round((d.handled_with_one_tap_approval ?? 0) * 100)}%`, num: true },
              { h: 'Wait median / max (min)', c: ([, d]: any) => `${d.wait_min?.median ?? '-'} / ${d.wait_min?.max ?? '-'}` },
              { h: 'Language', c: ([, d]: any) => d.language_detected_correctly }]} />
          <Table rows={lc.gates ?? []} cols={[{ h: 'Gate', c: (g: any) => g.gate },
            { h: '', c: (g: any) => <span className={`chip ${g.pass ? 'ok' : 'bad'}`}>{g.pass ? 'pass' : 'fail'}</span> }]} />
        </Card>
        <Card title="Edge cases and reply quality">
          <Table rows={lc.edges ?? []} empty="Run python -m scripts.live_check"
            cols={[{ h: 'Edge case', c: (e: any) => e.case },
              { h: '', c: (e: any) => <span className={`chip ${e.pass ? 'ok' : 'bad'}`}>{e.pass ? 'pass' : 'fail'}</span> }]} />
          {js && <p className="small">AI judge (Claude Haiku grading the replies, 1-10): accuracy <b>{js.avg_accuracy}</b>, no
            over-promising <b>{js.avg_no_overpromise}</b>, clarity <b>{js.avg_clarity}</b>; {js.pass_all_three_ge_8}/{js.judged} replies
            score 8+ on all three.</p>}
        </Card>
      </div>
      <Card title="Run history">
        <Table rows={t.history ?? []} cols={[{ h: 'When', c: (r: any) => when(r.at) }, { h: 'Run', c: (r: any) => r.kind.replace('_', ' ') },
          { h: 'Variant', c: (r: any) => r.label }, { h: 'Result', c: (r: any) => score(r) },
          { h: 'Version', c: (r: any) => <code>{r.version ?? '-'}</code> }]} />
      </Card>
    </>
  )
}
