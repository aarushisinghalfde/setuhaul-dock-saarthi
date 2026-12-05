"""The basic agentic loop (course: Tool Calling 1-2, The Basic Agentic Loop), used for driver QUESTIONS the code
router cannot answer with one fixed step (e.g. "what is my slot, and can I come earlier if I'm there by 11?").

    model (tools bound) -> tool calls? -> run each (validated, read-only, scoped to this driver) -> ToolMessage -> model
    ... until a plain answer, at most `max_rounds` model calls.

Guarantees kept from the deterministic design:
- read-only tools only (agent/tools.py); booking still happens only by the driver's tap;
- identity is bound in the tools, never an argument;
- the answer is used only if every time/dock/number in it appears in a tool result or the driver's own message
  (output guard); otherwise, and on any model failure or when the round cap is hit, the deterministic branch answers.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from agent import context as convctx
from agent import guards, turnlog
from agent.tools import make_tools, run_tool
from common.config import load

LANG_NAME = {"en": "English", "hi": "Hindi (Devanagari script)", "hi-Latn": "Hinglish (Hindi in Latin letters)",
             "pa": "Punjabi (Gurmukhi script)"}


def _cfg() -> dict:
    return load("models").get("tool_loop") or {}


def enabled() -> bool:
    return bool(_cfg().get("enabled", True))


def _llm(tool_schemas: list[dict]):
    from agent import models

    role = (models.ORDER or models.default_order())[0]
    return role, models.chat(role).bind_tools(tool_schemas)


def _facts_text(results: list[dict]) -> str:
    """Tool results as text the output guard can read ('"dock": "D2"' -> 'dock D2')."""
    return re.sub(r'"dock(?:_code)?"\s*:\s*"', "dock ", json.dumps(results, ensure_ascii=False, default=str))


def run(st: dict, llm=None) -> dict | None:
    """Returns {"text", "tool_calls", "rounds"} or None (fall back to the deterministic branch)."""
    from agent import models

    if models.get_settings().llm_fake and llm is None:
        return None
    tools = make_tools(st)
    role = "test"
    if llm is None:
        try:
            role, llm = _llm([t.schema() for t in tools.values()])
        except Exception:  # noqa: BLE001
            return None
    history, dropped = convctx.history_messages(st.get("history") or [])
    system = (Path(__file__).parent.joinpath("prompts", "v1", "answer.md").read_text(encoding="utf-8")
              + f"\n\nDriver's language: {LANG_NAME.get(st.get('lang'), 'English')}. Time now: {st['now'][11:16]}."
              + (f"\n({dropped} older messages are not shown.)" if dropped else ""))
    messages: list = [("system", system), *history, ("human", st["text_masked"])]
    log: list[dict] = []
    results: list[dict] = []
    max_rounds = int(_cfg().get("max_rounds", 6))
    for rnd in range(1, max_rounds + 1):
        t0 = time.perf_counter()
        try:
            ai = llm.invoke(messages)
            models._record(role, t0, True, ai) if role != "test" else None  # noqa: SLF001 - same usage ledger
        except Exception as e:  # noqa: BLE001
            if role != "test":
                models._record(role, t0, False, error=f"{type(e).__name__}: {e}"[:300])  # noqa: SLF001
            st["tool_loop"] = {"outcome": "model_error", "rounds": rnd, "tool_calls": log}
            return None
        messages.append(ai)
        calls = getattr(ai, "tool_calls", None) or []
        if not calls:
            text = (ai.content if isinstance(ai.content, str) else
                    " ".join(p.get("text", "") for p in ai.content if isinstance(p, dict))).strip()
            allowed = guards.facts_of(_facts_text(results)) | guards.facts_of(st["text"])
            ok, extra = guards.faithful(text, allowed)
            if not text or not ok or len(text) > 700:
                st["tool_loop"] = {"outcome": "guard_rejected", "rounds": rnd, "tool_calls": log,
                                   "unsupported": sorted(extra)}
                return None
            st["tool_loop"] = {"outcome": "answered", "rounds": rnd, "tool_calls": log}
            return {"text": text, "tool_calls": log, "rounds": rnd}
        for c in calls:
            t1 = time.perf_counter()
            with turnlog.step_trace(f"tool:{c.get('name')}", turnlog.langsmith_on(), run_type="tool"):
                res, ok = run_tool(tools, c.get("name"), c.get("args"))
            log.append({"tool": c.get("name"), "args": c.get("args"), "ok": ok,
                        "ms": round((time.perf_counter() - t1) * 1000, 1),
                        "result": json.dumps(res, ensure_ascii=False, default=str)[:1500],
                        **({} if ok else {"error": res.get("error")})})
            results.append(res)
            messages.append({"role": "tool", "content": json.dumps(res, ensure_ascii=False, default=str),
                             "tool_call_id": c.get("id") or c.get("name")})
    st["tool_loop"] = {"outcome": "round_cap", "rounds": max_rounds, "tool_calls": log}
    return None
