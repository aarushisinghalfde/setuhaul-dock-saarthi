"""Integrity proof (brief deliverable 5): many drivers tap the same slot at the same moment.

Positive: exactly one hold wins, every other caller gets SLOT_TAKEN, and no slot has two active claims.
Negative control: with the unique claim index dropped, the same race double-books, which proves the test
would catch a broken guarantee (a test that cannot fail proves nothing)."""
import json
import multiprocessing as mp

import pytest

from capacity import engine
from common.db import DB

NOW = "2026-08-04T10:15:00+05:30"
SLOT_START = "2026-08-04T13:00:00+05:30"


def _make_contenders(db: DB, n: int) -> list[tuple[str, str]]:
    """n synthetic copies of SHP1012 (same load, different trucks), each with an offer for D1 13:00."""
    out = []
    with db.tx() as t:
        base = t.one("SELECT * FROM shipments WHERE shipment_id = 'SHP1012'")
        for i in range(n):
            sid = f"SHPR{i:03d}"
            row = {**base, "shipment_id": sid, "order_reference": f"ORD-RACE-{i:03d}"}
            cols = ",".join(row)
            t.run(f"INSERT INTO shipments ({cols}) VALUES ({','.join(':' + c for c in row)})", row)
    for i in range(n):
        sid = f"SHPR{i:03d}"
        res = engine.offer(db, sid, f"race-{sid}", NOW, k=10)
        o = [x for x in res["offers"] if x["dock_code"] == "D1" and x["start"] == SLOT_START]
        assert o, f"no D1 13:00 offer for {sid}: {[(x['dock_code'], x['start']) for x in res['offers']]}"
        out.append((o[0]["offer_id"], f"race-{sid}"))
    return out


def _worker(url, offer_id, session, barrier, q):
    db = DB(url)
    barrier.wait()
    try:
        h = engine.hold(db, offer_id, session, NOW)
        q.put(("ok", h["hold_id"]))
    except engine.SlotTaken:
        q.put(("taken", None))
    except Exception as e:  # noqa: BLE001 - report anything unexpected
        q.put(("error", repr(e)))


def _race(db: DB, contenders):
    ctx = mp.get_context("fork" if "fork" in mp.get_all_start_methods() else "spawn")
    barrier, q = ctx.Barrier(len(contenders)), ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(db.url, o, s, barrier, q)) for o, s in contenders]
    for p in procs:
        p.start()
    results = [q.get(timeout=120) for _ in procs]
    for p in procs:
        p.join(timeout=60)
    return results


def _double_claimed(db: DB) -> int:
    return len(db.query("SELECT slot_id FROM slot_claims WHERE active = 1 GROUP BY slot_id HAVING COUNT(*) > 1"))


@pytest.mark.parametrize("n", [10, 50])
def test_race_exactly_one_winner(db, n):
    contenders = _make_contenders(db, n)
    results = _race(db, contenders)
    kinds = [k for k, _ in results]
    assert kinds.count("error") == 0, results
    assert kinds.count("ok") == 1 and kinds.count("taken") == n - 1
    assert _double_claimed(db) == 0
    _write_evidence(f"race_{n}", n, kinds, _double_claimed(db))


def test_race_negative_control_detects_double_booking(db):
    db.executescript("DROP INDEX ux_one_active_claim_per_slot")
    contenders = _make_contenders(db, 10)
    results = _race(db, contenders)
    kinds = [k for k, _ in results]
    assert kinds.count("ok") > 1, "without the unique index the race must double-book"
    assert _double_claimed(db) >= 1
    _write_evidence("race_negative_control", 10, kinds, _double_claimed(db), "sqlite, unique claim index DROPPED")


def test_double_tap_confirm_books_once(db):
    sid = "SHP1006"
    o = engine.offer(db, sid, "s1", NOW)["offers"][0]
    h = engine.hold(db, o["offer_id"], "s1", NOW)
    engine.confirm(db, h["hold_id"], "s1", NOW)
    with pytest.raises(engine.HoldExpired):
        engine.confirm(db, h["hold_id"], "s1", NOW)
    assert len(db.query("SELECT 1 FROM appointments WHERE shipment_id = :s AND is_current = 1", {"s": sid})) == 1


def _write_evidence(name, n, kinds, doubles, engine_note="sqlite (BEGIN IMMEDIATE + unique partial index)"):
    from common.settings import results_dir

    path = results_dir() / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"contenders": n, "winners": kinds.count("ok"), "slot_taken": kinds.count("taken"),
                                "errors": kinds.count("error"), "double_claimed_slots": doubles,
                                "engine": engine_note}, indent=2), encoding="utf-8")
