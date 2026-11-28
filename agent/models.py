"""Model access through LangChain `init_chat_model`, so OpenRouter (Gemini 2.5 Flash, primary) and Bedrock
(Claude Haiku, secondary + judge) are swappable by config (ADR-003). Timeouts: 8 s primary, 6 s secondary;
the turn has a 25 s cap. With LLM_FAKE=1 (default offline and in CI) nothing here is called.

Unverified in this sandbox: langchain packages and network are not available here.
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
    kwargs = {"temperature": cfg.get("temperature", 0), "timeout": cfg.get("timeout_s", 8), "max_retries": 1}
    if cfg["provider"] == "openrouter":
        return init_chat_model(cfg["model"], model_provider="openai", base_url="https://openrouter.ai/api/v1",
                               api_key=os.environ.get("OPENROUTER_API_KEY"), **kwargs)
    if cfg["provider"] == "bedrock":
        return init_chat_model(cfg["model"], model_provider="bedrock_converse",
                               region_name=os.environ.get("AWS_REGION", "ap-south-1"), **kwargs)
    raise ValueError(cfg["provider"])


def structured(schema, prompt: str):
    if get_settings().llm_fake:
        raise ModelUnavailable("LLM_FAKE=1")
    last = None
    for role in ("primary", "secondary"):
        try:
            return chat(role).with_structured_output(schema).invoke(prompt)
        except Exception as e:  # noqa: BLE001 - fall through to the next model, then to rules
            last = e
    raise ModelUnavailable(str(last))


def text(prompt: str, role: str = "primary") -> str:
    if get_settings().llm_fake:
        raise ModelUnavailable("LLM_FAKE=1")
    try:
        return chat(role).invoke(prompt).content
    except Exception as e:  # noqa: BLE001
        raise ModelUnavailable(str(e)) from e
