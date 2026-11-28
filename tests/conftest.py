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


def pytest_sessionfinish(session, exitstatus):
    """With PUBLISH_DATABASE_URL set, the run's totals go to the console's Testing section (common/publish.py)."""
    if not os.environ.get("PUBLISH_DATABASE_URL"):
        return
    rep = session.config.pluginmanager.get_plugin("terminalreporter")
    stats = {k: len(v) for k, v in (rep.stats if rep else {}).items() if k in ("passed", "failed", "skipped", "error")}
    failed = [r.nodeid for r in (rep.stats.get("failed", []) if rep else [])][:20]
    try:
        from common.publish import publish

        publish("tests", "pytest", {**stats, "failed_tests": failed, "exit_status": int(exitstatus)},
                passed=stats.get("passed", 0), total=sum(stats.values()))
    except Exception as e:  # noqa: BLE001 - publishing must never change the test result
        print(f"publish skipped: {type(e).__name__}: {e}")
