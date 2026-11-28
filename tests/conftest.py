import os
import shutil
from pathlib import Path

import pytest

NOW = "2026-08-04T10:15:00+05:30"
_TEMPLATE: Path | None = None


@pytest.fixture(scope="session")
def seeded_template(tmp_path_factory) -> Path:
    """Build the seeded SQLite DB once per test session; each test copies it."""
    global _TEMPLATE
    path = tmp_path_factory.mktemp("seed") / "template.db"
    from common.db import DB
    from scripts.load_seed import build

    build(DB(f"sqlite:///{path}"), reset=True, now=NOW)
    _TEMPLATE = path
    return path


@pytest.fixture()
def db(seeded_template, tmp_path, monkeypatch):
    from common.db import DB

    target = tmp_path / "t.db"
    shutil.copy(seeded_template, target)
    url = f"sqlite:///{target}"
    monkeypatch.setenv("DATABASE_URL", url)
    return DB(url)


@pytest.fixture()
def now():
    return NOW


def pytest_configure(config):
    import tempfile

    os.environ.setdefault("RESULTS_DIR", tempfile.mkdtemp(prefix="ds-results-"))
    os.environ.setdefault("LLM_FAKE", "1")
    os.environ.setdefault("AUTH_MODE", "local")
    os.environ.setdefault("LOCAL_JWT_SECRET", "test-only-not-a-secret-padding-to-32-bytes")
