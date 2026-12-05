"""Priority hold window: when a CRITICAL and a LOW truck want the same slot, the CRITICAL load gets it, without
wasting dock time. The unique claim index still makes a double booking impossible either way."""
import json

import pytest

from capacity import engine
from gateway import service

LOW = {"driver_id": "DRV001", "shipment_id": "SHP1017"}        # LOW priority
CRIT = {"driver_id": "DRV014", "shipment_id": "SHP1014"}       # CRITICAL
NORMAL = {"driver_id": "DRV013", "shipment_id": "SHP1013"}     # NORMAL


def _slots(db, offer_id):
    return set(json.loads(db.query("SELECT slot_ids FROM offers WHERE offer_id = :o", {"o": offer_id})[0]["slot_ids"]))


def _cards(db, c, now, k=10):
    return engine.offer(db, c["shipment_id"], f"{c['driver_id']}:{c['shipment_id']}", now, k=k)["offers"]


def _shared(db, low_cards, crit_cards):
    """A LOW card whose slot is also on the CRITICAL truck's cards."""
    crit_slots = set().union(*(_slots(db, o["offer_id"]) for o in crit_cards))
    return next(o for o in low_cards if _slots(db, o["offer_id"]) & crit_slots)


def test_low_priority_cannot_take_a_slot_shown_to_a_critical_load(db, now):
    low_cards = _cards(db, LOW, now)                      # LOW sees the slot first
    crit_cards = _cards(db, CRIT, now)                    # then the CRITICAL truck is shown it too
    shared = _shared(db, low_cards, crit_cards)
    with pytest.raises(engine.SlotTaken) as e:
        service.tap_hold(db, LOW, shared["offer_id"])
    assert e.value.extra["reason"] == "priority" and "higher-priority" in e.value.extra["text"]
    assert not any(_slots(db, o["offer_id"]) & _slots(db, shared["offer_id"]) for o in e.value.extra["offers"] or [])
    assert db.query("SELECT 1 FROM audit_log WHERE action = 'priority_protected' AND entity = 'SHP1017'")
    # the CRITICAL truck can take it
    crit_same = next(o for o in crit_cards if _slots(db, o["offer_id"]) & _slots(db, shared["offer_id"]))
    assert service.tap_hold(db, CRIT, crit_same["offer_id"])["hold"]["hold_id"]


def test_new_cards_for_the_lower_priority_truck_skip_protected_slots(db, now):
    crit_cards = _cards(db, CRIT, now)
    protected = set().union(*(_slots(db, o["offer_id"]) for o in crit_cards))
    low_cards = _cards(db, LOW, now)
    assert low_cards and not any(_slots(db, o["offer_id"]) & protected for o in low_cards)


def test_protection_ends_when_the_critical_truck_holds_something(db, now):
    low_cards = _cards(db, LOW, now)
    crit_cards = _cards(db, CRIT, now)
    shared = _shared(db, low_cards, crit_cards)
    other = next(o for o in crit_cards if not (_slots(db, o["offer_id"]) & _slots(db, shared["offer_id"])))
    service.tap_hold(db, CRIT, other["offer_id"])         # CRITICAL picked a different slot
    assert service.tap_hold(db, LOW, shared["offer_id"])["hold"]["hold_id"]


def test_protection_lapses_after_the_window_so_no_slot_is_wasted(db, now):
    low_cards = _cards(db, LOW, now)
    crit_cards = _cards(db, CRIT, now)
    shared = _shared(db, low_cards, crit_cards)
    later = "2026-08-04T10:16:30+05:30"                   # > 60 s after the CRITICAL truck was shown it
    with db.tx() as t:
        assert not (set(engine.protected_slots(t, "SHP1017", later)) & _slots(db, shared["offer_id"]))
    h = engine.hold(db, shared["offer_id"], "DRV001:SHP1017", later)
    assert h["hold_id"]


def test_equal_or_lower_priority_does_not_block(db, now):
    crit_cards = _cards(db, CRIT, now)
    with db.tx() as t:
        assert engine.protected_slots(t, "SHP1014", now) == {}           # nothing outranks CRITICAL
    normal_cards = _cards(db, NORMAL, now)
    with db.tx() as t:
        prot = engine.protected_slots(t, "SHP1013", now)
    assert prot and all(p["priority"] == "CRITICAL" for p in prot.values())
    assert crit_cards and normal_cards


def test_still_exactly_one_winner_when_two_critical_loads_race(db, now):
    a = _cards(db, CRIT, now)
    b = _cards(db, {"driver_id": "DRV009", "shipment_id": "SHP1009"}, now)   # also CRITICAL
    shared = next(((x, y) for x in a for y in b if _slots(db, x["offer_id"]) & _slots(db, y["offer_id"])), None)
    if shared is None:
        pytest.skip("no common slot for the two CRITICAL loads in this seed")
    x, y = shared
    engine.hold(db, x["offer_id"], "DRV014:SHP1014", now)
    with pytest.raises(engine.SlotTaken):
        engine.hold(db, y["offer_id"], "DRV009:SHP1009", now)


def test_console_counts_priority_protections(db, now):
    low_cards = _cards(db, LOW, now)
    crit_cards = _cards(db, CRIT, now)
    with pytest.raises(engine.SlotTaken):
        service.tap_hold(db, LOW, _shared(db, low_cards, crit_cards)["offer_id"])
    assert service.ops_breakdown(db)["priority_protections"] == 1
