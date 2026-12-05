"""The conversation graph. `run_turn` is the offline runner (no LangGraph needed); `build_langgraph` wires the very
same node functions into a LangGraph StateGraph for AgentCore. Both follow:

    load_context -> guard_input -> check_duplicate -> understand -> route(code) -> action -> respond -> persist
"""
from __future__ import annotations

import time

from agent import nodes

ACTIONS = {"clarify": nodes.clarify, "offer": nodes.offer, "status": nodes.status, "ack": nodes.ack,
           "policy": nodes.policy, "cancelled": nodes.cancelled, "callback": nodes.callback,
           "escalate": nodes.escalate, "duplicate": nodes.duplicate, "choose": nodes.choose,
           "agent": nodes.agent_answer}


def run_turn(state: dict) -> dict:
    from agent import models, turnlog

    trace = []
    state["t0"] = time.perf_counter()
    models.USAGE.clear()
    models.ORDER = []
    with turnlog.turn_trace(state) as run:
        traced = run is not None

        def step(name, fn):
            t0 = time.perf_counter()
            with turnlog.step_trace(name, traced):
                out = fn(state)
            trace.append({"node": name, "ms": round((time.perf_counter() - t0) * 1000, 1)})
            return out

        step("load_context", nodes.load_context)
        step("guard_input", nodes.guard_input)
        step("check_duplicate", nodes.check_duplicate)
        if not state.get("duplicate"):
            step("understand", nodes.understand)
        else:
            state["u"] = None
        branch = nodes.route(state) if state.get("u") or state.get("duplicate") else "clarify"
        state["branch"] = branch
        state["route_branch"] = branch
        step(branch, ACTIONS[branch])  # "agent" may fall back and set state["branch"] to the deterministic one
        step("respond", nodes.respond)
        step("persist", nodes.persist)
        state["trace"] = trace
        state["llm_calls"] = list(models.USAGE)
        state["turn_ms"] = round((time.perf_counter() - state["t0"]) * 1000, 1)
        state["turn_id"] = turnlog.record(state, run)
    return state


def build_langgraph():
    """LangGraph version (AgentCore). Unverified offline: langgraph is not installed in this sandbox."""
    from langgraph.graph import END, START, StateGraph  # type: ignore[import-not-found]

    g = StateGraph(dict)
    for name, fn in [("load_context", nodes.load_context), ("guard_input", nodes.guard_input),
                     ("check_duplicate", nodes.check_duplicate), ("understand", nodes.understand),
                     ("respond", nodes.respond), ("persist", nodes.persist), *ACTIONS.items()]:
        g.add_node(name, fn)
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "guard_input")
    g.add_edge("guard_input", "check_duplicate")
    g.add_conditional_edges("check_duplicate", lambda s: "duplicate" if s.get("duplicate") else "understand",
                            {"duplicate": "duplicate", "understand": "understand"})
    g.add_conditional_edges("understand", nodes.route, {k: k for k in ACTIONS})
    for k in ACTIONS:
        g.add_edge(k, "respond")
    g.add_edge("respond", "persist")
    g.add_edge("persist", END)
    return g.compile()
