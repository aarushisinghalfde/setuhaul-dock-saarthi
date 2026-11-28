"""The whole current conversation (this driver, this trip) for the understanding step, plus the facts gathered so far.

Everything here is PII-masked (the same text logs and analytics see) and is passed to the model as data, never as
instructions. A trip's conversation is short (tens of messages); if it ever exceeds the budget, the oldest turns are
replaced by the facts record, which already carries what they established (ETA, reasons, options shown, decisions).
"""
from __future__ import annotations

import json

MAX_CHARS = 8000


def facts_text(state: dict, shipment: dict, stage: str, mode: str) -> str:
    appt = shipment.get("appointment")
    lines = [f"stage: {stage}" + (" (a human coordinator owns this conversation)" if mode == "HUMAN" else "")]
    lines.append("current booking: " + (f"{appt['dock_code']} {appt['slot_start_ts'][11:16]}-{appt['slot_end_ts'][11:16]}"
                                         f" ({appt['appointment_status']})" if appt else "none"))
    if state.get("last_eta"):
        lines.append(f"last arrival time the driver gave: {state['last_eta']}")
    if state.get("reasons"):
        lines.append("reasons mentioned: " + ", ".join(state["reasons"]))
    if state.get("latest_finish"):
        lines.append(f"must leave the warehouse by: {state['latest_finish']}")
    if state.get("pending_guess"):
        lines.append(f"waiting for the driver to confirm arrival around {state['pending_guess']}")
    if state.get("last_offers"):
        lines.append("options last shown (numbered as on screen): " + "; ".join(
            f"{o['n']}) {o['dock']} {o['start']}-{o['end']}" for o in state["last_offers"]))
    if state.get("ticket_id"):
        lines.append(f"open ticket: {state['ticket_id']}")
    return "\n".join(f"- {x}" for x in lines)


def transcript(rows: list[dict]) -> str:
    """rows: conversation_messages in time order."""
    out = []
    for r in rows:
        who = {"driver": "Driver", "agent": "DockSaarthi", "staff": "Coordinator", "system": "System"}.get(r["sender"], r["sender"])
        line = f"[{r['at'][11:16]}] {who}: {r['text_masked']}"
        if r["sender"] == "agent" and r.get("payload"):
            try:
                offers = json.loads(r["payload"]).get("offers") or []
            except (TypeError, ValueError):
                offers = []
            if offers:
                line += "  [options shown: " + "; ".join(
                    f"{i}) {o.get('dock_code')} {str(o.get('start', ''))[11:16]}-{str(o.get('end', ''))[11:16]}"
                    for i, o in enumerate(offers, 1)) + "]"
        out.append(line)
    text = "\n".join(out)
    if len(text) <= MAX_CHARS:
        return text
    kept: list[str] = []
    size = 0
    for line in reversed(out):  # keep the newest turns that fit; the facts record covers the rest
        if size + len(line) + 1 > MAX_CHARS - 120:
            break
        kept.append(line)
        size += len(line) + 1
    return f"[{len(out) - len(kept)} earlier messages summarised in the facts above]\n" + "\n".join(reversed(kept))
