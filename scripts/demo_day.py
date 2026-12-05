"""Fill the pilot database with a realistic morning so the console shows real activity (conversations, bookings,
approvals waiting, tickets, turn traces). Unlike live_check (throwaway DB), this WRITES to DATABASE_URL.

    $env:DATABASE_URL = <Supabase URL>; python -m scripts.demo_day --yes            # adds activity
    python -m scripts.load_seed                                                       # reset to the clean seed later

Jaipur (seen by neha/anita): 6 seed drivers message in 4 languages; most book, one waits for approval, one has no
feasible slot (ticket). Network (seen by netops): the synthetic 4-facility network + N late trucks; tier-2 cases are
left PENDING so the Approvals tab has work. Rules mode by default (no model cost); --llm uses the real model.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
from collections import Counter

JAIPUR = [("DRV006", "SHP1006", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?"),
          ("DRV012", "SHP1012", "Tyre repaired. I can reach 11:10. I need to leave the warehouse before 13:30"),
          ("DRV013", "SHP1013", "jam me fasa hu, 11:40 tak pahunchunga"),
          ("DRV014", "SHP1014", "मैं 11:30 तक पहुँच जाऊँगा"),
          ("DRV010", "SHP1010", "Reefer load, reaching 12:15"),
          ("DRV015", "SHP1015", "Evening traffic. ETA 6:30. Can the reefer unload tonight?")]
LANG = ["Stuck in traffic near the toll, reaching around {t}.", "टोल के पास जाम है, {t} तक पहुँचूँगा।",
        "Toll pe jam hai, {t} tak pahunch jaunga.", "ਟੋਲ ਕੋਲ ਜਾਮ ਹੈ, {t} ਤੱਕ ਪਹੁੰਚਾਂਗਾ।"]


def drive(db, did, sid, text, now, force_rules):
    from agent.runtime import handle_message
    from capacity import engine
    from gateway import service

    c = {"driver_id": did, "shipment_id": sid}
    r = handle_message(db, did, sid, text, now, force_rules=force_rules)
    if not r["offers"]:
        return "ticket" if r["ticket_id"] else r["branch"]
    try:
        h = service.tap_hold(db, c, r["offers"][0]["offer_id"])
        done = service.tap_confirm(db, c, h["hold"]["hold_id"])
        return "awaiting_approval" if "pending_approval" in done else f"booked_tier{done.get('tier', 0)}"
    except engine.EngineError as e:
        return f"error:{type(e).__name__}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="confirm writing to DATABASE_URL")
    ap.add_argument("--spike", type=int, default=25)
    ap.add_argument("--llm", action="store_true")
    a = ap.parse_args()
    if not a.yes:
        raise SystemExit("this writes demo activity into DATABASE_URL; re-run with --yes")
    if not a.llm:
        os.environ["LLM_FAKE"] = "1"
    from common.clock import Clock
    from common.db import DB
    from generator.generate import add_network, add_spike

    db = DB()
    now = Clock(db).now()
    out = Counter()
    for did, sid, text in JAIPUR:
        res = drive(db, did, sid, text, now, not a.llm)
        out[res] += 1
        print(f"Jaipur {did}: {res}")
    rng = random.Random(7)
    if db.query("SELECT 1 AS x FROM facilities WHERE facility_id = 'FAC-SYN-01'"):
        print("synthetic network already present: adding trucks only")
    else:
        add_network(db, rng, fill=0.35)
    for i, r in enumerate(add_spike(db, rng, a.spike, now)):
        s = db.query("""SELECT s.driver_id, e.declared_eta_ts FROM shipments s JOIN eta_updates e ON e.shipment_id =
                        s.shipment_id WHERE s.shipment_id = :s""", {"s": r["shipment_id"]})[0]
        res = drive(db, s["driver_id"], r["shipment_id"], LANG[i % 4].format(t=s["declared_eta_ts"][11:16]), now, not a.llm)
        out[res] += 1
    print("\nOutcomes:", dict(out))
    print("Open the console: Control room / Approvals / Tickets (neha sees Jaipur; netops sees every facility; admin uses /admin).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
