"""Local stand-in for EventBridge Scheduler: sweep expired holds every 60 s and run the contention tick.
    python -m scripts.scheduler_loop"""
from __future__ import annotations

import time

from capacity import engine
from common.db import DB
from common.logs import get_logger
from gateway import service

log = get_logger("scheduler")


def main(interval_s: int = 60):
    db = DB()
    while True:
        try:
            now = service.now_of(db)
            swept = engine.sweep(db, now)
            tick = service.contention_tick(db)
            log.info("tick", extra={"swept": swept, "batched": tick.get("batched")})
        except Exception:  # noqa: BLE001 - keep the loop alive; errors are logged
            log.exception("scheduler tick failed")
        time.sleep(interval_s)


if __name__ == "__main__":
    main()
