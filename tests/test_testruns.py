"""Uploaded test runs: CSV validated, every row pushed through the real pipeline, outcomes vs expectations."""
import pytest

from common.settings import ROOT
from gateway import testruns

ADMIN = {"username": "admin", "role": "admin", "facility_ids": ["*"], "sub": "staff:admin"}


def test_sample_file_runs_end_to_end(db):
    text = (ROOT / "evals" / "samples" / "portal_test_sample.csv").read_text(encoding="utf-8")
    run = testruns.create(db, ADMIN, "sample.csv", text, start=False)
    assert run["status"] == "QUEUED" and run["rows_total"] == 8
    out = testruns.process(db, run["run_id"])
    assert out["status"] == "DONE" and out["rows_done"] == 8
    by = {r["row_no"]: r for r in out["rows"]}
    assert by[1]["outcome"].startswith("booked") and by[3]["outcome"] == "ticket"
    assert not [r for r in out["rows"] if (r["outcome"] or "").startswith("error")], out["rows"]
    assert db.query("SELECT COUNT(*) n FROM eval_runs WHERE kind = 'portal_test'")[0]["n"] == 1


@pytest.mark.parametrize("bad", ["", "type,message\nweird,hi", "type,message\nexisting,hi",
                                 "type,facility_id,eta,message\nsynthetic,FAC-JAI-01,1145,hi"])
def test_bad_files_are_rejected(db, bad):
    with pytest.raises(testruns.BadFile):
        testruns.create(db, ADMIN, "bad.csv", bad, start=False)
