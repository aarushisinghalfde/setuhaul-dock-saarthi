"""Rolling slot calendar. With the real clock the system keeps running day after day, so every active dock needs
bookable slots for today and the next few days. The pattern is copied from the dock's most recent day that has
slots (its normal operating grid, including the D4 long-load lane), as OPEN slots: a block or closure on one day is
an event of that day, not part of the grid. Idempotent: a day that already has slots for a dock is left alone.
"""
from __future__ import annotations

from datetime import timedelta

from common.clock import fmt, parse


def _day(ts: str) -> str:
    return ts[:10]


def ensure_slots(t, now: str, days_ahead: int = 2) -> int:
    """Create missing slots for today .. today+days_ahead on every active dock. Returns how many were created."""
    created = 0
    today = parse(now).date()
    docks = t.all("SELECT dock_id, facility_id FROM docks WHERE dock_status = 'ACTIVE'")
    for d in docks:
        rows = t.all("""SELECT slot_start_ts, slot_end_ts, slot_status FROM appointment_slots WHERE dock_id = :d
                        ORDER BY slot_start_ts""", {"d": d["dock_id"]})
        if not rows:
            continue
        have = {_day(r["slot_start_ts"]) for r in rows}
        latest = max(have)
        grid = [r for r in rows if _day(r["slot_start_ts"]) == latest and r["slot_status"] != "CLOSED"]
        if not grid:
            continue
        for k in range(days_ahead + 1):
            day = today + timedelta(days=k)
            iso = day.isoformat()
            if iso in have:
                continue
            for r in grid:
                start, end = parse(r["slot_start_ts"]), parse(r["slot_end_ts"])
                shift = day - start.date()
                s, e = fmt(start + shift), fmt(end + shift)
                sid = f"SLOT-{d['dock_id'].removeprefix('DOCK-')}-{day:%Y%m%d}-{s[11:13]}{s[14:16]}"
                exists = t.one("SELECT 1 AS x FROM appointment_slots WHERE dock_id = :d AND slot_start_ts = :s "
                               "AND slot_end_ts = :e", {"d": d["dock_id"], "s": s, "e": e})
                if exists:
                    continue
                t.run("""INSERT INTO appointment_slots (slot_id, facility_id, dock_id, slot_start_ts, slot_end_ts,
                         slot_status, block_reason, created_at) VALUES (:id, :f, :d, :s, :e, 'OPEN', NULL, :now)""",
                      {"id": sid, "f": d["facility_id"], "d": d["dock_id"], "s": s, "e": e, "now": now})
                created += 1
    return created
