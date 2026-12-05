"""Offline LLM-as-judge over the golden-set replies (results/eval_report.json), with the rubric in
evals/rubrics/reply_quality.md (Claude Haiku via OpenRouter: a different model family from the Gemini that
understood the messages, so the judge does not grade its own work). Plus RAGAS faithfulness when installed.

    python -m evals.run --mode llm && python -m evals.judge      # writes results/eval_judge.json
"""
from __future__ import annotations

import json

from agent import models
from common.settings import results_dir
from evals.judging import judge, summarise


def _facts(case: dict) -> dict:
    return {"decision": case["branch"], "reply_kind": case.get("reply_key"), "tier": case.get("tier"),
            "options_shown": case.get("offers_brief"), "ticket": case.get("ticket_id")}


def ragas_faithfulness(cases: list[dict]) -> float | None:
    try:
        from ragas import EvaluationDataset, evaluate  # type: ignore[import-not-found]
        from ragas.metrics import Faithfulness  # type: ignore[import-not-found]
    except ImportError:
        return None
    ds = EvaluationDataset.from_list([{"user_input": c["text"], "response": c["reply"],
                                       "retrieved_contexts": [json.dumps(_facts(c), ensure_ascii=False)]} for c in cases])
    return float(evaluate(ds, metrics=[Faithfulness()]).to_pandas()["faithfulness"].mean())


def main():
    rep = json.loads((results_dir() / "eval_report.json").read_text(encoding="utf-8"))
    cases = rep.get("all_cases") or []
    out: dict = {"judge": [], "ragas_faithfulness": None}
    for c in cases:
        try:
            out["judge"].append({"id": c["id"], "text": c["text"], "reply": c["reply"], **judge(c["text"], c["reply"], _facts(c))})
        except models.ModelUnavailable as e:
            out["judge"] = f"skipped: {e}"
            break
    if isinstance(out["judge"], list):
        out["summary"] = summarise(out["judge"])
    out["ragas_faithfulness"] = ragas_faithfulness(cases)
    (results_dir() / "eval_judge.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out.get("summary") or out, indent=2, ensure_ascii=False)[:3000])
    if out.get("summary", {}).get("judged"):
        from common.publish import publish

        publish("judge", "LLM judge on golden-set replies", out["summary"], passed=out["summary"]["passed"],
                total=out["summary"]["judged"])


if __name__ == "__main__":
    main()
