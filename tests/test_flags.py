"""Model routing feature flags: change which model answers, for everyone or for test drivers, without a deploy."""
import pytest

from agent import models
from capacity import engine
from gateway import service

ADMIN = {"username": "admin", "role": "admin", "facility_ids": ["*"]}


def test_default_and_overrides_fail_safe():
    assert models.order_from_flags({}, "DRV006") == ["gemini_flash", "haiku_openrouter"]
    assert models.order_from_flags({"llm_order": "haiku_in,gemini_flash"}, None) == ["haiku_in", "gemini_flash"]
    assert models.order_from_flags({"llm_order": "nonsense"}, None) == ["gemini_flash", "haiku_openrouter"]  # fail safe
    canary = {"llm_canary_drivers": "DRV013", "llm_canary_order": "haiku_in"}
    assert models.order_from_flags(canary, "DRV013") == ["haiku_in"]
    assert models.order_from_flags(canary, "DRV006") == ["gemini_flash", "haiku_openrouter"]  # everyone else untouched


def test_admin_sets_canary_validated_and_audited(db):
    out = service.set_flag(db, ADMIN, "llm_canary_drivers", "DRV013, DRV014")
    assert out["flags"]["llm_canary_drivers"] == "DRV013,DRV014"
    service.set_flag(db, ADMIN, "llm_canary_order", "haiku_in,gemini_flash")
    with pytest.raises(engine.EngineError):
        service.set_flag(db, ADMIN, "llm_canary_order", "gpt-9")
    with pytest.raises(engine.EngineError):
        service.set_flag(db, ADMIN, "anything_else", "x")
    assert db.query("SELECT COUNT(*) n FROM audit_log WHERE action = 'flag_changed'")[0]["n"] == 2


def test_turn_uses_the_flagged_order(db):
    from agent.runtime import handle_message

    service.set_flag(db, ADMIN, "llm_canary_drivers", "DRV006")
    service.set_flag(db, ADMIN, "llm_canary_order", "haiku_in")
    handle_message(db, "DRV006", "SHP1006", "Reaching 11:20", "2026-08-04T10:15:00+05:30")
    assert models.ORDER == ["haiku_in"]
    handle_message(db, "DRV013", "SHP1013", "Reaching 11:40", "2026-08-04T10:15:00+05:30")
    assert models.ORDER == ["gemini_flash", "haiku_openrouter"]


def test_bedrock_client_sends_no_unknown_request_fields(monkeypatch):
    """Regression: timeout/max_retries passed as model kwargs reached Bedrock as extra request fields and every
    Haiku call failed with ValidationException. They must live in the boto3 client config."""
    pytest.importorskip("langchain_aws")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    models.chat.cache_clear()
    client = models.chat("haiku_in")
    extra = getattr(client, "additional_model_request_fields", None) or {}
    assert "timeout" not in extra and "max_retries" not in extra, extra
    assert client.client.meta.config.read_timeout == 5
    models.chat.cache_clear()
