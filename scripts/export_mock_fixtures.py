"""Record real gateway/engine responses into web/src/mock/fixtures.json for the UI's demo mode (VITE_MOCK=1).
Nothing is invented: every value is what the service layer returned on a fresh seed at the pinned clock.

    python -m scripts.export_mock_fixtures
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

os.environ.setdefault("LOCAL_JWT_SECRET", "fixture-export-only-not-a-secret-32bytes")
os.environ.setdefault("LLM_FAKE", "1")

from agent.runtime import handle_message  # noqa: E402
from common.db import DB  # noqa: E402
from common.settings import ROOT  # noqa: E402
from gateway import auth, service  # noqa: E402
from scripts.load_seed import build  # noqa: E402

NOW = "2026-08-04T10:15:00+05:30"
DRIVER = {"role": "driver", "sub": "driver:DRV006", "driver_id": "DRV006", "shipment_id": "SHP1006"}
NEHA = {"role": "coordinator", "sub": "staff:neha", "username": "neha", "name": "Neha Bansal", "facility_ids": ["FAC-JAI-01"]}


def main() -> Path:
    tmp = Path(tempfile.mkdtemp()) / "fx.db"
    db = DB(f"sqlite:///{tmp}")
    build(db, reset=True, now=NOW)
    fx: dict = {"now": NOW}
    code = db.query("SELECT code FROM trip_codes WHERE shipment_id = 'SHP1006'")[0]["code"]
    st = auth.driver_start(db, "DRV006", code, NOW)
    fx["driver"] = {"driver_id": "DRV006", "booking_code": code, "masked_phone": st["masked_phone"], "lang": "hi-Latn",
                    "trip_before": service.trip(db, DRIVER)}
    msg = "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?"
    fx["driver"]["message_text"] = msg
    fx["driver"]["message_reply"] = service.send_message(db, DRIVER, msg)
    fx["driver"]["generic_reply"] = service.send_message(
        db, {**DRIVER, "driver_id": "DRV010", "shipment_id": "SHP1010", "sub": "driver:DRV010"}, "I am on time")
    first = fx["driver"]["message_reply"]["offers"][0]
    fx["driver"]["hold"] = service.tap_hold(db, DRIVER, first["offer_id"])
    fx["driver"]["confirm"] = service.tap_confirm(db, DRIVER, fx["driver"]["hold"]["hold"]["hold_id"])
    fx["driver"]["trip_after"] = service.trip(db, DRIVER)

    # tier 2: SHP1014 picks a slot past its customer commitment -> approval waiting in the console
    d14 = {**DRIVER, "driver_id": "DRV014", "shipment_id": "SHP1014", "sub": "driver:DRV014"}
    r14 = service.send_message(db, d14, "Origin released me late. ETA 11:25. This load is urgent.")
    t2 = next((o for o in r14["offers"] if o["needs_approval"]), None)
    if t2 is None:
        from capacity import engine

        allo = engine.offer(db, "SHP1014", "DRV014:SHP1014", NOW, k=10)["offers"]
        t2 = next((o for o in allo if o["needs_approval"]), None)
    if t2:
        h = service.tap_hold(db, d14, t2["offer_id"])
        service.tap_confirm(db, d14, h["hold"]["hold_id"])
    # tier 3 cases
    handle_message(db, "DRV015", "SHP1015", "Evening traffic. ETA 6:30. Can the reefer unload tonight?", NOW, force_rules=True)
    handle_message(db, "DRV009", "SHP1009", "mera accident ho gaya, chot lagi hai", NOW, force_rules=True)
    r16 = handle_message(db, "DRV007", "SHP1016", "Heavy trailer ETA 12:00. What can I do?", NOW, force_rules=True)
    handle_message(db, "DRV005", "SHP1005", "ਮੈਂ ਲੇਟ ਹਾਂ, 11:30 ਤੱਕ ਪਹੁੰਚਾਂਗਾ", NOW, force_rules=True)

    tid = r16["ticket_id"]
    fx["assist"] = {"ticket_id": tid, "extract": service.assist_extract(db, NEHA, tid)}
    fx["assist"]["recommend"] = service.assist_recommend(db, NEHA, tid, fx["assist"]["extract"]["form"])
    top = fx["assist"]["recommend"]["options"][0]["offer_id"]
    fx["assist"]["explain"] = service.assist_explain(db, NEHA, tid, [top])

    c = {"me": {**{k: NEHA[k] for k in ("role", "name", "facility_ids")}}}
    c["overview"] = service.overview(db, NEHA, "FAC-JAI-01")
    c["timeline"] = service.timeline(db, NEHA, "FAC-JAI-01")
    c["approvals"] = service.approvals(db, NEHA)
    c["fyi"] = service.fyi(db, NEHA)
    c["tickets"] = service.tickets(db, NEHA)
    c["ticket_detail"] = {t["ticket_id"]: service.ticket(db, NEHA, t["ticket_id"]) for t in c["tickets"]}
    c["alerts"] = service.alerts(db, NEHA)
    c["metrics"] = service.metrics(db, NEHA)
    fx["console"] = c
    fx["assist"]["book"] = service.assist_book(db, NEHA, tid, top, None)

    out = ROOT / "web" / "src" / "mock" / "fixtures.json"
    out.write_text(json.dumps(fx, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = main()
    print(p, p.stat().st_size, "bytes")
