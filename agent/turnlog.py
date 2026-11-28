"""Store one trace row per driver turn (agent_turns) and, when LangSmith tracing is on, one LangSmith trace per turn
with a child run per step. Best-effort: a failure here never fails the driver's turn."""
from __future__ import annotations

import contextlib
import json
import os

from common.config import load
from common.logs import get_logger, request_id

log = get_logger("turnlog")


def cost_usd(calls: list[dict]) -> float:
    prices = load("models").get("prices_per_mtok", {})
    total = 0.0
    for c in calls:
        p = prices.get(c.get("model") or "", {})
        total += (c.get("input_tokens") or 0) * p.get("input", 0) / 1e6 + (c.get("output_tokens") or 0) * p.get("output", 0) / 1e6
    return round(total, 6)


def langsmith_on() -> bool:
    return os.environ.get("LANGSMITH_TRACING", "").lower() == "true" and bool(os.environ.get("LANGSMITH_API_KEY"))


@contextlib.contextmanager
def turn_trace(state: dict):
    """A LangSmith parent run for the whole turn; LangChain model calls inside nest under it automatically.
    Inputs/outputs carry masked text only (set after the PII guard)."""
    if not langsmith_on():
        yield None
        return
    try:
        from langsmith import trace  # type: ignore[import-not-found]
    except ImportError:
        yield None
        return
    meta = {"session_key": state["session_key"], "driver_id": state["driver_id"], "shipment_id": state["shipment_id"],
            "request_id": request_id.get(), "prompt_version": load("models").get("prompt_version")}
    with trace(name="driver_turn", run_type="chain", inputs={}, metadata=meta,
               tags=["docksaarthi", "driver-turn"]) as rt:
        yield rt


@contextlib.contextmanager
def step_trace(name: str, enabled: bool):
    if not enabled:
        yield
        return
    from langsmith import trace  # type: ignore[import-not-found]

    with trace(name=name, run_type="chain"):
        yield


def record(state: dict, run=None) -> str | None:
    from capacity import engine

    u = state.get("u")
    calls = state.get("llm_calls") or []
    row = {
        "turn_id": engine.new_id("TURN"), "session_key": state["session_key"], "driver_id": state["driver_id"],
        "shipment_id": state["shipment_id"], "facility_id": (state.get("facility") or {}).get("facility_id"),
        "request_id": request_id.get(), "at": state["now"], "turn_ms": state.get("turn_ms"), "branch": state.get("branch"),
        "tier": int(state.get("tier") or 0), "reply_key": state.get("reply_key"), "intent": getattr(u, "intent", None),
        "understood": json.dumps(u.model_dump()) if u is not None else None,
        "understand_source": state.get("understand_source"), "reply_source": state.get("reply_source"),
        "offer_count": len(state.get("offers") or []), "ticket_id": state.get("ticket_id"), "lang": state.get("lang"),
        "lang_method": (state.get("lang_detect") or {}).get("method"),
        "pii_found": json.dumps(state.get("pii_found") or []), "signals": json.dumps(sorted(state.get("signals") or [])),
        "injection": 1 if state.get("injection") else 0, "steps": json.dumps(state.get("trace") or []),
        "llm_calls": json.dumps(calls), "input_tokens": sum(c.get("input_tokens") or 0 for c in calls),
        "output_tokens": sum(c.get("output_tokens") or 0 for c in calls), "cost_usd": cost_usd(calls),
        "langsmith_run_id": str(getattr(run, "id", "")) or None if run is not None else None,
        "text_masked": state.get("text_masked"), "reply_text": state.get("reply_text"),
    }
    if run is not None:
        with contextlib.suppress(Exception):
            run.end(outputs={"text_masked": row["text_masked"], "branch": row["branch"], "tier": row["tier"],
                             "reply": row["reply_text"], "understand_source": row["understand_source"]})
    try:
        cols = ", ".join(row)
        with state["db"].tx() as t:
            t.run(f"INSERT INTO agent_turns ({cols}) VALUES ({', '.join(':' + k for k in row)})", row)
            c = state.get("confidence")
            if c:
                t.run("""INSERT INTO turn_confidence (turn_id, session_key, at, score, band, reasons)
                         VALUES (:t, :k, :at, :s, :b, :r)""",
                      {"t": row["turn_id"], "k": row["session_key"], "at": row["at"], "s": c["score"], "b": c["band"],
                       "r": json.dumps(c["reasons"])})
        return row["turn_id"]
    except Exception as e:  # noqa: BLE001 - tracing never breaks a turn
        log.warning("turn not recorded", extra={"error": type(e).__name__})
        return None
