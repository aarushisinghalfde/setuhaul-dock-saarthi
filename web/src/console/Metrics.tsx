// Metrics: the brief's 9 measures, pass/fail gates, scheduling-tool replay, our own models. Engineering (admin).
import { useEffect, useState } from 'react'
import { ApiError, get, post } from '../lib/api'
import { Bars, Card, ErrorNote, Note, StatStrip, Table, Tile } from '../ui/kit'

export default function Metrics() {
  const [m, setM] = useState<any>(null)
  useEffect(() => { get('/api/console/metrics').then(setM) }, [])
  if (!m) return <p className="muted">Loading…</p>
  const ms = m.measures ?? {}
  if (!Object.keys(ms).length) return <Note>Run <code>python -m scenarios.run</code> to fill the measures.</Note>
  const rp = m.replay ?? {}
  return (
    <div className="grid">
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
