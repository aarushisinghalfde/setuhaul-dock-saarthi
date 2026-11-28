"""Online evals (need keys): LLM-as-judge on the reply-quality rubric with Claude Haiku (via OpenRouter, a different
model family from the Gemini that wrote the replies, so the judge does not grade its own work),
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
    if isinstance(out["judge"], list) and out["judge"]:
        keys = ("accuracy", "no_overpromise", "clarity")
        rows = [j for j in out["judge"] if all(isinstance(j.get(k), (int, float)) for k in keys)]
        out["summary"] = {
            "judged": len(rows), "of": len(cases),
            **({f"avg_{k}": round(sum(j[k] for j in rows) / len(rows), 2) for k in keys} if rows else {}),
            "pass_all_three_ge_8": sum(1 for j in rows if all(j[k] >= 8 for k in keys)),
            "lowest": sorted(rows, key=lambda j: min(j[k] for k in keys))[:5],
        }
    out["ragas_faithfulness"] = ragas_faithfulness(cases)
    (results_dir() / "eval_judge.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out.get("summary") or out, indent=2, ensure_ascii=False)[:3000])
    if out.get("summary"):
        from common.publish import publish

        publish("judge", "haiku judges replies", out["summary"], passed=out["summary"]["pass_all_three_ge_8"],
                total=out["summary"]["judged"])


if __name__ == "__main__":
    main()
