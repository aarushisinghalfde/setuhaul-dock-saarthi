"""Publish a test/evaluation run summary to the console (table eval_runs).

Runs happen on throwaway databases (a laptop, CI), so the target is a separate setting: PUBLISH_DATABASE_URL
(e.g. the Supabase URL from .env.cloud). Not set -> nothing is published and the run is unaffected.
"""
from __future__ import annotations

import json
import os
import subprocess
import uuid
from datetime import datetime, timezone


def _version() -> str | None:
    v = os.environ.get("APP_VERSION") or os.environ.get("GITHUB_SHA")
    if v:
        return v[:12]
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def publish(kind: str, label: str, summary: dict, passed: int | None = None, total: int | None = None) -> bool:
    url = os.environ.get("PUBLISH_DATABASE_URL")
    if not url:
        return False
    from common.db import DB

    db = DB(url)
    with db.tx() as t:
        t.run("""INSERT INTO eval_runs (run_id, kind, label, at, version, passed, total, summary)
                 VALUES (:id, :k, :l, :at, :v, :p, :n, :s)""",
              {"id": f"EVR-{uuid.uuid4().hex[:10]}", "k": kind, "l": label[:120],
               "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "v": _version(),
               "p": passed, "n": total, "s": json.dumps(summary, ensure_ascii=False, default=str)})
    print(f"published {kind} ({label}) to the console")
    return True
