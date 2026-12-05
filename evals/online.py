"""Online evals: the LLM judge scores a sample of live driver turns (scheduler job "judge", every 15 minutes).

Each new turn is sampled once, deterministically by its ID (config/models.yaml online_judge.sample_pct). The judge
sees only the driver's message, the reply and the facts the system had (decision, options shown, ticket), never the
whole trace. Results go to turn_judgements (console Metrics) and, when LangSmith is configured, to the turn's
LangSmith run as feedback "reply_quality", so judged scores sit next to the trace.

    python -m evals.online          # one pass against DATABASE_URL
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime

from common.config import load
from common.db import DB
from common.logs import get_logger

log = get_logger("online_judge")


def _sampled(turn_id: str, pct: int) -> bool:
    return int(hashlib.sha256(turn_id.encode()).hexdigest(), 16) % 100 < pct


def _facts(db: DB, t: dict) -> dict:
    offers = []
    rows = db.query("""SELECT payload FROM conversation_messages WHERE session_key = :k AND sender = 'agent'
                       AND text_masked = :r ORDER BY at DESC, message_id DESC LIMIT 1""",
                    {"k": t["session_key"], "r": t["reply_text"]})
    if rows and rows[0]["payload"]:
        try:
            offers = json.loads(rows[0]["payload"]).get("offers") or []
        except (TypeError, ValueError):
            offers = []
    tools = db.query("SELECT tool_calls FROM turn_tool_loop WHERE turn_id = :t", {"t": t["turn_id"]})
    return {"decision": t["branch"], "reply_kind": t["reply_key"], "tier": t["tier"], "ticket": t["ticket_id"],
            "tool_results": " | ".join(f"{c.get('tool')}: {c.get('result', '')}" for c in json.loads(tools[0]["tool_calls"]))
            if tools else None,
            "understood": (json.loads(t["understood"]) if t["understood"] else {}).get("intent"),
            "options_shown": "; ".join(f"{o.get('dock_code')} {str(o.get('start', ''))[11:16]}-{str(o.get('end', ''))[11:16]}"
                                       for o in offers) or None}


def _langsmith_feedback(run_id: str | None, j: dict) -> None:
    if not run_id or not os.environ.get("LANGSMITH_API_KEY"):
        return
    try:
        from langsmith import Client  # type: ignore[import-not-found]

        Client().create_feedback(run_id, key="reply_quality", score=round(j["score"] / 10, 3), value=j["label"],
                                 comment=j["notes"][:500])
    except Exception as e:  # noqa: BLE001 - feedback is best effort; the DB row is the record
        log.info("langsmith feedback failed", extra={"error": type(e).__name__})


def run(db: DB, limit: int | None = None) -> dict:
    from agent import models
    from evals.judging import judge

    cfg = load("models").get("online_judge") or {}
    pct, limit = int(cfg.get("sample_pct", 25)), int(limit or cfg.get("max_per_run", 20))
    judge_model = (load("models").get("judge") or {}).get("model")
    todo = db.query("""SELECT t.* FROM agent_turns t WHERE t.reply_text IS NOT NULL AND t.text_masked IS NOT NULL
                       AND NOT EXISTS (SELECT 1 FROM turn_judgements j WHERE j.turn_id = t.turn_id)
                       ORDER BY t.at, t.turn_id LIMIT :n""", {"n": limit * 10})
    out = {"seen": len(todo), "judged": 0, "not_sampled": 0, "errors": 0}
    for t in todo:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        row = {"t": t["turn_id"], "k": t["session_key"], "ta": t["at"], "now": now, "m": judge_model, "lbl": "not_sampled",
               "s": None, "p": 0, "sc": None, "n": None}
        if not _sampled(t["turn_id"], pct):
            out["not_sampled"] += 1
        elif out["judged"] + out["errors"] >= limit:
            continue  # leave for the next run
        else:
            try:
                j = judge(t["text_masked"], t["reply_text"], _facts(db, t))
            except models.ModelUnavailable as e:
                out["skipped"] = f"judge unavailable: {e}"[:200]
                break
            except Exception as e:  # noqa: BLE001 - one bad turn must not stop the run
                out["errors"] += 1
                row.update(lbl="error", n=f"{type(e).__name__}: {e}"[:300])
            else:
                out["judged"] += 1
                row.update(lbl=j["label"], s=j["score"], p=int(j["passed"]), n=j["notes"],
                           sc=json.dumps({k: j[k] for k in ("accuracy", "no_overpromise", "clarity", "language")}))
                _langsmith_feedback(t.get("langsmith_run_id"), j)
        with db.tx() as tx:
            tx.run("""INSERT INTO turn_judgements (turn_id, session_key, turn_at, judged_at, judge_model, label, score,
                      passed, scores, notes) VALUES (:t, :k, :ta, :now, :m, :lbl, :s, :p, :sc, :n)""", row)
    log.info("online judge", extra=out)
    return out


def summary(db: DB, last: int = 200) -> dict:
    """Console Metrics: the most recent judged live turns."""
    rows = db.query("""SELECT turn_id, session_key, turn_at, label, score, passed, scores, notes FROM turn_judgements
                       WHERE label NOT IN ('not_sampled', 'error') ORDER BY judged_at DESC LIMIT :n""", {"n": last})
    if not rows:
        return {"judged": 0}
    n = len(rows)
    labels = {k: sum(1 for r in rows if r["label"] == k) for k in ("acceptable", "not_acceptable", "insufficient_evidence")}
    return {"judged": n, "passed": sum(int(r["passed"]) for r in rows), "labels": labels,
            "acceptable_share": round(labels["acceptable"] / n, 3),
            "avg_score": round(sum(float(r["score"] or 0) for r in rows) / n, 2),
            "worst": [{k: r[k] for k in ("turn_id", "session_key", "turn_at", "label", "score", "notes")}
                      for r in sorted(rows, key=lambda r: float(r["score"] or 0))[:5]]}


if __name__ == "__main__":
    print(json.dumps(run(DB()), indent=2))
