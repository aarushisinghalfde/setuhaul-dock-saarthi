"""Transparent per-driver score (lower is better) and the top-3 pick, with reasons in plain words.
Weights live in config/scoring.yaml so the readout can show and defend each term (brief p.10)."""
from __future__ import annotations

from capacity.feasibility import Option
from common.clock import minutes_between
from common.config import load

REASON_TEXT = {
    "earliest": "earliest feasible start after your ETA",
    "lane": "dedicated long-load lane",
    "preferred_dock": "dock suited to this load",
    "tight": "unload plus changeover runs slightly past the slot",
    "lane_used_by_normal_load": "uses the long-load lane (no long load needs it)",
    "consecutive": "uses consecutive slots for a long unload",
    "starts_after_overrun": "starts after the previous truck's overrun",
    "reduced_capacity": "dock running at reduced capacity",
    "low_confidence_eta": "ETA is uncertain, so a buffer is added",
    "AFTER_HOURS": "starts after 21:00, needs coordinator approval (RULE005)",
    "CUSTOMER_COMMITMENT": "later than the customer commitment, needs coordinator approval",
    "THIRD_PARTY": "third-party facility, needs confirmation",
    "early_arrival": "earlier than your booking because you are already here",
    "mid_slot_start": "starts as soon as you reach the dock",
    "future_day": "next available day slot",
}


def score(o: Option, long_load: bool) -> float:
    w = load("scoring")["weights"]
    cost = w["wait_min"] * o.wait_min
    cost += w["needs_approval"] * (1 if o.needs_approval else 0)
    cost += w["tight"] * (1 if "tight" in o.flags else 0)
    cost += w["lane_used_by_normal"] * (1 if "lane_used_by_normal_load" in o.flags else 0)
    cost += w["extra_slots"] * (len(o.slot_ids) - 1)
    cost += w.get("idle_min", 0) * max(0.0, minutes_between(o.tail_end, o.end))
    preferred = (long_load and o.lane) or (long_load and o.dock_type == "HEAVY")
    if preferred:
        cost += w["preferred_dock"]
        o.flags.add("preferred_dock")
    return round(cost, 2)


def rank(options: list[Option], long_load: bool, k: int | None = None) -> list[Option]:
    k = k or int(load("scoring")["max_options"])
    for o in options:
        o.score = score(o, long_load)
    ordered = sorted(options, key=lambda o: (o.score, o.start, o.dock_code))
    picked: list[Option] = []
    seen_starts: set[tuple[str, str]] = set()
    for o in ordered:
        key = (o.start, o.dock_type)  # avoid three near-identical cards at the same time
        if key in seen_starts:
            continue
        seen_starts.add(key)
        picked.append(o)
        if len(picked) == k:
            break
    if picked:
        picked[0].reasons.append(REASON_TEXT["earliest"] if picked[0].wait_min <= picked[-1].wait_min else "")
    for o in picked:
        o.reasons += [REASON_TEXT[f] for f in sorted(o.flags) if f in REASON_TEXT]
        if o.approval_kind:
            o.reasons.append(REASON_TEXT[o.approval_kind])
        o.reasons = [r for r in o.reasons if r]
        if not o.reasons:
            o.reasons.append(f"alternative: {round(o.wait_min)} min wait")
    return picked
