"""Golden set (28 cases, 4 languages) must stay green offline."""
from evals.run import run


def test_golden_set_offline():
    rep = run("rules")
    assert rep["cases"] == 28
    assert rep["pass_rate"] == 1.0, [(f["id"], {k: v for k, v in f["checks"].items() if not v}) for f in rep["failures"]]
