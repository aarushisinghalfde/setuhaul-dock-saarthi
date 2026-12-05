"""Data alerts are acted on, not just listed (5 Dec): the agent handles every alert a rule covers and sends only the
rest to a coordinator.

- GUARDED: a runtime rule already neutralises the defect (feasibility ignores the bad row, the engine re-labels the
  ETA, the dedupe key answers once...). Nothing for a person to do; the alert records the rule.
- AGENT_REPLAN: the truck's booking is unsafe (stale, overweight dock, overrun into a booked slot) or it has none
  while moving. The agent searches fresh options and sends them to the driver (SLOT_AT_RISK + a chat message with
  cards). Writes still happen only when the driver taps Hold -> Confirm. No feasible option -> a tier-3 ticket.
- HUMAN: contradictory master data (one driver/vehicle on two live trips) or a failed warehouse notification. Only a
  person can decide which record is true, so a tier-3 ticket is raised with the evidence.
When the condition is gone (the driver rebooked, the trip completed), the alert is marked RESOLVED.
Load priority is never changed by any of this."""
from __future__ import annotations

import json

from capacity import alerts as audit_checks
from capacity import engine, repo
from common.db import DB

GUARDED = {
    "ETA_SOURCE_MISLABELLED": "The engine ignores the view's label and plans with MEDIUM confidence.",
    "DEDUPE_KEY_REUSED": "Duplicate message fingerprint: the retried thread gets the first reply, no second action.",
    "DOCK_EVENT_NOT_IN_SLOTS": "Feasibility checks dock events directly, so this slot is never offered.",
    "SLOT_OVERRUN": "The unload tail is planned into the next slot; later starts on the dock begin after it.",
}
REPLAN = {"STALE_CONFIRMED", "OVERWEIGHT_BOOKING", "OVERRUN_CONFLICT", "LIVE_NO_BOOKING"}
HUMAN = {"DRIVER_DOUBLE_TRIP": "data_conflict", "VEHICLE_DOUBLE_TRIP": "data_conflict",
         "NOTIFICATION_NOT_DELIVERED": "notification_failed"}
MOVING = ("IN_TRANSIT", "WAITING")


def _shipment_of(t, code: str, entities: list) -> str | None:
    if code in ("STALE_CONFIRMED", "OVERWEIGHT_BOOKING"):
        return entities[1]
    if code == "LIVE_NO_BOOKING":
        return entities[0]
    if code == "OVERRUN_CONFLICT":
        r = t.one("SELECT shipment_id FROM appointments WHERE appointment_id = :a", {"a": entities[0]})
        return r["shipment_id"] if r else None
    if code == "NOTIFICATION_NOT_DELIVERED":
        r = t.one("SELECT shipment_id FROM operational_messages WHERE operational_message_id = :m", {"m": entities[0]})
        return r["shipment_id"] if r else None
    if code == "DRIVER_DOUBLE_TRIP":
        return entities[0]
    if code == "VEHICLE_DOUBLE_TRIP":
        # the trip already moving is evidently real; the ticket sits on the other record (usually ASSIGNED, not started)
        a, b = (repo.shipment(t, x)["current_status"] for x in entities)
        return entities[0] if a not in MOVING and b in MOVING else entities[1]
    return None


def _covered(t, shipment_id: str) -> dict | None:
    """Another alert on this trip is already being handled (cards sent or a person asked): reuse that action
    instead of sending the driver a second set of options or raising a second ticket."""
    return t.one("""SELECT x.outcome, x.ticket_id FROM data_alert_actions x JOIN data_alerts d ON d.alert_id = x.alert_id
                    WHERE x.shipment_id = :s AND d.status IN ('AGENT_HANDLING','ESCALATED')
                    ORDER BY CASE x.outcome WHEN 'HUMAN' THEN 0 ELSE 1 END""", {"s": shipment_id})


def _conflicted(t, shipment_id: str) -> bool:
    """A driver recorded on two live trips is not re-planned automatically: a person first decides which is real."""
    return any(shipment_id in json.loads(r["entities"]) for r in t.all(
        "SELECT entities FROM data_alerts WHERE code = 'DRIVER_DOUBLE_TRIP' AND status IN ('OPEN','ESCALATED')"))


def _record(t, alert_id: str, status: str, outcome: str, detail: str, now: str, shipment_id=None, ticket_id=None):
    t.run("UPDATE data_alerts SET status = :s WHERE alert_id = :a", {"s": status, "a": alert_id})
    t.run("DELETE FROM data_alert_actions WHERE alert_id = :a", {"a": alert_id})
    t.run("""INSERT INTO data_alert_actions (alert_id, outcome, shipment_id, ticket_id, detail, at)
             VALUES (:a, :o, :s, :t, :d, :now)""",
          {"a": alert_id, "o": outcome, "s": shipment_id, "t": ticket_id, "d": detail, "now": now})
    engine.audit(t, "agent", "system", f"data_alert_{outcome.lower()}", alert_id,
                 after={"shipment_id": shipment_id, "ticket_id": ticket_id}, reason=detail[:240], now=now)


def _busy(t, session_key: str, shipment_id: str, now: str) -> bool:
    """The driver is mid-flow (live cards or a hold): do not replace their options; try again on a later sweep."""
    if t.one("""SELECT 1 AS x FROM offers WHERE session_key = :k AND superseded = 0 AND expires_at > :now""",
             {"k": session_key, "now": now}):
        return True
    return bool(t.one("SELECT 1 AS x FROM holds WHERE shipment_id = :s AND status IN ('HELD','PENDING_APPROVAL')",
                      {"s": shipment_id}))


def _still_true(t, code: str, entities: list, now: str) -> bool:
    if code == "OVERRUN_CONFLICT":
        return bool(t.one(f"""SELECT 1 AS x FROM appointments WHERE appointment_id = :a AND is_current = 1
                              AND appointment_status IN {repo.ACTIVE_APPT!r}""", {"a": entities[0]}))
    current = {(f["code"], json.dumps(f["entities"])) for f in audit_checks.run_audit(t, now) if f["code"] == code}
    return (code, json.dumps(entities)) in current


def run(db: DB, now: str, limit: int = 10) -> dict:
    """One pass (the sweep calls it every minute). Idempotent: each alert is acted on once, then only re-checked."""
    out = {"guarded": 0, "replanned": 0, "human": 0, "resolved": 0}
    with db.tx() as t:
        rows = t.all("""SELECT * FROM data_alerts WHERE status IN ('OPEN','ACKNOWLEDGED','AGENT_HANDLING','ESCALATED')
                        ORDER BY CASE severity WHEN 'HIGH' THEN 0 WHEN 'MEDIUM' THEN 1 ELSE 2 END, detected_at""")
    for a in rows:
        code, ent = a["code"], json.loads(a["entities"])
        with db.tx() as t:
            sid = _shipment_of(t, code, ent)
            s = repo.shipment(t, sid) if sid else None
            done = s is not None and s["current_status"] in repo.TERMINAL_SHIPMENT
            if a["status"] in ("AGENT_HANDLING", "ESCALATED"):
                if done or not _still_true(t, code, ent, now):
                    _record(t, a["alert_id"], "RESOLVED", "RESOLVED",
                            "Trip finished." if done else "Condition no longer holds (rebooked or corrected).", now, sid)
                    out["resolved"] += 1
                continue
            if code in GUARDED:
                _record(t, a["alert_id"], "HANDLED", "GUARDED", GUARDED[code], now, sid)
                out["guarded"] += 1
                continue
            if done:
                _record(t, a["alert_id"], "RESOLVED", "RESOLVED", "Trip already finished.", now, sid)
                out["resolved"] += 1
                continue
            if code in HUMAN:
                if code == "NOTIFICATION_NOT_DELIVERED" and "QUEUED" in a["detail"]:
                    _record(t, a["alert_id"], "HANDLED", "GUARDED",
                            "Still queued: the booking is treated as unconfirmed with the warehouse until delivered.", now, sid)
                    out["guarded"] += 1
                    continue
                tid = engine.escalate(t, sid, HUMAN[code], {"data_alert": a["alert_id"], "code": code,
                                                            "detail": a["detail"], "entities": ent}, now,
                                      driver_id=s["driver_id"] if s else None,
                                      priority=(s or {}).get("priority_code") or "NORMAL")
                _record(t, a["alert_id"], "ESCALATED", "HUMAN",
                        "Only a person can decide which record is true: ticket raised with the evidence.", now, sid, tid)
                out["human"] += 1
                continue
            if code not in REPLAN or not s:
                continue
            prior = _covered(t, sid)
            if prior:
                st = "ESCALATED" if prior["outcome"] == "HUMAN" else "AGENT_HANDLING"
                _record(t, a["alert_id"], st, prior["outcome"], "Covered by the action already taken on this trip.",
                        now, sid, prior["ticket_id"])
                out["human" if st == "ESCALATED" else "replanned"] += 1
                continue
            if code in ("LIVE_NO_BOOKING",) and _conflicted(t, sid):
                _record(t, a["alert_id"], "ESCALATED", "HUMAN",
                        "Driver is recorded on two live trips: a person confirms which trip is real before any booking.",
                        now, sid)
                out["human"] += 1
                continue
            if code == "LIVE_NO_BOOKING" and s["current_status"] not in MOVING:
                _record(t, a["alert_id"], "HANDLED", "GUARDED",
                        "Not moving yet: the driver is offered slots on first contact.", now, sid)
                out["guarded"] += 1
                continue
            sk = engine.session_for(t, sid) or f"{s['driver_id']}:{sid}"
            if _busy(t, sk, sid, now):
                continue
        res = engine.offer(db, sid, sk, now)
        with db.tx() as t:
            if res["offers"]:
                from agent import i18n
                cur = repo.current_appointment(t, sid)
                lang = (t.one("SELECT preferred_lang FROM driver_accounts WHERE driver_id = :d", {"d": s["driver_id"]})
                        or {}).get("preferred_lang") or "en"
                key = "slot_at_risk" if cur else "slot_needed"
                text = i18n.render(key, lang, dock=cur["dock_code"] if cur else "",
                                   start=cur["slot_start_ts"][11:16] if cur else "", n=len(res["offers"]))
                t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_en, lang,
                         payload, at) VALUES (:id, :k, 'agent', :m, :en, :l, :p, :now)""",
                      {"id": engine.new_id("MSG"), "k": sk, "m": text,
                       "en": i18n.render(key, "en", dock=cur["dock_code"] if cur else "",
                                         start=cur["slot_start_ts"][11:16] if cur else "", n=len(res["offers"])),
                       "l": lang, "p": json.dumps({"offers": res["offers"], "key": key, "data_alert": a["alert_id"]}),
                       "now": now})
                engine.push_event(t, sk, "SLOT_AT_RISK", {"data_alert": a["alert_id"], "code": code,
                                                         "offers": res["offers"]}, now)
                _record(t, a["alert_id"], "AGENT_HANDLING", "AGENT_REPLAN",
                        f"{len(res['offers'])} safer option(s) sent to the driver; nothing changes until they confirm.",
                        now, sid)
                out["replanned"] += 1
            else:
                tid = engine.escalate(t, sid, "no_feasible_option", {"data_alert": a["alert_id"], "code": code,
                                                                     "detail": a["detail"]}, now,
                                      driver_id=s["driver_id"], priority=s.get("priority_code") or "NORMAL")
                _record(t, a["alert_id"], "ESCALATED", "HUMAN", "No safe option found: ticket raised.", now, sid, tid)
                out["human"] += 1
        limit -= 1
        if limit <= 0:
            break
    return out


def close_delivered(t, now: str) -> int:
    """Approved tickets stay in progress until the trip is delivered or cancelled; then they close by themselves."""
    rows = t.all("""SELECT p.ticket_id, s.current_status FROM ticket_progress p
                    JOIN escalation_tickets k ON k.ticket_id = p.ticket_id
                    JOIN shipments s ON s.shipment_id = p.shipment_id
                    WHERE p.closed_at IS NULL AND k.status = 'TAKEN' AND s.current_status IN ('COMPLETED','CANCELLED')""")
    for r in rows:
        t.run("UPDATE escalation_tickets SET status = 'RESOLVED', resolved_at = :now WHERE ticket_id = :t",
              {"now": now, "t": r["ticket_id"]})
        t.run("UPDATE ticket_progress SET closed_at = :now WHERE ticket_id = :t", {"now": now, "t": r["ticket_id"]})
        engine.audit(t, "system", "system", "ticket_closed_on_delivery", r["ticket_id"],
                     after={"shipment_status": r["current_status"]}, now=now)
    return len(rows)
