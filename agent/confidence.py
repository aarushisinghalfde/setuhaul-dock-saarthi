"""Decision confidence for a turn (0-100) and the routing band. Evidence only; see config/confidence.yaml."""
from __future__ import annotations

from common.config import load
from common.settings import get_settings


def score(st: dict) -> dict:
    cfg = load("confidence")
    p, reasons = cfg["penalties"], []

    def hit(key: str, why: str, times: int = 1):
        if times > 0:
            reasons.append({"why": why, "minus": p[key] * times})

    u = st.get("u")
    conf = (st.get("eta_confidence") or getattr(u, "confidence", None) or "HIGH")
    eta = (st.get("shipment") or {}).get("eta") or {}
    if eta.get("route_eta") and eta.get("driver_eta"):
        from common.clock import minutes_between

        if abs(minutes_between(eta["driver_eta"], eta["route_eta"])) <= load("facilities")["location"]["agree_within_min"]:
            conf = "HIGH"  # the truck's shared location confirms the driver's time: no ETA doubt left
    if conf == "MEDIUM":
        hit("eta_medium", "arrival time is approximate")
    elif conf == "LOW":
        hit("eta_low", "driver is unsure of the arrival time")
    if st.get("understand_error") and not get_settings().llm_fake:
        hit("model_failed_rules_used", "model failed; rules understood the message")
    ru = st.get("rule_u")
    if st.get("understand_source") == "llm" and u is not None and ru is not None and u.eta_hhmm and ru.eta_hhmm:
        a, b = u.eta_hhmm, ru.eta_hhmm
        if abs((int(a[:2]) * 60 + int(a[3:])) - (int(b[:2]) * 60 + int(b[3:]))) > 10:
            hit("model_rules_disagree_eta", f"model read {a}, rules read {b}")
    ld = st.get("lang_detect") or {}
    if ld.get("confidence") is not None and ld["confidence"] < 0.8:
        hit("language_uncertain", f"language unclear ({ld.get('lang')} {ld['confidence']:.2f})")
    if st.get("eta_risk") is not None and st["eta_risk"] >= 0.5:
        hit("eta_slip_risk", f"high risk the ETA slips ({st['eta_risk']:.2f})")
    if eta.get("route_eta") and eta.get("driver_eta"):
        from common.clock import minutes_between

        gap = abs(minutes_between(eta["driver_eta"], eta["route_eta"]))
        if gap > 30:
            hit("route_driver_disagree", f"route ETA and driver ETA {int(gap)} min apart")
    n = min(2, int((st.get("conv") or {}).get("clarify_count") or 0))
    hit("per_clarification", f"needed {n} clarifying question(s)", n)
    if st.get("contradictory"):
        hit("contradictory_data", "conflicting data on this driver/trip")
    if st.get("injection"):
        hit("injection_suspected", "message contains instructions to the system")
    s = max(0, 100 - sum(r["minus"] for r in reasons))
    b = cfg["bands"]
    band = "auto" if s >= b["auto"] else "inform" if s >= b["inform"] else "approve" if s >= b["approve"] else "human"
    return {"score": s, "band": band, "reasons": reasons}
