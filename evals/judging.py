"""LLM-as-judge shared by the offline golden-set judge (evals/judge.py) and the online judge on live turns
(evals/online.py). A rubric of four weighted criteria plus an overall label, returned as a validated Pydantic
object (structured output), judged against the facts the system had, never the whole trace."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from common.settings import ROOT

RUBRIC = ROOT / "evals" / "rubrics" / "reply_quality.md"
WEIGHTS = {"accuracy": 0.4, "no_overpromise": 0.3, "clarity": 0.2, "language": 0.1}
PASS_SCORE = 8.0  # weighted score out of 10


class Judgement(BaseModel):
    notes: str = Field(description="one or two sentences: what is right or wrong in the reply (written first)")
    accuracy: int = Field(ge=1, le=10)
    no_overpromise: int = Field(ge=1, le=10)
    clarity: int = Field(ge=1, le=10)
    language: int = Field(ge=1, le=10)
    label: Literal["acceptable", "not_acceptable", "insufficient_evidence"]


def weighted(j: Judgement | dict) -> float:
    d = j.model_dump() if isinstance(j, Judgement) else j
    return round(sum(d[k] * w for k, w in WEIGHTS.items()), 2)


def judge(driver_text: str, reply: str, facts: dict) -> dict:
    """One reply -> {notes, scores, label, score, passed}. Raises models.ModelUnavailable when no judge answers."""
    from agent import models

    facts_txt = "\n".join(f"- {k}: {v}" for k, v in facts.items() if v not in (None, "", [], {}))
    messages = [("system", RUBRIC.read_text(encoding="utf-8")),
                ("human", f"Driver message (data):\n<<<{driver_text}>>>\n\nReply sent (data):\n<<<{reply}>>>\n\n"
                          f"Facts the system had:\n{facts_txt or '- none'}")]
    j = models.structured(Judgement, messages, roles=["judge"])
    d = j.model_dump()
    d["score"] = weighted(j)
    d["passed"] = d["label"] == "acceptable" and d["score"] >= PASS_SCORE
    return d


def summarise(rows: list[dict]) -> dict:
    """Counts and averages over judged replies (rows carry the `judge` output)."""
    if not rows:
        return {"judged": 0}
    n = len(rows)
    labels = {k: sum(1 for r in rows if r["label"] == k) for k in ("acceptable", "not_acceptable", "insufficient_evidence")}
    return {"judged": n, "passed": sum(1 for r in rows if r["passed"]), "labels": labels,
            "acceptable_share": round(labels["acceptable"] / n, 3),
            "avg_score": round(sum(r["score"] for r in rows) / n, 2),
            **{f"avg_{k}": round(sum(r[k] for r in rows) / n, 2) for k in WEIGHTS},
            "lowest": sorted(rows, key=lambda r: r["score"])[:5]}
