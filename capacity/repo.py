"""Read helpers for the capacity engine. Every function takes a `Tx` (or anything with `.all/.one`) so the
same reads run inside the booking transaction. No LLM code imports this module's callers' writes."""
from __future__ import annotations

from common.clock import add_minutes
from common.config import facility_defaults, facility_overrides

ACTIVE_APPT = ("PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS")
LIVE_HOLD = ("HELD", "PENDING_APPROVAL")
TERMINAL_SHIPMENT = ("COMPLETED", "CANCELLED")


def facility(t, facility_id: str) -> dict:
    f = t.one("SELECT * FROM facilities WHERE facility_id = :f", {"f": facility_id})
    if f is None:
        raise KeyError(facility_id)
    cfg = dict(facility_defaults())
    cfg.update(facility_overrides(facility_id))
    row = t.one("SELECT * FROM facility_config WHERE facility_id = :f", {"f": facility_id})
    if row:
        cfg.update({k: v for k, v in row.items() if v is not None})
    rules = {r["rule_type"]: r["rule_value"] for r in t.all(
        "SELECT rule_type, rule_value FROM facility_rules WHERE facility_id = :f AND active_flag = 1",
        {"f": facility_id})}
    if "LAST_NEW_START_TIME" in rules:
        cfg["last_new_start"] = rules["LAST_NEW_START_TIME"]
    cfg["heavy_kg"] = int(rules.get("HEAVY_DOCK_REQUIRED_KG", 25000))
    cfg["reefer_required"] = str(rules.get("REEFER_DOCK_REQUIRED", "TRUE")).upper() == "TRUE"
    return {**f, **cfg, "rules": rules}


def day_time(date_ts: str, hhmm: str) -> str:
    """'2026-08-04T10:15:00+05:30', '21:00' -> '2026-08-04T21:00:00+05:30'."""
    return f"{date_ts[:10]}T{hhmm}:00{date_ts[19:]}"


def docks(t, facility_id: str) -> list[dict]:
    return t.all("SELECT * FROM docks WHERE facility_id = :f AND dock_status = 'ACTIVE' ORDER BY dock_code",
                 {"f": facility_id})


def open_slots(t, facility_id: str) -> list[dict]:
    return t.all("""SELECT slot_id, dock_id, slot_start_ts, slot_end_ts FROM appointment_slots
                    WHERE facility_id = :f AND slot_status = 'OPEN' ORDER BY dock_id, slot_start_ts""",
                 {"f": facility_id})


def active_claims(t, facility_id: str) -> dict[str, dict]:
    rows = t.all("""SELECT c.*, s.dock_id, s.slot_start_ts, s.slot_end_ts FROM slot_claims c
                    JOIN appointment_slots s ON s.slot_id = c.slot_id
                    WHERE c.active = 1 AND s.facility_id = :f""", {"f": facility_id})
    return {r["slot_id"]: r for r in rows}


def dock_events(t, facility_id: str) -> list[dict]:
    return t.all("""SELECT e.* FROM dock_status_events e JOIN docks d ON d.dock_id = e.dock_id
                    WHERE d.facility_id = :f ORDER BY e.event_start_ts""", {"f": facility_id})


def current_appointment(t, shipment_id: str) -> dict | None:
    return t.one(f"""SELECT a.*, s.dock_id, s.slot_start_ts, s.slot_end_ts, d.dock_code FROM appointments a
                     JOIN appointment_slots s ON s.slot_id = a.slot_id JOIN docks d ON d.dock_id = s.dock_id
                     WHERE a.shipment_id = :s AND a.is_current = 1
                       AND a.appointment_status IN {ACTIVE_APPT!r}""", {"s": shipment_id})


def latest_eta(t, shipment_id: str) -> dict:
    """ETA precedence (brief-conformance G-fix): ops override > gate-in > warehouse estimate > driver > plan.
    Returns {at, source, confidence, reason, mislabelled}. Never trusts v_latest_eta's labels (data defect 6)."""
    s = t.one("SELECT original_eta_ts, latest_eta_ts FROM shipments WHERE shipment_id = :s", {"s": shipment_id})
    if s is None:
        raise KeyError(shipment_id)
    rows = t.all("""SELECT source_type, declared_eta_ts, confidence_code, delay_reason_code, created_at
                    FROM eta_updates WHERE shipment_id = :s ORDER BY created_at DESC, eta_update_id DESC""",
                 {"s": shipment_id})
    by_src: dict[str, dict] = {}
    for r in rows:
        by_src.setdefault(r["source_type"], r)
    chk = t.one("SELECT gate_in_ts FROM facility_checkins WHERE shipment_id = :s AND gate_in_ts IS NOT NULL",
                {"s": shipment_id})
    if "OPERATIONS_OVERRIDE" in by_src:
        r = by_src["OPERATIONS_OVERRIDE"]
        return _eta(r["declared_eta_ts"], "OPERATIONS_OVERRIDE", r["confidence_code"], r["delay_reason_code"])
    if chk:
        return _eta(chk["gate_in_ts"], "GATE_IN", "HIGH", None, at_facility=True)
    if "WAREHOUSE_ESTIMATE" in by_src:
        r = by_src["WAREHOUSE_ESTIMATE"]
        return _eta(r["declared_eta_ts"], "WAREHOUSE_ESTIMATE", r["confidence_code"], r["delay_reason_code"])
    route = _fresh_route(t, shipment_id)
    drv = by_src.get("DRIVER_DECLARED")
    if route and drv:
        # Both kept. Plan on the LATER of the two (never promise a slot either source says the truck will miss);
        # agreement within agree_within_min -> HIGH, otherwise the driver's own confidence capped at MEDIUM.
        from common.config import load
        from common.clock import minutes_between

        agree = abs(minutes_between(drv["declared_eta_ts"], route["route_eta"])) <= load("facilities")["location"]["agree_within_min"]
        use_route = route["route_eta"] >= drv["declared_eta_ts"]
        conf = "HIGH" if agree else ("MEDIUM" if drv["confidence_code"] == "HIGH" else drv["confidence_code"])
        out = _eta(route["route_eta"] if use_route else drv["declared_eta_ts"], "ROUTE" if use_route else "DRIVER_DECLARED",
                   conf, drv["delay_reason_code"])
        return {**out, "driver_eta": drv["declared_eta_ts"], "route_eta": route["route_eta"], "route": route}
    if route:
        return {**_eta(route["route_eta"], "ROUTE", "HIGH" if (route["accuracy_m"] or 9e9) <= 1000 else "MEDIUM", None),
                "route_eta": route["route_eta"], "route": route}
    if drv:
        return _eta(drv["declared_eta_ts"], "DRIVER_DECLARED", drv["confidence_code"], drv["delay_reason_code"])
    if s["latest_eta_ts"] and s["latest_eta_ts"] != s["original_eta_ts"]:
        # The shipment row moved but no update explains it: treat as MEDIUM, and the data audit flags it.
        return _eta(s["latest_eta_ts"], "SHIPMENT_LATEST", "MEDIUM", None, mislabelled=True)
    return _eta(s["original_eta_ts"], "ORIGINAL_PLAN", "HIGH", None)


def clock_now(t) -> str:
    """System time inside a transaction (the scenario clock in pinned mode)."""
    from common.clock import IST, fmt
    from common.settings import get_settings

    if get_settings().scenario_clock == "real":
        from datetime import datetime

        return fmt(datetime.now(IST))
    r = t.one("SELECT pinned_at, offset_s FROM scenario_clock WHERE id = 1")
    from common.clock import add_minutes

    return add_minutes(r["pinned_at"], (r["offset_s"] or 0) / 60) if r else get_settings().scenario_now


def _fresh_route(t, shipment_id: str) -> dict | None:
    """Latest usable route ETA for the shipment (status OK and still within its validity window)."""
    try:
        r = t.one("""SELECT snapshot_id, route_eta, valid_until, distance_km, duration_min, provider, accuracy_m, received_at
                     FROM location_snapshots WHERE shipment_id = :s AND status = 'OK'
                     ORDER BY received_at DESC, snapshot_id DESC LIMIT 1""", {"s": shipment_id})
    except Exception:  # noqa: BLE001 - table not migrated yet: behave exactly as before
        return None
    return r if r and r["valid_until"] >= clock_now(t) else None


def _eta(at, source, confidence, reason, at_facility=False, mislabelled=False) -> dict:
    return {"at": at, "source": source, "confidence": confidence or "MEDIUM", "reason": reason,
            "at_facility": at_facility, "mislabelled": mislabelled}


def shipment(t, shipment_id: str) -> dict:
    s = t.one("SELECT * FROM shipments WHERE shipment_id = :s", {"s": shipment_id})
    if s is None:
        raise KeyError(shipment_id)
    s["eta"] = latest_eta(t, shipment_id)
    s["appointment"] = current_appointment(t, shipment_id)
    return s


def planning_eta(s: dict, buffers: dict, now: str, gate_to_dock_min: int) -> str:
    """Earliest time the truck can be at a dock: ETA + confidence buffer + gate-to-dock, not before now."""
    eta = s["eta"]
    if eta["at_facility"]:
        earliest = add_minutes(max(eta["at"], now), 0)
    else:
        earliest = add_minutes(eta["at"], buffers.get(eta["confidence"], 15) + gate_to_dock_min)
    return max(earliest, now)


def lane_demand(t, facility_id: str, long_load_min: int, exclude_shipment: str | None = None) -> list[dict]:
    """Long loads at this facility that still need a slot (no valid current booking). Used to protect D4."""
    rows = t.all(f"""SELECT s.shipment_id FROM shipments s
                     WHERE s.destination_facility_id = :f AND s.expected_unload_min > :m
                       AND s.current_status NOT IN {TERMINAL_SHIPMENT!r}""",
                 {"f": facility_id, "m": long_load_min})
    out = []
    for r in rows:
        if r["shipment_id"] == exclude_shipment:
            continue
        sh = shipment(t, r["shipment_id"])
        appt = sh["appointment"]
        if appt is None or (appt["slot_start_ts"] < sh["eta"]["at"]):
            out.append(sh)
    return out
