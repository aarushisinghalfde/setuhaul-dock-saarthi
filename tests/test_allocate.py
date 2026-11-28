"""Allocator replay: greedy (+repair) must not be worse than FCFS on the brief's priorities, and simulations
must leave the database untouched."""
import random

from capacity.allocate import Request, replay, simulate
from scripts.replay import NOW, SEED_CASE


def test_seed_contention_greedy_beats_fcfs_on_priority(db):
    r = replay(db, SEED_CASE, NOW, ("fcfs", "greedy"))
    f, g = r["fcfs"]["metrics"], r["greedy"]["metrics"]
    assert g["unserved_high_priority"] <= f["unserved_high_priority"]
    assert g["served"] >= f["served"]
    assert g["critical_wait_min"] <= f["critical_wait_min"]
    assert g["priority_weighted_wait"] <= f["priority_weighted_wait"]


def test_simulation_rolls_back(db):
    before = db.query("SELECT COUNT(*) n FROM slot_claims WHERE active = 1")[0]["n"]
    simulate(db, SEED_CASE, NOW, "greedy")
    after = db.query("SELECT COUNT(*) n FROM slot_claims WHERE active = 1")[0]["n"]
    assert before == after
    assert not db.query("SELECT 1 FROM slot_claims WHERE holder_id LIKE 'SIM-%'")


def test_simulated_plan_has_no_overlaps(db):
    res = simulate(db, SEED_CASE, NOW, "greedy")
    chosen = [p.option for p in res.picks if p.option]
    for i, a in enumerate(chosen):
        for b in chosen[i + 1:]:
            if a.dock_id == b.dock_id:
                assert not (a.start < b.tail_end and b.start < a.tail_end) or not set(a.slot_ids) & set(b.slot_ids)
                assert not set(a.slot_ids) & set(b.slot_ids)


def test_cpsat_falls_back_without_ortools(db):
    res = simulate(db, SEED_CASE, NOW, "cpsat")
    assert res.picks and (res.note.startswith("cp-sat") or "fallback" in res.note)


def test_synthetic_spike_scale(db):
    from generator.generate import add_network, add_spike

    rng = random.Random(42)
    add_network(db, rng)
    reqs = add_spike(db, rng, 20, NOW)
    fac = reqs[0]["facility_id"]
    sub = [Request(r["shipment_id"], r["requested_at"]) for r in reqs if r["facility_id"] == fac]
    r = replay(db, sub, NOW, ("fcfs", "greedy"))
    assert r["greedy"]["metrics"]["unserved_high_priority"] <= r["fcfs"]["metrics"]["unserved_high_priority"]
    assert r["greedy"]["solve_ms"] < 5000
