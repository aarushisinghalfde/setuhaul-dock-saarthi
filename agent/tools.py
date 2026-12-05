"""Read-only tools the model may call while answering a driver (the agentic loop in agent/agentic.py).

Course pattern (Tool Calling 1 and 2): each tool is a plain function with a Pydantic argument schema and a
docstring-style description (what it does, when to call it, when not to). The tools are built per turn by
`make_tools(st)` and close over the signed-in driver and trip, so no tool takes a driver, trip or shipment ID:
the model can only ever read this driver's own data. None of them writes a booking: `find_slot_options` stores
tappable option cards (offers, which hold nothing), and booking still needs the driver to tap Hold, then Confirm.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindSlotArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrival_hhmm: str | None = Field(None, pattern=HHMM, description="when the driver says they could be at the gate, "
                                                                     "24h HH:MM, e.g. '11:00'. Omit if not stated.")
    after_hhmm: str | None = Field(None, pattern=HHMM, description="only slots starting at or after this time, 24h HH:MM")
    leave_by_hhmm: str | None = Field(None, pattern=HHMM, description="the driver must be unloaded and leave by this "
                                                                      "time, 24h HH:MM")


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[BaseModel], dict]

    def schema(self) -> dict:
        """OpenAI-style function definition (what bind_tools sends to the model)."""
        params = self.args.model_json_schema()
        params.pop("title", None)
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": params}}


def _hm(now: str, hm: str | None) -> str | None:
    return f"{now[:11]}{hm}:00{now[19:]}" if hm else None


def make_tools(st: dict) -> dict[str, Tool]:
    """Tools bound to this turn's driver and trip (from the verified login, never from the model)."""
    from capacity import engine, repo

    db, now, sid, did, session = st["db"], st["now"], st["shipment_id"], st["driver_id"], st["session_key"]

    def get_my_booking(_: NoArgs) -> dict:
        with db.tx() as t:
            s = repo.shipment(t, sid)
            fac = repo.facility(t, s["destination_facility_id"])
        a = s["appointment"]
        return {"now": now[11:16], "facility": fac["facility_name"], "order": s["order_reference"],
                "trip_status": s["current_status"],
                "booking": {"dock": a["dock_code"], "start": a["slot_start_ts"][11:16], "end": a["slot_end_ts"][11:16],
                            "date": a["slot_start_ts"][:10], "status": a["appointment_status"]} if a else None,
                "arrival_time_on_record": {"at": s["eta"]["at"][11:16], "confidence": s["eta"]["confidence"],
                                           "source": s["eta"]["source"]},
                "load": {"priority": s["priority_code"], "unload_min": s["expected_unload_min"],
                         "dock_type": s["required_dock_type"]}}

    def find_slot_options(a: FindSlotArgs) -> dict:
        arrival, after = _hm(now, a.arrival_hhmm), _hm(now, a.after_hhmm)
        nb = max(x for x in (arrival, after) if x) if (arrival or after) else None
        res = engine.offer(db, sid, session, now, latest_finish=_hm(now, a.leave_by_hhmm), not_before=nb,
                           horizon_days=1)
        st["tool_offers"] = res["offers"]
        return {"options": [{"n": i, "dock": o["dock_code"], "start": o["start"][11:16], "end": o["end"][11:16],
                             "date": o["start"][:10], "needs_coordinator_approval": bool(o.get("needs_approval"))}
                            for i, o in enumerate(res["offers"], 1)],
                "note": "Shown to the driver as cards. Nothing is held or booked until the driver taps Hold, then Confirm."
                        if res["offers"] else "No slot fits these times; a coordinator can look at it."}

    def get_facility_rules(_: NoArgs) -> dict:
        with db.tx() as t:
            fac = repo.facility(t, repo.shipment(t, sid)["destination_facility_id"])
        rules = fac.get("rules") or {}
        return {"facility": fac["facility_name"],
                "check_in_up_to_min_before_slot": rules.get("CHECKIN_EARLY_LIMIT_MIN", 60),
                "no_show_after_min_late": rules.get("NO_SHOW_GRACE_MIN", fac.get("checkin_grace_min", 30)),
                "latest_start_without_approval": fac.get("last_new_start", "21:00"),
                "gate_to_dock_min": fac.get("gate_to_dock_min", 10)}

    def get_callback_status(_: NoArgs) -> dict:
        cb = engine.callback_status(db, did, sid, now)
        if not cb:
            return {"open_request": False}
        return {"open_request": True, "reference": cb["ticket_id"], "promised_by": cb["sla_due"][11:16],
                "overdue": cb["overdue"], **({"desk_phone": cb["desk"].get("phone")} if cb.get("desk") else {})}

    tools = [
        Tool("get_my_booking", "The driver's current dock booking, the arrival time on record, the facility and the load. "
             "Call it when the driver asks about their slot, dock, time or trip. Do not call it to change anything.",
             NoArgs, get_my_booking),
        Tool("find_slot_options", "Find up to 3 free dock slots for this truck (read-only; the driver books by tapping a "
             "card). Call it when the driver asks what slots are possible, or 'can I come earlier/later if I am there by "
             "HH:MM'. Do not call it for a delay report with a new arrival time: that is handled elsewhere.",
             FindSlotArgs, find_slot_options),
        Tool("get_facility_rules", "Check-in window, no-show grace, the latest start without approval. Call it for "
             "questions about rules or policy.", NoArgs, get_facility_rules),
        Tool("get_callback_status", "Whether the driver already asked for a call, when the coordinator promised to call, "
             "and the desk number if that time has passed. Call it when the driver asks about a call.",
             NoArgs, get_callback_status),
    ]
    return {t.name: t for t in tools}


def run_tool(tools: dict[str, Tool], name: str, args: dict | str | None) -> tuple[dict, bool]:
    """Validate the model's arguments against the tool's schema, then run it. Errors go back to the model as data."""
    tool = tools.get(name)
    if tool is None:
        return {"error": f"unknown tool {name!r}"}, False
    try:
        parsed = tool.args.model_validate(json.loads(args) if isinstance(args, str) else (args or {}))
    except Exception as e:  # noqa: BLE001 - invalid arguments are reported to the model, never executed
        return {"error": f"invalid arguments: {e}"[:300]}, False
    try:
        return tool.fn(parsed), True
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"[:300]}, False
