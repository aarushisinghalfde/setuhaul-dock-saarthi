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
def step_trace(name: str, enabled: bool, run_type: str = "chain"):
    if not enabled:
        yield
        return
    from langsmith import trace  # type: ignore[import-not-found]

    with trace(name=name, run_type=run_type):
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
    emit_metrics(row, state)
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
            tl = state.get("tool_loop")
            if tl:
                t.run("""INSERT INTO turn_tool_loop (turn_id, session_key, at, outcome, rounds, tool_calls)
                         VALUES (:t, :k, :at, :o, :r, :c)""",
                      {"t": row["turn_id"], "k": row["session_key"], "at": row["at"], "o": tl["outcome"],
                       "r": int(tl.get("rounds") or 0), "c": json.dumps(tl.get("tool_calls") or [], default=str)})
        return row["turn_id"]
    except Exception as e:  # noqa: BLE001 - tracing never breaks a turn
        log.warning("turn not recorded", extra={"error": type(e).__name__})
        return None


def emit_metrics(row: dict, state: dict) -> None:
    """One CloudWatch Embedded Metric Format line per turn (stdout -> CloudWatch turns it into metrics, no API calls).
    Namespace DockSaarthi; dimensions keep cardinality low (host + branch). Never includes driver text."""
    if os.environ.get("EMF_METRICS", "1") != "1" or not os.environ.get("AWS_REGION"):
        return
    with contextlib.suppress(Exception):
        import time as _t

        host = "agentcore" if os.environ.get("AGENTCORE_RUNTIME") or not os.environ.get("AWS_LAMBDA_FUNCTION_NAME") else "lambda"
        calls = state.get("llm_calls") or []
        doc = {
            "_aws": {"Timestamp": int(_t.time() * 1000), "CloudWatchMetrics": [{
                "Namespace": "DockSaarthi", "Dimensions": [["Host"], ["Host", "Branch"]],
                "Metrics": [{"Name": "TurnMs", "Unit": "Milliseconds"}, {"Name": "Turns", "Unit": "Count"},
                            {"Name": "Tier3", "Unit": "Count"}, {"Name": "ModelErrors", "Unit": "Count"},
                            {"Name": "CostUSD", "Unit": "None"}, {"Name": "InputTokens", "Unit": "Count"},
                            {"Name": "OutputTokens", "Unit": "Count"}, {"Name": "ToolCalls", "Unit": "Count"},
                            {"Name": "ToolLoopFallbacks", "Unit": "Count"}]}]},
            "Host": host, "Branch": row.get("branch") or "unknown",
            "TurnMs": float(row.get("turn_ms") or 0), "Turns": 1, "Tier3": 1 if (row.get("tier") or 0) >= 3 else 0,
            "ModelErrors": sum(1 for c in calls if not c.get("ok", True)), "CostUSD": float(row.get("cost_usd") or 0),
            "InputTokens": int(row.get("input_tokens") or 0), "OutputTokens": int(row.get("output_tokens") or 0),
            "ToolCalls": len((state.get("tool_loop") or {}).get("tool_calls") or []),
            "ToolLoopFallbacks": 1 if (state.get("tool_loop") or {}).get("outcome") not in (None, "answered") else 0,
            "request_id": row.get("request_id"),
        }
        print(json.dumps(doc), flush=True)
