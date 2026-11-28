"""Structured JSON logs with request_id on every line (one ID across gateway, agent, audit and LangSmith).
On AWS these go to CloudWatch; `audit_event` lines feed metric filters. Never log raw driver text:
callers pass masked text only (PII plan, eval-plan §5)."""
from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import time
import uuid

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


def new_request_id() -> str:
    rid = uuid.uuid4().hex
    request_id.set(rid)
    return rid


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {"ts": round(time.time(), 3), "level": record.levelname, "logger": record.name,
                   "msg": record.getMessage(), "request_id": request_id.get()}
        extra = getattr(record, "extra_fields", None)
        if extra:
            payload.update(extra)
        for k in ("path", "method", "status", "ms"):  # passed via logger.info(..., extra={...})
            if hasattr(record, k):
                payload[k] = getattr(record, k)
        if record.exc_info:  # log.exception(): keep the traceback (it was silently dropped before)
            payload["error"] = f"{record.exc_info[0].__name__}: {record.exc_info[1]}"
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        # stderr: CloudWatch captures it the same as stdout, and CLI scripts keep stdout for their results
        # (so `python -m evals.run ... 2>$null` shows only the report). LOG_LEVEL=WARNING quiets it further.
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
        logger.propagate = False
    return logger


def audit_event(logger: logging.Logger, action: str, **fields) -> None:
    """Mirror of an audit_log row for CloudWatch (metric filter: { $.event = "audit_event" })."""
    logger.info(action, extra={"extra_fields": {"event": "audit_event", "action": action, **fields}})
