"""Settings from environment variables (12-factor). Defaults are safe local values; secrets never default."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    app_env: str = field(default_factory=lambda: _env("APP_ENV", "local"))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", f"sqlite:///{ROOT / 'var' / 'docksaarthi.db'}"))
    redis_url: str | None = field(default_factory=lambda: _env("REDIS_URL"))
    scenario_clock: str = field(default_factory=lambda: _env("SCENARIO_CLOCK", "pinned"))
    scenario_now: str = field(default_factory=lambda: _env("SCENARIO_NOW", "2026-08-04T10:15:00+05:30"))
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "local"))
    local_jwt_secret: str | None = field(default_factory=lambda: _env("LOCAL_JWT_SECRET"))
    llm_fake: bool = field(default_factory=lambda: _env("LLM_FAKE", "1") == "1")
    presidio_enabled: bool = field(default_factory=lambda: _env("PRESIDIO_ENABLED", "0") == "1")
    data_dir: Path = ROOT / "data" / "setuhaul"
    config_dir: Path = ROOT / "config"


def get_settings() -> Settings:
    return Settings()


def results_dir() -> Path:
    """Where evidence files go. Tests point RESULTS_DIR at a temp dir so they never rewrite tracked results."""
    p = Path(_env("RESULTS_DIR", str(ROOT / "results")))
    p.mkdir(parents=True, exist_ok=True)
    return p
