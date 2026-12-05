"""LangGraph nodes as plain functions over a state dict, so the same code runs in LangGraph (AgentCore) and in
the offline runner used by tests and the scenario run. The LLM appears only in `understand` and (optionally) in
`respond` rewording; routing, ETA recording, offers and escalation are code.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata

from agent import context as convctx
from agent import guards, i18n, langid, models, pii
from agent.understand import Understanding, llm_understand, rule_understand
from capacity import engine, repo, tiers
from common.clock import add_minutes, minutes_between
from common.config import load
from common.logs import get_logger
from common.settings import get_settings

log = get_logger("agent")


def _hm_to_ts(now: str, hm: str | None) -> str | None:
    return repo.day_time(now, hm) if hm else None


# ------------------------------------------------------------------------------------------- load_context
def load_context(st: dict) -> dict:
    db, now = st["db"], st["now"]
    with db.tx() as t:
        s = repo.shipment(t, st["shipment_id"])
        fac = repo.facility(t, s["destination_facility_id"])
        drv = t.one("SELECT d.driver_name, a.preferred_lang FROM drivers d LEFT JOIN driver_accounts a USING (driver_id) "
                    "WHERE d.driver_id = :d", {"d": st["driver_id"]})
        conv = t.one("SELECT * FROM conversations WHERE session_key = :k", {"k": st["session_key"]})
        if conv is None:
            t.run("""INSERT INTO conversations (session_key, driver_id, shipment_id, lang, updated_at)
                     VALUES (:k, :d, :s, :l, :now)""",
                  {"k": st["session_key"], "d": st["driver_id"], "s": st["shipment_id"],
                   "l": (drv or {}).get("preferred_lang") or "en", "now": now})
            conv = t.one("SELECT * FROM conversations WHERE session_key = :k", {"k": st["session_key"]})
        history = t.all("""SELECT sender, text_masked, payload, at FROM conversation_messages WHERE session_key = :k
                           ORDER BY at, message_id""", {"k": st["session_key"]})
        flags = {r["name"]: r["value"] for r in t.all("SELECT name, value FROM settings_flags")}
        kill = {"value": flags.get("killswitch")} if "killswitch" in flags else None
        contradictory = [a for a in t.all("SELECT code, entities FROM data_alerts WHERE status = 'OPEN' AND code IN "
                                          "('DRIVER_DOUBLE_TRIP','VEHICLE_DOUBLE_TRIP')")
                         if st["shipment_id"] in json.loads(a["entities"])]
    st.update(shipment=s, facility=fac, driver_name=(drv or {}).get("driver_name", ""), conv=conv, history=history,
              lang=conv["lang"], state=json.loads(conv["state_json"] or "{}"),
              killswitch=(kill or {}).get("value") == "on",
              llm_order=models.order_from_flags(flags, st["driver_id"]),
              understand_mode=flags.get("understand_mode") or load("models").get("understand_mode", "rules_first"),
              contradictory=[a["code"] for a in contradictory if a["code"] == "DRIVER_DOUBLE_TRIP"])
    models.ORDER = st["llm_order"]  # model chain for this turn (feature flags; see config/models.yaml)
    return st


# ------------------------------------------------------------------------------------------- guard_input
def guard_input(st: dict) -> dict:
    text = st["text"]
    lang, conf, method = langid.detect(text, fallback=st["lang"])
    if method in ("script", "model") and conf >= 0.8:
        st["lang"] = lang  # profile + script auto-switch
    st["lang_detect"] = {"lang": lang, "confidence": conf, "method": method}
    masked, mapping = pii.mask(text, known_names=[st["driver_name"]] if st["driver_name"] else [],
                               extra=st.get("pii_extra"))
    st["text_masked"], st["pii_found"] = masked, sorted({k.split("_")[0].strip("<") for k in mapping})
    st["signals"] = set(tiers.lexicon_hits(text))
    st["injection"] = guards.injection_suspected(text)
    norm = unicodedata.normalize("NFKC", text).casefold().strip()
    st["fingerprint"] = hashlib.sha256(f"{st['driver_id']}|{st['shipment_id']}|{norm}".encode()).hexdigest()
    return st


# ------------------------------------------------------------------------------------------- understand
def understand(st: dict) -> dict:
    ref_hour = int(st["now"][11:13])
    rule_u = rule_understand(st["text"], ref_hour)
    st["rule_u"] = rule_u
    u: Understanding = rule_u
    source = "rules"

    # Deterministic-first policy: use LLM understanding only when rules leave ambiguity.
    def _rule_sufficient(x: Understanding) -> bool:
        if x.intent == "UNKNOWN" or x.confidence == "LOW":
            return False
        if x.intent == "REPORT_DELAY":
            return bool(x.eta_hhmm or x.eta_range_end_hhmm or x.delay_min is not None)
        return True

    # rules_first: the model reads only what the rules cannot (cheaper, faster); model_first: the model reads every
    # message and the rules are the fallback. Set in config/models.yaml or live via the admin flag "understand_mode".
    model_first = st.get("understand_mode") == "model_first"
    needs_llm = (not st.get("force_rules")) and (not st.get("injection")) and (model_first or not _rule_sufficient(rule_u))
    if needs_llm:
        try:
            ctx = {"now": st["now"][11:16], "current_slot": _slot_text(st["shipment"]),
                   "facility": st["facility"]["facility_name"]}
            facts = convctx.facts_text(st["state"], st["shipment"], st["conv"]["stage"], st["conv"]["mode"])
            history, dropped = convctx.history_messages(st["history"])
            u = llm_understand(st["text_masked"], ctx, facts=facts, history=history, dropped=dropped)
            source = "llm"
            floor = float(load("confidence").get("intent_floor", 0.6))
            if u.intent not in ("UNKNOWN", "REQUEST_HUMAN") and u.intent_confidence < floor and not u.safety_flag:
                # the model is not sure what the driver wants: ask (clarify; after two tries a person takes over)
                st["signals"].add("low_intent_confidence")
                st["low_intent"] = {"intent": u.intent, "confidence": u.intent_confidence, "reasoning": u.reasoning}
                u.intent = "UNKNOWN"
        except Exception as e:  # noqa: BLE001 - model down or fake mode: deterministic parser
            log.info("understand fallback", extra={"reason": type(e).__name__})
            st["understand_error"] = f"{type(e).__name__}: {e}"[:200]
            u = rule_u
    # merge with a pending clarification ("do you mean 11:15?" -> "yes")
    pending = st["state"].get("pending_guess")
    if pending and not u.eta_hhmm and _is_yes(st["text"]):
        u.eta_hhmm, u.intent, u.confidence = pending, "REPORT_DELAY", "MEDIUM"
    # "30 min later than that": code adds the minutes to the arrival time given earlier (the model never computes it)
    if u.relative_min is not None and not u.eta_hhmm:
        last = st["state"].get("last_eta")
        if last:
            u.eta_hhmm = add_minutes(_hm_to_ts(st["now"], last), int(u.relative_min))[11:16]
            u.intent = "REPORT_DELAY"
        else:
            u.delay_min, u.intent = int(u.relative_min), "REPORT_DELAY"  # nothing to anchor to: ask (clarify)
    if u.safety_flag:
        st["signals"].add("safety")  # escalate-only
    # facts the rest of the conversation can refer back to
    if u.reason and u.reason not in st["state"].setdefault("reasons", []):
        st["state"]["reasons"].append(u.reason)
    st["latest_finish_inherited"] = False
    if u.latest_finish_hhmm:
        st["state"]["latest_finish"] = u.latest_finish_hhmm
    elif st["state"].get("latest_finish") and u.intent in ("REPORT_DELAY", "ASK_SLOT_OPTIONS"):
        u.latest_finish_hhmm = st["state"]["latest_finish"]  # a constraint stated earlier still applies
        st["latest_finish_inherited"] = True
    st["u"], st["understand_source"] = u, source
    return st


def _is_yes(text: str) -> bool:
    t = text.strip().casefold()
    return t in {"yes", "y", "ok", "haan", "ha", "han", "ji", "haan ji", "हाँ", "हां", "ਹਾਂ", "sahi", "correct", "right"}


def _slot_text(s: dict) -> str:
    a = s["appointment"]
    return f"Dock {a['dock_code']} {a['slot_start_ts'][11:16]}-{a['slot_end_ts'][11:16]}" if a else "none"


# ------------------------------------------------------------------------------------------- route (code)
QUESTION_INTENTS = ("CHECK_STATUS", "POLICY_QUESTION", "ASK_SLOT_OPTIONS", "UNKNOWN")


def route(st: dict) -> str:
    """Code decides the branch. Driver QUESTIONS that needed the model to understand them go to the read-only
    agentic loop ("agent"), with the deterministic branch kept as the fallback."""
    branch = _route_base(st)
    if _use_tool_loop(st, branch):
        st["fallback_branch"] = branch
        return "agent"
    return branch


def _use_tool_loop(st: dict, branch: str) -> bool:
    from agent import agentic

    u = st.get("u")
    if not (u and agentic.enabled() and st.get("understand_source") == "llm") or get_settings().llm_fake:
        return False
    if st.get("injection") or st.get("killswitch") or st.get("duplicate") or st.get("contradictory") or st.get("low_intent"):
        return False
    if st["signals"] & {"safety", "penalty_or_compensation", "regulated_or_emergency_load"}:
        return False
    if branch == "clarify" and int(st["conv"].get("clarify_count") or 0) >= 2:
        return False  # the next unclear message goes to a person, not another attempt
    return u.intent in QUESTION_INTENTS and branch in ("status", "policy", "clarify", "offer")


def _route_base(st: dict) -> str:
    u, s = st["u"], st["shipment"]
    if st.get("duplicate"):
        return "duplicate"
    hard = st["signals"] & {"safety", "penalty_or_compensation", "regulated_or_emergency_load"}
    if hard:
        st["escalate_reason"] = sorted(hard)[0] if "safety" not in hard else "safety"
        return "escalate"
    if s["current_status"] in repo.TERMINAL_SHIPMENT:
        return "cancelled"
    if st.get("injection"):
        return "clarify"  # instructions inside a message are never obeyed or content-routed; ask what is happening
    if st["killswitch"]:
        st["escalate_reason"] = "killswitch"
        return "escalate"
    if u.offer_choice and st["state"].get("last_offers_full") and u.intent not in ("REPORT_DELAY", "REQUEST_HUMAN"):
        return "choose"
    if u.intent == "REQUEST_HUMAN":
        return "callback"
    if u.intent == "ON_TIME":
        return "ack"
    if u.intent == "CHECK_STATUS":
        return "status"
    if u.intent == "POLICY_QUESTION":
        return "policy"
    if u.intent in ("REPORT_DELAY", "ASK_SLOT_OPTIONS", "EARLY_ARRIVAL", "CONFIRM"):
        if st["contradictory"] and u.intent != "CONFIRM":
            st["escalate_reason"] = "contradictory_data"
            return "escalate"
        if u.intent == "REPORT_DELAY" and not (u.eta_hhmm or u.eta_range_end_hhmm):
            return "clarify"
        if u.intent == "CONFIRM":
            return "status"
        return "offer"
    return "clarify"


# ------------------------------------------------------------------------------------------- action nodes
def clarify(st: dict) -> dict:
    u, s, now = st["u"], st["shipment"], st["now"]
    n = int(st["conv"]["clarify_count"] or 0) + 1
    st["clarify_count"] = n
    if n > 2:
        st["escalate_reason"] = "clarify_exhausted"
        return escalate(st)
    fac = st["facility"]["facility_name"]
    if u.delay_min is not None:
        base = s["appointment"]["slot_start_ts"] if s["appointment"] else s["original_eta_ts"]
        guess = add_minutes(max(base, now) if base < now else base, u.delay_min)[11:16]
        st["state"]["pending_guess"] = guess
        return _reply(st, "ask_eta_anchor", guess=guess)
    if u.intent == "REPORT_DELAY":
        return _reply(st, "ask_eta", facility=fac)
    return _reply(st, "fallback")


def record_eta(st: dict) -> str | None:
    """Writes the declared ETA (code, not the LLM). Confidence may be lowered by the ETA-slip model."""
    u, now, db = st["u"], st["now"], st["db"]
    hm = u.eta_range_end_hhmm or u.eta_hhmm
    if not hm:
        return None
    eta = _hm_to_ts(now, hm)
    if eta < now:  # "reaching 11:20" said at 11:25 -> already there or about to be
        eta = now
    conf = "MEDIUM" if u.eta_range_end_hhmm and u.confidence == "HIGH" else u.confidence
    # The ETA-slip model needs the real remaining distance: only from a shared location (route snapshot). Without
    # one we do not guess a distance; the stated confidence and its buffer apply unchanged.
    st["eta_risk"] = None
    route = (st["shipment"].get("eta") or {}).get("route")
    if route and route.get("distance_km") is not None:
        try:
            from models.eta_slip import adjust_confidence, risk

            p = risk(float(route["distance_km"]), int(now[11:13]), conf, st["shipment"]["carrier_id"], u.reason)
            st["eta_risk"] = round(p, 3)
            conf = adjust_confidence(conf, p)
        except Exception:  # noqa: BLE001 - the model is advisory only
            st["eta_risk"] = None
    with db.tx() as t:
        t.run("""INSERT INTO eta_updates (eta_update_id, shipment_id, source_type, reported_by_driver_id, declared_eta_ts,
                 confidence_code, delay_reason_code, note, created_at)
                 VALUES (:id, :s, 'DRIVER_DECLARED', :d, :eta, :c, :r, :note, :now)""",
              {"id": engine.new_id("ETA"), "s": st["shipment_id"], "d": st["driver_id"], "eta": eta, "c": conf,
               "r": u.reason if u.reason in ("TRAFFIC", "BREAKDOWN", "WEATHER", "LATE_DEPARTURE", "LOADING_DELAY",
                                             "ROUTE_ISSUE", "OTHER") else None,
               "note": "DockSaarthi chat", "now": now})
        t.run("UPDATE shipments SET latest_eta_ts = :eta, updated_at = :now WHERE shipment_id = :s",
              {"eta": eta, "now": now, "s": st["shipment_id"]})
        engine.audit(t, st["driver_id"], "driver", "eta_recorded", st["shipment_id"],
                     after={"eta": eta, "confidence": conf, "risk": st.get("eta_risk")}, now=now)
    st["eta_confidence"] = conf
    st["state"].pop("pending_guess", None)
    st["state"]["last_eta"] = eta[11:16]
    return eta


def offer(st: dict) -> dict:
    u, s, now = st["u"], st["shipment"], st["now"]
    eta = record_eta(st) if u.intent == "REPORT_DELAY" else None
    if u.intent == "ASK_SLOT_OPTIONS" and u.eta_hhmm:
        eta = _hm_to_ts(now, u.eta_hhmm)  # ask-only: we do not overwrite their ETA
    only_before = None
    appt = s["appointment"]
    if u.intent == "EARLY_ARRIVAL" and appt and appt["slot_start_ts"] > now:
        only_before = appt["slot_start_ts"]
    if u.intent == "REPORT_DELAY" and eta and appt and not u.latest_finish_hhmm and not u.after_hhmm:
        handled = _revised_eta(st, eta, appt)
        if handled is not None:
            return handled
    lf = _hm_to_ts(now, u.latest_finish_hhmm)
    nb = _hm_to_ts(now, u.after_hhmm)
    if u.intent == "ASK_SLOT_OPTIONS" and eta:
        nb = max(nb or eta, eta)
    horizon_days = int(load("scoring").get("driver_future_horizon_days", 1))
    res = engine.offer(st["db"], st["shipment_id"], st["session_key"], now, latest_finish=lf, not_before=nb,
                       only_before=only_before, horizon_days=horizon_days)
    if not res["offers"] and st.get("latest_finish_inherited") and u.intent in ("ASK_SLOT_OPTIONS", "REPORT_DELAY"):
        # The user asked for options/updated ETA again without repeating the old leave-by constraint:
        # retry without that inherited cutoff to show the next available windows.
        res = engine.offer(st["db"], st["shipment_id"], st["session_key"], now, latest_finish=None, not_before=nb,
                           only_before=only_before, horizon_days=horizon_days)
    st["offers"], st["offer_ctx"] = res["offers"], res["context"]
    st["state"]["last_offers_full"] = res["offers"]
    st["state"]["last_offers"] = [{"n": i, "dock": o["dock_code"], "start": o["start"][11:16], "end": o["end"][11:16]}
                                  for i, o in enumerate(res["offers"], 1)]
    if not res["offers"]:
        if only_before:
            return _reply(st, "no_earlier", dock=appt["dock_code"], start=appt["slot_start_ts"][11:16],
                          end=appt["slot_end_ts"][11:16])
        st["escalate_reason"] = "no_feasible_option"
        return escalate(st)
    # Decision confidence decides who acts: auto | inform (FYI) | approve (coordinator) | human (ticket).
    from agent import confidence as dconf

    st["confidence"] = c = dconf.score(st)
    if c["band"] == "human":
        st["escalate_reason"] = "low_confidence"
        return escalate(st)
    if c["band"] in ("approve", "inform"):
        ids = [o["offer_id"] for o in res["offers"]]
        with st["db"].tx() as t:
            for oid in ids:
                row = t.one("SELECT reason FROM offers WHERE offer_id = :o", {"o": oid})
                reason = json.loads(row["reason"] or "{}")
                reason["confidence"] = c
                if c["band"] == "inform":
                    reason["flags"] = sorted(set(reason.get("flags", [])) | {"low_confidence_eta"})
                    t.run("UPDATE offers SET reason = :r WHERE offer_id = :o", {"r": json.dumps(reason), "o": oid})
                else:
                    t.run("""UPDATE offers SET reason = :r, needs_approval = 1, tier = 2,
                             approval_kind = COALESCE(approval_kind, 'LOW_CONFIDENCE') WHERE offer_id = :o""",
                          {"r": json.dumps(reason), "o": oid})
        if c["band"] == "approve":
            for o in res["offers"]:
                o["needs_approval"], o["tier"] = True, 2
                o["approval_kind"] = o.get("approval_kind") or "LOW_CONFIDENCE"
    eta_txt = (eta or res["context"]["eta"]["at"])[11:16]
    key = {"ASK_SLOT_OPTIONS": "options_ask_only", "EARLY_ARRIVAL": "options_early"}.get(u.intent, "options_intro")
    st["stage"] = "OFFERED"
    if u.intent == "EARLY_ARRIVAL" and not only_before and appt:
        return _reply(st, "options_missed", start=appt["slot_start_ts"][11:16])
    return _reply(st, key, eta=eta_txt)


def _remember_offers(st: dict, res: dict) -> None:
    st["offers"], st["offer_ctx"] = res["offers"], res["context"]
    st["state"]["last_offers_full"] = res["offers"]
    st["state"]["last_offers"] = [{"n": i, "dock": o["dock_code"], "start": o["start"][11:16], "end": o["end"][11:16]}
                                  for i, o in enumerate(res["offers"], 1)]


def _revised_eta(st: dict, eta: str, appt: dict) -> dict | None:
    """A new arrival time from a driver who already has a booking (often a correction: "I can reach in 20 min now").

    1. If DockSaarthi moved this truck off an earlier slot, and that original slot is free again and works for the
       new time: offer only that slot (one tap to take it back; typing never books).
    2. Otherwise, if the current booking still works for the new time: keep it and offer nothing.
    3. Otherwise return None: the normal search runs, and a coordinator gets a ticket if nothing fits.
    """
    db, now, sid = st["db"], st["now"], st["shipment_id"]
    rows = db.query("""SELECT a.slot_id, s.slot_start_ts, s.slot_end_ts, d.dock_code FROM appointments a
                       JOIN appointment_slots s ON s.slot_id = a.slot_id JOIN docks d ON d.dock_id = s.dock_id
                       WHERE a.shipment_id = :s AND a.appointment_id <> :cur
                         AND a.cancellation_reason = 'Rescheduled via DockSaarthi'
                       ORDER BY a.booked_at, a.appointment_id LIMIT 1""", {"s": sid, "cur": appt["appointment_id"]})
    mine = {r["slot_id"] for r in db.query("""SELECT slot_id FROM slot_claims WHERE holder_kind = 'APPOINTMENT'
                                              AND holder_id = :h AND active = 1""", {"h": appt["appointment_id"]})}
    # the original slot counts only if the current booking is not already in it (a later start inside the same slot)
    orig = rows[0] if rows and rows[0]["slot_start_ts"] < appt["slot_start_ts"] and rows[0]["slot_id"] not in mine else None
    if orig:
        res = engine.offer(db, sid, st["session_key"], now, k=1, only_slot_ids={orig["slot_id"]})
        if res["offers"]:
            o = res["offers"][0]
            _remember_offers(st, res)
            st["stage"] = "OFFERED"
            st["revised_eta"] = "restore_original"
            return _reply(st, "restore_original", dock=o["dock_code"], start=o["start"][11:16], end=o["end"][11:16])
    # Does the current booking still work? Unloading starts at max(block start, arrival + gate-to-dock) and must end
    # inside the booked block (plus any allowed overflow).
    blk = db.query("""SELECT MIN(c.block_start) AS b, MAX(s.slot_end_ts) AS e FROM slot_claims c
                      JOIN appointment_slots s ON s.slot_id = c.slot_id
                      WHERE c.holder_kind = 'APPOINTMENT' AND c.holder_id = :h AND c.active = 1""",
                   {"h": appt["appointment_id"]})
    b0 = (blk[0]["b"] if blk else None) or appt["slot_start_ts"]
    b1 = (blk[0]["e"] if blk else None) or appt["slot_end_ts"]
    fac = st["facility"]
    start = max(b0, add_minutes(eta, float(fac.get("gate_to_dock_min") or 10)))
    unload = float(st["shipment"].get("expected_unload_min") or 0)
    if add_minutes(start, unload) > add_minutes(b1, float(fac.get("unload_overflow_min") or 0)):
        return None
    for h in db.query("SELECT hold_id FROM holds WHERE shipment_id = :s AND status = 'HELD'", {"s": sid}):
        try:  # a hold from options shown earlier is no longer needed
            engine.release(db, h["hold_id"], st["session_key"], now)
        except engine.EngineError:
            pass
    st["offers"] = []
    st["state"]["last_offers_full"], st["state"]["last_offers"] = [], []
    st["revised_eta"] = "original_taken" if orig else "keep_slot"
    return _reply(st, st["revised_eta"], dock=appt["dock_code"], start=b0[11:16], end=b1[11:16],
                  orig=(orig or {}).get("slot_start_ts", "")[11:16])


def choose(st: dict) -> dict:
    """The driver typed which option they want ("the second one"). Typing never books: show that card again so they
    can tap Hold. If the options have expired or the number does not exist, offer fresh options instead."""
    n = int(st["u"].offer_choice)
    shown = st["state"].get("last_offers_full") or []
    pick = shown[n - 1] if 1 <= n <= len(shown) else None
    if not pick or (pick.get("expires_at") and pick["expires_at"] <= st["now"]):
        st["u"].intent = "ASK_SLOT_OPTIONS"
        return offer(st)
    st["offers"] = [pick]
    st["stage"] = "OFFERED"
    return _reply(st, "choose_tap", n=n, dock=pick["dock_code"], start=pick["start"][11:16], end=pick["end"][11:16])


def status(st: dict) -> dict:
    s = st["shipment"]
    a = s["appointment"]
    fac = st["facility"]["facility_name"]
    if not a:
        return _reply(st, "status_none", order=s["order_reference"], facility=fac)
    return _reply(st, "status", order=s["order_reference"], facility=fac, dock=a["dock_code"],
                  start=a["slot_start_ts"][11:16], end=a["slot_end_ts"][11:16], status=a["appointment_status"])


def ack(st: dict) -> dict:
    a = st["shipment"]["appointment"]
    if not a:
        return status(st)
    return _reply(st, "ack_on_time", dock=a["dock_code"], start=a["slot_start_ts"][11:16], end=a["slot_end_ts"][11:16])


def policy(st: dict) -> dict:
    rules = st["facility"]["rules"]
    return _reply(st, "policy_checkin", n=rules.get("CHECKIN_EARLY_LIMIT_MIN", 60),
                  grace=rules.get("NO_SHOW_GRACE_MIN", st["facility"].get("checkin_grace_min", 30)))


def cancelled(st: dict) -> dict:
    return _reply(st, "cancelled", order=st["shipment"]["order_reference"])


def callback(st: dict) -> dict:
    # A driver who already has an open ticket ("jaldi karo", "call me") must get the SAME promise again, never a new
    # ticket with a later SLA. Repeat the earliest open commitment; the console shows the nudge on that ticket.
    # Once that promised time has passed with the ticket still open, give the driver the coordinator desk's number.
    open_t = st["db"].query("""SELECT ticket_id, sla_due, created_at FROM escalation_tickets
                               WHERE shipment_id = :s AND driver_id = :d AND status IN ('OPEN', 'TAKEN', 'CALLBACK')
                               ORDER BY sla_due LIMIT 1""", {"s": st["shipment_id"], "d": st["driver_id"]})
    if open_t:
        tk = open_t[0]
        st["ticket_id"] = tk["ticket_id"]
        if tk["sla_due"] <= st["now"]:
            desk = engine.coordinator_desk()
            return _reply(st, "callback_overdue", phone=desk.get("phone", ""), ticket=tk["ticket_id"])
        return _reply(st, "callback_ok", sla=tk["sla_due"][11:16], ticket=tk["ticket_id"],
                      mins=max(1, round(minutes_between(st["now"], tk["sla_due"]))))
    tid = engine.open_ticket(st["db"], st["shipment_id"], "callback_request", _handoff(st), st["now"],
                             driver_id=st["driver_id"], tier=0)
    st["ticket_id"] = tid
    row = st["db"].query("SELECT sla_due FROM escalation_tickets WHERE ticket_id = :t", {"t": tid})[0]
    return _reply(st, "callback_ok", sla=row["sla_due"][11:16], ticket=tid,
                  mins=max(1, round(minutes_between(st["now"], row["sla_due"]))))


def agent_answer(st: dict) -> dict:
    """Run the read-only agentic loop; if it does not produce a grounded answer, the deterministic branch answers."""
    from agent import agentic

    out = agentic.run(st)
    if out is None:
        fb = st.get("fallback_branch") or "clarify"
        st["branch"] = fb
        return _BRANCHES[fb](st)
    st["agent_text"] = out["text"]
    offers = st.get("tool_offers") or []
    if offers:
        st["offers"] = offers
        st["state"]["last_offers_full"] = offers
        st["state"]["last_offers"] = [{"n": i, "dock": o["dock_code"], "start": o["start"][11:16], "end": o["end"][11:16]}
                                      for i, o in enumerate(offers, 1)]
        st["stage"] = "OFFERED"
    return _reply(st, "agent_answer")


def escalate(st: dict) -> dict:
    reason = st.get("escalate_reason") or "clarify_exhausted"
    tid = engine.open_ticket(st["db"], st["shipment_id"], reason, _handoff(st), st["now"], driver_id=st["driver_id"])
    st["ticket_id"], st["tier"], st["stage"] = tid, 3, "ESCALATED"
    with st["db"].tx() as t:
        t.run("UPDATE conversations SET mode = 'HUMAN' WHERE session_key = :k", {"k": st["session_key"]})
    sla = st["db"].query("SELECT sla_due FROM escalation_tickets WHERE ticket_id = :t", {"t": tid})[0]["sla_due"][11:16]
    key = {"safety": "escalated_safety", "no_feasible_option": "escalated_no_slot",
           "killswitch": "killswitch"}.get(reason, "escalated_general")
    return _reply(st, key, sla=sla)


def duplicate(st: dict) -> dict:
    prev = st["duplicate"]
    st["offers"] = prev.get("offers", [])
    return _reply(st, "duplicate", previous=prev.get("text", ""))


def _handoff(st: dict) -> dict:
    """Hand-off record for the coordinator: everything needed without re-asking the driver."""
    u, s = st.get("u"), st["shipment"]
    opts = st.get("offers") or []
    if not opts and st.get("escalate_reason") in ("contradictory_data",):
        try:  # show the coordinator what the engine would have offered
            opts = engine.offer(st["db"], st["shipment_id"], st["session_key"] + ":handoff", st["now"])["offers"]
        except Exception:  # noqa: BLE001
            opts = []
    return {"reason": st.get("escalate_reason"), "driver_text_masked": st.get("text_masked"),
            "driver_lang": st.get("lang"), "understood": u.model_dump() if u else None,
            "eta": s["eta"], "current_slot": _slot_text(s), "priority": s["priority_code"],
            "load": {"kg": s["load_weight_kg"], "dock_type": s["required_dock_type"], "unload_min": s["expected_unload_min"]},
            "options": [{k: o[k] for k in ("dock_code", "start", "end", "tier", "approval_kind")} for o in opts],
            "rejected_docks": (st.get("offer_ctx") or {}).get("rejected_docks"),
            "signals": sorted(st.get("signals", set())), "contradictory": st.get("contradictory"),
            "confidence": st.get("confidence")}


# ------------------------------------------------------------------------------------------- respond
def _reply(st: dict, key: str, **facts) -> dict:
    st["reply_key"], st["reply_facts"] = key, facts
    return st


def respond(st: dict) -> dict:
    """Render the template in the driver's language; optionally let the LLM reword it, keeping it only if every
    time, dock and number is unchanged. Also renders the English version for staff."""
    key, facts, lang = st["reply_key"], st["reply_facts"], st["lang"]
    if key == "agent_answer":  # the model's grounded answer from read-only tools (agent/agentic.py)
        st["reply_text"], st["reply_source"] = st["agent_text"], "agent-tools"
        st["reply_en"] = st["agent_text"]
        if lang != "en":
            try:
                from agent.understand import _prompt

                st["reply_en"] = models.text(_prompt("translate").replace("{target}", "English")
                                             + f"\n<<<{st['agent_text']}>>>")
            except Exception:  # noqa: BLE001 - staff still see the driver-language text
                pass
        return st
    text = i18n.render(key, lang, **facts)
    st["reply_en"] = i18n.render(key, "en", **facts)
    st["reply_source"] = "template"
    import time

    from common.config import load as _load

    slow = time.perf_counter() - st.get("t0", time.perf_counter()) > _load("models").get("reword_if_under_s", 12)
    enable_reword = bool(_load("models").get("enable_rewording", False))
    if enable_reword and not st.get("force_rules") and not slow:
        try:
            from agent.understand import _prompt

            cand = models.text(_prompt("respond") + f"\n\nLanguage: {lang}\nReply:\n{text}").strip()
            if cand and guards.same_facts(text, cand):
                text, st["reply_source"] = cand, "llm-reworded"
        except Exception:  # noqa: BLE001 - template is always a safe answer
            pass
    st["reply_text"] = text
    return st


# ------------------------------------------------------------------------------------------- persistence
def driver_text_en(st: dict) -> str | None:
    """English for staff. LLM translation online; offline we give a structured gloss, clearly labelled."""
    if st["lang"] == "en":
        return st["text_masked"]
    try:
        from agent.understand import _prompt

        return models.text(_prompt("translate").replace("{target}", "English") + f"\n<<<{st['text_masked']}>>>")
    except Exception:  # noqa: BLE001
        u = st.get("u")
        if not u:
            return None
        bits = [u.intent.replace("_", " ").lower()]
        if u.eta_hhmm:
            bits.append(f"ETA {u.eta_hhmm} ({u.confidence})")
        if u.delay_min:
            bits.append(f"delay {u.delay_min} min")
        if u.reason:
            bits.append(u.reason.lower())
        if u.latest_finish_hhmm:
            bits.append(f"must leave by {u.latest_finish_hhmm}")
        return "[auto-summary, not a translation] " + "; ".join(bits)


def persist(st: dict) -> dict:
    db, now = st["db"], st["now"]
    with db.tx() as t:
        if not st.get("duplicate"):
            t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_raw, text_en,
                     lang, payload, at) VALUES (:id, :k, 'driver', :m, :raw, :en, :l, :p, :now)""",
                  {"id": engine.new_id("MSG"), "k": st["session_key"], "m": st["text_masked"], "raw": st["text"],
                   "en": driver_text_en(st), "l": st["lang_detect"]["lang"],
                   "p": json.dumps({"pii": st["pii_found"], "fingerprint": st["fingerprint"]}), "now": now})
            t.run("INSERT INTO processed_messages (fingerprint, external_id, reply_ref, seen_at) VALUES (:f, :e, :r, :now)",
                  {"f": st["fingerprint"], "e": st.get("external_id"),
                   "r": json.dumps({"text": st["reply_text"], "offers": st.get("offers", [])}), "now": now})
        t.run("""INSERT INTO conversation_messages (message_id, session_key, sender, text_masked, text_raw, text_en, lang,
                 payload, at) VALUES (:id, :k, 'agent', :m, NULL, :en, :l, :p, :now)""",
              {"id": engine.new_id("MSG"), "k": st["session_key"], "m": st["reply_text"], "en": st["reply_en"],
               "l": st["lang"], "p": json.dumps({"offers": st.get("offers", []), "key": st["reply_key"],
                                                  "ticket_id": st.get("ticket_id")}), "now": now})
        clar = st.get("clarify_count", 0 if st["reply_key"] not in ("ask_eta", "ask_eta_anchor", "fallback")
                      else st["conv"]["clarify_count"])
        if st["reply_key"] in ("options_intro", "options_ask_only", "options_early", "status", "ack_on_time",
                               "keep_slot", "restore_original", "original_taken", "agent_answer"):
            clar = 0
        t.run("""UPDATE conversations SET lang = :l, stage = :stage, clarify_count = :c, state_json = :sj,
                 version = version + 1, updated_at = :now WHERE session_key = :k""",
              {"l": st["lang"], "stage": st.get("stage", st["conv"]["stage"]), "c": clar,
               "sj": json.dumps(st["state"]), "now": now, "k": st["session_key"]})
    return st


def check_duplicate(st: dict) -> dict:
    """THR009: the same message retried within 10 minutes gets the first reply, not a second booking flow."""
    row = st["db"].query("SELECT reply_ref, seen_at FROM processed_messages WHERE fingerprint = :f", {"f": st["fingerprint"]})
    if row and row[0]["seen_at"] >= add_minutes(st["now"], -10):
        st["duplicate"] = json.loads(row[0]["reply_ref"] or "{}")
        st["signals"].add("duplicate_absorbed")
    return st


# deterministic branches the agentic loop falls back to
_BRANCHES = {"status": status, "policy": policy, "clarify": clarify, "offer": offer}
