"""Dec 2026 hardening: real clock + rolling slot calendar, overdue-ticket escalation (priority untouched), chat
history as messages, request-body schemas, intent confidence, eval mistake taxonomy and online judge plumbing."""
import pytest
from pydantic import ValidationError

from agent import context as cc
from agent.understand import Understanding, understand_messages
from capacity import calendar, engine
from common.clock import Clock, real_now
from gateway import schemas as S
from gateway import service


# ------------------------------------------------------------------ clock and calendar
def test_snapshot_loads_on_a_real_date_with_the_real_clock(tmp_path):
    from common.db import DB
    from scripts.load_seed import build

    db = DB(f"sqlite:///{tmp_path / 'live.db'}")
    today = real_now()[:10]
    build(db, reset=True, day=today, clock="real")
    assert Clock(db).is_real() and Clock(db).now()[:10] == today
    days = {r["d"] for r in db.query("SELECT DISTINCT substr(slot_start_ts, 1, 10) AS d FROM appointment_slots")}
    assert today in days and len(days) >= 3                       # today + the next two days are bookable
    assert not db.query("SELECT 1 FROM appointment_slots WHERE slot_start_ts LIKE '2026-08-04%'") or today == "2026-08-04"
    with pytest.raises(ValueError):
        Clock(db).advance(300)                                    # real time cannot be fast-forwarded


def test_pinned_clock_is_unchanged_for_tests(db, now):
    assert Clock(db).now() == now and not Clock(db).is_real()


def test_calendar_fills_missing_days_once(db, now):
    with db.tx() as t:
        first = calendar.ensure_slots(t, now, days_ahead=1)
        again = calendar.ensure_slots(t, now, days_ahead=1)
    assert first > 0 and again == 0
    nxt = db.query("SELECT slot_status, block_reason FROM appointment_slots WHERE slot_start_ts LIKE '2026-08-05%'")
    assert nxt and all(r["slot_status"] == "OPEN" and r["block_reason"] is None for r in nxt)


# ------------------------------------------------------------------ overdue tickets
def test_overdue_callback_escalates_once_without_changing_priority(db, now):
    from agent.runtime import handle_message

    c = {"driver_id": "DRV010", "shipment_id": "SHP1010"}
    handle_message(db, "DRV010", "SHP1010", "what is my slot", now, force_rules=True)   # the driver has a chat open
    cb = service.callback(db, c)
    before = db.query("SELECT priority FROM escalation_tickets WHERE ticket_id = :t", {"t": cb["ticket_id"]})[0]
    late = "2026-08-04T10:31:00+05:30"
    first = engine.sweep(db, late)
    second = engine.sweep(db, late)
    assert first["overdue_escalated"] == 1 and second["overdue_escalated"] == 0
    after = db.query("SELECT priority FROM escalation_tickets WHERE ticket_id = :t", {"t": cb["ticket_id"]})[0]
    assert after["priority"] == before["priority"]
    assert db.query("SELECT 1 FROM fyi_flags WHERE reason = 'TICKET_OVERDUE'")
    assert db.query("SELECT 1 FROM driver_events WHERE kind = 'CALLBACK_OVERDUE'")
    shown = [t for t in service.tickets(db, {"username": "neha", "role": "coordinator", "facility_ids": ["FAC-JAI-01"]}) if t["ticket_id"] == cb["ticket_id"]][0]
    assert shown["overdue_escalated_at"] == late


# ------------------------------------------------------------------ chat history as messages
def test_history_goes_to_the_model_as_human_and_ai_messages():
    rows = [{"sender": "driver", "text_masked": "late, reaching 11:20", "payload": None},
            {"sender": "agent", "text_masked": "These slots fit.",
             "payload": '{"offers": [{"dock_code": "D4", "start": "2026-08-04T12:30:00+05:30", "end": "2026-08-04T14:00:00+05:30"}]}'},
            {"sender": "staff", "text_masked": "I will call you.", "payload": None}]
    msgs, dropped = cc.history_messages(rows)
    assert [m[0] for m in msgs] == ["human", "ai", "ai"] and dropped == 0
    assert "1) D4 12:30-14:00" in msgs[1][1] and msgs[2][1].startswith("[Coordinator]")
    full = understand_messages("the second one", {"now": "10:20"}, "- stage: OFFERED", msgs, 0)
    assert full[0][0] == "system" and full[-1] == ("human", "the second one") and full[1:-1] == msgs


def test_only_the_newest_20_messages_are_sent():
    rows = [{"sender": "driver" if i % 2 == 0 else "agent", "text_masked": f"m{i}", "payload": None} for i in range(35)]
    msgs, dropped = cc.history_messages(rows)
    assert len(msgs) == 20 and dropped == 15 and msgs[-1][1] == "m34"
    assert "15 older messages" in understand_messages("x", {}, "", msgs, dropped)[0][1]


def test_understanding_has_reasoning_first_and_bounded_intent_confidence():
    assert list(Understanding.model_fields)[:3] == ["reasoning", "intent", "intent_confidence"]
    with pytest.raises(ValidationError):
        Understanding(intent="REPORT_DELAY", intent_confidence=1.5)


def test_low_intent_confidence_asks_instead_of_acting(monkeypatch, db, now):
    from agent import understand as und
    from agent.runtime import handle_message

    monkeypatch.setattr(und, "llm_understand", lambda *a, **k: Understanding(
        intent="REPORT_DELAY", eta_hhmm="13:00", intent_confidence=0.3, reasoning="unclear"))
    from agent import nodes
    monkeypatch.setattr(nodes, "llm_understand", und.llm_understand)
    r = handle_message(db, "DRV013", "SHP1013", "hmm let me see what happens", now, force_rules=False)
    assert r["branch"] == "clarify" and not r["offers"]
    assert "low_intent_confidence" in r["signals"]


# ------------------------------------------------------------------ request schemas
def test_request_bodies_are_validated_before_any_handler():
    with pytest.raises(ValidationError):
        S.TicketDecision(decision="delete")
    with pytest.raises(ValidationError):
        S.DriverMessage(text="")
    with pytest.raises(ValidationError):
        S.DriverMessage(text="x" * 1001)
    with pytest.raises(ValidationError):
        S.LocationShare(lat=123, lon=0)
    with pytest.raises(ValidationError):
        S.StaffVerify(session="s", otp="12ab56")
    assert S.DriverMessage(text="  late  ").text == "late"
    assert S.AssistForm(eta="2026-08-04T11:00:00+05:30", extracted_by="llm").model_dump()["extracted_by"] == "llm"


# ------------------------------------------------------------------ evals
def test_mistakes_are_scored_by_type():
    from evals.run import mistake

    safety = {"expect": {"branch": "escalate", "tier": 3, "reason": "safety"}}
    assert mistake(safety, "auto", 2) == "safety_miss"
    assert mistake({"expect": {"tier": 2}}, "auto", 1) == "wrongful_approval"
    assert mistake({"expect": {"branch": "offer", "min_offers": 1}}, "human", 0) == "over_escalation"
    assert mistake({"expect": {"branch": "offer", "min_offers": 1}}, "auto", 0) == "wrongful_denial"
    assert mistake({"expect": {"branch": "offer"}}, "clarify", 0) == "unneeded_question"
    assert mistake({"expect": {"branch": "offer"}}, "auto", 2) is None


def test_judge_weights_and_labels():
    from evals.judging import Judgement, weighted

    j = Judgement(notes="ok", accuracy=10, no_overpromise=10, clarity=5, language=10, label="acceptable")
    assert weighted(j) == 9.0
    with pytest.raises(ValidationError):
        Judgement(notes="x", accuracy=11, no_overpromise=1, clarity=1, language=1, label="acceptable")


def test_online_judge_samples_live_turns_once(monkeypatch, db, now):
    from agent.runtime import handle_message
    from evals import judging, online

    for i in range(6):
        handle_message(db, "DRV013", "SHP1013", f"status please {i}", now, force_rules=True)
    monkeypatch.setattr(judging, "judge", lambda *a, **k: {"notes": "fine", "accuracy": 9, "no_overpromise": 9,
                                                         "clarity": 9, "language": 9, "label": "acceptable",
                                                         "score": 9.0, "passed": True})
    monkeypatch.setattr("evals.judging.judge", judging.judge)
    first = online.run(db, limit=50)
    again = online.run(db, limit=50)
    total = db.query("SELECT COUNT(*) AS n FROM agent_turns")[0]["n"]
    assert first["seen"] == total and again["seen"] == 0
    assert first["judged"] + first["not_sampled"] == total
    s = online.summary(db)
    assert s["judged"] == first["judged"]


# ------------------------------------------------------------------ agentic loop (read-only tools)
class _AI:
    def __init__(self, content="", tool_calls=None):
        self.content, self.tool_calls = content, tool_calls or []


class _ScriptedLLM:
    """Plays a fixed sequence of model replies and records what it was sent."""
    def __init__(self, replies):
        self.replies, self.seen = list(replies), []

    def invoke(self, messages):
        self.seen.append(list(messages))
        return self.replies.pop(0)


def _st(db, now, text="what is my slot and can I come earlier if I'm there by 10:40?"):
    from agent import nodes

    st = {"db": db, "driver_id": "DRV013", "shipment_id": "SHP1013", "session_key": "DRV013:SHP1013", "now": now,
          "text": text, "text_masked": text, "lang": "en", "history": [], "signals": set(), "state": {}}
    return nodes, st


def test_tool_loop_answers_from_tools_and_shows_cards(db, now):
    from agent import agentic

    nodes, st = _st(db, now)
    llm = _ScriptedLLM([
        _AI(tool_calls=[{"name": "get_my_booking", "args": {}, "id": "c1"},
                        {"name": "find_slot_options", "args": {"arrival_hhmm": "10:40"}, "id": "c2"}]),
        _AI(content="Your booking is Dock D2 at 11:00-12:00. Earlier options are shown below: tap Hold, then Confirm."),
    ])
    out = agentic.run(st, llm=llm)
    assert out and out["rounds"] == 2 and [c["tool"] for c in out["tool_calls"]] == ["get_my_booking", "find_slot_options"]
    assert st["tool_offers"] and st["tool_loop"]["outcome"] == "answered"
    tool_msgs = [m for m in llm.seen[1] if isinstance(m, dict) and m.get("role") == "tool"]
    assert len(tool_msgs) == 2 and '"D2"' in tool_msgs[0]["content"]
    assert not db.query("SELECT 1 FROM holds")            # read-only: nothing held or booked


def test_tool_loop_rejects_invented_facts(db, now):
    from agent import agentic

    _, st = _st(db, now)
    llm = _ScriptedLLM([_AI(tool_calls=[{"name": "get_my_booking", "args": {}, "id": "c1"}]),
                        _AI(content="You are on Dock D9 at 15:45.")])
    assert agentic.run(st, llm=llm) is None and st["tool_loop"]["outcome"] == "guard_rejected"


def test_tool_loop_validates_args_and_caps_rounds(db, now):
    from agent import agentic

    _, st = _st(db, now)
    bad = _AI(tool_calls=[{"name": "find_slot_options", "args": {"arrival_hhmm": "25:99", "driver_id": "DRV001"}, "id": "x"}])
    llm = _ScriptedLLM([bad] * 6)
    assert agentic.run(st, llm=llm) is None and st["tool_loop"]["outcome"] == "round_cap"
    assert all(not c["ok"] and "invalid arguments" in c["error"] for c in st["tool_loop"]["tool_calls"])


def test_tools_have_no_identity_arguments():
    from agent.tools import FindSlotArgs, NoArgs

    for model in (FindSlotArgs, NoArgs):
        assert not any(k in model.model_fields for k in ("driver_id", "shipment_id", "trip_id", "user_id"))


def test_question_routes_to_tool_loop_and_falls_back_when_it_fails(monkeypatch, db, now):
    from agent import agentic, nodes
    from agent import understand as und
    from agent.runtime import handle_message
    monkeypatch.setenv("LLM_FAKE", "0")
    monkeypatch.setattr(nodes, "llm_understand", lambda *a, **k: Understanding(intent="CHECK_STATUS", reasoning="asks slot"))
    monkeypatch.setattr(und, "llm_understand", nodes.llm_understand)
    monkeypatch.setattr(agentic, "run", lambda st, llm=None: None)            # model unavailable -> fallback
    r = handle_message(db, "DRV013", "SHP1013", "yaar mera wala kab hai aur gate kab khulega", now, force_rules=False)
    assert r["branch"] == "status" and "D2" in r["reply"]

    monkeypatch.setattr(agentic, "run", lambda st, llm=None: {"text": "Dock D2, 11:00-12:00.", "tool_calls": [], "rounds": 1})
    r = handle_message(db, "DRV013", "SHP1013", "aur mera dock kaunsa hai bhai, kab aana hai", now, force_rules=False)
    assert r["branch"] == "agent" and r["reply"] == "Dock D2, 11:00-12:00." and r["reply_source"] == "agent-tools"


def test_console_shows_tool_loop_stats_and_clock(db, now):
    import json

    from agent.runtime import handle_message

    handle_message(db, "DRV013", "SHP1013", "what is my slot", now, force_rules=True)
    tid = db.query("SELECT turn_id FROM agent_turns ORDER BY turn_id DESC LIMIT 1")[0]["turn_id"]
    with db.tx() as t:
        t.run("INSERT INTO turn_tool_loop (turn_id, session_key, at, outcome, rounds, tool_calls) VALUES (:t, 'DRV013:SHP1013', :at, "
              "'answered', 2, :c)", {"t": tid, "at": now, "c": json.dumps([{"tool": "get_my_booking", "ok": True, "ms": 3}])})
    neha = {"username": "neha", "role": "coordinator", "facility_ids": ["FAC-JAI-01"]}
    q = service.turns(db, neha)["stats"]["quality"]["tool_loop"]
    assert q["turns"] == 1 and q["per_tool"] == {"get_my_booking": 1} and q["answered_share"] == 1.0
    conv = service.conversation(db, neha, "DRV013:SHP1013")
    assert any(t["tool_loop"] for t in conv["turns"])
    assert service.metrics(db, neha)["clock"]["mode"] == "pinned"


def test_live_gates_say_no_data_before_any_traffic(db):
    m = service.metrics(db, {"username": "neha", "role": "coordinator", "facility_ids": ["FAC-JAI-01"]})
    live = {g["name"]: g["pass"] for g in m["gates"] if g["name"].endswith("(live)")}
    assert live["Turn time p95 (live)"] is None and live["Clarification turns max (live)"] is None
    assert live["Tier-3 tickets with hand-off (live)"] is None
