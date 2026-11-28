"""Decision confidence: evidence lowers the score; the band decides auto / FYI / coordinator / human."""
from types import SimpleNamespace

from agent import confidence


def st(**kw):
    base = {"u": SimpleNamespace(confidence="HIGH", eta_hhmm="11:20"), "understand_source": "rules",
            "lang_detect": {"lang": "en", "confidence": 0.99}, "conv": {"clarify_count": 0}, "shipment": {"eta": {}}}
    return {**base, **kw}


def test_clear_message_is_auto():
    c = confidence.score(st())
    assert c["score"] == 100 and c["band"] == "auto" and c["reasons"] == []


def test_unsure_driver_books_with_fyi():
    c = confidence.score(st(u=SimpleNamespace(confidence="LOW", eta_hhmm="12:00")))
    assert c["score"] == 75 and c["band"] == "inform"


def test_model_and_rules_disagree_plus_vague_goes_to_coordinator():
    c = confidence.score(st(u=SimpleNamespace(confidence="LOW", eta_hhmm="13:00"), understand_source="llm",
                            rule_u=SimpleNamespace(eta_hhmm="11:00")))
    assert c["score"] == 55 and c["band"] == "approve"


def test_injection_and_conflicting_data_go_to_a_human():
    c = confidence.score(st(injection=True, contradictory=["DRIVER_DOUBLE_TRIP"], conv={"clarify_count": 1}))
    assert c["score"] == 30 and c["band"] == "human"
    assert {r["why"] for r in c["reasons"]} >= {"conflicting data on this driver/trip"}
