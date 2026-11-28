"""Load YAML config once (rules live in config/, not in code or prompts)."""
from __future__ import annotations

from functools import lru_cache

import yaml

from common.settings import get_settings


@lru_cache(maxsize=None)
def load(name: str) -> dict:
    path = get_settings().config_dir / f"{name}.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def facility_defaults() -> dict:
    return load("facilities")["defaults"]


def facility_overrides(facility_id: str) -> dict:
    return (load("facilities").get("facilities") or {}).get(facility_id, {}) or {}
