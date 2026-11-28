"""Replay: compare FCFS vs greedy (+repair) vs CP-SAT on the seed contention case and on a synthetic spike.
    python -m scripts.replay            # writes results/replay.json and prints the summary table"""
from __future__ import annotations

import json
from collections import defaultdict

from capacity.allocate import Request, replay
from common.db import DB
from common.settings import results_dir

NOW = "2026-08-04T10:15:00+05:30"
SEED_CASE = [Request("SHP1013", "2026-08-04T09:19:00+05:30"),
             Request("SHP1012", "2026-08-04T09:29:00+05:30", "2026-08-04T13:30:00+05:30"),
             Request("SHP1006", "2026-08-04T09:34:00+05:30"), Request("SHP1016", "2026-08-04T09:39:00+05:30"),
             Request("SHP1014", "2026-08-04T09:44:00+05:30"), Request("SHP1017", "2026-08-04T09:55:00+05:30")]


def run(db: DB | None = None) -> dict:
    db = db or DB()
    out = {"seed_contention": replay(db, SEED_CASE, NOW)}
    spike = results_dir() / "spike_requests.json"
    if spike.exists():
        by_fac = defaultdict(list)
        for r in json.loads(spike.read_text(encoding="utf-8")):
            by_fac[r["facility_id"]].append(Request(r["shipment_id"], r["requested_at"]))
        agg: dict = {}
        for fac, reqs in sorted(by_fac.items()):
            res = replay(db, reqs, NOW)
            for pol, v in res.items():
                a = agg.setdefault(pol, defaultdict(float))
                for k, val in v["metrics"].items():
                    if isinstance(val, (int, float)) and val is not None and k not in ("avg_wait_min", "max_wait_min"):
                        a[k] += val
                a["solve_ms"] += v["solve_ms"]
                a["waits"] = a.get("waits", 0) + sum(p["wait_min"] or 0 for p in v["picks"])
        for pol, a in agg.items():
            a["avg_wait_min"] = round(a.pop("waits") / a["served"], 1) if a["served"] else None
        out["synthetic_spike"] = {pol: dict(a) for pol, a in agg.items()}
    (results_dir() / "replay.json").write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = run()
    for case, pols in res.items():
        print(f"\n== {case}")
        for pol, v in pols.items():
            m = v.get("metrics", v)
            print(f"{pol:7s} served={m.get('served')}/{m.get('requests')} unserved_hi={m.get('unserved_high_priority')} "
                  f"avg_wait={m.get('avg_wait_min')} prio_wait={m.get('priority_weighted_wait')} "
                  f"crit_wait={m.get('critical_wait_min')} idle={m.get('idle_dock_min')} "
                  f"approvals={m.get('needs_approval')} {v.get('note', '')}")
