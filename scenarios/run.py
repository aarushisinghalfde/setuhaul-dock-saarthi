"""Scenario run (brief deliverable 4): must-show 1-7 on a fresh copy of the snapshot, ending in an escalation.
Writes results/scenario_run.json (measures) and results/scenario_transcript.md (what each party saw).

    python -m scenarios.run            # offline: rules mode, pinned clock 2026-08-04 10:15 IST
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from agent.runtime import handle_message
from capacity import engine
from capacity.allocate import replay
from common.clock import add_minutes, minutes_between
from common.db import DB
from common.settings import ROOT, results_dir
from scripts import evidence
from scripts.load_seed import build
from scripts.replay import SEED_CASE

NOW = "2026-08-04T10:15:00+05:30"


class Run:
    def __init__(self, db: DB):
        self.db, self.now, self.log, self.turns = db, NOW, [], []
        self.infeasible_after_offer = 0
        self.offers_shown = 0

    def tick(self, minutes: float):
        self.now = add_minutes(self.now, minutes)

    def say(self, item: str, driver: str, shipment: str, text: str) -> dict:
        t0 = time.perf_counter()
        r = handle_message(self.db, driver, shipment, text, self.now, force_rules=True)
        ms = (time.perf_counter() - t0) * 1000
        self.offers_shown += len(r["offers"])
        self.turns.append({"item": item, "shipment": shipment, "branch": r["branch"], "ms": ms, "tier": r["tier"]})
        self.log.append({"item": item, "at": self.now[11:16], "who": f"{driver}/{shipment}", "driver": text,
                         "agent": r["reply"], "agent_en": r["reply_en"], "branch": r["branch"], "tier": r["tier"],
                         "offers": [f"{o['dock_code']} {o['start'][11:16]}-{o['end'][11:16]} T{o['tier']}" for o in r["offers"]],
                         "ticket": r["ticket_id"], "ms": round(ms, 1)})
        return r

    def tap(self, item: str, shipment: str, offer: dict, driver: str) -> dict:
        sk = f"{driver}:{shipment}"
        try:
            h = engine.hold(self.db, offer["offer_id"], sk, self.now)
            self.tick(0.5)
            res = engine.confirm(self.db, h["hold_id"], sk, self.now)
            what = res.get("appointment") or res.get("pending_approval")
            self.log.append({"item": item, "at": self.now[11:16], "who": f"{driver}/{shipment}", "tap": "hold+confirm",
                             "result": what})
            return res
        except engine.SlotTaken as e:
            self.infeasible_after_offer += 1
            self.log.append({"item": item, "at": self.now[11:16], "who": f"{driver}/{shipment}", "tap": "hold",
                             "result": f"SLOT_TAKEN: {e.detail}"})
            return {"slot_taken": True}

    def note(self, item: str, text: str, data=None):
        self.log.append({"item": item, "at": self.now[11:16], "note": text, "data": data})


def scenario(db: DB) -> Run:
    r = Run(db)
    # the scheduling-tool replay (item 7) is a read-only simulation of the 10:15 snapshot, so take it before any booking
    r.replay = replay(db, SEED_CASE, NOW, ("fcfs", "greedy", "cpsat"))
    # Order: 1, 4, 2, 3, 5, 7, 6 (contention before the clarified truck books, so two drivers really chase one slot)
    # 1 — driver only asks about options (THR011)
    r.say("1 ask-only", "DRV001", "SHP1017", "What slots are possible after 1 PM if I reach around 12:45?")
    # 4 — several delayed trucks chase nearby slots; two tap the same slot at once
    r.tick(1)
    x = r.say("4 contention", "DRV006", "SHP1006", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?")
    y = r.say("4 contention", "DRV012", "SHP1012", "Tyre repaired. I can reach 11:10. I need to leave before 1:30 PM.")
    z = r.say("4 contention", "DRV014", "SHP1014", "Origin released me late. ETA 11:25. This load is urgent.")
    same = [o for o in y["offers"] if x["offers"] and o["dock_code"] == x["offers"][0]["dock_code"]
            and o["start"] == x["offers"][0]["start"]]
    if same:
        r.tap("4 contention", "SHP1012", same[0], "DRV012")       # SHP1012 taps first and wins
        lost = r.tap("4 contention", "SHP1006", x["offers"][0], "DRV006")  # same slot -> SLOT_TAKEN
        if lost.get("slot_taken"):
            again = r.say("4 contention", "DRV006", "SHP1006", "ok what else, reaching 11:20")
            if again["offers"]:
                r.tap("4 contention", "SHP1006", again["offers"][0], "DRV006")
    else:
        if x["offers"]:
            r.tap("4 contention", "SHP1006", x["offers"][0], "DRV006")
        if y["offers"]:
            r.tap("4 contention", "SHP1012", y["offers"][0], "DRV012")
    if z["offers"]:
        r.tap("4 contention", "SHP1014", z["offers"][0], "DRV014")
    # 2 — message misses key facts (THR003): one question, then resolved
    r.say("2 missing facts", "DRV013", "SHP1013", "I am late by one hour.")
    r.tick(1)
    a = r.say("2 missing facts", "DRV013", "SHP1013", "yes")
    if a["offers"]:
        r.tap("2 missing facts", "SHP1013", a["offers"][0], "DRV013")
    # 3 — rules narrow choices: reefer -> D5 only; heavy -> D6 only (Hindi driver)
    r.tick(1)
    r.say("3 rules narrow", "DRV010", "SHP1010", "Running late, ETA 11:40")
    h = r.say("3 rules narrow", "DRV011", "SHP1011", "मैं लेट हूँ, 12:30 तक पहुँचूँगा")
    if h["offers"]:
        r.tap("3 rules narrow", "SHP1011", h["offers"][0], "DRV011")
    # 5 — the world changes mid-conversation: duplicate retry (THR009) and a dock breakdown between hold and confirm
    r.tick(1)
    r.say("5 world changes", "DRV006", "SHP1006", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?")
    s17 = r.say("5 world changes", "DRV001", "SHP1017", "running late, reaching 13:20")
    if s17["offers"]:
        o = s17["offers"][0]
        hold = engine.hold(db, o["offer_id"], "DRV001:SHP1017", r.now)
        ev = engine.apply_dock_event(db, o["dock_id"], "BREAKDOWN", r.now, add_minutes(r.now, 300),
                                     "Leveller fault reported by gate", r.now)
        r.replanned = ev["affected"]
        r.note("5 world changes", f"breakdown on {o['dock_code']} after the driver held {o['start'][11:16]}; "
                                  f"{len(ev['affected'])} existing booking(s) re-offered (LOOP 15)", ev["affected"])
        try:
            engine.confirm(db, hold["hold_id"], "DRV001:SHP1017", r.now)
        except engine.SlotTaken as e:
            r.infeasible_after_offer += 1
            r.note("5 world changes", f"confirm refused: {e.detail}; driver re-offered")
            again = r.say("5 world changes", "DRV001", "SHP1017", "ok, other options? reaching 13:20")
            if again["offers"]:
                r.tap("5 world changes", "SHP1017", again["offers"][0], "DRV001")
    # 7 — scheduling tool: the replay was taken on the untouched 10:15 snapshot at the start (see above)
    r.note("7 scheduling tool", "replay on the seed contention case at 10:15 (before any rebooking)",
           {k: v["metrics"] for k, v in r.replay.items()})
    # 6 — no feasible slot: reefer after the D5 maintenance window -> tier 3 with hand-off; run ends in escalation
    r.tick(1)
    r.say("6 no feasible slot", "DRV015", "SHP1015", "Evening traffic. ETA 6:30. Can the reefer unload tonight?")
    return r


def measures(r: Run) -> dict:
    db = r.db
    ev = evidence.run(db)
    by_case: dict[str, list] = {}
    for t in r.turns:
        by_case.setdefault(t["shipment"], []).append(t)
    booked = db.query("""SELECT a.shipment_id, a.booked_at, c.block_start, s.priority_code FROM appointments a
                         JOIN slot_claims c ON c.holder_kind = 'APPOINTMENT' AND c.holder_id = a.appointment_id AND c.active = 1
                         JOIN shipments s USING (shipment_id)
                         WHERE a.booking_source = 'DRIVER_CHAT' AND a.is_current = 1 GROUP BY a.appointment_id""")
    etas = {x["shipment_id"]: x["latest_eta_ts"] for x in db.query("SELECT shipment_id, latest_eta_ts FROM shipments")}
    waits = {b["shipment_id"]: max(0.0, minutes_between(add_minutes(etas[b["shipment_id"]], 10), b["block_start"]))
             for b in booked}
    tickets = db.query("SELECT * FROM escalation_tickets WHERE tier = 3")
    escalated_cases = {t["shipment_id"] for t in tickets}
    cases = set(by_case)
    clar = [sum(1 for t in ts if t["branch"] == "clarify") for ts in by_case.values()]
    lat = sorted(t["ms"] for t in r.turns)
    open_min = db.query("""SELECT SUM((julianday(slot_end_ts) - julianday(slot_start_ts)) * 1440) m FROM appointment_slots
                           WHERE facility_id = 'FAC-JAI-01' AND slot_status = 'OPEN' AND slot_start_ts >= '2026-08-04T11:00'
                           AND slot_end_ts <= '2026-08-04T16:00'""")[0]["m"] or 1
    used_min = db.query("""SELECT SUM((julianday(s.slot_end_ts) - julianday(s.slot_start_ts)) * 1440) m FROM slot_claims c
                           JOIN appointment_slots s USING (slot_id) WHERE c.active = 1 AND s.facility_id = 'FAC-JAI-01'
                           AND s.slot_status = 'OPEN' AND s.slot_start_ts >= '2026-08-04T11:00'
                           AND s.slot_end_ts <= '2026-08-04T16:00'""")[0]["m"] or 0
    # Priority-policy violation: a lower-priority truck booked a block that was also offered to a higher-priority
    # truck while the lower-priority truck had other offered options of its own (so it did not need that block).
    prio_rank = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
    prio = {b["shipment_id"]: b["priority_code"] for b in booked}
    # options each truck had when it booked = the offer batch its confirmed hold came from; a higher-priority truck
    # "had" a block if it was offered before the lower-priority truck booked it.
    booked_from = db.query("""SELECT h.shipment_id, h.dock_id, h.start_ts, o.batch_id, a.booked_at FROM holds h
                              JOIN offers o ON o.offer_id = h.offer_id JOIN appointments a ON a.appointment_id = h.appointment_id
                              WHERE h.status = 'CONFIRMED' AND a.is_current = 1""")
    violations = []
    for lo in booked_from:
        alts = db.query("SELECT COUNT(*) n FROM offers WHERE batch_id = :b AND NOT (dock_id = :d AND start_ts = :s)",
                        {"b": lo["batch_id"], "d": lo["dock_id"], "s": lo["start_ts"]})[0]["n"]
        if alts == 0:
            continue  # it was the lower-priority truck's only option: not a violation
        for hi in booked_from:
            if prio_rank[prio.get(hi["shipment_id"], "NORMAL")] >= prio_rank[prio.get(lo["shipment_id"], "NORMAL")]:
                continue
            had = db.query("""SELECT 1 FROM offers WHERE shipment_id = :s AND dock_id = :d AND start_ts = :t
                              AND created_at <= :when""", {"s": hi["shipment_id"], "d": lo["dock_id"], "t": lo["start_ts"],
                                                           "when": lo["booked_at"]})
            if had and hi["start_ts"] > lo["start_ts"]:
                violations.append({"lower": lo["shipment_id"], "higher": hi["shipment_id"],
                                   "block": f"{lo['dock_id']} {lo['start_ts'][11:16]}"})
    return {
        "1_time_to_usable_outcome": {"p50_ms": round(lat[len(lat) // 2], 1), "p95_ms": round(lat[int(len(lat) * 0.95) - 1], 1),
                                     "turns_per_case_max": max(len(v) for v in by_case.values()),
                                     "note": "offline rules mode; LLM latency measured separately in the live run"},
        "2_share_resolved_without_takeover": round(len(cases - escalated_cases) / len(cases), 2),
        "3_conflicting_allocations": sum(len(v) for v in ev.values()),
        "4_options_later_found_infeasible": {"count": r.infeasible_after_offer, "offers_shown": r.offers_shown,
                                              "note": "contention loss + breakdown after hold; each was re-offered"},
        "5_no_slot_escalations_handled": {"tickets": len([t for t in tickets if t["reason_code"] == "no_feasible_option"]),
                                          "with_handoff": len([t for t in tickets if t["reason_code"] == "no_feasible_option"
                                                               and "rejected_docks" in t["handoff"]])},
        "6_driver_waiting_min": {"avg": round(sum(waits.values()) / max(len(waits), 1), 1),
                                 "max": round(max(waits.values(), default=0), 1), "per_shipment": waits},
        "7_slot_utilisation_jaipur_11_16": round(used_min / open_min, 3),
        "8_priority_policy_violations": {"count": len(violations), "cases": violations},
        "9_clarification_turns": {"max": max(clar), "median": sorted(clar)[len(clar) // 2]},
        "detention_risk_over_120_min": sum(1 for w in waits.values() if w > 120),
        "tier3_tickets": [{"shipment": t["shipment_id"], "reason": t["reason_code"], "priority": t["priority"]} for t in tickets],
        "integrity_checks": {k: len(v) for k, v in ev.items()},
        "at_risk_replan_offered": evidence.at_risk(db),
    }


def transcript(r: Run) -> str:
    out = ["# Scenario run transcript (offline rules mode, pinned clock)", ""]
    item = None
    for e in r.log:
        if e["item"] != item:
            item = e["item"]
            out += ["", f"## {item}"]
        if "driver" in e:
            out.append(f"- **{e['at']} driver {e['who']}:** {e['driver']}")
            out.append(f"  - **DockSaarthi** ({e['branch']}, tier {e['tier']}): {e['agent']}")
            if e["agent_en"] != e["agent"]:
                out.append(f"  - *English for staff:* {e['agent_en']}")
            if e["offers"]:
                out.append(f"  - cards: {', '.join(e['offers'])}")
            if e["ticket"]:
                out.append(f"  - ticket: {e['ticket']}")
        elif "tap" in e:
            out.append(f"- {e['at']} {e['who']} taps {e['tap']} → `{json.dumps(e['result'], default=str)}`")
        else:
            out.append(f"- {e['at']} note: {e['text'] if 'text' in e else e['note']}")
            if e.get("data"):
                out.append(f"  - `{json.dumps(e['data'], default=str)}`")
    return "\n".join(out) + "\n"


def main(db_path: Path | None = None) -> dict:
    db_path = db_path or ROOT / "var" / "scenario.db"
    db = DB(f"sqlite:///{db_path}")
    build(db, reset=True, now=NOW)
    r = scenario(db)
    m = measures(r)
    res = results_dir()
    res.mkdir(exist_ok=True)
    (res / "scenario_run.json").write_text(json.dumps({"measures": m, "replay": {k: v["metrics"] for k, v in r.replay.items()}},
                                                      indent=2, default=str), encoding="utf-8")
    (res / "scenario_transcript.md").write_text(transcript(r), encoding="utf-8")
    return m


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, default=str))
