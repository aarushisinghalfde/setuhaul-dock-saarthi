"""Feasibility: which dock blocks can this truck use? Pure rules, no LLM (LLD §3.1).

A block is one slot, or k consecutive free slots on the same dock (hybrid slot model). Rules checked:
facility, dock type (reefer -> reefer dock, > 25 t -> heavy dock), weight, dock events, earliest start
(planning ETA), occupancy incl. spill from an earlier overrun, facility hours, after-21:00 approval,
the D4 long-load lane guard, the driver's latest finish and the consignee commitment window.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from capacity import repo
from common.clock import add_minutes, minutes_between
from common.config import load

BLOCKING_EVENTS = ("BREAKDOWN", "MAINTENANCE", "MANUAL_BLOCK")
MAX_SLOTS = 3


@dataclass
class Option:
    shipment_id: str
    facility_id: str
    dock_id: str
    dock_code: str
    dock_type: str
    slot_ids: list[str]
    start: str          # unload start (slot start, or later if an earlier truck spills over)
    end: str            # block end
    unload_end: str
    tail_end: str       # unload end + changeover
    wait_min: float
    lane: bool
    flags: set[str] = field(default_factory=set)
    approval_kind: str | None = None
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)

    @property
    def needs_approval(self) -> bool:
        return self.approval_kind is not None

    @property
    def tier(self) -> int:
        if self.approval_kind:
            return 2
        return 1 if self.flags & {"tight", "lane_used_by_normal_load", "low_confidence_eta", "early_arrival"} else 0


def compatible(dock: dict, s: dict, fac: dict) -> tuple[bool, str]:
    needs_reefer = bool(s["temperature_control_required"]) or s["required_dock_type"] == "REEFER"
    needs_heavy = s["load_weight_kg"] > fac["heavy_kg"] or s["required_dock_type"] == "HEAVY"
    if needs_reefer:
        ok = dock["dock_type"] == "REEFER" and bool(dock["supports_refrigerated"])
        why = "reefer load needs a reefer dock (RULE003)"
    elif needs_heavy:
        ok = dock["dock_type"] == "HEAVY"
        why = f"load over {fac['heavy_kg']} kg needs the heavy dock (RULE004)"
    else:
        ok = dock["dock_type"] == "STANDARD"
        why = "standard load uses a standard dock"
    if ok and s["load_weight_kg"] > dock["max_vehicle_weight_kg"]:
        return False, f"{s['load_weight_kg']} kg is over {dock['dock_code']}'s {dock['max_vehicle_weight_kg']} kg limit"
    return ok, why


def _overlaps(a0: str, a1: str, b0: str, b1: str | None) -> bool:
    return a0 < (b1 or "9999") and b0 < a1


def _day_bound(ts: str, hhmm: str) -> str:
    return f"{ts[:10]}T{hhmm}:00{ts[19:]}"


def find_options(t, shipment_id: str, now: str, latest_finish: str | None = None,
                 s: dict | None = None, horizon_days: int = 0) -> tuple[list[Option], dict]:
    """All feasible blocks for one shipment, unranked. Returns (options, context) where context explains
    the inputs (planning ETA, rejected docks) for the reply, the hand-off record and the console."""
    sc = load("scoring")
    s = s or repo.shipment(t, shipment_id)
    fac = repo.facility(t, s["destination_facility_id"])
    unload0 = int(s["expected_unload_min"])
    long_load = unload0 > int(sc["long_load_min"])
    change = int(fac["changeover_min"])
    overflow = int(fac.get("unload_overflow_min", 0))
    earliest = repo.planning_eta(s, sc["eta_confidence_buffer_min"], now, int(fac["gate_to_dock_min"]))
    horizon_end = repo.day_time(add_minutes(now, 1440 * int(max(horizon_days, 0))), fac["close_time"])
    # this truck's own booking/hold does not block its own new options: booking a new block releases the old claims
    # first (engine._book), so a re-slot may reuse or overlap them (e.g. moving back to the original slot)
    claims = {k: v for k, v in repo.active_claims(t, fac["facility_id"]).items() if v["shipment_id"] != shipment_id}
    events = repo.dock_events(t, fac["facility_id"])
    lane_id = fac.get("lane_dock_id")
    lane_demand: list[str] = []
    if lane_id and not long_load:
        lane_dock = t.one("SELECT * FROM docks WHERE dock_id = :d", {"d": lane_id})
        lane_demand = [repo.planning_eta(x, sc["eta_confidence_buffer_min"], now, int(fac["gate_to_dock_min"]))
                       for x in repo.lane_demand(t, fac["facility_id"], int(sc["long_load_min"]), shipment_id)
                       if compatible(lane_dock, x, fac)[0]]
    appt = s["appointment"]
    commit_due = None
    if s["priority_code"] in sc["commitment_window_min"]:
        base = appt["slot_start_ts"] if appt else s["original_eta_ts"]
        commit_due = add_minutes(base, sc["commitment_window_min"][s["priority_code"]])

    slots_by_dock: dict[str, list[dict]] = {}
    for sl in repo.open_slots(t, fac["facility_id"]):
        slots_by_dock.setdefault(sl["dock_id"], []).append(sl)

    ctx = {"shipment_id": shipment_id, "facility_id": fac["facility_id"], "earliest_start": earliest,
           "eta": s["eta"], "unload_min": unload0, "long_load": long_load, "rejected_docks": {},
           "commitment_due": commit_due, "now": now, "horizon_days": int(max(horizon_days, 0))}
    options: list[Option] = []
    for dock in repo.docks(t, fac["facility_id"]):
        ok, why = compatible(dock, s, fac)
        if not ok:
            ctx["rejected_docks"][dock["dock_code"]] = why
            continue
        seq = slots_by_dock.get(dock["dock_id"], [])
        dev = [e for e in events if e["dock_id"] == dock["dock_id"]]
        for i, first in enumerate(seq):
            if first["slot_start_ts"] > horizon_end:
                continue
            if first["slot_end_ts"] <= earliest:
                continue
            if first["slot_start_ts"] < _day_bound(first["slot_start_ts"], fac["open_time"]):
                continue
            if first["slot_id"] in claims:
                continue
            # A free slot can be entered part-way through (minimum waiting): start at the later of the slot start,
            # the truck's earliest arrival at the dock, and the previous holder's tail (unload + changeover).
            flags: set[str] = set()
            start = max(first["slot_start_ts"], earliest)
            if start > first["slot_start_ts"]:
                flags.add("mid_slot_start")
            prev = _prev_claim(claims, dock["dock_id"], first["slot_start_ts"])
            if prev and prev["tail_end"] > start:
                start = prev["tail_end"]
                flags.add("starts_after_overrun")
            if start >= first["slot_end_ts"]:
                continue
            unload = unload0
            if any(e["event_type"] == "CAPACITY_REDUCTION" and _overlaps(start, add_minutes(start, unload),
                   e["event_start_ts"], e["event_end_ts"]) for e in dev):
                unload = int(round(unload * float(fac.get("reduced_capacity_factor", 1.25))))
                flags.add("reduced_capacity")
            unload_end = add_minutes(start, unload)
            block = [first]
            j = i

            # The unload must fit its block (up to `unload_overflow_min` past it, default 0); otherwise the block
            # grows into consecutive slots. Only the changeover may spill into a free next slot (flagged "tight";
            # that slot's next truck starts after our tail). The changeover is counted once, after the unload.
            while True:
                end = block[-1]["slot_end_ts"]
                nxt = _next_free(seq, j, block[-1]["slot_end_ts"], claims)
                if unload_end <= end or (overflow and unload_end <= add_minutes(end, overflow) and nxt is not None):
                    break
                if nxt is None or len(block) >= MAX_SLOTS:
                    break
                block.append(nxt)
                j += 1
            end = block[-1]["slot_end_ts"]
            nxt = _next_free(seq, j, end, claims)
            if unload_end > end and not (overflow and unload_end <= add_minutes(end, overflow) and nxt is not None):
                continue
            tail = add_minutes(unload_end, change)
            if tail > end:
                # the tail overflows: allowed only when the next slot is not claimed by someone else
                after = seq[j + 1] if j + 1 < len(seq) else None
                if after is not None and after["slot_start_ts"] == end and after["slot_id"] in claims:
                    continue
                flags.add("tight")
            if any(e["event_type"] in BLOCKING_EVENTS and _overlaps(start, tail, e["event_start_ts"], e["event_end_ts"])
                   for e in dev):
                continue
            if unload_end > _day_bound(first["slot_start_ts"], fac["close_time"]):
                continue
            if latest_finish and add_minutes(unload_end, int(fac["gate_to_dock_min"])) > latest_finish:
                continue
            is_lane = dock["dock_id"] == lane_id
            if is_lane and not long_load:
                horizon = int(sc["lane_guard_horizon_min"])
                if any(d <= start <= add_minutes(d, horizon) for d in lane_demand):
                    continue  # a long load that still needs a slot could use this lane slot
                flags.add("lane_used_by_normal_load")
            if len(block) > 1:
                flags.add("consecutive")
            approval = None
            if start > _day_bound(start, fac["last_new_start"]):
                approval = "AFTER_HOURS"
            elif commit_due and start > commit_due:
                approval = "CUSTOMER_COMMITMENT"
            elif not int(fac["owned_by_setuhaul"]):
                approval = "THIRD_PARTY"
            if s["eta"]["confidence"] == "LOW":
                flags.add("low_confidence_eta")
            if s["eta"]["at_facility"] and appt and start < appt["slot_start_ts"]:
                flags.add("early_arrival")
            if start[:10] > now[:10]:
                flags.add("future_day")
            options.append(Option(
                shipment_id=shipment_id, facility_id=fac["facility_id"], dock_id=dock["dock_id"],
                dock_code=dock["dock_code"], dock_type=dock["dock_type"], slot_ids=[b["slot_id"] for b in block],
                start=start, end=end, unload_end=unload_end, tail_end=tail,
                wait_min=max(0.0, minutes_between(earliest, start)), lane=is_lane, flags=flags,
                approval_kind=approval))
    return options, ctx


def _next_free(seq: list[dict], j: int, block_end: str, claims: dict) -> dict | None:
    """The slot right after position j on this dock, if it is contiguous and unclaimed."""
    nxt = seq[j + 1] if j + 1 < len(seq) else None
    if nxt is None or nxt["slot_start_ts"] != block_end or nxt["slot_id"] in claims:
        return None
    return nxt


def _prev_claim(claims: dict[str, dict], dock_id: str, start: str) -> dict | None:
    prev = [c for c in claims.values() if c["dock_id"] == dock_id and c["slot_start_ts"] < start]
    return max(prev, key=lambda c: c["tail_end"]) if prev else None
