"""Data audit: detect the snapshot's planted defects at runtime and raise data alerts (discovery §1.6).
Each check is one SQL query (shown in the console and reproduced by `scripts/evidence.py`). Alerts are
upserted by (code, entities), so re-running is idempotent. We guard against bad data; we do not rewrite it."""
from __future__ import annotations

import hashlib
import json

from capacity import repo
from common.clock import add_minutes

ACTIVE = repo.ACTIVE_APPT

CHECKS: dict[str, dict] = {
    "OVERWEIGHT_BOOKING": {
        "severity": "HIGH", "action": "Excluded from that dock in feasibility; rebook on a dock that can take the weight.",
        "sql": f"""SELECT a.appointment_id, a.shipment_id, d.dock_code, s.load_weight_kg, d.max_vehicle_weight_kg
                   FROM appointments a JOIN shipments s USING (shipment_id)
                   JOIN appointment_slots sl ON sl.slot_id = a.slot_id JOIN docks d ON d.dock_id = sl.dock_id
                   WHERE a.is_current = 1 AND a.appointment_status IN {ACTIVE!r}
                     AND s.load_weight_kg > d.max_vehicle_weight_kg""",
        "entities": ("appointment_id", "shipment_id"),
        "detail": "{shipment_id} ({load_weight_kg} kg) is booked on {dock_code} (max {max_vehicle_weight_kg} kg)"},
    "SLOT_OVERRUN": {
        "severity": "MEDIUM", "action": "The overrun tail is claimed in the next slot or shown as a conflict; "
                                        "later starts on that dock are pushed past the tail.",
        "sql": f"""SELECT a.appointment_id, a.shipment_id, d.dock_code, s.expected_unload_min,
                          sl.slot_start_ts, sl.slot_end_ts
                   FROM appointments a JOIN shipments s USING (shipment_id)
                   JOIN appointment_slots sl ON sl.slot_id = a.slot_id JOIN docks d ON d.dock_id = sl.dock_id
                   WHERE a.is_current = 1 AND a.appointment_status IN {ACTIVE!r}""",
        "entities": ("appointment_id",), "post": "overrun",
        "detail": "{shipment_id} needs {expected_unload_min} min to unload in a {slot_min}-min slot on {dock_code}"},
    "STALE_CONFIRMED": {
        "severity": "HIGH", "action": "Treated as at risk: the driver is asked to rebook; the slot is not counted as safe.",
        "sql": f"""SELECT a.appointment_id, a.shipment_id, sl.slot_start_ts, d.dock_code
                   FROM appointments a JOIN appointment_slots sl ON sl.slot_id = a.slot_id
                   JOIN docks d ON d.dock_id = sl.dock_id
                   WHERE a.is_current = 1 AND a.appointment_status IN {ACTIVE!r}""",
        "entities": ("appointment_id", "shipment_id"), "post": "stale",
        "detail": "{shipment_id} has ETA {eta} after its {slot_start} slot on {dock_code} but is still {status}"},
    "DOCK_EVENT_NOT_IN_SLOTS": {
        "severity": "HIGH", "action": "Feasibility checks dock events directly, so the slot is never offered.",
        "sql": """SELECT sl.slot_id, d.dock_code, e.dock_event_id, e.event_type, sl.slot_start_ts, sl.slot_end_ts
                  FROM appointment_slots sl JOIN docks d ON d.dock_id = sl.dock_id
                  JOIN dock_status_events e ON e.dock_id = sl.dock_id
                  WHERE sl.slot_status = 'OPEN' AND e.event_type IN ('BREAKDOWN','MAINTENANCE','MANUAL_BLOCK')
                    AND sl.slot_start_ts < COALESCE(e.event_end_ts, '9999') AND e.event_start_ts < sl.slot_end_ts""",
        "entities": ("slot_id", "dock_event_id"),
        "detail": "{dock_code} slot {slot_start_ts}–{slot_end_ts} is OPEN but overlaps {event_type} {dock_event_id}"},
    "DRIVER_DOUBLE_TRIP": {
        "severity": "HIGH", "action": "Contradictory data: tier-3 escalation if that driver asks to book.",
        "sql": """SELECT a.shipment_id AS s1, b.shipment_id AS s2, a.driver_id AS who
                  FROM shipments a JOIN shipments b ON a.driver_id = b.driver_id AND a.shipment_id < b.shipment_id
                  WHERE a.current_status IN ('IN_TRANSIT','IN_DOCK','WAITING')
                    AND b.current_status IN ('IN_TRANSIT','IN_DOCK','WAITING')""",
        "entities": ("s1", "s2"), "detail": "Driver {who} is on {s1} and {s2} at the same time"},
    "VEHICLE_DOUBLE_TRIP": {
        "severity": "MEDIUM", "action": "Contradictory data: flagged on both trips; staff confirm which is real.",
        "sql": """SELECT a.shipment_id AS s1, b.shipment_id AS s2, a.vehicle_id AS who
                  FROM shipments a JOIN shipments b ON a.vehicle_id = b.vehicle_id AND a.shipment_id < b.shipment_id
                  WHERE a.current_status NOT IN ('COMPLETED','CANCELLED') AND b.current_status NOT IN ('COMPLETED','CANCELLED')""",
        "entities": ("s1", "s2"), "detail": "Vehicle {who} is on {s1} and {s2} at the same time"},
    "ETA_SOURCE_MISLABELLED": {
        "severity": "MEDIUM", "action": "The engine ignores the view's label and plans with MEDIUM confidence.",
        "sql": """SELECT v.shipment_id, v.eta_source, v.eta_confidence, s.original_eta_ts, s.latest_eta_ts
                  FROM v_latest_eta v JOIN shipments s USING (shipment_id)
                  WHERE v.eta_source = 'ORIGINAL_PLAN' AND s.latest_eta_ts <> s.original_eta_ts""",
        "entities": ("shipment_id",),
        "detail": "{shipment_id}: view says {eta_source}/{eta_confidence} but ETA moved {original_eta_ts} → {latest_eta_ts}"},
    "NOTIFICATION_NOT_DELIVERED": {
        "severity": "HIGH", "action": "Booking treated as unconfirmed with the warehouse; FAILED → tier-3 ticket.",
        "sql": """SELECT m.operational_message_id, m.shipment_id, m.delivery_status, m.recipient_address,
                         (SELECT COUNT(*) FROM facility_contacts c WHERE c.email = m.recipient_address) AS known
                  FROM operational_messages m WHERE m.delivery_status IN ('FAILED','QUEUED')""",
        "entities": ("operational_message_id",),
        "detail": "{operational_message_id} for {shipment_id} is {delivery_status} (to {recipient_address}; in contacts: {known})"},
    "DEDUPE_KEY_REUSED": {
        "severity": "LOW", "action": "Message fingerprint dedupe; the retried thread is answered with the first reply.",
        "sql": """SELECT dedupe_key, MIN(exception_id) AS first_id, MAX(exception_id) AS dup_id, COUNT(*) AS n
                  FROM driver_exceptions GROUP BY dedupe_key HAVING COUNT(*) > 1""",
        "entities": ("first_id", "dup_id"), "detail": "{first_id} and {dup_id} share dedupe key {dedupe_key}"},
    "LIVE_NO_BOOKING": {
        "severity": "MEDIUM", "action": "Offered slots on first contact; listed in the control room.",
        "sql": f"""SELECT s.shipment_id, s.current_status FROM shipments s
                   WHERE s.current_status NOT IN ('COMPLETED','CANCELLED')
                     AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.shipment_id = s.shipment_id
                                     AND a.is_current = 1 AND a.appointment_status IN {ACTIVE!r})""",
        "entities": ("shipment_id",), "detail": "{shipment_id} is {current_status} with no current booking"},
}


def run_audit(t, now: str) -> list[dict]:
    found = []
    for code, chk in CHECKS.items():
        for r in t.all(chk["sql"]):
            r = dict(r)
            post = chk.get("post")
            if post == "overrun":
                fac = repo.facility(t, t.one("SELECT destination_facility_id f FROM shipments WHERE shipment_id = :s",
                                             {"s": r["shipment_id"]})["f"])
                # Only a real overrun is a defect: the unload itself is longer than the slot. A changeover that
                # spills into the next slot is normal planning ("tight"), not an alert.
                unload_end = add_minutes(r["slot_start_ts"], int(r["expected_unload_min"]))
                if unload_end <= r["slot_end_ts"]:
                    continue
                r["slot_min"] = int(_mins(r["slot_start_ts"], r["slot_end_ts"]))
            elif post == "stale":
                eta = repo.latest_eta(t, r["shipment_id"])
                if eta["at"] <= r["slot_start_ts"]:
                    continue
                appt = t.one("SELECT appointment_status FROM appointments WHERE appointment_id = :a",
                             {"a": r["appointment_id"]})
                r.update(eta=eta["at"][11:16], slot_start=r["slot_start_ts"][11:16], status=appt["appointment_status"])
            entities = [str(r[e]) for e in chk["entities"]]
            detail = chk["detail"].format(**{k: (v[11:16] if isinstance(v, str) and len(v) == 25 and v[10] == "T" else v)
                                              for k, v in r.items()})
            found.append({"code": code, "severity": chk["severity"], "entities": entities, "detail": detail,
                          "action": chk["action"]})
    for a in found:
        ent = json.dumps(a["entities"])
        if t.one("SELECT 1 AS x FROM data_alerts WHERE code = :c AND entities = :e", {"c": a["code"], "e": ent}):
            continue
        t.run("""INSERT INTO data_alerts (alert_id, code, severity, facility_id, entities, detail, action, status, detected_at)
                 VALUES (:id, :c, :sev, NULL, :e, :d, :a, 'OPEN', :now)""",
              {"id": "DAL-" + hashlib.sha1(f"{a['code']}|{ent}".encode()).hexdigest()[:10].upper(), "c": a["code"],
               "sev": a["severity"], "e": ent, "d": a["detail"], "a": a["action"], "now": now})
    return found


def _mins(a: str, b: str) -> float:
    from common.clock import minutes_between
    return minutes_between(a, b)
