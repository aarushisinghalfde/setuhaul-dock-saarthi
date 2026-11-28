"""Load everything slow once per container (cold start), so the first driver message is not the one that waits.
Called from the Lambda entry point and by the 5-minute warm job; each part is best-effort and timed."""
from __future__ import annotations

import time

from common.logs import get_logger

log = get_logger("warm")
_DONE = False


def warm_up(force: bool = False) -> dict:
    global _DONE
    if _DONE and not force:
        return {"warm": "already"}
    out: dict = {}

    def part(name, fn):
        t0 = time.perf_counter()
        try:
            fn()
            out[name] = round((time.perf_counter() - t0) * 1000)
        except Exception as e:  # noqa: BLE001 - warming is an optimisation, never a failure
            out[name] = f"skipped: {type(e).__name__}"

    from agent import langid, models, pii
    from common.db import DB

    part("pii", lambda: pii.mask("warm up Rajesh +91 9000010001", known_names=["Rajesh"]))
    part("langid", lambda: langid.detect("main late hoon"))
    part("eta_model", lambda: __import__("models.eta_slip", fromlist=["risk"]).risk(250, 10, "HIGH", "CAR001", None))
    part("db", lambda: DB().query("SELECT 1 AS x"))
    part("llm_clients", models.warm)
    _DONE = True
    log.info("warm_up", extra=out)
    return out
