"""Contention batch allocator (LOOP 05) and the replay that compares policies (brief p.10).

Policies
- `fcfs`   : baseline — requests in arrival order, each takes its earliest feasible start (no score).
- `greedy` : DockSaarthi default — priority class, then planning ETA, then arrival; each takes its
             best-scored option (transparent score in config/scoring.yaml) against what earlier picks claimed.
- `cpsat`  : OR-Tools CP-SAT over pre-computed candidate blocks (brief's job-shop mapping), 2 s limit,
             falls back to greedy if OR-Tools is missing, times out or finds nothing.

`simulate()` runs a policy inside a transaction and rolls it back, so the replay uses the real feasibility
rules and claims but never changes the database. `allocate_batch()` is the live path: it decides the order and
returns which offer each driver should be shown first; the driver still taps hold/confirm.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from capacity import engine, feasibility, ranking, repo
from common.clock import minutes_between
from common.config import load

PRIO = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
PRIO_WEIGHT = {"CRITICAL": 4.0, "HIGH": 2.0, "NORMAL": 1.0, "LOW": 0.5}


@dataclass
class Request:
    shipment_id: str
    requested_at: str
    latest_finish: str | None = None


@dataclass
class Pick:
    shipment_id: str
    priority: str
    option: feasibility.Option | None
    earliest: str


@dataclass
class Result:
    policy: str
    picks: list[Pick]
    solve_ms: float
    note: str = ""
    metrics: dict = field(default_factory=dict)


class _Rollback(Exception):
    pass


def _claim_option(t, o: feasibility.Option, now: str):
    engine._claim(t, o.slot_ids, "HOLD", f"SIM-{o.shipment_id}", o.shipment_id, o.start, o.tail_end, now)


def _order(t, reqs: list[Request], now: str, policy: str) -> list[tuple[Request, dict, str]]:
    sc = load("scoring")
    rows = []
    for r in reqs:
        s = repo.shipment(t, r.shipment_id)
        fac = repo.facility(t, s["destination_facility_id"])
        earliest = repo.planning_eta(s, sc["eta_confidence_buffer_min"], now, int(fac["gate_to_dock_min"]))
        rows.append((r, s, earliest))
    if policy == "fcfs":
        rows.sort(key=lambda x: (x[0].requested_at, x[0].shipment_id))
    else:
        rows.sort(key=lambda x: (PRIO.get(x[1]["priority_code"], 2), x[2], x[0].requested_at))
    return rows


def _release_own(t, sid: str):
    """In a simulation the requester's current booking is given up (it is being rescheduled)."""
    appt = repo.current_appointment(t, sid)
    if appt:
        engine._release_claims(t, "APPOINTMENT", appt["appointment_id"])


def _key(picks: list[Pick]) -> tuple:
    m = metrics(picks)
    return (m["unserved_high_priority"], m["unserved"], m["priority_weighted_wait"], m["idle_dock_min"])


def _run_sequential(t, reqs, now, policy, max_repairs: int = 3) -> list[Pick]:
    """fcfs: one pass in arrival order. greedy: priority pass, then up to `max_repairs` repair passes that move
    an unserved truck to the front; a pass is kept only if it is strictly better (fewer unserved high-priority,
    then fewer unserved, then lower priority-weighted wait). Each pass runs in a savepoint and is undone."""
    ordered = _order(t, reqs, now, policy)
    for r, _s, _e in ordered:
        _release_own(t, r.shipment_id)
    best = _pass(t, ordered, now, policy, commit=False)
    if policy != "fcfs":
        for _ in range(max_repairs):
            lost = [i for i, p in enumerate(best[1]) if p.option is None]
            if not lost:
                break
            trial_order = [best[0][lost[0]]] + [x for i, x in enumerate(best[0]) if i != lost[0]]
            trial = _pass(t, trial_order, now, policy, commit=False)
            if _key(trial[1]) < _key(best[1]):
                best = trial
            else:
                break
    return _pass(t, best[0], now, policy, commit=True)[1]


def _pass(t, ordered, now, policy, commit: bool):
    if not commit:
        t.run("SAVEPOINT alloc_pass")
    try:
        return ordered, _one_pass(t, ordered, now, policy)
    finally:
        if not commit:
            t.run("ROLLBACK TO SAVEPOINT alloc_pass")
            t.run("RELEASE SAVEPOINT alloc_pass")


def _one_pass(t, ordered, now, policy) -> list[Pick]:
    picks = []
    for r, s, earliest in ordered:
        opts, ctx = feasibility.find_options(t, r.shipment_id, now, r.latest_finish)
        if policy == "fcfs":
            opts.sort(key=lambda o: (o.start, o.dock_code))
            best = opts[0] if opts else None
        else:
            ranked = ranking.rank(opts, ctx["long_load"], k=1)
            best = ranked[0] if ranked else None
        if best:
            _claim_option(t, best, now)
        picks.append(Pick(r.shipment_id, s["priority_code"], best, earliest))
    return picks


def _run_cpsat(t, reqs, now, time_limit_s: float = 2.0) -> tuple[list[Pick], str]:
    try:
        from ortools.sat.python import cp_model  # optional dependency
    except ImportError:
        return _run_sequential(t, reqs, now, "greedy"), "ortools not installed: greedy fallback"
    ordered = _order(t, reqs, now, "greedy")
    for r, _s, _e in ordered:
        _release_own(t, r.shipment_id)
    cands: dict[str, list[feasibility.Option]] = {}
    meta = {}
    for r, s, earliest in ordered:
        opts, ctx = feasibility.find_options(t, r.shipment_id, now, r.latest_finish)
        for o in opts:
            o.score = ranking.score(o, ctx["long_load"])
        cands[r.shipment_id] = opts
        meta[r.shipment_id] = (s, earliest)
    m = cp_model.CpModel()
    x = {(sid, i): m.NewBoolVar(f"x_{sid}_{i}") for sid, opts in cands.items() for i in range(len(opts))}
    served = {sid: m.NewBoolVar(f"served_{sid}") for sid in cands}
    for sid, opts in cands.items():
        m.Add(sum(x[sid, i] for i in range(len(opts))) == served[sid])
    flat = [(sid, i, o) for sid, opts in cands.items() for i, o in enumerate(opts)]
    # no two chosen blocks may overlap on a dock (interval incl. changeover tail), nor share a slot
    for a in range(len(flat)):
        sa, ia, oa = flat[a]
        for b in range(a + 1, len(flat)):
            sb, ib, ob = flat[b]
            if sa == sb or oa.dock_id != ob.dock_id:
                continue
            if set(oa.slot_ids) & set(ob.slot_ids) or (oa.start < ob.tail_end and ob.start < oa.tail_end):
                m.AddBoolOr([x[sa, ia].Not(), x[sb, ib].Not()])
    big = 10_000
    obj = []
    for sid, opts in cands.items():
        w = PRIO_WEIGHT.get(meta[sid][0]["priority_code"], 1.0)
        obj.append(int(big * w) * (1 - served[sid]))
        for i, o in enumerate(opts):
            obj.append(int(round(o.score * w * 10)) * x[sid, i])
    m.Minimize(sum(obj))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_workers = 8
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return _run_sequential(t, reqs, now, "greedy"), f"cp-sat status {solver.StatusName(status)}: greedy fallback"
    picks = []
    for r, s, earliest in ordered:
        chosen = None
        for i, o in enumerate(cands[r.shipment_id]):
            if solver.Value(x[r.shipment_id, i]):
                chosen = o
                _claim_option(t, o, now)
        picks.append(Pick(r.shipment_id, s["priority_code"], chosen, earliest))
    return picks, f"cp-sat {solver.StatusName(status)} obj={solver.ObjectiveValue():.0f}"


def simulate(db, reqs: list[Request], now: str, policy: str) -> Result:
    holder: dict = {}
    t0 = time.perf_counter()
    try:
        with db.tx() as t:
            engine.expire_due(t, now)
            if policy == "cpsat":
                picks, note = _run_cpsat(t, reqs, now)
            else:
                picks, note = _run_sequential(t, reqs, now, policy), ""
            holder["res"] = Result(policy, picks, (time.perf_counter() - t0) * 1000, note)
            raise _Rollback
    except _Rollback:
        pass
    res = holder["res"]
    res.metrics = metrics(res.picks)
    return res


def metrics(picks: list[Pick]) -> dict:
    served = [p for p in picks if p.option]
    waits = [p.option.wait_min for p in served]
    wwait = sum(p.option.wait_min * PRIO_WEIGHT.get(p.priority, 1) for p in served)
    hi = [p for p in picks if p.priority in ("CRITICAL", "HIGH")]
    return {
        "requests": len(picks), "served": len(served), "unserved": len(picks) - len(served),
        "unserved_high_priority": sum(1 for p in hi if not p.option),
        "avg_wait_min": round(sum(waits) / len(waits), 1) if waits else None,
        "max_wait_min": round(max(waits), 1) if waits else None,
        "priority_weighted_wait": round(wwait, 1),
        "needs_approval": sum(1 for p in served if p.option.needs_approval),
        "lane_used_by_normal": sum(1 for p in served if "lane_used_by_normal_load" in p.option.flags),
        "idle_dock_min": round(sum(max(0.0, minutes_between(p.option.tail_end, p.option.end)) for p in served), 1),
        "critical_wait_min": round(sum(p.option.wait_min for p in served if p.priority == "CRITICAL"), 1),
    }


def replay(db, reqs: list[Request], now: str, policies=("fcfs", "greedy", "cpsat")) -> dict:
    out = {}
    for pol in policies:
        r = simulate(db, reqs, now, pol)
        out[pol] = {"metrics": r.metrics, "solve_ms": round(r.solve_ms, 1), "note": r.note,
                    "picks": [{"shipment_id": p.shipment_id, "priority": p.priority,
                               "dock": p.option.dock_code if p.option else None,
                               "start": p.option.start[11:16] if p.option else None,
                               "wait_min": round(p.option.wait_min) if p.option else None} for p in r.picks]}
    return out


def allocate_batch(db, reqs: list[Request], now: str, policy: str = "greedy") -> dict[str, dict | None]:
    """Live contention tick: the planner's view of who should get which block (logged for the console). Live
    enforcement of priority is the priority hold window in capacity/engine.py (protected_slots): a slot shown to a
    higher-priority truck is kept from lower-priority ones for a few minutes; the unique claim decides the rest."""
    res = simulate(db, reqs, now, policy)
    return {p.shipment_id: ({"dock_id": p.option.dock_id, "start": p.option.start, "slot_ids": p.option.slot_ids}
                            if p.option else None) for p in res.picks}
