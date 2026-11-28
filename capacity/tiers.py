"""Exception tiers decided in code (ADR-005). The LLM can add `safety` (escalate-only); it can never lower a tier.

0 normal · 1 book & inform (FYI flag) · 2 needs approval · 3 human escalation."""
from __future__ import annotations

import unicodedata

from common.config import load

FLAG_TO_SIGNAL = {
    "tight": "tight_booking",
    "lane_used_by_normal_load": "lane_used_by_normal_load",
    "low_confidence_eta": "low_confidence_eta",
    "early_arrival": "early_arrival",
}
APPROVAL_TO_SIGNAL = {
    "AFTER_HOURS": "after_hours_start",
    "CUSTOMER_COMMITMENT": "customer_commitment_broken",
    "THIRD_PARTY": "third_party_facility",
    "SWAP": "bump_or_swap_confirmed",
    "BUMP": "bump_or_swap_confirmed",
    "MOVES_OTHER": "moves_other_truck",
    "LOW_CONFIDENCE": "low_decision_confidence",
}


def classify(signals: set[str]) -> tuple[int, list[str]]:
    """Highest tier wins; returns (tier, the signals that set it)."""
    cfg = load("exceptions")
    for tier, key in ((3, "tier3"), (2, "tier2"), (1, "tier1")):
        hit = [s for s in cfg[key] if s in signals]
        if hit:
            return tier, hit
    return 0, []


def option_signals(flags: set[str], approval_kind: str | None) -> set[str]:
    out = {FLAG_TO_SIGNAL[f] for f in flags if f in FLAG_TO_SIGNAL}
    if approval_kind:
        out.add(APPROVAL_TO_SIGNAL[approval_kind])
    return out


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold()


def lexicon_hits(text: str) -> set[str]:
    """Deterministic safety/penalty/regulated check on the raw driver text (any of the 4 languages)."""
    lex = load("safety_lexicon")
    t = _norm(text)
    out = set()
    if any(_norm(w) in t for w in lex.get("safety", [])):
        out.add("safety")
    if any(_norm(w) in t for w in lex.get("penalty", [])):
        out.add("penalty_or_compensation")
    if any(_norm(w) in t for w in lex.get("regulated", [])):
        out.add("regulated_or_emergency_load")
    return out
