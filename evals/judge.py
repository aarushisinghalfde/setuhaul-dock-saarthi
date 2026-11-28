"""Online evals (need keys; unverified in the sandbox): LLM-as-judge on the reply-quality rubric with Claude Haiku,
and RAGAS faithfulness of each reply to the tool output it was built from. Reads results/eval_report.json cases.

    python -m evals.judge            # writes results/eval_judge.json
"""
from __future__ import annotations

import json

from agent import models
from common.settings import ROOT, results_dir

RUBRIC = ROOT / "evals" / "rubrics" / "reply_quality.md"


def judge_case(case: dict) -> dict:
    prompt = (RUBRIC.read_text(encoding="utf-8") + "\n\nDriver message:\n" + case["text"] + "\n\nReply:\n" + case["reply"]
              + "\n\nTool output summary: branch=" + case["branch"])
    raw = models.text(prompt, role="judge")
    return json.loads(raw[raw.index("{"): raw.rindex("}") + 1])


def ragas_faithfulness(cases: list[dict]) -> float | None:
    try:
        from ragas import EvaluationDataset, evaluate  # type: ignore[import-not-found]
        from ragas.metrics import Faithfulness  # type: ignore[import-not-found]
    except ImportError:
        return None
    ds = EvaluationDataset.from_list([{"user_input": c["text"], "response": c["reply"],
                                       "retrieved_contexts": [c.get("tool_output", c["branch"])]} for c in cases])
    return float(evaluate(ds, metrics=[Faithfulness()]).to_pandas()["faithfulness"].mean())


def main():
    rep = json.loads((results_dir() / "eval_report.json").read_text(encoding="utf-8"))
    cases = rep.get("all_cases") or rep.get("failures") or []
    out = {"judge": [], "ragas_faithfulness": None}
    for c in cases:
        try:
            out["judge"].append({"id": c["id"], **judge_case(c)})
        except models.ModelUnavailable as e:
            out["judge"] = f"skipped: {e}"
            break
    out["ragas_faithfulness"] = ragas_faithfulness(cases)
    (results_dir() / "eval_judge.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False)[:2000])


if __name__ == "__main__":
    main()
