"""Agent entry points.

- `handle_message(...)`: in-process call used by the gateway locally and by tests/scenarios.
- AgentCore: `app` (BedrockAgentCoreApp) with `@app.entrypoint`, deployed by scripts/deploy_agent.sh (zip package,
  Python 3.12). The gateway invokes it with the verified driver/trip from the JWT; the payload never
  carries IDs chosen by the model. Unverified here: bedrock_agentcore SDK is not installed in this sandbox.
"""
from __future__ import annotations

from agent.graph import run_turn
from common.clock import Clock
from common.db import DB


def handle_message(db: DB, driver_id: str, shipment_id: str, text: str, now: str | None = None,
                   force_rules: bool = False, external_id: str | None = None, pii_extra: list | None = None) -> dict:
    now = now or Clock(db).now()
    st = run_turn({"db": db, "driver_id": driver_id, "shipment_id": shipment_id, "text": text, "now": now,
                   "session_key": f"{driver_id}:{shipment_id}", "force_rules": force_rules,
                   "external_id": external_id, "pii_extra": pii_extra or []})
    return {
        "reply": st["reply_text"], "reply_en": st["reply_en"], "lang": st["lang"], "reply_key": st["reply_key"],
        "offers": st.get("offers", []), "branch": st["branch"], "tier": st.get("tier", 0),
        "ticket_id": st.get("ticket_id"), "understood": st["u"].model_dump() if st.get("u") else None,
        "understand_source": st.get("understand_source"), "understand_error": st.get("understand_error"),
        "reply_source": st.get("reply_source"),
        "lang_detect": st.get("lang_detect"), "pii_found": st.get("pii_found"), "trace": st.get("trace"),
        "signals": sorted(st.get("signals", set())), "eta_risk": st.get("eta_risk"), "confidence": st.get("confidence"),
        "tool_loop": st.get("tool_loop"),
    }


try:  # AgentCore Runtime wrapper (only present in the deployed image)
    from bedrock_agentcore.runtime import BedrockAgentCoreApp  # type: ignore[import-not-found]

    from common.secrets import load_ssm_secrets

    load_ssm_secrets()

    app = BedrockAgentCoreApp()

    @app.entrypoint
    def invoke(payload: dict, context=None) -> dict:
        if payload.get("ping"):  # release smoke + warmer: loads models and checks the DB, writes nothing
            from agent.warm import warm_up

            return {"reply": "pong", "warm": warm_up(force=True)}
        if payload.get("request_id"):  # carry the gateway's request ID into this container's logs and the turn row
            from common.logs import request_id

            request_id.set(str(payload["request_id"])[:64])
        # driver_id / shipment_id come from the gateway's verified JWT claims, never from user text
        missing = [k for k in ("driver_id", "shipment_id", "text") if not payload.get(k)]
        if missing:  # e.g. a console test with {"prompt": ...}: say what is expected instead of a bare 500
            return {"error": "bad_request", "missing": missing,
                    "expected": {"driver_id": "DRV013", "shipment_id": "SHP1013", "text": "reaching 11:20"}}
        return handle_message(DB(), payload["driver_id"], payload["shipment_id"], payload["text"],
                              now=payload.get("now"), external_id=payload.get("message_id"),
                              pii_extra=payload.get("pii_extra"))

except ImportError:  # local / tests
    app = None
