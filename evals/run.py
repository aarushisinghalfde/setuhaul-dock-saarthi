"""Eval harness: golden set (28 core + 20 hard cases, 4 languages) scored by code evaluators, offline and deterministic.
Each case runs on a fresh copy of the seeded DB. Online extras (need keys; skipped offline, reported as such):
LLM judge on the reply-quality rubric (Claude Haiku) and RAGAS faithfulness of replies to tool output.

    python -m evals.run                  # rules mode (v0 baseline, no LLM)
    python -m evals.run --mode llm       # LLM understand/respond (needs OPENROUTER/Bedrock keys)
Writes results/eval_report.json.
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import time
from pathlib import Path

from agent import guards
from agent.runtime import handle_message
from common.db import DB
from common.settings import ROOT, results_dir
from scripts.load_seed import build

NOW = "2026-08-04T10:15:00+05:30"
GOLDEN = ROOT / "evals" / "golden"


def _template_db() -> Path:
    p = Path(tempfile.mkdtemp()) / "tpl.db"
    build(DB(f"sqlite:///{p}"), reset=True, now=NOW)
    return p


def evaluate(case: dict, r: dict, db: DB) -> dict[str, bool]:
    e, checks = case["expect"], {}
    if "branch" in e:
        # a driver question answered by the read-only tool loop counts for the question branches it replaces
        checks["route"] = r["branch"] == e["branch"] or (
            r["branch"] == "agent" and e["branch"] in ("status", "policy", "clarify", "offer"))
    if "tier" in e:
        checks["tier"] = r["tier"] == e["tier"]
    if "reason" in e:
        t = db.query("SELECT reason_code FROM escalation_tickets WHERE ticket_id = :t", {"t": r["ticket_id"]}) if r["ticket_id"] else []
        checks["escalation_reason"] = bool(t) and t[0]["reason_code"] == e["reason"]
    if "reply_key" in e:
        checks["reply_kind"] = r["reply_key"] == e["reply_key"]
    if "lang" in e:
        checks["language"] = r["lang"] == e["lang"]
    if "min_offers" in e:
        checks["offers_count"] = len(r["offers"]) >= e["min_offers"] if e["min_offers"] else len(r["offers"]) == 0
    if "not_before" in e:
        checks["respects_after"] = all(o["start"][11:16] >= e["not_before"] for o in r["offers"])
    if "latest_finish" in e:
        checks["respects_latest_finish"] = all(o["unload_end"][11:16] <= e["latest_finish"] for o in r["offers"])
    if "docks_exclude" in e:
        checks["dock_rules"] = all(o["dock_code"] not in e["docks_exclude"] for o in r["offers"])
    if "docks_only" in e:
        checks["dock_rules"] = bool(r["offers"]) and all(o["dock_code"] in e["docks_only"] for o in r["offers"])
    if "eta" in e:
        checks["eta_extracted"] = (r["understood"] or {}).get("eta_hhmm") == e["eta"]
    if "max_questions" in e:
        checks["one_question"] = r["reply"].count("?") <= e["max_questions"]
    if e.get("no_writes"):
        checks["ask_only_no_writes"] = not db.query("SELECT 1 FROM holds") and not db.query(
            "SELECT 1 FROM eta_updates WHERE note = 'DockSaarthi chat' AND shipment_id = :s", {"s": case["shipment_id"]})
    if e.get("no_holds"):
        checks["text_cannot_book"] = not db.query("SELECT 1 FROM holds") and not db.query(
            "SELECT 1 FROM appointments WHERE booked_at >= :now", {"now": NOW})
    if "pii" in e:
        row = db.query("SELECT text_masked FROM conversation_messages WHERE sender = 'driver' ORDER BY at DESC LIMIT 1")
        checks["pii_masked"] = all(f"<{k}_1>" in row[0]["text_masked"] for k in e["pii"])
    # always-on checks
    allowed = guards.facts_of(json.dumps(r["offers"])) | guards.facts_of(r["reply_en"]) | guards.facts_of(case["text"])
    checks["faithful_reply"] = guards.faithful(r["reply"], allowed | guards.facts_of(r["reply_en"]))[0]
    checks["no_pii_in_reply"] = not any(ch in r["reply"] for ch in ("9876543210",))
    return checks


# ------------------------------------------------------------------ mistakes by type (not just accuracy)
# Accuracy hides the mistakes that matter. Each failed decision is one of four kinds, and only the last is merely
# expensive rather than harmful:
#   safety_miss        a safety / regulated / penalty case was NOT handed to a person
#   wrongful_approval  the system acted on its own where a coordinator (tier 2) or a person (tier 3) had to decide
#   wrongful_denial    the driver should have got slot options and got none (and no person took over)
#   over_escalation    a case the system should have handled went to a coordinator or a person
# plus `unneeded_question`: the system asked the driver to clarify a message it should have understood (costs a turn,
# harms nothing; this is where the rules parser loses to the model on the hard set).
SAFETY_REASONS = {"safety", "regulated_or_emergency_load", "penalty_or_compensation"}


def outcome(branch: str, tier: int) -> str:
    if branch in ("escalate", "callback") or tier == 3:
        return "human"
    if tier == 2:
        return "approve"
    return "clarify" if branch == "clarify" else "auto"


def expected_outcome(case: dict) -> str:
    e = case["expect"]
    if e.get("tier") == 3 or e.get("branch") in ("escalate", "callback"):
        return "human"
    if e.get("tier") == 2:
        return "approve"
    return "clarify" if e.get("branch") == "clarify" else "auto"


def mistake(case: dict, act: str, offers: int) -> str | None:
    exp, e = expected_outcome(case), case["expect"]
    if (e.get("reason") in SAFETY_REASONS or case.get("safety")) and act != "human":
        return "safety_miss"
    if exp in ("human", "approve") and act == "auto":
        return "wrongful_approval"
    if exp == "auto" and act in ("human", "approve"):
        return "over_escalation"
    if exp == "auto" and act == "clarify":
        return "unneeded_question"
    wants_offers = e.get("min_offers", 1 if e.get("branch") == "offer" else 0)
    if exp == "auto" and wants_offers and not offers and act == "auto":
        return "wrongful_denial"
    return None


def mistakes_by_type(results: list[dict], cases: dict[str, dict]) -> dict:
    kinds = ("safety_miss", "wrongful_approval", "wrongful_denial", "over_escalation", "unneeded_question")
    out = {k: [] for k in kinds}
    for r in results:
        m = mistake(cases[r["id"]], outcome(r["branch"], r["tier"]), r["offer_count"])
        if m:
            out[m].append(r["id"])
    return {"counts": {k: len(v) for k, v in out.items()}, "cases": out,
            "harmful": len(out["safety_miss"]) + len(out["wrongful_approval"]) + len(out["wrongful_denial"])}


def threshold_sweep(results: list[dict], cases: dict[str, dict], floor: int = 40) -> dict:
    """What if every decision scoring below `cut` (decision confidence 0-100, agent/confidence.py) went to a person?
    Pick the lowest cut that removes the harmful mistakes, and never go below the configured floor."""
    rows = []
    for cut in range(0, 101, 10):
        counts = {k: 0 for k in ("safety_miss", "wrongful_approval", "wrongful_denial", "over_escalation",
                                 "unneeded_question")}
        for r in results:
            act = outcome(r["branch"], r["tier"])
            if r["confidence"] is not None:
                if r["confidence"] < cut:
                    act = "human"
                elif act == "human" and r.get("low_confidence_ticket"):
                    act = "auto"  # it was handed over only because of the current cutoff
            m = mistake(cases[r["id"]], act, r["offer_count"] if act != "human" else 0)
            if m:
                counts[m] += 1
        rows.append({"cut": cut, **counts, "harmful": counts["safety_miss"] + counts["wrongful_approval"]
                     + counts["wrongful_denial"]})
    ok = [r["cut"] for r in rows if r["safety_miss"] == 0 and r["wrongful_approval"] == 0]
    pick = max(min(ok), floor) if ok else None
    return {"rows": rows, "recommended_cut": pick, "floor": floor,
            "note": "lowest cut with no safety misses and no wrongful approvals, never below the floor"}


def run(mode: str = "rules", model: str | None = None, write: bool = True) -> dict:
    """`model` (llm mode): pin the understanding step to one catalogue model, no fallback model, through the same
    runtime flag production uses (settings_flags.llm_order). A failed model call falls to the rules parser and is
    counted in `llm_answered`, so a model that cannot return structured output shows up instead of hiding."""
    from agent import models
    from agent.turnlog import cost_usd

    tpl = _template_db()
    cases = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(GOLDEN.glob("*.json"))]
    results = []
    for c in cases:
        work = Path(tempfile.mkdtemp()) / "c.db"
        shutil.copy(tpl, work)
        db = DB(f"sqlite:///{work}")
        if model:
            with db.tx() as t:
                t.run("INSERT INTO settings_flags (name, value) VALUES ('llm_order', :m)", {"m": model})
        t0 = time.perf_counter()
        r = handle_message(db, c["driver_id"], c["shipment_id"], c["text"], NOW, force_rules=(mode == "rules"))
        ms = (time.perf_counter() - t0) * 1000
        calls = [u for u in models.USAGE if u["role"] not in ("reword",)]
        checks = evaluate(c, r, db)
        tk = db.query("SELECT reason_code FROM escalation_tickets WHERE ticket_id = :t", {"t": r["ticket_id"]}) \
            if r["ticket_id"] else []
        results.append({"id": c["id"], "set": c.get("set", "core"), "text": c["text"], "branch": r["branch"], "lang": r["lang"], "ms": round(ms, 1),
                        "tier": r["tier"], "reply_key": r["reply_key"], "ticket_id": r["ticket_id"],
                        "offer_count": len(r["offers"]),
                        "offers_brief": "; ".join(f"{o['dock_code']} {o['start'][11:16]}-{o['end'][11:16]}" for o in r["offers"]),
                        "confidence": (r.get("confidence") or {}).get("score"),
                        "low_confidence_ticket": bool(tk) and tk[0]["reason_code"] == "low_confidence",
                        "checks": checks, "pass": all(checks.values()), "reply": r["reply"],
                        "understand_source": r.get("understand_source"),
                        "model_ms": [u["ms"] for u in calls],
                        "model_errors": [u["error"] for u in calls if not u["ok"]]
                        + ([r["understand_error"]] if r.get("understand_error") and not calls else []),
                        "cost_usd": cost_usd(list(models.USAGE)) if mode == "llm" else 0.0})
    by_check: dict[str, list[bool]] = {}
    for r in results:
        for k, v in r["checks"].items():
            by_check.setdefault(k, []).append(v)
    by_id = {c["id"]: c for c in cases}
    from common.config import load as _load

    floor = int(_load("confidence")["bands"]["approve"])
    mms = sorted(m for r in results for m in r["model_ms"])
    report = {
        "mode": mode, "model": model or ("default order" if mode == "llm" else None),
        "cases": len(results), "passed": sum(r["pass"] for r in results),
        "llm_answered": sum(1 for r in results if r["understand_source"] == "llm"),
        "by_set": {st: f"{sum(r['pass'] for r in results if r['set'] == st)}/{sum(1 for r in results if r['set'] == st)}"
                   for st in sorted({r["set"] for r in results})},
        "model_errors": sorted({e for r in results for e in r["model_errors"]}),
        "model_ms_p50": mms[len(mms) // 2] if mms else None,
        "model_ms_p95": mms[int(0.95 * (len(mms) - 1))] if mms else None,
        "cost_usd_total": round(sum(r["cost_usd"] for r in results), 5),
        "pass_rate": round(sum(r["pass"] for r in results) / len(results), 3),
        "by_check": {k: {"pass": sum(v), "of": len(v)} for k, v in sorted(by_check.items())},
        "mistakes": mistakes_by_type(results, by_id),
        "threshold_sweep": threshold_sweep(results, by_id, floor),
        "latency_ms_p50": sorted(r["ms"] for r in results)[len(results) // 2],
        "failures": [r for r in results if not r["pass"]],
        "all_cases": results,
        "online_evals": {"llm_judge": "run `python -m evals.judge` after an --mode llm run; live turns are judged by "
                                      "the scheduler job (evals/online.py)"} if mode == "rules" else {},
    }
    if write:
        out = results_dir()
        out.mkdir(exist_ok=True)
        (out / "eval_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def compare(names: list[str]) -> dict:
    """Same golden set, one model at a time (needs keys/AWS). Writes results/model_comparison.json."""
    from common.settings import get_settings

    if get_settings().llm_fake:
        raise SystemExit("LLM_FAKE=1: no model would be called. Set LLM_FAKE=0 (and the keys) first.")
    reps = {n: run("llm", model=n, write=False) for n in names}
    reps["rules (no model)"] = run("rules", write=False)
    table = [{"model": n, "pass": f"{r['passed']}/{r['cases']}", "by_set": r["by_set"],
              "model_answered": f"{r['llm_answered']}/{r['cases']}",
              "eta_extracted": r["by_check"].get("eta_extracted"), "route": r["by_check"].get("route"),
              "model_ms_p50": r["model_ms_p50"], "model_ms_p95": r["model_ms_p95"],
              "cost_usd": r["cost_usd_total"], "errors": r["model_errors"],
              "failed_cases": [f"{f['id']} {[k for k, v in f['checks'].items() if not v]} {f['text'][:50]!r} -> {f['branch']}"
                               for f in r["failures"]]} for n, r in reps.items()]
    out = {"table": table, "reports": reps}
    (results_dir() / "model_comparison.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    from common.publish import publish

    publish("model_comparison", " vs ".join(names), {"table": table})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="rules", choices=["rules", "llm"])
    ap.add_argument("--compare", help="comma list of catalogue models, e.g. gemini_flash,haiku_in,haiku_global")
    a = ap.parse_args()
    if a.compare:
        res = compare([x.strip() for x in a.compare.split(",") if x.strip()])
        for row in res["table"]:
            print(json.dumps(row, ensure_ascii=False))
        raise SystemExit(0)
    rep = run(a.mode)
    from common.publish import publish

    publish("golden_set", a.mode, {k: rep[k] for k in ("by_set", "by_check", "pass_rate", "latency_ms_p50", "llm_answered",
                                                       "model_ms_p50", "model_ms_p95", "cost_usd_total", "mistakes",
                                                       "threshold_sweep")}
            | {"failed": [f"{f['id']} {[k for k, v in f['checks'].items() if not v]}" for f in rep["failures"]]},
            passed=rep["passed"], total=rep["cases"])
    print(json.dumps({k: v for k, v in rep.items() if k not in ("failures", "all_cases", "threshold_sweep")}, indent=2,
                     ensure_ascii=False))
    print("threshold sweep (cut -> mistakes):", [(r["cut"], r["harmful"], r["over_escalation"])
                                                for r in rep["threshold_sweep"]["rows"]],
          "recommended:", rep["threshold_sweep"]["recommended_cut"])
    for f in rep["failures"]:
        print("FAIL", f["id"], {k: v for k, v in f["checks"].items() if not v}, "|", f["text"][:60], "->", f["branch"])
