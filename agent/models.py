"""Model access through LangChain `init_chat_model`, so OpenRouter (Gemini 2.5 Flash, primary) and Bedrock
(Claude Haiku, secondary + judge) are swappable by config (ADR-003). Timeouts: 6 s primary, 5 s secondary, 4 s for
the optional rewording; no retries (a retry would double the wait and break API Gateway's 30 s limit; the next
model, then the rules parser, is the fallback). With LLM_FAKE=1 (offline and in CI) nothing here is called.
Every call records model, latency and token usage in `USAGE` for the turn trace and cost.
"""
from __future__ import annotations

import os
from functools import lru_cache

from common.config import load
from common.settings import get_settings


class ModelUnavailable(Exception):
    pass


def _cfg(name: str) -> dict:
    """A role (primary, secondary, reword, judge) or a catalogue name (gemini_flash, haiku_in, ...)."""
    m = load("models")
    return m[name] if name in m and isinstance(m[name], dict) and "provider" in m[name] else m["catalogue"][name]


def default_order() -> list[str]:
    return list(load("models").get("understand_order") or ["primary", "secondary"])


def order_from_flags(flags: dict, driver_id: str | None) -> list[str]:
    """Runtime model order for the understanding step (feature flags in settings_flags; no deploy needed).
    Fails safe: anything unknown or empty falls back to the configured default."""
    known = set(load("models").get("catalogue", {}))

    def parse(v):
        names = [x.strip() for x in (v or "").split(",") if x.strip()]
        return [n for n in names if n in known]

    canary = {x.strip() for x in (flags.get("llm_canary_drivers") or "").split(",") if x.strip()}
    if driver_id and driver_id in canary and parse(flags.get("llm_canary_order")):
        return parse(flags["llm_canary_order"])
    return parse(flags.get("llm_order")) or default_order()


ORDER: list[str] = []  # set per turn by load_context; empty = default_order()


@lru_cache(maxsize=8)
def chat(role: str = "primary"):
    from langchain.chat_models import init_chat_model  # type: ignore[import-not-found]

    cfg = _cfg(role)
    kwargs = {"temperature": cfg.get("temperature", 0), "timeout": cfg.get("timeout_s", 6), "max_retries": 0}
    if cfg["provider"] == "openrouter":
        return init_chat_model(cfg["model"], model_provider="openai", base_url="https://openrouter.ai/api/v1",
                               api_key=os.environ.get("OPENROUTER_API_KEY"), **kwargs)
    if cfg["provider"] == "bedrock":
        # ChatBedrockConverse has no `timeout` / `max_retries` fields: passed as kwargs they are forwarded to the
        # model as unknown request fields and Bedrock rejects every call (ValidationException). Timeouts and
        # retries belong to the boto3 client config instead.
        from botocore.config import Config

        return init_chat_model(cfg["model"], model_provider="bedrock_converse",
                               region_name=os.environ.get("AWS_REGION", "ap-south-1"),
                               temperature=cfg.get("temperature", 0),
                               config=Config(read_timeout=cfg.get("timeout_s", 6), connect_timeout=3,
                                             retries={"max_attempts": 1, "mode": "standard"}))
    raise ValueError(cfg["provider"])


USAGE: list[dict] = []  # per turn: reset by the graph; {role, model, ms, ok, input_tokens, output_tokens, error}


def _record(role: str, t0: float, ok: bool, msg=None, error: str | None = None) -> None:
    import time

    cfg = _cfg(role)
    um = getattr(msg, "usage_metadata", None) or {}
    USAGE.append({"role": role, "model": cfg["model"], "ms": round((time.perf_counter() - t0) * 1000),
                  "ok": ok, "input_tokens": um.get("input_tokens"), "output_tokens": um.get("output_tokens"),
                  "error": error})


def structured(schema, prompt, roles: list[str] | None = None):
    """`prompt` is a string or a message list [("system", ...), ("human", ...), ("ai", ...), ...]."""
    import time

    if get_settings().llm_fake:
        raise ModelUnavailable("LLM_FAKE=1")
    last = None
    for role in (roles or ORDER or default_order()):
        t0 = time.perf_counter()
        try:
            raw = chat(role).with_structured_output(schema, include_raw=True).invoke(prompt)
            if raw.get("parsed") is None:
                raise ModelUnavailable(f"unparseable: {raw.get('parsing_error')}")
            _record(role, t0, True, raw.get("raw"))
            return raw["parsed"]
        except Exception as e:  # noqa: BLE001 - fall through to the next model, then to rules
            _record(role, t0, False, error=f"{type(e).__name__}: {e}"[:300])
            last = e
    raise ModelUnavailable(str(last))


def text(prompt: str, role: str = "reword") -> str:
    import time

    if get_settings().llm_fake:
        raise ModelUnavailable("LLM_FAKE=1")
    t0 = time.perf_counter()
    try:
        msg = chat(role).invoke(prompt)
        _record(role, t0, True, msg)
        return msg.content
    except Exception as e:  # noqa: BLE001
        _record(role, t0, False, error=f"{type(e).__name__}: {e}"[:300])
        raise ModelUnavailable(str(e)) from e


def warm() -> None:
    """Build the model clients at cold start (imports + HTTP clients), so the first driver turn does not pay for it."""
    if get_settings().llm_fake:
        return
    for role in [*default_order(), "reword"]:
        try:
            chat(role)
        except Exception:  # noqa: BLE001 - a missing key shows up on the first real call, and is traced there
            pass
