"""Driver corrects their arrival time after a delay, and the 'Request a call' promise (demo prep, Dec 2026)."""
from agent.runtime import handle_message
from capacity import engine
from gateway import service


def turn(db, now, driver, shipment, text):
    return handle_message(db, driver, shipment, text, now, force_rules=True)


def _rebook_later(db, now):
    """SHP1013 (D2 11:00-12:00, 60 min unload) is late, then confirms a later slot."""
    r = turn(db, now, "DRV013", "SHP1013", "Running late, reaching 11:40")
    assert r["branch"] == "offer" and r["offers"]
    o = next(x for x in r["offers"] if x["start"] >= "2026-08-04T12:00:00+05:30")   # a slot after the original one
    h = engine.hold(db, o["offer_id"], "DRV013:SHP1013", now)
    engine.confirm(db, h["hold_id"], "DRV013:SHP1013", now)
    appt = db.query("""SELECT s.slot_start_ts FROM appointments a JOIN appointment_slots s ON s.slot_id = a.slot_id
                       WHERE a.shipment_id = 'SHP1013' AND a.is_current = 1""")[0]
    assert appt["slot_start_ts"] > "2026-08-04T11:00:00+05:30"
    return appt


def test_eta_within_current_slot_keeps_the_booking(db, now):
    r = turn(db, now, "DRV013", "SHP1013", "Running a bit late, reaching 10:45")
    assert r["reply_key"] == "keep_slot" and not r["offers"]
    assert "D2" in r["reply"] and "11:00" in r["reply"]


def test_earlier_eta_after_rebook_offers_only_the_original_slot_if_free(db, now):
    _rebook_later(db, now)
    r = turn(db, "2026-08-04T10:20:00+05:30", "DRV013", "SHP1013", "Traffic cleared, I can reach 10:45 now")
    assert r["reply_key"] == "restore_original"
    assert len(r["offers"]) == 1 and r["offers"][0]["dock_code"] == "D2"
    assert r["offers"][0]["start"][11:16] == "11:00"
    # typing never books: still on the later slot until the driver taps Hold + Confirm
    cur = db.query("""SELECT s.slot_start_ts FROM appointments a JOIN appointment_slots s ON s.slot_id = a.slot_id
                      WHERE a.shipment_id = 'SHP1013' AND a.is_current = 1""")[0]
    assert cur["slot_start_ts"] > "2026-08-04T11:00:00+05:30"


def test_earlier_eta_after_rebook_keeps_new_booking_if_original_was_taken(db, now):
    _rebook_later(db, now)
    slot = db.query("""SELECT a.slot_id FROM appointments a WHERE a.shipment_id = 'SHP1013'
                       AND a.cancellation_reason = 'Rescheduled via DockSaarthi'""")[0]["slot_id"]
    with db.tx() as t:  # another truck takes the freed 11:00 slot
        engine._claim(t, [slot], "HOLD", "HLD-OTHER", "SHP1012", "2026-08-04T11:00:00+05:30",
                      "2026-08-04T11:55:00+05:30", now)
    r = turn(db, "2026-08-04T10:20:00+05:30", "DRV013", "SHP1013", "Traffic cleared, I can reach 10:45 now")
    assert r["reply_key"] == "original_taken" and not r["offers"]
    assert "11:00" in r["reply"]


def test_callback_sla_is_15_min_for_priority_loads_and_30_for_others(db, now):
    high = service.callback(db, {"driver_id": "DRV010", "shipment_id": "SHP1010"})        # HIGH
    normal = service.callback(db, {"driver_id": "DRV013", "shipment_id": "SHP1013"})      # NORMAL
    assert high["sla_due"][11:16] == "10:30" and high["minutes_left"] == 15 and "15 minutes" in high["text"]
    assert normal["sla_due"][11:16] == "10:45" and normal["minutes_left"] == 30
    assert "desk" not in high and not high["overdue"]
    again = service.callback(db, {"driver_id": "DRV010", "shipment_id": "SHP1010"})
    assert again["existing"] and again["ticket_id"] == high["ticket_id"]                  # same promise, no new ticket


def test_after_the_promised_time_the_driver_gets_the_desk_number(db, now):
    c = {"driver_id": "DRV010", "shipment_id": "SHP1010"}
    first = service.callback(db, c)
    late = "2026-08-04T10:31:00+05:30"
    st = service.callback_status(db, c, late)
    assert st["overdue"] and st["desk"]["phone"]
    r = turn(db, late, "DRV010", "SHP1010", "please call me")
    assert r["reply_key"] == "callback_overdue" and st["desk"]["phone"] in r["reply"]
    assert first["ticket_id"] in r["reply"]
    # chat keeps working normally after the promise has lapsed
    r2 = turn(db, late, "DRV010", "SHP1010", "what is my slot")
    assert r2["branch"] == "status"


def test_shortest_wait_is_offered_first(db, now):
    """'Minimum to no waiting': a 20-30 min wait on two slots ranks above an 80 min wait on one (5 Dec fix)."""
    r = turn(db, now, "DRV013", "SHP1013", "Running late due to traffic, reaching around 11:40")
    waits = [o["wait_min"] for o in r["offers"]]
    assert waits and waits[0] == min(waits)


def test_every_offered_card_can_be_held(db, now):
    r = turn(db, now, "DRV013", "SHP1013", "Running late, reaching 11:40")
    for o in r["offers"]:
        h = engine.hold(db, o["offer_id"], "DRV013:SHP1013", now)
        engine.release(db, h["hold_id"], "DRV013:SHP1013", now)
