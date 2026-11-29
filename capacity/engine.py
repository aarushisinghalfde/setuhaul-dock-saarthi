"""The booking engine: offers, holds, confirm, release, expiry, approvals, swap, assisted booking, escalation.

The only code that writes bookings. The no-double-booking guarantee is the unique index
`ux_one_active_claim_per_slot` on `slot_claims` (plus the seed's own `ux_active_appointment_per_slot`):
whoever inserts the claim first wins; everyone else gets `SlotTaken` and is re-offered.
Every transaction starts with lazy expiry, so an expired hold never blocks a slot even if the sweeper is late.
"""
from __future__ import annotations

import json
import uuid

from capacity import feasibility, ranking, repo, tiers
from common.clock import add_minutes
from common.db import DB, IntegrityError
from common.logs import audit_event, get_logger, request_id

log = get_logger("capacity")


class EngineError(Exception):
    code = "VALIDATION"

    def __init__(self, detail: str, **extra):
        super().__init__(detail)
        self.detail, self.extra = detail, extra


class SlotTaken(EngineError):
    code = "SLOT_TAKEN"


class OfferExpired(EngineError):
    code = "OFFER_EXPIRED"


class HoldExpired(EngineError):
    code = "HOLD_EXPIRED"


class NotFound(EngineError):
    code = "NOT_FOUND"


class Forbidden(EngineError):
    code = "FORBIDDEN_SCOPE"


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


# --------------------------------------------------------------------------------------------- helpers
def audit(t, actor: str, role: str, action: str, entity: str, before=None, after=None, reason=None, now=""):
    t.run("""INSERT INTO audit_log (audit_id, at, actor, actor_role, action, entity, before_json, after_json,
             reason, request_id) VALUES (:id, :at, :actor, :role, :action, :entity, :b, :a, :reason, :rid)""",
          {"id": new_id("AUD"), "at": now, "actor": actor, "role": role, "action": action, "entity": entity,
           "b": json.dumps(before) if before is not None else None,
           "a": json.dumps(after) if after is not None else None, "reason": reason, "rid": request_id.get()})
    audit_event(log, action, actor=actor, role=role, entity=entity, reason=reason)


def push_event(t, session_key: str | None, kind: str, payload: dict, now: str):
    if not session_key:
        return
    row = t.one("SELECT COALESCE(MAX(seq), 0) AS m FROM driver_events WHERE session_key = :k", {"k": session_key})
    t.run("""INSERT INTO driver_events (event_id, session_key, seq, kind, payload, at)
             VALUES (:id, :k, :seq, :kind, :p, :at)""",
          {"id": new_id("EVT"), "k": session_key, "seq": (row["m"] if row else 0) + 1, "kind": kind,
           "p": json.dumps(payload), "at": now})


def session_for(t, shipment_id: str) -> str | None:
    row = t.one("SELECT session_key FROM conversations WHERE shipment_id = :s ORDER BY updated_at DESC",
                {"s": shipment_id})
    return row["session_key"] if row else None


def _claim(t, slot_ids: list[str], holder_kind: str, holder_id: str, shipment_id: str, start: str,
           tail_end: str, now: str):
    kind = "SINGLE" if len(slot_ids) == 1 else "CONSECUTIVE"
    for sid in slot_ids:
        t.run("""INSERT INTO slot_claims (claim_id, slot_id, holder_kind, holder_id, shipment_id, claim_kind,
                 block_start, tail_end, active, created_at)
                 VALUES (:id, :slot, :hk, :hid, :sh, :kind, :start, :tail, 1, :now)""",
              {"id": new_id("CLM"), "slot": sid, "hk": holder_kind, "hid": holder_id, "sh": shipment_id,
               "kind": kind, "start": start, "tail": tail_end, "now": now})


def _release_claims(t, holder_kind: str, holder_id: str) -> int:
    return t.run("UPDATE slot_claims SET active = 0 WHERE holder_kind = :k AND holder_id = :h AND active = 1",
                 {"k": holder_kind, "h": holder_id})


# --------------------------------------------------------------------------------------------- expiry
def expire_due(t, now: str) -> dict:
    """Lazy expiry (every transaction) and the 1-minute sweeper. Driver holds expire after 180 s; a system
    hold waiting for approval expires after 10 min and escalates to tier 3."""
    out = {"holds": 0, "approvals": 0}
    for h in t.all("SELECT * FROM holds WHERE status IN ('HELD','PENDING_APPROVAL') AND expires_at <= :now",
                   {"now": now}):
        t.run("UPDATE holds SET status = 'EXPIRED' WHERE hold_id = :h AND status = :st",
              {"h": h["hold_id"], "st": h["status"]})
        _release_claims(t, "HOLD", h["hold_id"])
        out["holds"] += 1
        sk = session_for(t, h["shipment_id"])
        push_event(t, sk, "HOLD_EXPIRED", {"hold_id": h["hold_id"]}, now)
        if h["status"] == "PENDING_APPROVAL":
            for a in t.all("SELECT * FROM approvals WHERE hold_id = :h AND status = 'PENDING'", {"h": h["hold_id"]}):
                t.run("UPDATE approvals SET status = 'EXPIRED', decided_at = :now WHERE approval_id = :a",
                      {"a": a["approval_id"], "now": now})
                out["approvals"] += 1
                escalate(t, h["shipment_id"], "approval_timeout",
                         {"approval_id": a["approval_id"], "kind": a["kind"], "hold": h}, now)
        audit(t, "system", "system", "hold_expired", h["hold_id"], before={"status": h["status"]}, now=now)
    # stale approvals without a hold (swap)
    for a in t.all("SELECT * FROM approvals WHERE status = 'PENDING' AND hold_id IS NULL AND expires_at <= :now",
                   {"now": now}):
        t.run("UPDATE approvals SET status = 'EXPIRED', decided_at = :now WHERE approval_id = :a",
              {"a": a["approval_id"], "now": now})
        escalate(t, a["shipment_id"], "approval_timeout", {"approval_id": a["approval_id"], "kind": a["kind"]}, now)
        out["approvals"] += 1
    return out


def sweep(db: DB, now: str) -> dict:
    with db.tx() as t:
        return expire_due(t, now)


# --------------------------------------------------------------------------------------------- offers
def offer(db: DB, shipment_id: str, session_key: str, now: str, latest_finish: str | None = None,
          k: int | None = None, not_before: str | None = None, only_before: str | None = None,
          horizon_days: int = 0) -> dict:
    """Search, rank and store up to 3 opaque offers for this session; older offers are superseded.
    Returns {offers:[...], tier, signals, context}. No slot is held by an offer."""
    with db.tx() as t:
        expire_due(t, now)
        s = repo.shipment(t, shipment_id)
        if s["current_status"] in repo.TERMINAL_SHIPMENT:
            raise EngineError("shipment is not active", status=s["current_status"])
        def _apply_filters(opts):
            out = opts
            if not_before:  # "any slot after 12?"
                out = [o for o in out if o.start >= not_before]
            if only_before:  # early arrival: only slots earlier than the current booking
                out = [o for o in out if o.start < only_before]
            return out

        options, ctx = feasibility.find_options(t, shipment_id, now, latest_finish, s=s, horizon_days=0)
        options = _apply_filters(options)
        if not options and horizon_days > 0:
            options, ctx = feasibility.find_options(t, shipment_id, now, latest_finish, s=s, horizon_days=horizon_days)
            options = _apply_filters(options)
            ctx["horizon_fallback_used"] = True
        else:
            ctx["horizon_fallback_used"] = False
        picked = ranking.rank(options, ctx["long_load"], k)
        t.run("UPDATE offers SET superseded = 1 WHERE session_key = :k AND superseded = 0", {"k": session_key})
        fac = repo.facility(t, s["destination_facility_id"])
        batch = new_id("BAT")
        expires = add_minutes(now, 10)
        out = []
        for rank_i, o in enumerate(picked, start=1):
            oid = new_id("OFR")
            t.run("""INSERT INTO offers (offer_id, session_key, shipment_id, dock_id, slot_ids, start_ts, end_ts, rank,
                     tier, needs_approval, approval_kind, lane, reason, batch_id, created_at, expires_at, superseded)
                     VALUES (:id, :k, :s, :d, :slots, :st, :en, :r, :tier, :na, :ak, :lane, :reason, :b, :now, :exp, 0)""",
                  {"id": oid, "k": session_key, "s": shipment_id, "d": o.dock_id, "slots": json.dumps(o.slot_ids),
                   "st": o.start, "en": o.end, "r": rank_i, "tier": o.tier, "na": int(o.needs_approval),
                   "ak": o.approval_kind, "lane": int(o.lane),
                   "reason": json.dumps({"text": o.reasons, "flags": sorted(o.flags), "score": o.score,
                                         "wait_min": o.wait_min, "unload_end": o.unload_end, "tail_end": o.tail_end}),
                   "b": batch, "now": now, "exp": expires})
            out.append(offer_view(oid, o, rank_i, expires))
        signals = set()
        if not out:
            signals.add("no_feasible_option")
        tier, why = tiers.classify(signals)
        ctx["facility_name"] = fac["facility_name"]
        return {"offers": out, "tier": tier, "signals": why, "context": ctx}


def offer_view(oid: str, o: feasibility.Option, rank_i: int, expires: str) -> dict:
    return {"offer_id": oid, "rank": rank_i, "dock_code": o.dock_code, "dock_id": o.dock_id, "start": o.start,
            "end": o.end, "unload_end": o.unload_end, "slots": len(o.slot_ids), "reason": "; ".join(o.reasons),
            "flags": sorted(o.flags), "tier": o.tier, "needs_approval": o.needs_approval,
            "approval_kind": o.approval_kind, "lane": o.lane, "wait_min": round(o.wait_min), "score": o.score,
            "expires_at": expires}


# --------------------------------------------------------------------------------------------- hold
def hold(db: DB, offer_id: str, session_key: str, now: str, kind: str = "DRIVER", actor: str = "driver") -> dict:
    """Tap 'Hold': claim the offer's slots for 180 s. Raises SlotTaken if anyone claimed them first."""
    with db.tx() as t:
        expire_due(t, now)
        o = t.one("SELECT * FROM offers WHERE offer_id = :o", {"o": offer_id})
        if o is None:
            raise NotFound("offer not found")
        if o["session_key"] != session_key:
            raise Forbidden("offer belongs to another session")
        if o["superseded"] or o["expires_at"] <= now:
            raise OfferExpired("offer expired or replaced; ask for fresh options")
        slot_ids = json.loads(o["slot_ids"])
        # re-check the slot is still bookable (dock events, slot status) before claiming
        bad = t.all(f"""SELECT slot_id FROM appointment_slots WHERE slot_id IN ({",".join(f":s{i}" for i in range(len(slot_ids)))})
                        AND slot_status <> 'OPEN'""", {f"s{i}": s for i, s in enumerate(slot_ids)})
        if bad:
            raise SlotTaken("slot no longer open", slots=[b["slot_id"] for b in bad])
        fac = repo.facility(t, repo.shipment(t, o["shipment_id"])["destination_facility_id"])
        # one live hold per shipment: tapping a different card releases the earlier hold
        for old in t.all("SELECT hold_id FROM holds WHERE shipment_id = :s AND status = 'HELD'", {"s": o["shipment_id"]}):
            t.run("UPDATE holds SET status = 'RELEASED' WHERE hold_id = :h", {"h": old["hold_id"]})
            _release_claims(t, "HOLD", old["hold_id"])
        hid = new_id("HLD")
        secs = int(fac["driver_hold_s"] if kind == "DRIVER" else fac["system_hold_s"])
        exp = add_minutes(now, secs / 60)
        reason = json.loads(o["reason"])
        t.run("""INSERT INTO holds (hold_id, offer_id, shipment_id, dock_id, slot_ids, start_ts, end_ts, kind, status,
                 created_at, expires_at, created_by) VALUES (:h, :o, :s, :d, :slots, :st, :en, :kind, 'HELD', :now, :exp, :by)""",
              {"h": hid, "o": offer_id, "s": o["shipment_id"], "d": o["dock_id"], "slots": o["slot_ids"],
               "st": o["start_ts"], "en": o["end_ts"], "kind": kind, "now": now, "exp": exp, "by": actor})
        try:
            _claim(t, slot_ids, "HOLD", hid, o["shipment_id"], o["start_ts"], reason["tail_end"], now)
        except IntegrityError as e:
            raise SlotTaken("another driver took this slot a moment ago", offer_id=offer_id) from e
        audit(t, actor, "driver" if kind == "DRIVER" else "staff", "hold_created", hid,
              after={"offer_id": offer_id, "slots": slot_ids, "expires_at": exp}, now=now)
        return {"hold_id": hid, "offer_id": offer_id, "dock_id": o["dock_id"], "start": o["start_ts"],
                "end": o["end_ts"], "expires_at": exp, "needs_approval": bool(o["needs_approval"]),
                "approval_kind": o["approval_kind"]}


def release(db: DB, hold_id: str, session_key: str | None, now: str, actor: str = "driver") -> dict:
    with db.tx() as t:
        expire_due(t, now)
        h = _own_hold(t, hold_id, session_key)
        if h["status"] != "HELD":
            return {"ok": True, "status": h["status"]}
        t.run("UPDATE holds SET status = 'RELEASED' WHERE hold_id = :h", {"h": hold_id})
        _release_claims(t, "HOLD", hold_id)
        audit(t, actor, "driver", "hold_released", hold_id, now=now)
        return {"ok": True, "status": "RELEASED"}


def _own_hold(t, hold_id: str, session_key: str | None) -> dict:
    h = t.one("SELECT h.*, o.session_key, o.tier AS offer_tier FROM holds h LEFT JOIN offers o ON o.offer_id = h.offer_id "
              "WHERE h.hold_id = :h", {"h": hold_id})
    if h is None:
        raise NotFound("hold not found")
    if session_key is not None and h["session_key"] != session_key:
        raise Forbidden("hold belongs to another session")
    return h


# --------------------------------------------------------------------------------------------- confirm
def confirm(db: DB, hold_id: str, session_key: str | None, now: str, actor: str = "driver",
            booking_source: str = "DRIVER_CHAT", skip_approval: bool = False, conn=None) -> dict:
    """Tap 'Confirm'. Tier 0/1: book now (old booking cancelled in the same transaction). Tier 2: convert to a
    10-minute system hold and ask a coordinator; the driver sees 'waiting for approval'."""
    with db.tx(conn) as t:
        expire_due(t, now)
        h = _own_hold(t, hold_id, session_key)
        t.lock("SELECT hold_id FROM holds WHERE hold_id = :h", {"h": hold_id})
        if h["status"] != "HELD" or h["expires_at"] <= now:
            raise HoldExpired("this hold has expired; please pick an option again")
        o = t.one("SELECT * FROM offers WHERE offer_id = :o", {"o": h["offer_id"]}) if h["offer_id"] else None
        # LOOP 15: the world may change between hold and confirm (breakdown, maintenance, manual block)
        tail = json.loads(o["reason"])["tail_end"] if o else h["end_ts"]
        hit = t.one("""SELECT dock_event_id, event_type FROM dock_status_events WHERE dock_id = :d
                       AND event_type IN ('BREAKDOWN','MAINTENANCE','MANUAL_BLOCK')
                       AND event_start_ts < :tail AND COALESCE(event_end_ts, '9999') > :start""",
                    {"d": h["dock_id"], "tail": tail, "start": h["start_ts"]})
        if hit:
            t.run("UPDATE holds SET status = 'RELEASED' WHERE hold_id = :h", {"h": hold_id})
            _release_claims(t, "HOLD", hold_id)
            audit(t, "system", "system", "hold_invalidated", hold_id, reason=f"{hit['event_type']} {hit['dock_event_id']}",
                  now=now)
            invalid = hit  # commit the release first, then tell the caller
        else:
            approval_kind = o["approval_kind"] if o else None
            if approval_kind and not skip_approval:
                return _request_approval(t, h, o, now, actor)
            return _book(t, h, o, now, actor, booking_source)
    raise SlotTaken(f"dock became unavailable ({invalid['event_type'].lower()})", event=invalid["dock_event_id"])


def _request_approval(t, h: dict, o: dict, now: str, actor: str) -> dict:
    fac = repo.facility(t, repo.shipment(t, h["shipment_id"])["destination_facility_id"])
    exp = add_minutes(now, int(fac["system_hold_s"]) / 60)
    t.run("UPDATE holds SET status = 'PENDING_APPROVAL', kind = 'SYSTEM', expires_at = :exp WHERE hold_id = :h",
          {"h": h["hold_id"], "exp": exp})
    aid = new_id("APR")
    min_role = "shift_manager" if o["approval_kind"] in ("AFTER_HOURS", "BUMP") else "coordinator"
    cur = repo.current_appointment(t, h["shipment_id"])
    payload = {"summary": f"{h['shipment_id']} → {o['approval_kind']} {h['start_ts'][11:16]} on {h['dock_id']}",
               "before": _appt_brief(cur), "after": {"dock_id": h["dock_id"], "start": h["start_ts"], "end": h["end_ts"]},
               "reason": json.loads(o["reason"])}
    t.run("""INSERT INTO approvals (approval_id, kind, facility_id, shipment_id, hold_id, payload, status,
             requested_at, expires_at, min_role) VALUES (:a, :k, :f, :s, :h, :p, 'PENDING', :now, :exp, :role)""",
          {"a": aid, "k": o["approval_kind"], "f": fac["facility_id"], "s": h["shipment_id"], "h": h["hold_id"],
           "p": json.dumps(payload), "now": now, "exp": exp, "role": min_role})
    audit(t, actor, "driver", "approval_requested", aid, after=payload, now=now)
    return {"pending_approval": {"approval_id": aid, "kind": o["approval_kind"], "expires_at": exp, "tier": 2,
                                 "summary": payload["summary"]}}


def _appt_brief(a: dict | None) -> dict | None:
    if not a:
        return None
    return {"appointment_id": a["appointment_id"], "dock_id": a["dock_id"], "start": a["slot_start_ts"],
            "end": a["slot_end_ts"], "status": a["appointment_status"]}


def _book(t, h: dict, o: dict | None, now: str, actor: str, booking_source: str) -> dict:
    sid = h["shipment_id"]
    s = repo.shipment(t, sid)
    fac = repo.facility(t, s["destination_facility_id"])
    cur = s["appointment"]
    # 1) retire the current booking and its claims first (so a re-slot onto the same dock never self-conflicts)
    if cur:
        t.run("""UPDATE appointments SET appointment_status = 'CANCELLED', is_current = 0, cancelled_at = :now,
                 cancellation_reason = 'Rescheduled via DockSaarthi', updated_at = :now WHERE appointment_id = :a""",
              {"a": cur["appointment_id"], "now": now})
        _release_claims(t, "APPOINTMENT", cur["appointment_id"])
    # 2) the new booking: existing statuses only; third-party sites stay PENDING_CONFIRMATION
    aid = new_id("APT")
    status = "CONFIRMED" if int(fac["owned_by_setuhaul"]) else "PENDING_CONFIRMATION"
    slot_ids = json.loads(h["slot_ids"])
    t.run("""INSERT INTO appointments (appointment_id, shipment_id, slot_id, appointment_status, booking_source, is_current,
             booked_at, confirmed_at, replaced_appointment_id, updated_at)
             VALUES (:a, :s, :slot, :st, :src, 1, :now, :conf, :rep, :now)""",
          {"a": aid, "s": sid, "slot": slot_ids[0], "st": status, "src": booking_source, "now": now,
           "conf": now if status == "CONFIRMED" else None, "rep": cur["appointment_id"] if cur else None})
    # 3) move the hold's claims to the appointment (same rows, so the slots are never free in between)
    t.run("UPDATE slot_claims SET holder_kind = 'APPOINTMENT', holder_id = :a WHERE holder_kind = 'HOLD' "
          "AND holder_id = :h AND active = 1", {"a": aid, "h": h["hold_id"]})
    t.run("UPDATE holds SET status = 'CONFIRMED', appointment_id = :a WHERE hold_id = :h", {"a": aid, "h": h["hold_id"]})
    reason = json.loads(o["reason"]) if o else {"flags": []}
    after = {"appointment_id": aid, "dock_id": h["dock_id"], "start": h["start_ts"], "end": h["end_ts"],
             "slots": slot_ids, "status": status, "source": booking_source}
    audit(t, actor, "driver" if booking_source == "DRIVER_CHAT" else "staff", "booking_confirmed", aid,
          before=_appt_brief(cur), after=after, now=now)
    # tier 1 → FYI flag for the coordinator
    signals = tiers.option_signals(set(reason.get("flags", [])), None)
    if cur and cur["slot_start_ts"] < now:
        signals.add("rebook_after_missed_or_cancelled")
    tier, why = tiers.classify(signals)
    if tier == 1:
        t.run("""INSERT INTO fyi_flags (flag_id, facility_id, shipment_id, reason, detail, created_at)
                 VALUES (:f, :fac, :s, :r, :d, :now)""",
              {"f": new_id("FYI"), "fac": fac["facility_id"], "s": sid, "r": ",".join(why),
               "d": json.dumps(after), "now": now})
    notify_parties(t, s, after, now)
    push_event(t, session_for(t, sid), "CONFIRMED", after, now)
    return {"appointment": after, "tier": tier, "signals": why}


def notify_parties(t, s: dict, after: dict, now: str):
    """Outbox for the brief's other parties (carrier dispatch, consignee, warehouse). Delivery is a worker's job;
    a FAILED delivery raises a tier-3 `notification_failure` (data defect 8: OM004)."""
    body = (f"{s['shipment_id']} ({s['order_reference']}) rescheduled to {after['start'][11:16]}-{after['end'][11:16]} "
            f"on {after['dock_id']}. Status {after['status']}.")
    carrier = t.one("SELECT * FROM carriers WHERE carrier_id = :c", {"c": s["carrier_id"]})
    coord = t.one("SELECT email FROM facility_contacts WHERE facility_id = :f AND contact_role = 'WAREHOUSE_COORDINATOR' "
                  "AND active_flag = 1", {"f": s["destination_facility_id"]})
    for audience, recipient in (("CARRIER", (carrier or {}).get("contact_email")),
                                ("CONSIGNEE", s.get("customer_name")),
                                ("WAREHOUSE", (coord or {}).get("email"))):
        t.run("""INSERT INTO notifications (notification_id, shipment_id, audience, channel, recipient, subject, body,
                 status, created_at) VALUES (:n, :s, :a, :c, :r, :subj, :b, 'QUEUED', :now)""",
              {"n": new_id("NTF"), "s": s["shipment_id"], "a": audience, "c": "EMAIL", "r": recipient,
               "subj": f"Dock appointment update {s['shipment_id']}", "b": body, "now": now})


# --------------------------------------------------------------------------------------------- approvals
def decide(db: DB, approval_id: str, decision: str, actor: str, role: str, reason: str, now: str) -> dict:
    rank = {"coordinator": 1, "shift_manager": 2, "admin": 3}
    with db.tx() as t:
        expire_due(t, now)
        a = t.one("SELECT * FROM approvals WHERE approval_id = :a", {"a": approval_id})
        if a is None:
            raise NotFound("approval not found")
        if rank.get(role, 0) < rank[a["min_role"]]:
            raise Forbidden(f"{a['kind']} needs {a['min_role']} or above")
        if a["status"] != "PENDING":
            raise EngineError(f"approval already {a['status']}")
        if not reason or not reason.strip():
            raise EngineError("a reason is required")
        t.run("UPDATE approvals SET status = :st, decided_by = :by, decided_at = :now, reason = :r WHERE approval_id = :a",
              {"st": "APPROVED" if decision == "approve" else "REJECTED", "by": actor, "now": now, "r": reason,
               "a": approval_id})
        audit(t, actor, role, f"approval_{decision}", approval_id, reason=reason, now=now)
        sk = session_for(t, a["shipment_id"])
        if a["kind"] == "SWAP":
            if decision == "approve":
                p = json.loads(a["payload"])
                res = _swap(t, p["a"], p["b"], actor, role, now)
            else:
                res = {"rejected": True}
            push_event(t, sk, "APPROVAL_RESULT", {"approval_id": approval_id, "decision": decision}, now)
            return res
        h = t.one("SELECT * FROM holds WHERE hold_id = :h", {"h": a["hold_id"]})
        if decision == "approve":
            t.run("UPDATE holds SET status = 'HELD' WHERE hold_id = :h", {"h": h["hold_id"]})
            h["status"] = "HELD"
            o = t.one("SELECT * FROM offers WHERE offer_id = :o", {"o": h["offer_id"]})
            res = _book(t, h, o, now, actor, "DRIVER_CHAT")
        else:
            t.run("UPDATE holds SET status = 'REJECTED' WHERE hold_id = :h", {"h": h["hold_id"]})
            _release_claims(t, "HOLD", h["hold_id"])
            res = {"rejected": True, "reason": reason}
        push_event(t, sk, "APPROVAL_RESULT", {"approval_id": approval_id, "decision": decision, **res}, now)
        return res


# --------------------------------------------------------------------------------------------- swap
def request_swap(db: DB, appt_a: str, appt_b: str, requested_by: str, now: str, why: str) -> dict:
    """A swap of two confirmed bookings always needs approval (tier 2)."""
    with db.tx() as t:
        a = t.one("SELECT * FROM appointments WHERE appointment_id = :a AND is_current = 1", {"a": appt_a})
        b = t.one("SELECT * FROM appointments WHERE appointment_id = :a AND is_current = 1", {"a": appt_b})
        if not a or not b:
            raise NotFound("both bookings must be current")
        _check_swap(t, a, b, now)
        s = repo.shipment(t, a["shipment_id"])
        fac = repo.facility(t, s["destination_facility_id"])
        aid = new_id("APR")
        payload = {"a": appt_a, "b": appt_b, "summary": f"Swap {a['shipment_id']} ↔ {b['shipment_id']}", "why": why}
        t.run("""INSERT INTO approvals (approval_id, kind, facility_id, shipment_id, hold_id, payload, status, requested_at,
                 expires_at, min_role) VALUES (:a, 'SWAP', :f, :s, NULL, :p, 'PENDING', :now, :exp, 'coordinator')""",
              {"a": aid, "f": fac["facility_id"], "s": a["shipment_id"], "p": json.dumps(payload), "now": now,
               "exp": add_minutes(now, int(fac["system_hold_s"]) / 60)})
        audit(t, requested_by, "system", "swap_requested", aid, after=payload, now=now)
        return {"approval_id": aid, **payload}


def _slot(t, slot_id: str) -> dict:
    return t.one("SELECT * FROM appointment_slots WHERE slot_id = :s", {"s": slot_id})


def _check_swap(t, a: dict, b: dict, now: str):
    for mine, theirs in ((a, b), (b, a)):
        s = repo.shipment(t, mine["shipment_id"])
        fac = repo.facility(t, s["destination_facility_id"])
        slot = _slot(t, theirs["slot_id"])
        dock = t.one("SELECT * FROM docks WHERE dock_id = :d", {"d": slot["dock_id"]})
        ok, why = feasibility.compatible(dock, s, fac)
        if not ok:
            raise EngineError(f"swap infeasible for {mine['shipment_id']}: {why}")
        earliest = repo.planning_eta(s, {"HIGH": 0, "MEDIUM": 15, "LOW": 30}, now, int(fac["gate_to_dock_min"]))
        if slot["slot_start_ts"] < earliest:
            raise EngineError(f"swap infeasible for {mine['shipment_id']}: cannot reach the dock by "
                              f"{slot['slot_start_ts'][11:16]}")


def _swap(t, appt_a: str, appt_b: str, actor: str, role: str, now: str) -> dict:
    """Atomic swap: lock both in id order, retire both claims, then write both new bookings."""
    first, second = sorted([appt_a, appt_b])
    t.lock("SELECT appointment_id FROM appointments WHERE appointment_id IN (:x, :y) ORDER BY appointment_id",
           {"x": first, "y": second})
    a = t.one("SELECT * FROM appointments WHERE appointment_id = :a", {"a": appt_a})
    b = t.one("SELECT * FROM appointments WHERE appointment_id = :a", {"a": appt_b})
    if not (a["is_current"] and b["is_current"]):
        raise EngineError("a booking changed since the swap was requested")
    _check_swap(t, a, b, now)
    claims = {x["appointment_id"]: t.all("SELECT * FROM slot_claims WHERE holder_kind = 'APPOINTMENT' AND holder_id = :h "
                                         "AND active = 1", {"h": x["appointment_id"]}) for x in (a, b)}
    for x in (a, b):
        t.run("""UPDATE appointments SET appointment_status = 'CANCELLED', is_current = 0, cancelled_at = :now,
                 cancellation_reason = 'Swapped via DockSaarthi (approved)', updated_at = :now WHERE appointment_id = :a""",
              {"a": x["appointment_id"], "now": now})
        _release_claims(t, "APPOINTMENT", x["appointment_id"])
    out = {}
    for mine, theirs in ((a, b), (b, a)):
        s = repo.shipment(t, mine["shipment_id"])
        fac = repo.facility(t, s["destination_facility_id"])
        slot = _slot(t, theirs["slot_id"])
        new = new_id("APT")
        t.run("""INSERT INTO appointments (appointment_id, shipment_id, slot_id, appointment_status, booking_source,
                 is_current, booked_at, confirmed_at, replaced_appointment_id, updated_at)
                 VALUES (:a, :s, :slot, 'CONFIRMED', 'SCHEDULING_TOOL', 1, :now, :now, :rep, :now)""",
              {"a": new, "s": mine["shipment_id"], "slot": slot["slot_id"], "now": now, "rep": mine["appointment_id"]})
        unload_end = add_minutes(slot["slot_start_ts"], int(s["expected_unload_min"]))
        slot_ids = [c["slot_id"] for c in claims[theirs["appointment_id"]]] or [slot["slot_id"]]
        _claim(t, slot_ids, "APPOINTMENT", new, mine["shipment_id"], slot["slot_start_ts"],
               add_minutes(unload_end, int(fac["changeover_min"])), now)
        audit(t, actor, role, "booking_swapped", new, before=_appt_brief({**mine, "dock_id": None,
              "slot_start_ts": None, "slot_end_ts": None}), after={"slot_id": slot["slot_id"]}, now=now)
        out[mine["shipment_id"]] = {"appointment_id": new, "slot_id": slot["slot_id"]}
        push_event(t, session_for(t, mine["shipment_id"]), "CONFIRMED", out[mine["shipment_id"]], now)
    return {"swapped": out}


# --------------------------------------------------------------------------------------------- escalation
def escalate(t, shipment_id: str | None, reason_code: str, handoff: dict, now: str, driver_id: str | None = None,
             priority: str = "NORMAL", tier: int = 3) -> str:
    """Tier 3: a ticket with a hand-off record (ETA, constraints, options tried, rules hit). One open ticket per
    shipment+reason, so retries do not create duplicates."""
    existing = t.one("SELECT ticket_id FROM escalation_tickets WHERE shipment_id IS :s AND reason_code = :r "
                     "AND status IN ('OPEN','TAKEN')" if t.kind == "sqlite" else
                     "SELECT ticket_id FROM escalation_tickets WHERE shipment_id IS NOT DISTINCT FROM :s AND reason_code = :r "
                     "AND status IN ('OPEN','TAKEN')", {"s": shipment_id, "r": reason_code})
    if existing:
        return existing["ticket_id"]
    fac_id, drv = None, driver_id
    if shipment_id:
        s = t.one("SELECT destination_facility_id, driver_id, priority_code FROM shipments WHERE shipment_id = :s",
                  {"s": shipment_id})
        if s:
            fac_id, drv = s["destination_facility_id"], drv or s["driver_id"]
            if s["priority_code"] in ("CRITICAL", "HIGH"):
                priority = "HIGH"
    if reason_code in ("safety", "regulated_or_emergency_load"):
        priority = "URGENT"
    if tier < 3:
        priority = "LOW"  # a driver's "Request a call" below tier 3 is a low-priority callback
    tid = new_id("TKT")
    sla = add_minutes(now, {"URGENT": 5, "HIGH": 15, "NORMAL": 30}.get(priority, 60))
    t.run("""INSERT INTO escalation_tickets (ticket_id, tier, reason_code, facility_id, shipment_id, driver_id, priority,
             status, handoff, created_at, sla_due) VALUES (:t, :tier, :r, :f, :s, :d, :p, :st, :h, :now, :sla)""",
          {"t": tid, "tier": tier, "st": "OPEN" if tier == 3 else "CALLBACK", "r": reason_code, "f": fac_id, "s": shipment_id, "d": drv, "p": priority,
           "h": json.dumps(handoff, default=str), "now": now, "sla": sla})
    audit(t, "system", "system", "ticket_opened", tid, after={"reason": reason_code, "priority": priority}, now=now)
    push_event(t, session_for(t, shipment_id) if shipment_id else None, "ESCALATED",
               {"ticket_id": tid, "reason": reason_code, "sla_due": sla}, now)
    return tid


def open_ticket(db: DB, shipment_id: str | None, reason_code: str, handoff: dict, now: str, **kw) -> str:
    with db.tx() as t:
        return escalate(t, shipment_id, reason_code, handoff, now, **kw)


# --------------------------------------------------------------------------------------------- dock events (LOOP 15)
def apply_dock_event(db: DB, dock_id: str, event_type: str, start: str, end: str | None, reason: str, now: str,
                     actor: str = "ops") -> dict:
    """Record a breakdown/maintenance/block and re-plan every live booking it hits: the driver gets SLOT_AT_RISK with
    fresh offers, the coordinator an FYI. The old booking stays visible (at risk) until the driver rebooks."""
    eid = new_id("DEVT")
    with db.tx() as t:
        t.run("""INSERT INTO dock_status_events (dock_event_id, dock_id, event_type, event_start_ts, event_end_ts, reason,
                 created_at) VALUES (:e, :d, :k, :s, :x, :r, :now)""",
              {"e": eid, "d": dock_id, "k": event_type, "s": start, "x": end, "r": reason, "now": now})
        audit(t, actor, "staff", "dock_event", eid, after={"dock": dock_id, "type": event_type, "start": start, "end": end},
              now=now)
        hit = t.all(f"""SELECT DISTINCT a.appointment_id, a.shipment_id, s.destination_facility_id AS fac
                        FROM slot_claims c JOIN appointments a ON c.holder_kind = 'APPOINTMENT' AND c.holder_id = a.appointment_id
                        JOIN appointment_slots sl ON sl.slot_id = c.slot_id JOIN shipments s ON s.shipment_id = a.shipment_id
                        WHERE c.active = 1 AND sl.dock_id = :d AND a.is_current = 1
                          AND a.appointment_status IN {repo.ACTIVE_APPT!r}
                          AND c.block_start < :x AND c.tail_end > :s""",
                    {"d": dock_id, "s": start, "x": end or "9999"})
        for h in hit:
            t.run("""INSERT INTO fyi_flags (flag_id, facility_id, shipment_id, reason, detail, created_at)
                     VALUES (:f, :fac, :s, 'dock_event_replan', :d, :now)""",
                  {"f": new_id("FYI"), "fac": h["fac"], "s": h["shipment_id"],
                   "d": json.dumps({"event": eid, "appointment_id": h["appointment_id"]}), "now": now})
    affected = []
    for h in hit:
        sk = None
        with db.tx() as t:
            sk = session_for(t, h["shipment_id"])
        if not sk:
            continue
        res = offer(db, h["shipment_id"], sk, now)
        with db.tx() as t:
            push_event(t, sk, "SLOT_AT_RISK", {"event": eid, "event_type": event_type, "appointment_id": h["appointment_id"],
                                                "offers": res["offers"]}, now)
        if not res["offers"]:
            open_ticket(db, h["shipment_id"], "no_feasible_option", {"after_dock_event": eid}, now)
        affected.append({"shipment_id": h["shipment_id"], "offers": len(res["offers"])})
    return {"dock_event_id": eid, "affected": affected}
