"""Gateway -> agent dispatch: AgentCore when its ARN is known, in-process otherwise or on error."""
import io
import json

from gateway import agent_client


class FakeAgentCore:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def invoke_agent_runtime(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise TimeoutError("read timeout")
        return {"response": io.BytesIO(json.dumps({"reply": "from agentcore", "offers": []}).encode())}


def test_inprocess_without_arn(db, monkeypatch):
    monkeypatch.delenv("AGENTCORE_RUNTIME_ARN", raising=False)
    assert agent_client.mode() == "inprocess"
    r = agent_client.run(db, "DRV006", "SHP1006", "Reaching 11:20", "2026-08-04T10:15:00+05:30")
    assert r["reply"] and agent_client.LAST["where"] == "inprocess"


def test_agentcore_payload_is_scoped_and_session_is_long_enough(db, monkeypatch):
    fake = FakeAgentCore()
    monkeypatch.setenv("AGENT_MODE", "agentcore")
    monkeypatch.setenv("AGENTCORE_RUNTIME_ARN", "arn:aws:bedrock-agentcore:ap-south-1:123456789012:runtime/docksaarthi_agent-abc")
    monkeypatch.setattr(agent_client, "_client", lambda: fake)
    r = agent_client.run(db, "DRV006", "SHP1006", "Reaching 11:20", "2026-08-04T10:15:00+05:30", "m1")
    assert r["reply"] == "from agentcore" and agent_client.LAST["where"] == "agentcore"
    call = fake.calls[0]
    assert len(call["runtimeSessionId"]) >= 33 and call["qualifier"] == "DEFAULT"
    body = json.loads(call["payload"])
    assert set(body) == {"driver_id", "shipment_id", "text", "now", "message_id", "pii_extra", "request_id"}
    assert (body["driver_id"], body["shipment_id"]) == ("DRV006", "SHP1006")


def test_agentcore_error_falls_back_in_process(db, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "agentcore")
    monkeypatch.setenv("AGENTCORE_RUNTIME_ARN", "arn:aws:bedrock-agentcore:ap-south-1:123456789012:runtime/docksaarthi_agent-abc")
    monkeypatch.setattr(agent_client, "_client", lambda: FakeAgentCore(fail=True))
    r = agent_client.run(db, "DRV006", "SHP1006", "Reaching 11:20", "2026-08-04T10:15:00+05:30")
    assert r["reply"] != "from agentcore" and agent_client.LAST["where"] == "inprocess_fallback"


def test_kill_switch(monkeypatch):
    monkeypatch.setenv("AGENTCORE_RUNTIME_ARN", "arn:aws:bedrock-agentcore:ap-south-1:123456789012:runtime/docksaarthi_agent-abc")
    monkeypatch.setenv("AGENT_MODE", "inprocess")
    assert agent_client.mode() == "inprocess"


def test_upstream_pii_spans_are_masked():
    from agent import pii

    text = "Call Suresh Yadav at the gate"
    masked, mapping = pii.mask(text, extra=[["PERSON", 5, 17]])
    assert "Suresh" not in masked and "<PERSON_1>" in masked
    assert pii.mask(text, extra=[["PERSON", 50, 60]])[0] == text  # out-of-range spans are ignored
