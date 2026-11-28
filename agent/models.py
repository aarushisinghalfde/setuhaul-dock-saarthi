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


@lru_cache(maxsize=4)
def chat(role: str = "primary"):
    from langchain.chat_models import init_chat_model  # type: ignore[import-not-found]

    cfg = load("models")[role]
    kwargs = {"temperature": cfg.get("temperature", 0), "timeout": cfg.get("timeout_s", 6), "max_retries": 0}
    if cfg["provider"] == "openrouter":
        return init_chat_model(cfg["model"], model_provider="openai", base_url="https://openrouter.ai/api/v1",
                               api_key=os.environ.get("OPENROUTER_API_KEY"), **kwargs)
    if cfg["provider"] == "bedrock":
        return init_chat_model(cfg["model"], model_provider="bedrock_converse",
                               region_name=os.environ.get("AWS_REGION", "ap-south-1"), **kwargs)
    raise ValueError(cfg["provider"])


USAGE: list[dict] = []  # per turn: reset by the graph; {role, model, ms, ok, input_tokens, output_tokens, error}


def _record(role: str, t0: float, ok: bool, msg=None, error: str | None = None) -> None:
    import time

    cfg = load("models")[role]
    um = getattr(msg, "usage_metadata", None) or {}
    USAGE.append({"role": role, "model": cfg["model"], "ms": round((time.perf_counter() - t0) * 1000),
                  "ok": ok, "input_tokens": um.get("input_tokens"), "output_tokens": um.get("output_tokens"),
                  "error": error})


def structured(schema, prompt: str):
    import time

    if get_settings().llm_fake:
        raise ModelUnavailable("LLM_FAKE=1")
    last = None
    for role in ("primary", "secondary"):
        t0 = time.perf_counter()
        try:
            raw = chat(role).with_structured_output(schema, include_raw=True).invoke(prompt)
            if raw.get("parsed") is None:
                raise ModelUnavailable(f"unparseable: {raw.get('parsing_error')}")
            _record(role, t0, True, raw.get("raw"))
            return raw["parsed"]
        except Exception as e:  # noqa: BLE001 - fall through to the next model, then to rules
            _record(role, t0, False, error=type(e).__name__)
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
        _record(role, t0, False, error=type(e).__name__)
        raise ModelUnavailable(str(e)) from e


def warm() -> None:
    """Build the model clients at cold start (imports + HTTP clients), so the first driver turn does not pay for it."""
    if get_settings().llm_fake:
        return
    for role in ("primary", "secondary", "reword"):
        try:
            chat(role)
        except Exception:  # noqa: BLE001 - a missing key shows up on the first real call, and is traced there
            pass
