"""Golden set offline (rules mode): the 28 core cases (4 languages) must stay green. The 20 'hard' cases are
written to separate a model from the rules parser, so the rules baseline on them is reported, not gated."""
from evals.run import run


def test_golden_set_offline():
    rep = run("rules")
    core = [c for c in rep["all_cases"] if c["set"] == "core"]
    assert len(core) == 28
    bad = [(c["id"], {k: v for k, v in c["checks"].items() if not v}) for c in core if not c["pass"]]
    assert not bad, bad
    assert sum(1 for c in rep["all_cases"] if c["set"] == "hard") == 20
