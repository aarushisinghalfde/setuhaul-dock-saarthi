"""Capacity engine: feasibility rules, hold/confirm/release, expiry, approvals, swap, escalation, data audit."""
import json

import pytest

from capacity import engine, feasibility, repo, tiers
from common.clock import add_minutes


def offers_for(db, sid, now, **kw):
    return engine.offer(db, sid, f"sess-{sid}", now, **kw)


def active_claim_count(db):
    rows = db.query("SELECT slot_id, COUNT(*) n FROM slot_claims WHERE active = 1 GROUP BY slot_id HAVING COUNT(*) > 1")
    return len(rows)


# ------------------------------------------------------------------ seed / audit
def test_seed_regrids_lane_and_keeps_brief_tables(db):
    lane = db.query("SELECT slot_start_ts, slot_end_ts FROM appointment_slots WHERE slot_id LIKE 'SLOT-JAI-D4L-%' "
                    "ORDER BY slot_start_ts")
    assert [r["slot_start_ts"][11:16] for r in lane] == ["12:00", "12:30", "14:00", "15:30", "17:00", "18:30", "20:00"]
    assert lane[-1]["slot_end_ts"][11:16] == "21:30"
    # the 18 supplied tables still exist untouched (we only add tables)
    assert len(db.query("SELECT * FROM appointments")) == 20


@pytest.mark.parametrize("code,entity", [
    ("OVERWEIGHT_BOOKING", "SHP1014"), ("OVERWEIGHT_BOOKING", "SHP1005"),
    ("STALE_CONFIRMED", "SHP1006"), ("STALE_CONFIRMED", "SHP1017"),
    ("DOCK_EVENT_NOT_IN_SLOTS", "SLOT-JAI-030"), ("DRIVER_DOUBLE_TRIP", "SHP1016"),
    ("ETA_SOURCE_MISLABELLED", "SHP1009"), ("NOTIFICATION_NOT_DELIVERED", "OM004"),
    ("DEDUPE_KEY_REUSED", "EXC009"), ("LIVE_NO_BOOKING", "SHP1012"),
])
def test_data_audit_finds_planted_defects(db, code, entity):
    rows = db.query("SELECT entities FROM data_alerts WHERE code = :c", {"c": code})
    assert any(entity in json.loads(r["entities"]) for r in rows), f"{code} missing {entity}"


def test_no_double_claims_after_seed(db):
    assert active_claim_count(db) == 0


# ------------------------------------------------------------------ feasibility
def test_reefer_only_d5_and_heavy_only_d6(db, now):
    reefer = offers_for(db, "SHP1010", now)["offers"]
    heavy = offers_for(db, "SHP1016", now)["offers"]
    assert reefer and {o["dock_code"] for o in reefer} == {"D5"}
    assert heavy and {o["dock_code"] for o in heavy} == {"D6"}


def test_overweight_never_offered_on_small_dock(db, now):
    res = offers_for(db, "SHP1014", now)
    assert "D1" in res["context"]["rejected_docks"] and "D3" in res["context"]["rejected_docks"]
    assert all(o["dock_code"] not in ("D1", "D3") for o in res["offers"])


def test_start_after_eta_buffer_and_never_in_blocked_window(db, now):
    res = offers_for(db, "SHP1006", now)
    earliest = res["context"]["earliest_start"]
    assert earliest == "2026-08-04T11:30:00+05:30"  # 11:20 HIGH + 10 min gate-to-dock
    for o in res["offers"]:
        assert o["start"] >= earliest
        assert o["dock_code"] != "D3" or o["start"] >= "2026-08-04T13:00:00+05:30"  # D3 breakdown to 13:00


def test_overrun_pushes_next_start(db, now):
    # SHP1013 (pending, D2 11:00, 60 min) ends 12:00 + 10 changeover → next start on D2 is 12:10, not 12:00
    res = offers_for(db, "SHP1012", now)
    d2 = [o for o in res["offers"] if o["dock_code"] == "D2"]
    assert d2 and d2[0]["start"] == "2026-08-04T12:10:00+05:30"


def test_changeover_counted_once_and_unload_must_fit(db, now):
    # The 10-min changeover is added once, after the unload. The unload itself may not run past its block
    # (unload_overflow_min = 0): a 70-min unload on 60-min slots takes two slots and ends inside them.
    with db.tx() as t:
        t.run("UPDATE shipments SET expected_unload_min = 70 WHERE shipment_id = 'SHP1012'")
    with db.tx() as t:
        options, _ = feasibility.find_options(t, "SHP1012", now, None)
    assert options
    for o in options:
        unload = 70 if "reduced_capacity" not in o.flags else round(70 * 1.25)
        assert o.unload_end == add_minutes(o.start, unload) and o.unload_end <= o.end, o
        assert o.tail_end == add_minutes(o.unload_end, 10), o  # exactly one changeover
        if o.dock_code in ("D1", "D2", "D3"):  # 60-min slots
            assert len(o.slot_ids) >= 2, o


def test_changeover_spill_is_not_an_overrun_alert(db):
    # APT1004 is a 60-min unload in a 60-min slot: only the changeover spills, which is normal ("tight")
    rows = db.query("SELECT entities FROM data_alerts WHERE code = 'SLOT_OVERRUN'")
    flagged = {e for r in rows for e in json.loads(r["entities"])}
    assert "APT1004" not in flagged and "APT1007" not in flagged


def test_no_feasible_slot_escalates_tier3(db, now):
    res = offers_for(db, "SHP1015", now)  # reefer after D5 maintenance from 18:00
    assert res["offers"] == [] and res["tier"] == 3 and "no_feasible_option" in res["signals"]


def test_long_load_prefers_lane_or_heavy(db, now):
    best = offers_for(db, "SHP1014", now)["offers"][0]  # 75-min standard load
    assert best["dock_code"] == "D4" and best["lane"]


def test_latest_finish_filters(db, now):
    lf = "2026-08-04T13:30:00+05:30"  # THR002: must leave before 13:30
    res = offers_for(db, "SHP1012", now, latest_finish=lf)
    for o in res["offers"]:
        assert add_minutes(o["unload_end"], 10) <= lf


def test_after_hours_needs_approval(db, now):
    late = "2026-08-04T20:50:00+05:30"
    db.executescript("UPDATE scenario_clock SET pinned_at = '2026-08-04T20:50:00+05:30'")
    res = offers_for(db, "SHP1020", late)
    assert all(o["start"] >= late for o in res["offers"])
    assert any(o["approval_kind"] == "AFTER_HOURS" for o in res["offers"] if o["start"][11:16] > "21:00") or \
        all(o["start"][11:16] <= "21:00" for o in res["offers"])


def test_cancelled_shipment_refused(db, now):
    with pytest.raises(engine.EngineError):
        offers_for(db, "SHP1019", now)


# ------------------------------------------------------------------ hold / confirm / release
def test_hold_confirm_replaces_booking(db, now):
    o = offers_for(db, "SHP1006", now)["offers"][0]
    h = engine.hold(db, o["offer_id"], "sess-SHP1006", now)
    res = engine.confirm(db, h["hold_id"], "sess-SHP1006", add_minutes(now, 1))
    appt = res["appointment"]
    cur = db.query("SELECT * FROM appointments WHERE shipment_id = 'SHP1006' AND is_current = 1")
    assert len(cur) == 1 and cur[0]["appointment_id"] == appt["appointment_id"]
    assert cur[0]["appointment_status"] == "CONFIRMED" and cur[0]["replaced_appointment_id"] == "APT1006"
    old = db.query("SELECT appointment_status, is_current FROM appointments WHERE appointment_id = 'APT1006'")[0]
    assert old == {"appointment_status": "CANCELLED", "is_current": 0}
    # old D4 10:00 claim released, new claim held by the appointment
    assert not db.query("SELECT 1 FROM slot_claims WHERE holder_id = 'APT1006' AND active = 1")
    assert db.query("SELECT 1 FROM slot_claims WHERE holder_id = :a AND active = 1", {"a": appt["appointment_id"]})
    assert db.query("SELECT COUNT(*) n FROM notifications WHERE shipment_id = 'SHP1006'")[0]["n"] == 3
    assert db.query("SELECT COUNT(*) n FROM audit_log WHERE action = 'booking_confirmed'")[0]["n"] == 1
    assert active_claim_count(db) == 0


def test_second_driver_gets_slot_taken(db, now):
    # (the NORMAL truck is shown the slot first: a HIGH truck's cards would keep it from NORMAL ones; see
    #  tests/test_priority_hold_window.py)
    b = offers_for(db, "SHP1012", now)["offers"]
    a = [o for o in offers_for(db, "SHP1006", now)["offers"] if any(o["start"] == x["start"] and o["dock_code"] == x["dock_code"]
                                                                  for x in b)][0]
    b = [x for x in b if x["start"] == a["start"] and x["dock_code"] == a["dock_code"]][0]
    engine.hold(db, a["offer_id"], "sess-SHP1006", now)
    with pytest.raises(engine.SlotTaken):
        engine.hold(db, b["offer_id"], "sess-SHP1012", now)


def test_offer_ownership_and_supersede(db, now):
    o = offers_for(db, "SHP1006", now)["offers"][0]
    with pytest.raises(engine.Forbidden):
        engine.hold(db, o["offer_id"], "sess-someone-else", now)
    offers_for(db, "SHP1006", now)  # new search supersedes the first set
    with pytest.raises(engine.OfferExpired):
        engine.hold(db, o["offer_id"], "sess-SHP1006", now)


def test_hold_expires_lazily_and_frees_slot(db, now):
    a = offers_for(db, "SHP1006", now)["offers"][0]
    h = engine.hold(db, a["offer_id"], "sess-SHP1006", now)
    later = add_minutes(now, 3.5)  # driver hold is 180 s
    b = [o for o in offers_for(db, "SHP1012", later)["offers"] if o["start"] == a["start"] and o["dock_code"] == a["dock_code"]]
    assert b, "slot should be free again after the hold expired"
    with pytest.raises(engine.HoldExpired):
        engine.confirm(db, h["hold_id"], "sess-SHP1006", later)
    assert db.query("SELECT status FROM holds WHERE hold_id = :h", {"h": h["hold_id"]})[0]["status"] == "EXPIRED"


def test_release_frees_slot(db, now):
    a = offers_for(db, "SHP1006", now)["offers"][0]
    h = engine.hold(db, a["offer_id"], "sess-SHP1006", now)
    engine.release(db, h["hold_id"], "sess-SHP1006", now)
    assert not db.query("SELECT 1 FROM slot_claims WHERE holder_id = :h AND active = 1", {"h": h["hold_id"]})


def test_new_hold_replaces_previous_hold_same_shipment(db, now):
    offers = offers_for(db, "SHP1006", now)["offers"]
    h1 = engine.hold(db, offers[0]["offer_id"], "sess-SHP1006", now)
    engine.hold(db, offers[1]["offer_id"], "sess-SHP1006", now)
    assert db.query("SELECT status FROM holds WHERE hold_id = :h", {"h": h1["hold_id"]})[0]["status"] == "RELEASED"


# ------------------------------------------------------------------ approvals (tier 2)
def _approval_offer(db, now):
    for o in offers_for(db, "SHP1006", now)["offers"]:
        if o["approval_kind"]:
            return o
    pytest.skip("no tier-2 option in this snapshot")


def test_tier2_confirm_waits_for_approval_then_books(db, now):
    o = _approval_offer(db, now)
    h = engine.hold(db, o["offer_id"], "sess-SHP1006", now)
    pend = engine.confirm(db, h["hold_id"], "sess-SHP1006", now)["pending_approval"]
    assert pend["tier"] == 2
    with pytest.raises(engine.Forbidden):
        engine.decide(db, pend["approval_id"], "approve", "x", "driver", "ok", now)
    res = engine.decide(db, pend["approval_id"], "approve", "neha", "coordinator", "consignee agreed", add_minutes(now, 2))
    assert res["appointment"]["status"] == "CONFIRMED"


def test_tier2_reject_releases(db, now):
    o = _approval_offer(db, now)
    h = engine.hold(db, o["offer_id"], "sess-SHP1006", now)
    pend = engine.confirm(db, h["hold_id"], "sess-SHP1006", now)["pending_approval"]
    engine.decide(db, pend["approval_id"], "reject", "neha", "coordinator", "customer refuses late", now)
    assert not db.query("SELECT 1 FROM slot_claims WHERE holder_id = :h AND active = 1", {"h": h["hold_id"]})


def test_tier2_timeout_escalates_tier3(db, now):
    o = _approval_offer(db, now)
    h = engine.hold(db, o["offer_id"], "sess-SHP1006", now)
    engine.confirm(db, h["hold_id"], "sess-SHP1006", now)
    engine.sweep(db, add_minutes(now, 11))
    t = db.query("SELECT * FROM escalation_tickets WHERE shipment_id = 'SHP1006'")
    assert t and t[0]["reason_code"] == "approval_timeout" and t[0]["tier"] == 3


# ------------------------------------------------------------------ swap
def _book(db, sid, now, pick):
    """Setup helper: put a truck on a given slot. Approval is skipped here (an already-approved booking), because
    some setup slots sit past the customer-commitment window and would otherwise stop at a tier-2 approval."""
    offers = offers_for(db, sid, now)["offers"]
    o = pick(offers)
    h = engine.hold(db, o["offer_id"], f"sess-{sid}", now)
    return engine.confirm(db, h["hold_id"], f"sess-{sid}", now, skip_approval=True)["appointment"]["appointment_id"]


def test_swap_is_atomic_and_needs_approval(db, now):
    a = _book(db, "SHP1006", now, lambda os: [o for o in os if o["start"][11:16] == "13:00"][0])
    b = _book(db, "SHP1012", now, lambda os: [o for o in os if o["start"][11:16] == "14:00"][0])
    req = engine.request_swap(db, a, b, "planner", now, "SHP1012 must leave by 13:30")
    assert db.query("SELECT status FROM approvals WHERE approval_id = :a", {"a": req["approval_id"]})[0]["status"] == "PENDING"
    res = engine.decide(db, req["approval_id"], "approve", "neha", "coordinator", "agreed with both drivers", now)
    assert set(res["swapped"]) == {"SHP1006", "SHP1012"}
    for sid in ("SHP1006", "SHP1012"):
        assert len(db.query("SELECT 1 FROM appointments WHERE shipment_id = :s AND is_current = 1", {"s": sid})) == 1
    assert active_claim_count(db) == 0


def test_infeasible_swap_refused(db, now):
    a = _book(db, "SHP1012", now, lambda os: os[0])
    with pytest.raises(engine.EngineError, match="cannot reach"):
        engine.request_swap(db, a, "APT1020", "planner", now, "x")


# ------------------------------------------------------------------ tiers
def test_tiers_highest_wins():
    assert tiers.classify({"tight_booking", "after_hours_start"})[0] == 2
    assert tiers.classify({"after_hours_start", "safety"})[0] == 3
    assert tiers.classify(set())[0] == 0


@pytest.mark.parametrize("text", ["minor accident near toll", "मेरा एक्सीडेंट हो गया", "ਹਾਦਸਾ ਹੋ ਗਿਆ", "bahut neend aa rahi hai"])
def test_safety_lexicon_multilingual(text):
    assert "safety" in tiers.lexicon_hits(text)


def test_penalty_lexicon():
    assert "penalty_or_compensation" in tiers.lexicon_hits("who pays the detention charge?")


def test_escalation_dedupes(db, now):
    a = engine.open_ticket(db, "SHP1015", "no_feasible_option", {"x": 1}, now)
    b = engine.open_ticket(db, "SHP1015", "no_feasible_option", {"x": 2}, now)
    assert a == b


def test_eta_precedence_ops_override(db, now):
    db.executescript("""INSERT INTO eta_updates (eta_update_id, shipment_id, source_type, declared_eta_ts, confidence_code,
                        created_at) VALUES ('ETAX', 'SHP1006', 'OPERATIONS_OVERRIDE', '2026-08-04T12:30:00+05:30', 'HIGH',
                        '2026-08-04T09:00:00+05:30')""")
    with db.tx() as t:
        e = repo.latest_eta(t, "SHP1006")
    assert e["source"] == "OPERATIONS_OVERRIDE" and e["at"].endswith("12:30:00+05:30")


def test_compatible_rules():
    fac = {"heavy_kg": 25000}
    std = {"dock_type": "STANDARD", "supports_refrigerated": 0, "max_vehicle_weight_kg": 20000, "dock_code": "D1"}
    load = {"temperature_control_required": 0, "required_dock_type": "STANDARD", "load_weight_kg": 21000}
    assert not feasibility.compatible(std, load, fac)[0]


def test_evidence_queries_clean_after_bookings(db, now):
    from scripts import evidence

    for sid in ("SHP1006", "SHP1012", "SHP1014", "SHP1016"):
        o = offers_for(db, sid, now)["offers"][0]
        h = engine.hold(db, o["offer_id"], f"sess-{sid}", now)
        engine.confirm(db, h["hold_id"], f"sess-{sid}", now)
    assert {k: v for k, v in evidence.run(db).items() if v} == {}


def test_confirm_rechecks_dock_events(db, now):
    o = offers_for(db, "SHP1006", now)["offers"][0]
    h = engine.hold(db, o["offer_id"], "sess-SHP1006", now)
    db.executescript(f"""INSERT INTO dock_status_events (dock_event_id, dock_id, event_type, event_start_ts, event_end_ts,
        reason, created_at) VALUES ('DEVTX', '{o["dock_id"]}', 'BREAKDOWN', '{now}', NULL, 'leveller', '{now}')""")
    with pytest.raises(engine.SlotTaken, match="unavailable"):
        engine.confirm(db, h["hold_id"], "sess-SHP1006", now)
    assert not db.query("SELECT 1 FROM slot_claims WHERE holder_id = :h AND active = 1", {"h": h["hold_id"]})
