"""Integrity evidence queries (brief deliverable 5). Run after any scenario:  python -m scripts.evidence
Each query must return zero rows; a non-empty result is printed and the exit code is 1."""
from __future__ import annotations

import json
import sys

from common.db import DB

CHECKS = {
    "two active claims on one slot": """
        SELECT slot_id, COUNT(*) AS n FROM slot_claims WHERE active = 1 GROUP BY slot_id HAVING COUNT(*) > 1""",
    "two current active bookings for one shipment": """
        SELECT shipment_id, COUNT(*) AS n FROM appointments WHERE is_current = 1
          AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
        GROUP BY shipment_id HAVING COUNT(*) > 1""",
    "two active bookings on one slot": """
        SELECT slot_id, COUNT(*) AS n FROM appointments
        WHERE appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
        GROUP BY slot_id HAVING COUNT(*) > 1""",
    "DockSaarthi booking without an active claim": """
        SELECT a.appointment_id FROM appointments a WHERE a.is_current = 1
          AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') AND a.booking_source <> 'PLANNER'
          AND NOT EXISTS (SELECT 1 FROM slot_claims c WHERE c.holder_kind = 'APPOINTMENT'
                          AND c.holder_id = a.appointment_id AND c.active = 1)""",
    "active claim held by an expired/released hold": """
        SELECT c.claim_id, h.status FROM slot_claims c JOIN holds h ON h.hold_id = c.holder_id
        WHERE c.holder_kind = 'HOLD' AND c.active = 1 AND h.status NOT IN ('HELD','PENDING_APPROVAL')""",
    "DockSaarthi booking made onto an already-known blocked dock window": """
        SELECT a.appointment_id, e.dock_event_id FROM appointments a
        JOIN slot_claims c ON c.holder_kind = 'APPOINTMENT' AND c.holder_id = a.appointment_id AND c.active = 1
        JOIN appointment_slots s ON s.slot_id = c.slot_id
        JOIN dock_status_events e ON e.dock_id = s.dock_id AND e.event_type IN ('BREAKDOWN','MAINTENANCE','MANUAL_BLOCK')
         AND c.block_start < COALESCE(e.event_end_ts, '9999') AND e.event_start_ts < c.tail_end
        WHERE a.booking_source <> 'PLANNER' AND a.is_current = 1
          AND a.booked_at >= e.created_at""",
    # informational, not a violation: bookings made before a later dock event, re-plan offered (LOOP 15)
    "DockSaarthi booking over the dock's weight limit": """
        SELECT a.appointment_id FROM appointments a JOIN shipments sh USING (shipment_id)
        JOIN appointment_slots s ON s.slot_id = a.slot_id JOIN docks d ON d.dock_id = s.dock_id
        WHERE a.is_current = 1 AND sh.load_weight_kg > d.max_vehicle_weight_kg
          -- only bookings DockSaarthi made; the seed's own overweight booking (APT1014A) is a data alert, not ours
          AND EXISTS (SELECT 1 FROM audit_log l WHERE l.entity = a.appointment_id
                      AND l.action IN ('booking_confirmed', 'booking_swapped'))""",
}


AT_RISK = """
    SELECT DISTINCT a.appointment_id, a.shipment_id, e.dock_event_id FROM appointments a
    JOIN slot_claims c ON c.holder_kind = 'APPOINTMENT' AND c.holder_id = a.appointment_id AND c.active = 1
    JOIN appointment_slots s ON s.slot_id = c.slot_id
    JOIN dock_status_events e ON e.dock_id = s.dock_id AND e.event_type IN ('BREAKDOWN','MAINTENANCE','MANUAL_BLOCK')
     AND c.block_start < COALESCE(e.event_end_ts, '9999') AND e.event_start_ts < c.tail_end
    WHERE a.is_current = 1 AND a.booked_at < e.created_at"""


def at_risk(db: DB | None = None) -> list[dict]:
    return (db or DB()).query(AT_RISK)


def run(db: DB | None = None) -> dict:
    db = db or DB()
    return {name: db.query(sql) for name, sql in CHECKS.items()}


def main() -> int:
    res = run()
    bad = {k: v for k, v in res.items() if v}
    print(json.dumps({"checks": len(res), "violations": bad, "at_risk_replan_pending": at_risk()}, indent=2, default=str))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
