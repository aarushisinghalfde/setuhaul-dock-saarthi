"""The scenario run is a regression test: integrity holds, policy holds, and it ends in an escalation."""
from scenarios import run as scenario


def test_scenario_run(tmp_path):
    m = scenario.main(tmp_path / "scn.db")
    assert m["3_conflicting_allocations"] == 0
    assert m["8_priority_policy_violations"]["count"] == 0
    assert m["5_no_slot_escalations_handled"]["tickets"] >= 1
    assert m["5_no_slot_escalations_handled"]["with_handoff"] == m["5_no_slot_escalations_handled"]["tickets"]
    assert m["4_options_later_found_infeasible"]["count"] >= 1  # contention loss and breakdown were exercised
    assert any(t["shipment"] == "SHP1015" for t in m["tier3_tickets"])
