"""Gateway service layer: framework-free functions behind every route in API-CONTRACT.md (tested directly; the
FastAPI layer in main.py only parses HTTP, checks RBAC and calls these). Claims come from a verified token."""
from __future__ import annotations

import json

from agent import i18n
from agent.runtime import handle_message
from capacity import engine, repo
from capacity.allocate import Request, replay
from common.clock import Clock, add_minutes, minutes_between
from common.db import DB
from common.logs import get_logger
from gateway.rbac import Forbidden, facility_filter

log = get_logger(__name__)

ACTIVE = repo.ACTIVE_APPT


def now_of(db: DB) -> str:
    return Clock(db).now()


# ============================================================================================ driver
def trip(db: DB, c: dict) -> dict:
    with db.tx() as t:
        s = repo.shipment(t, c["shipment_id"])
        fac = t.one("SELECT facility_id, facility_name FROM facilities WHERE facility_id = :f",
                    {"f": s["destination_facility_id"]})
        veh = t.one("SELECT registration_number FROM vehicles WHERE vehicle_id = :v", {"v": s["vehicle_id"]})
    a = s["appointment"]
    if a:  # show the real start/end of the claimed block (after any overrun spill), not the nominal slot
        blk = db.query("SELECT MIN(block_start) b, MAX(slot_end_ts) e FROM slot_claims c JOIN appointment_slots USING (slot_id) "
                       "WHERE holder_kind = 'APPOINTMENT' AND holder_id = :h AND active = 1", {"h": a["appointment_id"]})[0]
        a = {**a, "slot_start_ts": blk["b"] or a["slot_start_ts"], "slot_end_ts": blk["e"] or a["slot_end_ts"]}
    reg = (veh or {}).get("registration_number") or ""
    return {"trip_id": s["shipment_id"], "shipment_id": s["shipment_id"], "order_reference": s["order_reference"],
            "facility": {"id": fac["facility_id"], "name": fac["facility_name"]},
            "vehicle_label": f"{reg[:4]}••{reg[-2:]}" if reg else "",
            "load": {"weight_kg": s["load_weight_kg"], "dock_type": s["required_dock_type"],
                     "unload_min": s["expected_unload_min"], "priority": s["priority_code"]},
            "current_slot": {"dock_code": a["dock_code"], "start": a["slot_start_ts"], "end": a["slot_end_ts"],
                             "status": a["appointment_status"]} if a else None,
            "eta": {"at": s["eta"]["at"], "confidence": s["eta"]["confidence"], "source": s["eta"]["source"]},
            "callback": callback_status(db, c)}


def session_key(c: dict) -> str:
    return f"{c['driver_id']}:{c['shipment_id']}"


def send_message(db: DB, c: dict, text: str, now: str | None = None) -> dict:
    if not text or len(text) > 1000:
        raise engine.EngineError("message must be 1-1000 characters")
    now = now or now_of(db)
    from gateway import agent_client

    r = agent_client.run(db, c["driver_id"], c["shipment_id"], text, now)
    # Ask (once per valid window) for a one-time location when the driver reported a delay and we have no fresh
    # route ETA: the UI shows a "Share location" button; only the driver's tap triggers the browser prompt.
    action = None
    if r["branch"] == "offer" and r["offers"] and ((r.get("understood") or {}).get("intent") == "REPORT_DELAY"):
        with db.tx() as t:
            if not repo._fresh_route(t, c["shipment_id"]):
                action = "REQUEST_BROWSER_LOCATION"
    return {"messages": [{"sender": "agent", "text": r["reply"], "text_en": r["reply_en"], "lang": r["lang"], "at": now,
                          "offers": [_card(o, r["lang"]) for o in r["offers"]]}],
            "offers": [_card(o, r["lang"]) for o in r["offers"]], "tier": r["tier"], "state": r["branch"],
            "ticket_id": r["ticket_id"], "client_action": action}


def share_location(db: DB, c: dict, body: dict) -> dict:
    """One-time location snapshot from the driver's browser (only after their tap). Computes a truck route ETA,
    keeps it next to the driver's own ETA (repo.latest_eta decides which one plans), and re-offers slots with the
    buffer each leaves. Denied / unavailable / stale / inaccurate -> the normal driver-ETA flow continues."""
    from datetime import UTC, datetime

    from capacity import route as routing
    from common.config import load

    cfg = load("facilities")["location"]
    now = now_of(db)
    lang = _lang(db, c)
    sid, k = c["shipment_id"], session_key(c)
    status = str(body.get("status") or "ok").lower()
    snap = {"id": engine.new_id("LOC"), "s": sid, "d": c["driver_id"], "st": "OK", "lat": None, "lon": None, "acc": None,
            "cap": None, "rec": datetime.now(UTC).isoformat(timespec="seconds"), "now": now, "prov": None, "dist": None,
            "dur": None, "eta": None, "valid": None, "err": None}
    why = None
    if status in ("denied", "unavailable", "error", "timeout"):
        snap["st"] = "DENIED" if status == "denied" else "UNAVAILABLE"
    else:
        try:
            lat, lon = float(body["lat"]), float(body["lon"])
            acc = float(body.get("accuracy_m") or 0)
            cap = datetime.fromisoformat(str(body["captured_at"]).replace("Z", "+00:00"))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("coordinates out of range")
        except (KeyError, TypeError, ValueError) as e:
            raise engine.EngineError(f"bad location payload: {e}") from None
        age = (datetime.now(UTC) - cap).total_seconds() / 60
        snap.update(lat=lat, lon=lon, acc=acc, cap=cap.isoformat(timespec="seconds"))
        if age > cfg["max_age_min"]:
            snap["st"], why = "STALE", f"{int(age)} min old"
        elif acc > cfg["max_accuracy_m"]:
            snap["st"], why = "INACCURATE", f"accuracy {int(acc)} m"
        else:
            with db.tx() as t:
                fac = repo.facility(t, repo.shipment(t, sid)["destination_facility_id"])
            try:
                rt = routing.route_eta(lat, lon, fac, now, age_min=max(0.0, age))
                snap.update(prov=rt["provider"], dist=rt["distance_km"], dur=rt["duration_min"], eta=rt["route_eta"],
                            valid=rt["valid_until"], err=rt["error"])
            except Exception as e:  # noqa: BLE001 - routing failure never breaks the chat
                snap["st"], why, snap["err"] = "ROUTE_FAILED", "route service unavailable", str(e)[:200]
    with db.tx() as t:
        t.run("""INSERT INTO location_snapshots (snapshot_id, shipment_id, driver_id, status, lat, lon, accuracy_m,
                 captured_at, received_at, scenario_at, provider, distance_km, duration_min, route_eta, valid_until, error)
                 VALUES (:id, :s, :d, :st, :lat, :lon, :acc, :cap, :rec, :now, :prov, :dist, :dur, :eta, :valid, :err)""", snap)
        engine.audit(t, c["driver_id"], "driver", "location_shared", sid,
                     after={"status": snap["st"], "provider": snap["prov"], "distance_km": snap["dist"],
                            "route_eta": snap["eta"]}, now=now)  # coordinates are not copied into the audit log

    offers_raw: list[dict] = []
    if snap["st"] != "OK":
        text = i18n.render("location_skipped" if why is None else "location_unusable", lang, why=why or "")
    else:
        with db.tx() as t:
            eta = repo.latest_eta(t, sid)
            fac = repo.facility(t, repo.shipment(t, sid)["destination_facility_id"])
        conv = db.query("SELECT state_json FROM conversations WHERE session_key = :k", {"k": k})
        state = json.loads((conv[0]["state_json"] if conv else None) or "{}")
        lf = add_minutes(now[:11] + state["latest_finish"] + ":00" + now[19:], 0) if state.get("latest_finish") else None
        res = engine.offer(db, sid, k, now, latest_finish=lf)
        offers_raw = res["offers"]
        facts = {"km": round(snap["dist"]), "route_eta": snap["eta"][11:16], "used": eta["at"][11:16],
                 "driver_eta": (eta.get("driver_eta") or "")[11:16]}
        text = i18n.render("location_eta" if eta.get("driver_eta") else "location_eta_only", lang, **facts)
        if not offers_raw:
            tid = engine.open_ticket(db, sid, "no_feasible_option",
                                     {"reason": "no_feasible_option", "eta": eta, "route": {k2: snap[k2] for k2 in
                                      ("prov", "dist", "dur", "eta")}}, now, driver_id=c["driver_id"])
            sla = db.query("SELECT sla_due FROM escalation_tickets WHERE ticket_id = :t", {"t": tid})[0]["sla_due"][11:16]
            text += " " + i18n.render("escalated_no_slot", lang, sla=sla)
        dock_at = add_minutes(eta["at"], int(fac["gate_to_dock_min"]))
        state["last_offers_full"] = offers_raw
        state["last_eta"] = eta["at"][11:16]
        with db.tx() as t:
            t.run("UPDATE conversations SET stage = 'OFFERED', state_json = :sj, version = version + 1, updated_at = :now "
                  "WHERE session_key = :k", {"sj": json.dumps(state), "now": now, "k": k})
    cards = []
    for o in offers_raw:
        card = _card(o, lang)
        if snap["st"] == "OK":
            buf = max(0, round(minutes_between(dock_at, o["start"])))
            card["buffer_min"] = buf
            card["note"] = (card.get("note", "") + " " if card.get("note") else "") + i18n.render("buffer_note", lang, min=buf)
        cards.append(card)
    with db.tx() as t:
        t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_raw, text_en, lang,
                 payload, at) VALUES (:id, :k, 'agent', :m, NULL, :en, :l, :p, :now)""",
              {"id": engine.new_id("MSG"), "k": k, "m": text, "en": text if lang == "en" else None, "l": lang,
               "p": json.dumps({"offers": offers_raw, "key": "location", "snapshot": snap["id"], "status": snap["st"]}),
               "now": now})
    return {"messages": [{"sender": "agent", "text": text, "lang": lang, "at": now, "offers": cards}], "offers": cards,
            "location": {"status": snap["st"], "provider": snap["prov"], "distance_km": snap["dist"],
                         "route_eta": snap["eta"], "why": why}}


def _card(o: dict, lang: str) -> dict:
    out = {k: o[k] for k in ("offer_id", "dock_code", "start", "end", "slots", "reason", "tier", "needs_approval", "lane",
                             "expires_at", "approval_kind", "wait_min")}
    # The driver sees when unloading starts and ends; the dock block (possibly two slots) is for staff.
    out["block_end"] = o["end"]
    out["title"] = i18n.render("option_line", lang, dock=o["dock_code"], start=o["start"][11:16],
                               end=(o.get("unload_end") or o["end"])[11:16])
    # Reasons in the driver's language (the engine's English reasons stay for staff): wait first, then what matters.
    parts = [i18n.render("reason_wait", lang, min=round(o.get("wait_min") or 0))] if o.get("wait_min") else \
        [i18n.render("reason_no_wait", lang)]
    parts += [i18n.render(f"reason_{f}", lang) for f in o.get("flags", []) if f"reason_{f}" in i18n.table("en")]
    if o.get("approval_kind") and f"reason_{o['approval_kind']}" in i18n.table("en"):
        parts.append(i18n.render(f"reason_{o['approval_kind']}", lang))
    # Driver sees only the wait (short); the full reasons are for staff (console trail shows reason_en per option).
    out["reason_en"], out["reason"], out["reason_detail"] = o["reason"], parts[0], " · ".join(parts)
    if o["needs_approval"]:
        out["note"] = i18n.render("needs_approval_note", lang)
    return out


def messages(db: DB, c: dict) -> list[dict]:
    rows = db.query("SELECT * FROM conversation_messages WHERE session_key = :k ORDER BY at, message_id",
                    {"k": session_key(c)})
    return [_msg(r, driver_view=True) for r in rows]


def live_offers(db: DB, c: dict, now: str | None = None) -> dict:
    """The option cards the driver can still tap: those of the latest agent message that carried options, while they
    are not superseded, not expired and not already acted on (a hold or booking made after them). The page reloads
    these on open, after a reply without options (e.g. a question) and after a gateway timeout, so a valid card never
    disappears just because another message arrived (5 Dec fix: "No slots were shown")."""
    now = now or now_of(db)
    k = session_key(c)
    rows = db.query("""SELECT payload, lang FROM conversation_messages WHERE session_key = :k AND sender = 'agent'
                       ORDER BY at DESC, message_id DESC LIMIT 20""", {"k": k})
    for r in rows:
        raw = json.loads(r["payload"] or "{}").get("offers") or []
        if not raw:
            continue
        ids = [o["offer_id"] for o in raw if o.get("offer_id")]
        if not ids:
            break
        ph = ", ".join(f":o{i}" for i in range(len(ids)))
        live = {x["offer_id"]: x for x in db.query(
            f"""SELECT offer_id, created_at FROM offers WHERE session_key = :k AND superseded = 0 AND expires_at > :now
                AND offer_id IN ({ph})""", {"k": k, "now": now, **{f"o{i}": v for i, v in enumerate(ids)}})}
        if not live:
            break
        first = min(x["created_at"] for x in live.values())
        acted = db.query("""SELECT 1 AS x FROM holds WHERE shipment_id = :s AND created_at >= :t
                            AND status IN ('HELD', 'PENDING_APPROVAL', 'CONFIRMED')""",
                         {"s": c["shipment_id"], "t": first})
        if acted:
            break
        return {"offers": [_card(o, r["lang"]) for o in raw if o.get("offer_id") in live]}
    return {"offers": []}


def _msg(r: dict, driver_view: bool) -> dict:
    p = json.loads(r["payload"] or "{}")
    text = r["text_raw"] if (driver_view and r["sender"] == "driver" and r["text_raw"]) else r["text_masked"]
    out = {"id": r["message_id"], "sender": r["sender"], "text": text, "lang": r["lang"], "at": r["at"]}
    if not driver_view:
        out["text_en"] = r["text_en"]
        out["machine_translation"] = r["sender"] == "driver" and r["lang"] != "en"
    if p.get("offers"):
        out["offers"] = p["offers"]
    return out


def events(db: DB, c: dict, since: int = 0) -> dict:
    rows = db.query("SELECT * FROM driver_events WHERE session_key = :k AND seq > :s ORDER BY seq",
                    {"k": session_key(c), "s": since})
    return {"events": [{"id": r["event_id"], "kind": r["kind"], "at": r["at"], "payload": json.loads(r["payload"])}
                       for r in rows], "cursor": rows[-1]["seq"] if rows else since}


def tap_hold(db: DB, c: dict, offer_id: str) -> dict:
    now = now_of(db)
    try:
        h = engine.hold(db, offer_id, session_key(c), now)
    except engine.SlotTaken as e:
        reserved = isinstance(e, engine.SlotReserved)
        if reserved:
            engine.record_priority_protection(db, c["shipment_id"], e, now)
        fresh = engine.offer(db, c["shipment_id"], session_key(c), now)
        lang = _lang(db, c)
        raise engine.SlotTaken("this slot is held for a higher-priority load" if reserved
                               else "another driver took this slot a moment ago",
                               offers=[_card(o, lang) for o in fresh["offers"]], reason="priority" if reserved else "taken",
                               text=i18n.render("slot_reserved" if reserved else "slot_taken", lang)) from None
    return {"hold": {"hold_id": h["hold_id"], "offer_id": offer_id, "dock_code": _dock_code(db, h["dock_id"]),
                     "start": h["start"], "end": h["end"], "expires_at": h["expires_at"],
                     "needs_approval": h["needs_approval"]},
            "text": i18n.render("held", _lang(db, c), dock=_dock_code(db, h["dock_id"]), start=h["start"][11:16],
                                end=h["end"][11:16], expires=h["expires_at"][11:16])}


def tap_confirm(db: DB, c: dict, hold_id: str) -> dict:
    now = now_of(db)
    res = engine.confirm(db, hold_id, session_key(c), now)
    lang = _lang(db, c)
    if "pending_approval" in res:
        p = res["pending_approval"]
        return {"pending_approval": p, "tier": 2, "text": i18n.render("pending_approval", lang, expires=p["expires_at"][11:16])}
    a = res["appointment"]
    fac = trip(db, c)["facility"]["name"]
    gate = add_minutes(a["start"], -10)[11:16]
    return {"appointment": {**a, "dock_code": _dock_code(db, a["dock_id"])}, "tier": res["tier"],
            "text": i18n.render("confirmed", lang, dock=_dock_code(db, a["dock_id"]), start=a["start"][11:16],
                                end=a["end"][11:16], facility=fac, gate=gate)}


def tap_release(db: DB, c: dict, hold_id: str) -> dict:
    return engine.release(db, hold_id, session_key(c), now_of(db))


def callback_status(db: DB, c: dict, now: str | None = None) -> dict | None:
    return engine.callback_status(db, c["driver_id"], c["shipment_id"], now or now_of(db))


def callback(db: DB, c: dict, window: str | None = None) -> dict:
    now = now_of(db)
    lang = _lang(db, c)
    cur = callback_status(db, c, now)
    if cur is None:  # one promise per driver: never replace an earlier call-back time with a later one
        engine.open_ticket(db, c["shipment_id"], "callback_request", {"preferred_window": window}, now,
                           driver_id=c["driver_id"], tier=0)
        cur = callback_status(db, c, now)
        existing = False
    else:
        existing = True
    if cur["overdue"]:
        text = i18n.render("callback_overdue", lang, phone=cur["desk"].get("phone", ""), ticket=cur["ticket_id"])
    else:
        text = i18n.render("callback_ok", lang, mins=cur["minutes_left"], sla=cur["sla_due"][11:16],
                           ticket=cur["ticket_id"])
    return {**cur, "existing": existing, "text": text}


def feedback(db: DB, c: dict, solved: bool, reason: str | None) -> dict:
    with db.tx() as t:
        engine.audit(t, c["driver_id"], "driver", "feedback", c["shipment_id"],
                     after={"solved": bool(solved), "reason": (reason or "")[:200]}, now=now_of(db))
    return {"ok": True}


def _lang(db: DB, c: dict) -> str:
    row = db.query("SELECT lang FROM conversations WHERE session_key = :k", {"k": session_key(c)})
    return row[0]["lang"] if row else "en"


def _dock_code(db: DB, dock_id: str) -> str:
    r = db.query("SELECT dock_code FROM docks WHERE dock_id = :d", {"d": dock_id})
    return r[0]["dock_code"] if r else dock_id


# ============================================================================================ console
def _facs(db: DB, c: dict, facility: str | None) -> list[str]:
    allowed = facility_filter(c)
    if facility:
        if allowed is not None and facility not in allowed:
            raise Forbidden("Outside your facility.")
        return [facility]
    if allowed is None:
        return [r["facility_id"] for r in db.query("SELECT facility_id FROM facilities")]
    return allowed


def _in(col: str, facs: list[str]) -> tuple[str, dict]:
    keys = {f"f{i}": f for i, f in enumerate(facs)}
    return f"{col} IN ({','.join(':' + k for k in keys) or 'NULL'})", keys


def overview(db: DB, c: dict, facility: str | None = None) -> dict:
    facs = _facs(db, c, facility)
    w, p = _in("facility_id", facs)
    tiers = db.query(f"SELECT tier, COUNT(*) n FROM escalation_tickets WHERE {w} AND status IN ('OPEN','TAKEN','CALLBACK') "
                     "GROUP BY tier", p)
    fyi = db.query(f"SELECT COUNT(*) n FROM fyi_flags WHERE {w} AND acknowledged_by IS NULL", p)[0]["n"]
    appr = db.query(f"SELECT COUNT(*) n FROM approvals WHERE {w} AND status = 'PENDING'", p)[0]["n"]
    holds = db.query("SELECT COUNT(*) n FROM holds WHERE status IN ('HELD','PENDING_APPROVAL')")[0]["n"]
    # only alerts a person must act on count as open; ones the agent guarded or is re-planning are shown separately
    alerts = db.query("SELECT COUNT(*) n FROM data_alerts WHERE status IN ('OPEN','ESCALATED')")[0]["n"]
    conv = db.query("""SELECT COUNT(*) n FROM conversations""")[0]["n"]
    t3 = sum(r["n"] for r in tiers if r["tier"] == 3)
    river = [{"tier": 0, "count": max(conv - fyi - appr - t3, 0)}, {"tier": 1, "count": fyi}, {"tier": 2, "count": appr},
             {"tier": 3, "count": t3}]
    return {"now": now_of(db), "facilities": facs,
            "stats": {"conversations": conv, "holds_live": holds, "approvals_waiting": appr, "fyi_open": fyi,
                      "tickets_open": t3, "callbacks": sum(r["n"] for r in tiers if r["tier"] < 3), "alerts_open": alerts,
                      "alerts_agent": db.query("""SELECT COUNT(*) n FROM data_alerts
                                                  WHERE status IN ('HANDLED','AGENT_HANDLING','RESOLVED')""")[0]["n"]},
            "river": river}


def timeline(db: DB, c: dict, facility: str) -> dict:
    _facs(db, c, facility)
    now = now_of(db)
    docks = db.query("SELECT d.*, fc.lane_dock_id FROM docks d LEFT JOIN facility_config fc USING (facility_id) "
                     "WHERE d.facility_id = :f ORDER BY dock_code", {"f": facility})
    blocks = []
    for s in db.query("""SELECT s.*, d.dock_code FROM appointment_slots s JOIN docks d USING (dock_id)
                         WHERE s.facility_id = :f ORDER BY dock_code, slot_start_ts""", {"f": facility}):
        if s["slot_status"] == "BLOCKED":
            blocks.append({"dock_code": s["dock_code"], "start": s["slot_start_ts"], "end": s["slot_end_ts"],
                           "kind": "BLOCKED", "label": s["block_reason"]})
        elif s["slot_status"] == "OPEN":
            blocks.append({"dock_code": s["dock_code"], "start": s["slot_start_ts"], "end": s["slot_end_ts"], "kind": "OPEN"})
    kind_of = {"COMPLETED": "COMPLETED", "IN_PROGRESS": "IN_PROGRESS", "CONFIRMED": "CONFIRMED",
               "PENDING_CONFIRMATION": "PENDING", "CANCELLED": "CANCELLED", "NO_SHOW": "NO_SHOW"}
    for a in db.query("""SELECT a.*, sl.slot_start_ts, sl.slot_end_ts, d.dock_code, s.priority_code FROM appointments a
                         JOIN appointment_slots sl ON sl.slot_id = a.slot_id JOIN docks d ON d.dock_id = sl.dock_id
                         JOIN shipments s ON s.shipment_id = a.shipment_id WHERE sl.facility_id = :f""", {"f": facility}):
        claim = db.query("SELECT MIN(block_start) b, MAX(tail_end) e FROM slot_claims WHERE holder_kind = 'APPOINTMENT' "
                         "AND holder_id = :h AND active = 1", {"h": a["appointment_id"]})[0]
        blocks.append({"dock_code": a["dock_code"], "start": claim["b"] or a["slot_start_ts"],
                       "end": claim["e"] or a["slot_end_ts"], "kind": kind_of.get(a["appointment_status"], "CONFIRMED"),
                       "shipment_id": a["shipment_id"], "label": f"{a['shipment_id']} {a['priority_code']}",
                       "source": a["booking_source"]})
    for h in db.query("""SELECT h.*, d.dock_code FROM holds h JOIN docks d USING (dock_id)
                         WHERE h.status IN ('HELD','PENDING_APPROVAL') AND d.facility_id = :f""", {"f": facility}):
        blocks.append({"dock_code": h["dock_code"], "start": h["start_ts"], "end": h["end_ts"], "kind": "HELD",
                       "shipment_id": h["shipment_id"], "label": f"hold until {h['expires_at'][11:16]}"})
    for al in db.query("SELECT * FROM data_alerts WHERE code = 'OVERRUN_CONFLICT'"):
        apt = json.loads(al["entities"])[0]
        row = db.query("""SELECT d.dock_code, sl.slot_end_ts FROM appointments a JOIN appointment_slots sl USING (slot_id)
                          JOIN docks d ON d.dock_id = sl.dock_id WHERE a.appointment_id = :a AND sl.facility_id = :f""",
                       {"a": apt, "f": facility})
        if row:
            blocks.append({"dock_code": row[0]["dock_code"], "start": row[0]["slot_end_ts"],
                           "end": add_minutes(row[0]["slot_end_ts"], 20), "kind": "LEGACY_CONFLICT", "label": al["detail"]})
    events = db.query("""SELECT e.*, d.dock_code FROM dock_status_events e JOIN docks d USING (dock_id)
                         WHERE d.facility_id = :f""", {"f": facility})
    for e in events:
        kind = {"BREAKDOWN": "BREAKDOWN", "MAINTENANCE": "MAINTENANCE", "CAPACITY_REDUCTION": "REDUCED",
                "MANUAL_BLOCK": "BLOCKED"}.get(e["event_type"])
        if kind:
            blocks.append({"dock_code": e["dock_code"], "start": e["event_start_ts"],
                           "end": e["event_end_ts"] or repo.day_time(now, "22:00"), "kind": kind, "label": e["reason"]})
    return {"now": now, "docks": [{"dock_id": d["dock_id"], "dock_code": d["dock_code"], "dock_type": d["dock_type"],
                                   "max_kg": d["max_vehicle_weight_kg"], "lane": d["dock_id"] == d["lane_dock_id"]}
                                  for d in docks],
            "blocks": blocks, "events": [{k: e[k] for k in ("dock_code", "event_type", "event_start_ts", "event_end_ts",
                                                             "reason")} for e in events]}


def approvals(db: DB, c: dict) -> list[dict]:
    facs = _facs(db, c, None)
    w, p = _in("facility_id", facs)
    rows = db.query(f"SELECT * FROM approvals WHERE {w} ORDER BY status = 'PENDING' DESC, requested_at DESC", p)
    return [{**{k: r[k] for k in ("approval_id", "kind", "shipment_id", "status", "requested_at", "expires_at",
                                  "decided_by", "reason", "min_role")}, "tier": 2, **json.loads(r["payload"])} for r in rows]


def decide(db: DB, c: dict, approval_id: str, decision: str, reason: str) -> dict:
    a = db.query("SELECT facility_id FROM approvals WHERE approval_id = :a", {"a": approval_id})
    if not a:
        raise engine.NotFound("approval not found")
    _facs(db, c, a[0]["facility_id"])
    if decision not in ("approve", "reject"):
        raise engine.EngineError("decision must be approve or reject")
    if not (reason or "").strip():
        raise engine.EngineError("a decision reason is required")
    return engine.decide(db, approval_id, decision, c.get("username", c["sub"]), c["role"], reason, now_of(db))


def fyi(db: DB, c: dict) -> list[dict]:
    w, p = _in("facility_id", _facs(db, c, None))
    return [{"id": r["flag_id"], "reason": r["reason"], "shipment_id": r["shipment_id"], "detail": json.loads(r["detail"]),
             "at": r["created_at"], "acknowledged": bool(r["acknowledged_by"])}
            for r in db.query(f"SELECT * FROM fyi_flags WHERE {w} ORDER BY created_at DESC", p)]


def ack_fyi(db: DB, c: dict, flag_id: str) -> dict:
    with db.tx() as t:
        t.run("UPDATE fyi_flags SET acknowledged_by = :u WHERE flag_id = :f", {"u": c.get("username"), "f": flag_id})
        engine.audit(t, c.get("username"), c["role"], "fyi_ack", flag_id, now=now_of(db))
    return {"ok": True}


def tickets(db: DB, c: dict) -> list[dict]:
    w, p = _in("facility_id", _facs(db, c, None))
    rows = db.query(f"""SELECT t.*, cv.lang, od.escalated_at AS overdue_escalated_at, tp.appointment_id AS booked_appointment,
                               tp.decided_at AS booked_at, da.phone AS driver_phone
                        FROM escalation_tickets t
                        LEFT JOIN conversations cv ON cv.shipment_id = t.shipment_id AND cv.driver_id = t.driver_id
                        LEFT JOIN ticket_overdue od ON od.ticket_id = t.ticket_id
                        LEFT JOIN ticket_progress tp ON tp.ticket_id = t.ticket_id
                        LEFT JOIN driver_accounts da ON da.driver_id = t.driver_id
                        WHERE {w.replace('facility_id', 't.facility_id')} ORDER BY t.status IN ('OPEN','TAKEN','CALLBACK') DESC,
                        CASE t.priority WHEN 'URGENT' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'NORMAL' THEN 2 ELSE 3 END, t.created_at""", p)
    return [{**{k: r[k] for k in ("ticket_id", "tier", "reason_code", "shipment_id", "driver_id", "priority", "status",
                                  "owner", "created_at", "sla_due", "overdue_escalated_at", "booked_appointment",
                                  "booked_at", "driver_phone")}, "driver_lang": r["lang"] or "en",
             # TAKEN + a booking = approved and waiting for delivery; closes by itself when the trip completes
             "in_progress": bool(r["booked_appointment"]) and r["status"] == "TAKEN",
             "handoff": json.loads(r["handoff"])} for r in rows]


def ticket(db: DB, c: dict, ticket_id: str) -> dict:
    t = [x for x in tickets(db, c) if x["ticket_id"] == ticket_id]
    if not t:
        raise engine.NotFound("ticket not found")
    k = f"{t[0]['driver_id']}:{t[0]['shipment_id']}"
    trail = db.query("SELECT * FROM conversation_messages WHERE session_key = :k ORDER BY at, message_id", {"k": k})
    audit_rows = db.query("SELECT at, actor, actor_role, action, entity, reason FROM audit_log WHERE entity = :s OR entity = :t "
                          "ORDER BY at", {"s": t[0]["shipment_id"], "t": ticket_id})
    return {**t[0], "analysis": _ticket_analysis(t[0]), "thread": [_msg(r, driver_view=False) for r in trail], "audit": audit_rows}


def _ticket_analysis(tk: dict) -> dict:
    """Coordinator-ready synthesis from the hand-off record (LLM understanding + deterministic engine evidence)."""
    h = tk.get("handoff") or {}
    understood = h.get("understood") or {}
    options = h.get("options") or []
    reason_lines: list[str] = []
    raw_reason = h.get("reason")
    if isinstance(raw_reason, dict):
        for item in (raw_reason.get("text") or []):
            txt = str(item).strip()
            if txt:
                reason_lines.append(txt)
    elif isinstance(raw_reason, str) and raw_reason.strip():
        reason_lines.append(raw_reason.strip())
    eta = h.get("eta") or {}
    recommendation = "CALLBACK_OR_ESCALATE"
    rec_note = "No feasible slot in the current constraints."
    suggested = None
    if options:
        first = options[0]
        recommendation = "APPROVE_TOP_OPTION"
        suggested = {
            "offer_id": first.get("offer_id"),
            "dock_code": first.get("dock_code"),
            "start": first.get("start"),
            "end": first.get("end"),
            "needs_approval": first.get("needs_approval"),
            "approval_kind": first.get("approval_kind"),
        }
        rec_note = f"Book {first.get('dock_code')} at {str(first.get('start', ''))[11:16]} as the top-ranked feasible option."
    top_options = [{
        "offer_id": o.get("offer_id"),
        "dock_code": o.get("dock_code"),
        "start": o.get("start"),
        "end": o.get("end"),
        "needs_approval": o.get("needs_approval"),
        "approval_kind": o.get("approval_kind"),
        "reason": ((o.get("reason") or {}).get("text") or [])[:2],
    } for o in options[:3]]
    return {
        "source": "llm+rules+engine",
        "intent": understood.get("intent"),
        "eta_hhmm": understood.get("eta_hhmm"),
        "confidence": understood.get("confidence", eta.get("confidence")),
        "recommendation": recommendation,
        "recommendation_note": rec_note,
        "suggested_offer": suggested,
        "reason_lines": reason_lines,
        "top_options": top_options,
        "rejected_docks": h.get("rejected_docks") or {},
        "contradictory": h.get("contradictory") or [],
    }


def take(db: DB, c: dict, ticket_id: str, action: str) -> dict:
    status = {"take": "TAKEN", "close": "RESOLVED", "handback": "OPEN"}[action]
    now = now_of(db)
    with db.tx() as t:
        tk = t.one("SELECT * FROM escalation_tickets WHERE ticket_id = :t", {"t": ticket_id})
        if not tk:
            raise engine.NotFound("ticket not found")
        t.run("UPDATE escalation_tickets SET status = :s, owner = :o, resolved_at = :r WHERE ticket_id = :t",
              {"s": status, "o": c.get("username") if action == "take" else tk["owner"],
               "r": now if action == "close" else None, "t": ticket_id})
        mode = "HUMAN" if action == "take" else "AGENT"
        t.run("UPDATE conversations SET mode = :m, owner_staff = :o WHERE shipment_id = :s AND driver_id = :d",
              {"m": mode, "o": c.get("username") if action == "take" else None, "s": tk["shipment_id"], "d": tk["driver_id"]})
        engine.audit(t, c.get("username"), c["role"], f"ticket_{action}", ticket_id, now=now)
    return {"ticket_id": ticket_id, "status": status}


def ticket_decision(db: DB, c: dict, ticket_id: str, decision: str, reason: str | None = None) -> dict:
    """Explicit coordinator decision path from ticket/dashboard: approve booking or mark callback/escalation."""
    decision = (decision or "").strip().lower()
    why = (reason or "").strip()
    if decision not in ("approve", "callback", "reject", "close"):
        raise engine.EngineError("decision must be approve, callback, reject or close")
    if not why:
        raise engine.EngineError("a decision reason is required")
    tk = ticket(db, c, ticket_id)
    _facs(db, c, tk["handoff"].get("facility_id") if isinstance(tk.get("handoff"), dict) else None)
    if decision == "approve":
        # Prefer the analyzed top option from the current hand-off; refresh options if needed.
        suggested = ((tk.get("analysis") or {}).get("suggested_offer") or {}).get("offer_id")
        offer_id = suggested
        if not offer_id:
            form = assist_extract(db, c, ticket_id)["form"]
            rec = assist_recommend(db, c, ticket_id, form)
            if not rec.get("options"):
                raise engine.EngineError("no feasible options to approve on this ticket")
            offer_id = rec["options"][0]["offer_id"]
        booked = assist_book(db, c, ticket_id, offer_id, why)
        return {"ticket_id": ticket_id, "status": "IN_PROGRESS", "decision": "APPROVED", "appointment": booked["appointment"]}

    now = now_of(db)
    if decision in ("reject", "close"):
        # reject: the coordinator spoke to the driver and declines the request (no suitable slot / not allowed): the
        # driver is told why and given the desk number. close: enough information, nothing more to do. Either way the
        # ticket is closed by a person with a reason; nothing is handed back to the agent.
        status = "CLOSED" if decision == "reject" else "RESOLVED"
        with db.tx() as t:
            row = t.one("SELECT shipment_id, driver_id FROM escalation_tickets WHERE ticket_id = :t", {"t": ticket_id})
            if not row:
                raise engine.NotFound("ticket not found")
            t.run("""UPDATE escalation_tickets SET status = :st, owner = COALESCE(owner, :o), resolved_at = :now
                     WHERE ticket_id = :t""", {"st": status, "o": c.get("username"), "now": now, "t": ticket_id})
            t.run("""UPDATE conversations SET mode = 'AGENT', owner_staff = NULL
                     WHERE shipment_id = :s AND driver_id = :d""",
                  {"s": row["shipment_id"], "d": row["driver_id"]})
            k = f"{row['driver_id']}:{row['shipment_id']}"
            if decision == "reject":
                desk = engine.coordinator_desk()
                msg = (f"The coordinator reviewed your request and could not approve it: {why[:240]}. "
                       f"Call the coordinator desk on {desk.get('phone', '')} if you need help.")
            else:
                msg = f"Your request was handled by the coordinator: {why[:240]}"
            t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_en, lang, payload, at)
                     VALUES (:id, :k, 'staff', :m, :en, 'en', :p, :now)""",
                  {"id": engine.new_id("MSG"), "k": k, "m": msg, "en": msg,
                   "p": json.dumps({"staff": c.get("username"), "kind": f"decision_{decision}"}), "now": now})
            engine.push_event(t, k, "STAFF_MESSAGE", {"text": msg, "ticket_id": ticket_id}, now)
            engine.audit(t, c.get("username"), c["role"], f"ticket_{decision}", ticket_id,
                         after={"decision": decision, "status": status}, reason=why[:240], now=now)
        return {"ticket_id": ticket_id, "status": status, "decision": decision.upper()}

    with db.tx() as t:
        row = t.one("SELECT shipment_id, driver_id FROM escalation_tickets WHERE ticket_id = :t", {"t": ticket_id})
        if not row:
            raise engine.NotFound("ticket not found")
        t.run("""UPDATE escalation_tickets
                 SET status = 'CALLBACK', owner = :o, resolved_at = NULL
                 WHERE ticket_id = :t""", {"o": c.get("username"), "t": ticket_id})
        t.run("""UPDATE conversations SET mode = 'HUMAN', owner_staff = :o
                 WHERE shipment_id = :s AND driver_id = :d""",
              {"o": c.get("username"), "s": row["shipment_id"], "d": row["driver_id"]})
        t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_en, lang, payload, at)
                 VALUES (:id, :k, 'staff', :m, :en, 'en', :p, :now)""",
              {"id": engine.new_id("MSG"), "k": f"{row['driver_id']}:{row['shipment_id']}",
               "m": f"Coordinator callback queued: {why[:240]}", "en": f"Coordinator callback queued: {why[:240]}",
               "p": json.dumps({"staff": c.get("username"), "kind": "decision_callback"}), "now": now})
        engine.audit(t, c.get("username"), c["role"], "ticket_callback", ticket_id,
                     after={"decision": "callback"}, reason=why[:240], now=now)
    return {"ticket_id": ticket_id, "status": "CALLBACK", "decision": "CALLBACK"}


def cancel_shipment(db: DB, c: dict, shipment_id: str, reason: str | None) -> dict:
    """Staff cancellation on behalf of driver with deterministic cleanup + audit."""
    why = (reason or "").strip()
    if not why:
        raise engine.EngineError("a cancellation reason is required")
    row = db.query("""SELECT shipment_id, driver_id, destination_facility_id, current_status
                      FROM shipments WHERE shipment_id = :s""", {"s": shipment_id})
    if not row:
        raise engine.NotFound("shipment not found")
    info = row[0]
    _facs(db, c, info["destination_facility_id"])
    now = now_of(db)
    if info["current_status"] == "COMPLETED":
        raise engine.EngineError("completed shipments cannot be cancelled")
    with db.tx() as t:
        cur = repo.current_appointment(t, shipment_id)
        if cur:
            t.run("""UPDATE appointments
                     SET appointment_status = 'CANCELLED', is_current = 0, cancelled_at = :now,
                         cancellation_reason = :r, updated_at = :now
                     WHERE appointment_id = :a""",
                  {"a": cur["appointment_id"], "r": f"Cancelled by operations: {why[:240]}", "now": now})
            t.run("""UPDATE slot_claims SET active = 0
                     WHERE holder_kind = 'APPOINTMENT' AND holder_id = :a AND active = 1""",
                  {"a": cur["appointment_id"]})
        holds = t.all("SELECT hold_id FROM holds WHERE shipment_id = :s AND status IN ('HELD','PENDING_APPROVAL')",
                      {"s": shipment_id})
        for h in holds:
            t.run("UPDATE holds SET status = 'RELEASED' WHERE hold_id = :h", {"h": h["hold_id"]})
            t.run("UPDATE slot_claims SET active = 0 WHERE holder_kind = 'HOLD' AND holder_id = :h AND active = 1",
                  {"h": h["hold_id"]})
            t.run("""UPDATE approvals
                     SET status = 'REJECTED', decided_by = :by, decided_at = :now, reason = :r
                     WHERE hold_id = :h AND status = 'PENDING'""",
                  {"h": h["hold_id"], "by": c.get("username"), "now": now, "r": f"Shipment cancelled: {why[:240]}"})
        t.run("""UPDATE approvals
                 SET status = 'REJECTED', decided_by = :by, decided_at = :now, reason = :r
                 WHERE shipment_id = :s AND status = 'PENDING'""",
              {"s": shipment_id, "by": c.get("username"), "now": now, "r": f"Shipment cancelled: {why[:240]}"})
        t.run("""UPDATE escalation_tickets
                 SET status = 'CLOSED', resolved_at = :now, owner = COALESCE(owner, :o)
                 WHERE shipment_id = :s AND status IN ('OPEN','TAKEN','CALLBACK')""",
              {"s": shipment_id, "now": now, "o": c.get("username")})
        t.run("UPDATE shipments SET current_status = 'CANCELLED', updated_at = :now WHERE shipment_id = :s",
              {"s": shipment_id, "now": now})
        t.run("UPDATE trip_codes SET revoked_at = COALESCE(revoked_at, :now) WHERE shipment_id = :s",
              {"s": shipment_id, "now": now})
        sk = engine.session_for(t, shipment_id)
        if sk:
            msg = f"Shipment {shipment_id} was cancelled by operations: {why[:240]}"
            t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_en, lang, payload, at)
                     VALUES (:id, :k, 'staff', :m, :en, 'en', :p, :now)""",
                  {"id": engine.new_id("MSG"), "k": sk, "m": msg, "en": msg,
                   "p": json.dumps({"staff": c.get("username"), "kind": "shipment_cancelled"}), "now": now})
            engine.push_event(t, sk, "SHIPMENT_CANCELLED",
                              {"shipment_id": shipment_id, "reason": why[:240], "by": c.get("username")}, now)
        engine.audit(t, c.get("username"), c["role"], "shipment_cancelled", shipment_id,
                     before={"status": info["current_status"], "appointment": cur["appointment_id"] if cur else None},
                     after={"status": "CANCELLED"}, reason=why[:240], now=now)
    return {"shipment_id": shipment_id, "status": "CANCELLED", "cancelled_by": c.get("username"),
            "reason": why[:240]}


def staff_preview(db: DB, c: dict, ticket_id: str, text_en: str) -> dict:
    """Two-version preview: English as typed + the driver's language. Numbers and times must match or sending is
    blocked. Offline the translation step is the template/LLM-unavailable path, labelled as such."""
    from agent import guards, models
    from agent.understand import _prompt

    tk = ticket(db, c, ticket_id)
    lang = tk["driver_lang"]
    translated, source = text_en, "none (driver reads English)"
    if lang != "en":
        try:
            translated = models.text(_prompt("translate").replace("{target}", lang) + f"\n<<<{text_en}>>>")
            source = "machine translation"
        except models.ModelUnavailable:
            translated, source = text_en, "translation unavailable offline: English will be sent"
    ok = guards.same_facts(text_en, translated) and guards.same_facts(translated, text_en)
    pid = engine.new_id("PRV")
    with db.tx() as t:
        t.run("INSERT INTO idempotency (key, scope, response, created_at) VALUES (:k, 'staff_preview', :r, :now)",
              {"k": pid, "r": json.dumps({"ticket_id": ticket_id, "en": text_en, "translated": translated, "lang": lang,
                                          "ok": ok}), "now": now_of(db)})
    return {"preview_id": pid, "en": text_en, "driver_lang": lang, "text_translated": translated,
            "translation_source": source, "facts_match": ok}


def staff_send(db: DB, c: dict, ticket_id: str, preview_id: str) -> dict:
    row = db.query("SELECT response FROM idempotency WHERE key = :k AND scope = 'staff_preview'", {"k": preview_id})
    if not row:
        raise engine.NotFound("preview not found")
    p = json.loads(row[0]["response"])
    if p["ticket_id"] != ticket_id or not p["ok"]:
        raise engine.EngineError("numbers or times differ between the two versions; edit and preview again")
    tk = ticket(db, c, ticket_id)
    k = f"{tk['driver_id']}:{tk['shipment_id']}"
    now = now_of(db)
    with db.tx() as t:
        t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_en, lang, payload, at)
                 VALUES (:id, :k, 'staff', :m, :en, :l, :p, :now)""",
              {"id": engine.new_id("MSG"), "k": k, "m": p["translated"], "en": p["en"], "l": p["lang"],
               "p": json.dumps({"staff": c.get("username")}), "now": now})
        engine.push_event(t, k, "STAFF_MESSAGE", {"text": p["translated"]}, now)
        engine.audit(t, c.get("username"), c["role"], "staff_message", ticket_id, now=now)
    return {"ok": True}


# ------------------------------------------------------------------------------------------- assisted booking
def assist_extract(db: DB, c: dict, ticket_id: str) -> dict:
    """LLM extraction into an editable form (offline: from the hand-off record's structured understanding)."""
    tk = ticket(db, c, ticket_id)
    h = tk["handoff"]
    u = h.get("understood") or {}
    eta = repo.day_time(now_of(db), u["eta_hhmm"]) if u.get("eta_hhmm") else (h.get("eta") or {}).get("at")
    return {"form": {"eta": eta, "confidence": u.get("confidence", (h.get("eta") or {}).get("confidence", "MEDIUM")),
                     "latest_finish": repo.day_time(now_of(db), u["latest_finish_hhmm"]) if u.get("latest_finish_hhmm") else None,
                     "constraints": [], "lang": tk["driver_lang"], "reason": h.get("reason")}, "source": "hand-off record"}


def assist_recommend(db: DB, c: dict, ticket_id: str, form: dict) -> dict:
    """The engine ranks (never the LLM). The coordinator's corrected ETA is recorded as a warehouse estimate."""
    tk = ticket(db, c, ticket_id)
    now = now_of(db)
    if form.get("eta"):
        eta_override(db, c, tk["shipment_id"], form["eta"], "WAREHOUSE_ESTIMATE", "assisted booking form",
                     form.get("confidence", "MEDIUM"))
    res = engine.offer(db, tk["shipment_id"], f"assist:{ticket_id}", now, latest_finish=form.get("latest_finish"), k=10)
    return {"options": res["offers"][:3], "all_feasible": res["offers"], "context": {
        "earliest_start": res["context"]["earliest_start"], "rejected_docks": res["context"]["rejected_docks"]}}


def assist_explain(db: DB, c: dict, ticket_id: str, offer_ids: list[str]) -> dict:
    tk = ticket(db, c, ticket_id)
    rows = [r for r in db.query("SELECT * FROM offers WHERE session_key = :k", {"k": f"assist:{ticket_id}"})
            if r["offer_id"] in offer_ids]
    expl = {r["offer_id"]: "; ".join(json.loads(r["reason"])["text"]) for r in rows}
    first = rows[0] if rows else None
    msg = None
    if first:
        dock = _dock_code(db, first["dock_id"])
        msg = {"en": i18n.render("held", "en", dock=dock, start=first["start_ts"][11:16], end=first["end_ts"][11:16],
                                 expires="-").split(" for you")[0],
               "translated": i18n.render("option_line", tk["driver_lang"], dock=dock, start=first["start_ts"][11:16],
                                         end=first["end_ts"][11:16])}
    return {"explanations": expl, "driver_message": msg, "source": "engine reasons (LLM wording when online)"}


def assist_book(db: DB, c: dict, ticket_id: str, offer_id: str, override_reason: str | None) -> dict:
    tk = ticket(db, c, ticket_id)
    o = db.query("SELECT rank FROM offers WHERE offer_id = :o AND session_key = :k", {"o": offer_id, "k": f"assist:{ticket_id}"})
    if not o:
        raise engine.NotFound("offer not found for this ticket")
    if o[0]["rank"] != 1 and not (override_reason or "").strip():
        raise engine.EngineError("an override reason is required when not booking the top-ranked option")
    now = now_of(db)
    h = engine.hold(db, offer_id, f"assist:{ticket_id}", now, kind="STAFF", actor=c.get("username", "staff"))
    res = engine.confirm(db, h["hold_id"], f"assist:{ticket_id}", now, actor=c.get("username", "staff"),
                         booking_source="MANUAL_OVERRIDE", skip_approval=True)
    with db.tx() as t:
        engine.audit(t, c.get("username"), c["role"], "assisted_booking", res["appointment"]["appointment_id"],
                     after={"ticket": ticket_id, "rank": o[0]["rank"]}, reason=override_reason, now=now)
        # Booked by the coordinator: the ticket stays in progress (TAKEN) until the trip is delivered or cancelled;
        # the sweep closes it then (remediate.close_delivered).
        t.run("UPDATE escalation_tickets SET status = 'TAKEN', resolved_at = NULL, owner = :o WHERE ticket_id = :t",
              {"o": c.get("username"), "t": ticket_id})
        t.run("DELETE FROM ticket_progress WHERE ticket_id = :t", {"t": ticket_id})
        t.run("""INSERT INTO ticket_progress (ticket_id, shipment_id, appointment_id, decided_by, decided_at)
                 VALUES (:t, :s, :a, :by, :now)""", {"t": ticket_id, "s": tk["shipment_id"],
                                                     "a": res["appointment"]["appointment_id"], "by": c.get("username"),
                                                     "now": now})
        t.run("UPDATE conversations SET mode = 'AGENT', owner_staff = NULL WHERE shipment_id = :s AND driver_id = :d",
              {"s": tk["shipment_id"], "d": tk["driver_id"]})
        k = f"{tk['driver_id']}:{tk['shipment_id']}"
        a = res["appointment"]
        lang = tk["driver_lang"]
        text = i18n.render("confirmed", lang, dock=_dock_code(db, a["dock_id"]), start=a["start"][11:16],
                           end=a["end"][11:16], facility="", gate=add_minutes(a["start"], -10)[11:16]).replace(" , ", " ")
        t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_en, lang, at)
                 VALUES (:id, :k, 'staff', :m, :en, :l, :now)""",
              {"id": engine.new_id("MSG"), "k": k, "m": text, "en": text if lang == "en" else None, "l": lang, "now": now})
        engine.push_event(t, k, "CONFIRMED", a, now)
    return {"appointment": res["appointment"]}


# ------------------------------------------------------------------------------------------- ops controls
def propose_swap(db: DB, c: dict, shipment_a: str, shipment_b: str, why: str) -> dict:
    """Coordinator proposes swapping two confirmed bookings at their facility (e.g. a CRITICAL load into a NORMAL
    load's earlier slot). The engine checks both trucks fit the other's dock and time; the swap itself happens only
    when an approval is granted (tier 2, atomic)."""
    if shipment_a == shipment_b:
        raise engine.EngineError("pick two different trips")
    if not (why or "").strip():
        raise engine.EngineError("a reason is required for a swap")
    appts = []
    for sid in (shipment_a, shipment_b):
        r = db.query("""SELECT a.appointment_id, s.destination_facility_id AS f FROM appointments a
                        JOIN shipments s ON s.shipment_id = a.shipment_id
                        WHERE a.shipment_id = :s AND a.is_current = 1 AND a.appointment_status IN ('CONFIRMED', 'PENDING_CONFIRMATION')""",
                     {"s": sid})
        if not r:
            raise engine.NotFound(f"{sid} has no current booking")
        _facs(db, c, r[0]["f"])
        appts.append(r[0])
    if appts[0]["f"] != appts[1]["f"]:
        raise engine.EngineError("both trips must be at the same facility")
    return engine.request_swap(db, appts[0]["appointment_id"], appts[1]["appointment_id"], c.get("username") or "staff",
                               now_of(db), why.strip()[:300])


def eta_override(db: DB, c: dict, shipment_id: str, eta: str, source: str, reason: str, confidence: str = "HIGH") -> dict:
    src = {"OPS_OVERRIDE": "OPERATIONS_OVERRIDE"}.get(source, source)
    if src not in ("OPERATIONS_OVERRIDE", "WAREHOUSE_ESTIMATE"):
        raise engine.EngineError("source must be OPS_OVERRIDE or WAREHOUSE_ESTIMATE")
    s = db.query("SELECT destination_facility_id f FROM shipments WHERE shipment_id = :s", {"s": shipment_id})
    if not s:
        raise engine.NotFound("shipment not found")
    _facs(db, c, s[0]["f"])
    now = now_of(db)
    with db.tx() as t:
        t.run("""INSERT INTO eta_updates (eta_update_id, shipment_id, source_type, declared_eta_ts, confidence_code, note,
                 created_at) VALUES (:id, :s, :src, :eta, :c, :n, :now)""",
              {"id": engine.new_id("ETA"), "s": shipment_id, "src": src, "eta": eta, "c": confidence, "n": reason, "now": now})
        engine.audit(t, c.get("username"), c["role"], "eta_override", shipment_id, after={"eta": eta, "source": src},
                     reason=reason, now=now)
    return {"ok": True}


def dock_event(db: DB, c: dict, dock_id: str, event_type: str, start: str, end: str | None, reason: str) -> dict:
    d = db.query("SELECT facility_id FROM docks WHERE dock_id = :d", {"d": dock_id})
    if not d:
        raise engine.NotFound("dock not found")
    _facs(db, c, d[0]["facility_id"])
    return engine.apply_dock_event(db, dock_id, event_type, start, end, reason, now_of(db), actor=c.get("username", "ops"))


def alerts(db: DB, c: dict) -> list[dict]:
    rows = db.query("""SELECT d.*, x.outcome, x.detail AS handled, x.ticket_id, x.at AS handled_at FROM data_alerts d
                       LEFT JOIN data_alert_actions x ON x.alert_id = d.alert_id
                       ORDER BY CASE d.status WHEN 'ESCALATED' THEN 0 WHEN 'OPEN' THEN 1 WHEN 'AGENT_HANDLING' THEN 2
                                ELSE 3 END, CASE d.severity WHEN 'HIGH' THEN 0 WHEN 'MEDIUM' THEN 1 ELSE 2 END, d.code""")
    return [{"id": r["alert_id"], "code": r["code"], "severity": r["severity"], "entities": json.loads(r["entities"]),
             "detail": r["detail"], "action": r["action"], "status": r["status"], "outcome": r["outcome"],
             "handled": r["handled"], "ticket_id": r["ticket_id"], "handled_at": r["handled_at"]} for r in rows]


def ack_alert(db: DB, c: dict, alert_id: str) -> dict:
    with db.tx() as t:
        t.run("UPDATE data_alerts SET status = 'ACKNOWLEDGED' WHERE alert_id = :a", {"a": alert_id})
        engine.audit(t, c.get("username"), c["role"], "alert_ack", alert_id, now=now_of(db))
    return {"ok": True}


def notifications(db: DB, c: dict) -> list[dict]:
    return db.query("SELECT * FROM notifications ORDER BY created_at DESC LIMIT 200")


def metrics(db: DB, c: dict, detail: bool = False) -> dict:
    from common.settings import results_dir

    def read(name):
        p = results_dir() / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    scen = read("scenario_run.json") or {}
    m = scen.get("measures", {})
    gates = [
        {"name": "Conflicting allocations", "target": "0", "value": m.get("3_conflicting_allocations"),
         "pass": m.get("3_conflicting_allocations") == 0},
        {"name": "Priority-policy violations", "target": "0", "value": (m.get("8_priority_policy_violations") or {}).get("count"),
         "pass": (m.get("8_priority_policy_violations") or {}).get("count") == 0},
        {"name": "No-slot escalations with hand-off", "target": "100%",
         "value": m.get("5_no_slot_escalations_handled"), "pass": bool(m.get("5_no_slot_escalations_handled"))},
        {"name": "Clarification turns (max)", "target": "≤ 2", "value": (m.get("9_clarification_turns") or {}).get("max"),
         "pass": ((m.get("9_clarification_turns") or {}).get("max") or 0) <= 2},
    ]
    race = read("race_50.json") or {}
    gates.append({"name": "50-way race winners", "target": "1", "value": race.get("winners"), "pass": race.get("winners") == 1})
    tiers_rows = db.query("SELECT tier, COUNT(*) n FROM escalation_tickets GROUP BY tier")
    errors: dict[str, str] = {}

    def safe(name, fn, default=None):
        # One broken section must not blank the whole Metrics page: log it, show the rest.
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            log.exception("metrics section %s failed", name)
            errors[name] = f"{type(e).__name__}: {e}"[:200]
            return default

    empty = {"3_conflicting_allocations": None, "1_time_to_usable_outcome": {"p95_ms": None},
             "9_clarification_turns": {"max": None}, "5_no_slot_escalations_handled": {"tickets": 0, "with_handoff": 0}}
    live = safe("live_measures", lambda: live_measures(db), empty)
    gates = [
        {"name": "Conflicting allocations (live DB)", "target": "0", "value": live["3_conflicting_allocations"],
         "pass": live["3_conflicting_allocations"] == 0},
        # no live traffic yet -> "no data" (pass = None), never a pass the system has not earned
        {"name": "Turn time p95 (live)", "target": "≤ 10 s", "value": live["1_time_to_usable_outcome"]["p95_ms"],
         "pass": None if live["1_time_to_usable_outcome"]["p95_ms"] is None
         else live["1_time_to_usable_outcome"]["p95_ms"] <= 10000},
        {"name": "Clarification turns max (live)", "target": "≤ 2", "value": live["9_clarification_turns"]["max"],
         "pass": None if not live.get("conversations") else (live["9_clarification_turns"]["max"] or 0) <= 2},
        {"name": "Tier-3 tickets with hand-off (live)", "target": "100%", "value": live["5_no_slot_escalations_handled"],
         "pass": None if not live["5_no_slot_escalations_handled"]["tickets"]
         else live["5_no_slot_escalations_handled"]["tickets"] == live["5_no_slot_escalations_handled"]["with_handoff"]},
    ] + [dict(g, name=g["name"] + " (offline run)") for g in gates]

    def _online():
        from evals import online

        return online.summary(db)

    judged = safe("online_judge", _online, {"judged": 0})
    if judged.get("judged"):
        gates.insert(4, {"name": "LLM judge: live replies acceptable", "target": "≥ 90%",
                         "value": f"{judged['labels']['acceptable']}/{judged['judged']}",
                         "pass": judged["acceptable_share"] >= 0.9})
    clock = {"mode": "real" if Clock(db).is_real() else "pinned", "now": now_of(db)}
    base = {"measures": live, "measures_offline": m, "gates": gates, "online_judge": judged, "clock": clock, "tiers": tiers_rows, "replay": scen.get("replay"),
            "section_errors": errors, "links": {"langsmith": (_langsmith_base() or "")[:-2] or None}}
    if not detail:
        # Keep default payload small and quick for live dashboards; detailed sections are lazy-loaded by the UI.
        return base
    return {**base,
            "testing": safe("testing", lambda: testing(db)),
            "ops": safe("ops", lambda: ops_breakdown(db)),
            "models": {"langid": read("langid_eval.json"), "eta_slip": read("eta_slip_eval.json")},
            "evals": read("eval_report.json")}


def ops_breakdown(db: DB) -> dict:
    """Operating view: who decided (system vs people), model calls, slowest turns, escalations."""
    from common.clock import minutes_between

    def med(xs):
        xs = sorted(x for x in xs if x is not None)
        return round(xs[len(xs) // 2], 1) if xs else None

    ap = db.query("SELECT status, decided_by, requested_at, decided_at FROM approvals")
    tk = db.query("SELECT reason_code, status, owner, created_at, sla_due, resolved_at FROM escalation_tickets")
    booked = db.query("""SELECT COUNT(*) AS n FROM audit_log WHERE action IN ('booking_confirmed', 'booking_swapped')""")[0]["n"]
    people: dict[str, int] = {}
    for a in ap:
        if a["decided_by"]:
            people[a["decided_by"]] = people.get(a["decided_by"], 0) + 1
    for t in tk:
        if t["owner"]:
            people[t["owner"]] = people.get(t["owner"], 0) + 1
    by_reason: dict[str, int] = {}
    for t in tk:
        by_reason[t["reason_code"]] = by_reason.get(t["reason_code"], 0) + 1
    calls: dict[str, dict] = {}
    slow = []
    for r in db.query("SELECT session_key, turn_ms, branch, tier, llm_calls, at FROM agent_turns"):
        slow.append({k: r[k] for k in ("session_key", "turn_ms", "branch", "tier", "at")})
        for c in json.loads(r["llm_calls"] or "[]"):
            m = calls.setdefault(c.get("model") or "?", {"calls": 0, "ok": 0, "ms": [], "in": 0, "out": 0})
            m["calls"] += 1
            m["ok"] += 1 if c.get("ok") else 0
            m["ms"].append(c.get("ms"))
            m["in"] += c.get("input_tokens") or 0
            m["out"] += c.get("output_tokens") or 0
    from agent.turnlog import cost_usd

    model_rows = [{"model": k, "calls": v["calls"], "ok_share": round(v["ok"] / v["calls"], 3), "p50_ms": med(v["ms"]),
                   "tokens_in": v["in"], "tokens_out": v["out"],
                   "cost_usd": cost_usd([{"model": k, "input_tokens": v["in"], "output_tokens": v["out"]}])}
                  for k, v in calls.items()]
    return {
        "decided_by": {"system_booked": booked,
                       "approvals": {s: sum(1 for a in ap if a["status"] == s) for s in ("PENDING", "APPROVED", "REJECTED", "EXPIRED")},
                       "tickets": {s: sum(1 for t in tk if t["status"] == s) for s in ("OPEN", "TAKEN", "CALLBACK", "RESOLVED", "CLOSED")}},
        "people": [{"who": k, "decisions": v} for k, v in sorted(people.items(), key=lambda x: -x[1])],
        "approval_decision_min_median": med([minutes_between(a["requested_at"], a["decided_at"]) for a in ap if a["decided_at"]]),
        "ticket_resolve_min_median": med([minutes_between(t["created_at"], t["resolved_at"]) for t in tk if t["resolved_at"]]),
        "tickets_past_sla_open": sum(1 for t in tk if t["status"] in ("OPEN", "TAKEN", "CALLBACK") and t["sla_due"] < now_of(db)),
        "priority_protections": db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'priority_protected'")[0]["n"],
        "escalations_by_reason": by_reason,
        "model_calls": model_rows,
        "slowest_turns": sorted(slow, key=lambda r: -(r["turn_ms"] or 0))[:5],
    }


def testing(db: DB) -> dict:
    """Published test and evaluation runs (common/publish.py): the latest of each kind plus a short history."""
    try:
        rows = db.query("SELECT kind, label, at, version, passed, total, summary FROM eval_runs ORDER BY at DESC")
    except Exception:  # noqa: BLE001 - table not migrated yet
        return {"latest": {}, "history": []}
    latest: dict[str, dict] = {}
    for r in rows:
        if r["kind"] not in latest:
            latest[r["kind"]] = {**r, "summary": json.loads(r["summary"])}
    hist = [{k: r[k] for k in ("kind", "label", "at", "version", "passed", "total")} for r in rows[:40]]
    return {"latest": latest, "history": hist}


def live_measures(db: DB) -> dict:
    """The brief's 9 measures computed from the live database (what has actually happened in this deployment)."""
    from scripts import evidence

    turns_ = db.query("SELECT session_key, turn_ms, tier, understand_source, cost_usd FROM agent_turns")
    ms = sorted(t["turn_ms"] for t in turns_ if t["turn_ms"] is not None)

    def pct(q):
        return round(ms[min(len(ms) - 1, int(q * len(ms)))], 1) if ms else None

    per_session: dict[str, int] = {}
    for t in turns_:
        per_session[t["session_key"]] = per_session.get(t["session_key"], 0) + 1
    sessions = set(per_session)
    human = {r["session_key"] for r in db.query("SELECT session_key FROM conversations WHERE mode = 'HUMAN'")}
    t3 = db.query("SELECT ticket_id, handoff FROM escalation_tickets WHERE tier = 3")
    ev = evidence.run(db)  # {check name: offending rows}; every list must be empty
    conflicts = sum(len(v) for v in ev.values())
    invalid = db.query("""SELECT COUNT(*) n FROM audit_log WHERE action IN ('hold_invalidated', 'slot_taken')""")[0]["n"]
    shown = db.query("SELECT COALESCE(SUM(offer_count), 0) n FROM agent_turns")[0]["n"]
    waits = db.query("""SELECT a.appointment_id, sl.slot_start_ts, s.latest_eta_ts FROM appointments a
                        JOIN appointment_slots sl ON sl.slot_id = a.slot_id JOIN shipments s ON s.shipment_id = a.shipment_id
                        WHERE a.is_current = 1 AND a.appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION')
                          AND EXISTS (SELECT 1 FROM audit_log l WHERE l.entity = a.appointment_id
                                      AND l.action IN ('booking_confirmed','booking_swapped'))""")
    from common.clock import minutes_between

    wait_min = [max(0, minutes_between(w["latest_eta_ts"], w["slot_start_ts"])) for w in waits if w["latest_eta_ts"]]
    clar = [r["clarify_count"] for r in db.query("SELECT clarify_count FROM conversations")]
    return {
        "1_time_to_usable_outcome": {"p50_ms": pct(0.5), "p95_ms": pct(0.95),
                                     "turns_per_case_max": max(per_session.values()) if per_session else 0},
        "2_share_resolved_without_takeover": round(len(sessions - human) / len(sessions), 3) if sessions else None,
        "3_conflicting_allocations": conflicts,
        "4_options_later_found_infeasible": {"count": invalid, "offers_shown": shown},
        "5_no_slot_escalations_handled": {"tickets": len(t3), "with_handoff": sum(1 for r in t3 if r["handoff"])},
        "6_driver_waiting_min": {"avg": round(sum(wait_min) / len(wait_min), 1) if wait_min else None,
                                 "max": max(wait_min) if wait_min else None, "bookings": len(wait_min)},
        "8_priority_policy_violations": {"count": None, "note": "computed by the scenario run and the replay"},
        "9_clarification_turns": {"max": max(clar) if clar else 0, "median": sorted(clar)[len(clar) // 2] if clar else 0},
        "conversations": len(sessions), "turns": len(turns_),
        "llm_share": round(sum(1 for t in turns_ if t["understand_source"] == "llm") / len(turns_), 3) if turns_ else None,
        "cost_usd_total": round(sum(t["cost_usd"] or 0 for t in turns_), 4),
        "cost_usd_per_conversation": round(sum(t["cost_usd"] or 0 for t in turns_) / len(sessions), 5) if sessions else None,
        "integrity_checks": {"run": len(ev), "failing": [k for k, v in ev.items() if v]},
    }


def killswitch(db: DB, c: dict, on: bool) -> dict:
    with db.tx() as t:
        t.run("UPDATE settings_flags SET value = :v WHERE name = 'killswitch'", {"v": "on" if on else "off"})
        engine.audit(t, c.get("username"), c["role"], "killswitch", "killswitch", after={"on": on}, now=now_of(db))
    return {"on": on}


FLAG_NAMES = ("llm_order", "llm_canary_drivers", "llm_canary_order")


def flags(db: DB, c: dict) -> dict:
    """Runtime feature flags + what they resolve to (admin)."""
    from agent import models
    from common.config import load

    rows = {r["name"]: r["value"] for r in db.query("SELECT name, value FROM settings_flags")}
    return {"flags": {k: rows.get(k, "") for k in FLAG_NAMES}, "killswitch": rows.get("killswitch", "off"),
            "models": sorted(load("models").get("catalogue", {})), "default_order": models.default_order(),
            "effective_order": models.order_from_flags(rows, None)}


def set_flag(db: DB, c: dict, name: str, value: str) -> dict:
    """Change a model-routing flag at runtime (no deploy). Values are validated; every change is audited."""
    from common.config import load

    if name not in FLAG_NAMES:
        raise engine.EngineError(f"unknown flag {name}; allowed: {', '.join(FLAG_NAMES)}")
    value = ",".join(x.strip() for x in (value or "").split(",") if x.strip())
    if name in ("llm_order", "llm_canary_order"):
        known = set(load("models").get("catalogue", {}))
        bad = [x for x in value.split(",") if x and x not in known]
        if bad:
            raise engine.EngineError(f"unknown model(s) {bad}; allowed: {sorted(known)}")
    if name == "llm_canary_drivers" and any(not x.startswith("DRV") for x in value.split(",") if x):
        raise engine.EngineError("llm_canary_drivers takes driver IDs such as DRV013")
    with db.tx() as t:
        before = t.one("SELECT value FROM settings_flags WHERE name = :n", {"n": name})
        if before is None:
            t.run("INSERT INTO settings_flags (name, value) VALUES (:n, :v)", {"n": name, "v": value})
        else:
            t.run("UPDATE settings_flags SET value = :v WHERE name = :n", {"n": name, "v": value})
        engine.audit(t, c.get("username"), c["role"], "flag_changed", name,
                     before={"value": (before or {}).get("value")}, after={"value": value}, now=now_of(db))
    return flags(db, c)


def run_scenario(db: DB, c: dict, name: str) -> dict:
    from common.settings import get_settings

    if get_settings().app_env not in ("local", "demo"):
        raise Forbidden("scenario runner is local/demo only")
    now = now_of(db)
    if name == "replay":
        from scripts.replay import SEED_CASE

        return replay(db, SEED_CASE, now)
    if name == "breakdown_d3":
        return engine.apply_dock_event(db, "DOCK-JAI-D3", "BREAKDOWN", now, add_minutes(now, 120), "demo breakdown", now)
    if name == "advance_clock_5m":
        if Clock(db).is_real():
            raise engine.EngineError("The clock follows real time in this deployment; it cannot be advanced.")
        Clock(db).advance(300)
        return {"now": now_of(db), "swept": engine.sweep(db, now_of(db))}
    if name == "no_slot_shp1015":
        return handle_message(db, "DRV015", "SHP1015", "Evening traffic. ETA 6:30. Can the reefer unload tonight?", now)
    if name == "delay_shp1006":
        return handle_message(db, "DRV006", "SHP1006", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?", now)
    raise engine.NotFound(f"unknown scenario {name}")


def contention_tick(db: DB) -> dict:
    """Scheduler job: batch requests that arrived in the contention window and decide who sees which block first."""
    now = now_of(db)
    rows = db.query("""SELECT DISTINCT o.shipment_id, MIN(o.created_at) AS at FROM offers o WHERE o.superseded = 0
                       AND o.expires_at > :now AND o.session_key NOT LIKE 'assist:%' GROUP BY o.shipment_id""", {"now": now})
    if len(rows) < 2:
        return {"batched": 0}
    from capacity.allocate import allocate_batch

    plan = allocate_batch(db, [Request(r["shipment_id"], r["at"]) for r in rows], now)
    return {"batched": len(rows), "plan": plan}


# ------------------------------------------------------------------------------------------- conversations + traces
def _tool_loops(db: DB, turn_ids: list[str]) -> dict[str, dict]:
    """turn_id -> {outcome, rounds, tool_calls} for turns that used the read-only agentic loop."""
    if not turn_ids:
        return {}
    keys = {f"t{i}": t for i, t in enumerate(turn_ids)}
    try:
        rows = db.query(f"SELECT * FROM turn_tool_loop WHERE turn_id IN ({','.join(':' + k for k in keys)})", keys)
    except Exception:  # noqa: BLE001 - table not migrated yet
        return {}
    return {r["turn_id"]: {"outcome": r["outcome"], "rounds": r["rounds"], "tool_calls": json.loads(r["tool_calls"] or "[]")}
            for r in rows}


def _turn_out(r: dict) -> dict:
    out = dict(r)
    for k in ("understood", "pii_found", "signals", "steps", "llm_calls"):
        out[k] = json.loads(r[k]) if r.get(k) else ([] if k != "understood" else None)
    out["links"] = trace_links(r.get("request_id"), r.get("langsmith_run_id"))
    return out


_LS_BASE: list = []  # cached "https://smith.langchain.com/o/<org>/projects/p/<project>/r/" (one lookup per container)


def _langsmith_base() -> str | None:
    if not _LS_BASE:
        base = None
        try:
            import os

            from langsmith import Client  # type: ignore[import-not-found]

            if os.environ.get("LANGSMITH_API_KEY"):
                cl = Client()
                pid = cl.read_project(project_name=os.environ.get("LANGSMITH_PROJECT", "docksaarthi")).id
                base = f"{cl._host_url}/o/{cl._get_tenant_id()}/projects/p/{pid}/r/"  # noqa: SLF001 - SDK's own URL parts
        except Exception:  # noqa: BLE001 - a missing link must never break the console
            log.warning("langsmith link unavailable")
        _LS_BASE.append(base)
    return _LS_BASE[0]


def trace_links(rid: str | None, run_id: str | None) -> dict:
    """One request ID ties the console turn to CloudWatch (gateway and AgentCore logs) and to the LangSmith run."""
    import os
    from urllib.parse import quote

    region = os.environ.get("AWS_REGION")
    group = os.environ.get("AWS_LAMBDA_LOG_GROUP_NAME")
    cw = None
    if region and group and rid and rid != "-":
        enc = lambda v: quote(quote(v, safe=""), safe="").replace("%", "$")  # noqa: E731 - CloudWatch console encoding
        cw = (f"https://{region}.console.aws.amazon.com/cloudwatch/home?region={region}#logsV2:log-groups/log-group/"
              f"{enc(group)}/log-events$3FfilterPattern$3D{enc(chr(34) + rid + chr(34))}")
    base = _langsmith_base() if run_id else None
    return {"request_id": rid, "cloudwatch": cw, "langsmith": f"{base}{run_id}?poll=true" if base and run_id else None}


def conversations(db: DB, c: dict, limit: int = 100) -> list[dict]:
    """Every driver conversation in the caller's facilities, newest first, with its latest turn outcome."""
    facs = _facs(db, c, None)
    w, p = _in("s.destination_facility_id", facs)
    rows = db.query(f"""SELECT cv.session_key, cv.driver_id, cv.shipment_id, cv.mode, cv.stage, cv.lang, cv.updated_at,
                               s.destination_facility_id AS facility_id, s.priority_code,
                               (SELECT COUNT(*) FROM agent_turns tn WHERE tn.session_key = cv.session_key) AS turns,
                               (SELECT MAX(tn.tier) FROM agent_turns tn WHERE tn.session_key = cv.session_key) AS max_tier
                        FROM conversations cv JOIN shipments s ON s.shipment_id = cv.shipment_id
                        WHERE {w} ORDER BY cv.updated_at DESC LIMIT {int(limit)}""", p)
    return rows


def conversation(db: DB, c: dict, session_key: str) -> dict:
    cv = db.query("""SELECT cv.*, s.destination_facility_id AS facility_id FROM conversations cv
                     JOIN shipments s ON s.shipment_id = cv.shipment_id WHERE cv.session_key = :k""", {"k": session_key})
    if not cv:
        raise engine.EngineError("conversation not found")
    _facs(db, c, cv[0]["facility_id"])  # scope check
    msgs = db.query("SELECT * FROM conversation_messages WHERE session_key = :k ORDER BY at, message_id", {"k": session_key})
    turns = db.query("SELECT * FROM agent_turns WHERE session_key = :k ORDER BY at, turn_id", {"k": session_key})
    try:
        confs = {r["turn_id"]: {"score": r["score"], "band": r["band"], "reasons": json.loads(r["reasons"])}
                 for r in db.query("SELECT * FROM turn_confidence WHERE session_key = :k", {"k": session_key})}
    except Exception:  # noqa: BLE001 - table not migrated yet
        confs = {}
    loops = _tool_loops(db, [t["turn_id"] for t in turns])
    turns = [{**t, "confidence": confs.get(t["turn_id"]), "tool_loop": loops.get(t["turn_id"])} for t in turns]
    return {"conversation": {k: v for k, v in cv[0].items() if k != "state_json"},
            "state": json.loads(cv[0]["state_json"] or "{}"),
            "messages": [_msg(r, driver_view=False) for r in msgs], "turns": [_turn_out(t) for t in turns]}


def turns(db: DB, c: dict, limit: int = 200) -> dict:
    """Recent turns (all facilities in scope) with step timings, for the engineering view and latency stats."""
    facs = _facs(db, c, None)
    w, p = _in("facility_id", facs)
    rows = [_turn_out(r) for r in db.query(f"SELECT * FROM agent_turns WHERE {w} ORDER BY at DESC, turn_id DESC "
                                           f"LIMIT {int(limit)}", p)]
    loops = _tool_loops(db, [r["turn_id"] for r in rows])
    for r in rows:
        r["tool_loop"] = loops.get(r["turn_id"])
    ms = sorted(r["turn_ms"] for r in rows if r.get("turn_ms") is not None)

    def pct(q):
        return ms[min(len(ms) - 1, int(q * len(ms)))] if ms else None

    return {"turns": rows, "stats": {"n": len(rows), "p50_ms": pct(0.5), "p95_ms": pct(0.95),
                                     "llm_share": round(sum(1 for r in rows if r["understand_source"] == "llm") / len(rows), 3)
                                     if rows else None,
                                     "cost_usd": round(sum(r["cost_usd"] or 0 for r in rows), 4),
                                     "quality": _quality(rows)}}


def _quality(rows: list[dict]) -> dict:
    """What the agent saw and how it coped: languages, who understood (model vs rules), model failures, guards."""
    def count(key):
        out: dict[str, int] = {}
        for r in rows:
            v = r.get(key) or "-"
            out[v] = out.get(v, 0) + 1
        return out

    errors: dict[str, int] = {}
    for r in rows:
        for call in r.get("llm_calls") or []:
            if not call.get("ok"):
                k = (call.get("error") or "error").split(":")[0]
                errors[k] = errors.get(k, 0) + 1
    loops = [r["tool_loop"] for r in rows if r.get("tool_loop")]
    per_tool: dict[str, int] = {}
    tool_errors = 0
    outcomes: dict[str, int] = {}
    for lp in loops:
        outcomes[lp["outcome"]] = outcomes.get(lp["outcome"], 0) + 1
        for call in lp["tool_calls"]:
            per_tool[call.get("tool") or "?"] = per_tool.get(call.get("tool") or "?", 0) + 1
            tool_errors += 0 if call.get("ok") else 1
    n_calls = sum(per_tool.values())
    return {"languages": count("lang"), "understood_by": count("understand_source"), "branches": count("branch"),
            "tiers": {f"T{k}": v for k, v in count("tier").items()}, "model_errors": errors,
            "injection_flagged": sum(1 for r in rows if r.get("injection")),
            "pii_masked_turns": sum(1 for r in rows if r.get("pii_found")),
            "tool_loop": {"turns": len(loops), "outcomes": outcomes, "tool_calls": n_calls, "per_tool": per_tool,
                          "tool_errors": tool_errors,
                          "tool_calls_per_turn": round(n_calls / len(loops), 2) if loops else None,
                          "model_rounds_per_turn": round(sum(lp["rounds"] for lp in loops) / len(loops), 2) if loops else None,
                          "answered_share": round(outcomes.get("answered", 0) / len(loops), 3) if loops else None}}
