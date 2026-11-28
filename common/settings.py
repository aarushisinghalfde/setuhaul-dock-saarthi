"""Settings from environment variables (12-factor). Defaults are safe local values; secrets never default."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env loader for local runs (no extra dependency). Real environment variables always win;
    `KEY=value  # comment` is supported. In the cloud there is no .env: secrets come from SSM."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


if os.environ.get("APP_ENV", "local") == "local" and "PYTEST_CURRENT_TEST" not in os.environ:
    _load_dotenv()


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
    # default follows the environment: the local issuer locally, Cognito everywhere else (AgentCore, triggers, ...)
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "local" if _env("APP_ENV", "local") == "local"
                                                         else "cognito"))
    local_jwt_secret: str | None = field(default_factory=lambda: _env("LOCAL_JWT_SECRET"))
    llm_fake: bool = field(default_factory=lambda: _env("LLM_FAKE", "1") == "1")
    presidio_enabled: bool = field(default_factory=lambda: _env("PRESIDIO_ENABLED", "0") == "1")
    data_dir: Path = ROOT / "data" / "setuhaul"
    config_dir: Path = ROOT / "config"

    def __post_init__(self):
        # Fail closed: the local token issuer (and its dev-only signing key) must never be reachable in the cloud.
        if self.app_env != "local" and self.auth_mode == "local":
            raise RuntimeError(f"AUTH_MODE=local is only allowed with APP_ENV=local (APP_ENV={self.app_env})")


def get_settings() -> Settings:
    return Settings()


def results_dir() -> Path:
    """Where evidence files go. Tests point RESULTS_DIR at a temp dir so they never rewrite tracked results."""
    p = Path(_env("RESULTS_DIR", str(ROOT / "results")))
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:  # read-only image (Lambda /var/task): reading bundled results still works; writes go to RESULTS_DIR
        pass
    return p
