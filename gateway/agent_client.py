"""Where a driver turn runs: on the AgentCore Runtime (cloud, when its ARN is known) or in this process.

- AGENT_MODE=auto (default): AgentCore when AGENTCORE_RUNTIME_ARN is set (env or SSM), else in-process.
- AGENT_MODE=inprocess: always in-process (kill switch, no redeploy of the agent needed).
- The payload carries only the driver/trip from the verified JWT, the text, the scenario time and the gateway's
  Presidio spans; the agent never picks IDs. On an AgentCore error the turn runs in-process (ADR-006 fallback);
  the agent's fingerprint dedupe makes a turn that did complete on AgentCore come back as the earlier reply.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time

from agent import pii
from agent.runtime import handle_message
from common.db import DB
from common.logs import request_id

log = logging.getLogger("docksaarthi.agent_client")
_CLIENT = None
_CLIENT_AT = 0.0  # assumed-role credentials last an hour: rebuild the client after 50 minutes
LAST: dict = {}  # where the last turn ran (for /api/health and tests)


def runtime_arn() -> str:
    return os.environ.get("AGENTCORE_RUNTIME_ARN", "").strip()


def mode() -> str:
    m = os.environ.get("AGENT_MODE", "auto").lower()
    if m in ("inprocess", "local") or not runtime_arn():
        return "inprocess"
    return "agentcore"


def session_id(driver_id: str, shipment_id: str) -> str:
    """One runtime session per trip conversation (sticky micro-VM); AgentCore needs 33+ characters."""
    return "docksaarthi-" + hashlib.sha256(f"{driver_id}:{shipment_id}".encode()).hexdigest()


def _client():
    global _CLIENT, _CLIENT_AT
    if _CLIENT is None or time.time() - _CLIENT_AT > 3000:
        _CLIENT_AT = time.time()
        import boto3
        from botocore.config import Config

        # API Gateway gives the whole request 30 s; leave room for the in-process fallback's rules path
        kw = {}
        role = os.environ.get("AGENTCORE_ASSUME_ROLE_ARN", "").strip()
        if role:  # runtime hosted in another AWS account: act through a role that account trusts us to assume
            cr = boto3.client("sts").assume_role(RoleArn=role, RoleSessionName="docksaarthi-gateway",
                                                 DurationSeconds=3600)["Credentials"]
            kw = {"aws_access_key_id": cr["AccessKeyId"], "aws_secret_access_key": cr["SecretAccessKey"],
                  "aws_session_token": cr["SessionToken"]}
        _CLIENT = boto3.client("bedrock-agentcore", region_name=os.environ.get("AGENTCORE_REGION") or None, **kw, config=Config(
            read_timeout=float(os.environ.get("AGENTCORE_TIMEOUT_S", "20")), connect_timeout=3,
            retries={"max_attempts": 1, "mode": "standard"}))
    return _CLIENT


def _invoke_agentcore(payload: dict) -> dict:
    resp = _client().invoke_agent_runtime(
        agentRuntimeArn=runtime_arn(), qualifier="DEFAULT",
        runtimeSessionId=session_id(payload["driver_id"], payload["shipment_id"]),
        contentType="application/json", accept="application/json",
        payload=json.dumps(payload).encode())
    body = resp["response"]
    raw = body.read() if hasattr(body, "read") else b"".join(body)
    out = json.loads(raw)
    if not isinstance(out, dict) or "reply" not in out:
        raise RuntimeError(f"unexpected AgentCore response: {str(out)[:200]}")
    return out


def run(db: DB, driver_id: str, shipment_id: str, text: str, now: str, message_id: str | None = None) -> dict:
    if mode() == "agentcore":
        t0 = time.perf_counter()
        payload = {"driver_id": driver_id, "shipment_id": shipment_id, "text": text, "now": now,
                   "message_id": message_id, "pii_extra": pii.presidio_spans(text),
                   "request_id": request_id.get()}  # same ID in gateway logs, AgentCore logs, the turn row and LangSmith
        try:
            out = _invoke_agentcore(payload)
            LAST.update(where="agentcore", ms=round((time.perf_counter() - t0) * 1000), error=None)
            return out
        except Exception as e:  # noqa: BLE001 - the driver must still get an answer
            log.warning(json.dumps({"event": "agentcore_fallback", "error": f"{type(e).__name__}: {e}"[:300],
                                    "ms": round((time.perf_counter() - t0) * 1000)}))
            LAST.update(where="inprocess_fallback", error=type(e).__name__)
    else:
        LAST.update(where="inprocess", error=None)
    return handle_message(db, driver_id, shipment_id, text, now, external_id=message_id)
