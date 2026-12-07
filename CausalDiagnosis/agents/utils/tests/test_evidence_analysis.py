"""Summary and hypothesis semantics over invented, already served evidence."""

import copy

import pytest

from CausalDiagnosis.agents.utils.table_evidence import table_observation
from CausalDiagnosis.agents.utils.evidence_analysis import summarize_table, assess_hypotheses


def evidence():
    return table_observation(["pressure", "state", "enabled", "absent"], [0, 1, 2],
                             [[1, "Idle", False, None], [None, None, True, None], [3, "Moving", True, None]],
                             source="recording", time_unit="hours")


def claim(identifier, field="pressure", metric="change", operator="gt", value=0):
    return dict(evidence_id=identifier, field=field, metric=metric, operator=operator, value=value)


def test_summaries_preserve_units_missingness_and_do_not_bridge_state_gaps():
    row = evidence()
    summary = summarize_table(row)
    assert summary == summarize_table(row)
    assert summary["evidence_id"] == row["id"] and summary["coverage"]["time_unit"] == "hours"
    pressure = summary["columns"]["pressure"]
    assert pressure["change"] == 2 and pressure["minimum"] == 1 and pressure["maximum"] == 3
    assert pressure["missing"] == 1 and pressure["first"]["time"] == 0 and pressure["last"]["time"] == 2
    assert summary["columns"]["state"]["transitions"] is None
    assert summary["columns"]["state"]["adjacent_observed_pairs"] == 0
    assert summary["columns"]["enabled"]["transitions"] == 1
    assert summary["columns"]["absent"]["first"] is None
    assert "inside_band" not in str(summary)


def test_modified_evidence_is_refused_instead_of_summarized_under_a_stale_id():
    row = evidence()
    row["text"] = row["text"].replace('"hours"', '"seconds"')
    with pytest.raises(ValueError, match="identifier"):
        summarize_table(row)


def test_predictions_are_checked_without_treating_missingness_as_a_negative_diagnosis():
    row = evidence()
    hypotheses = [{"candidate_id": "rising", "claims": [claim(row["id"])]},
                  {"candidate_id": "falling", "claims": [claim(row["id"], operator="lt")]},
                  {"candidate_id": "unknown", "claims": [claim(row["id"], field="absent")]},
                  {"candidate_id": "no_state_change", "claims": [claim(row["id"], "state", "transitions", "eq", 0)]}]
    report = assess_hypotheses({row["id"]: summarize_table(row)}, hypotheses)
    assert [h["verdict"] for h in report["hypotheses"]] == ["consistent", "contradicted", "undetermined", "undetermined"]
    assert "not diagnosis correctness" in report["meaning"]


def test_a_contradiction_is_not_hidden_by_another_unavailable_claim():
    row = evidence()
    claims = [claim(row["id"], field="absent"), claim(row["id"], operator="lt")]
    result = assess_hypotheses({row["id"]: summarize_table(row)}, [{"candidate_id": "candidate", "claims": claims}])
    assert result["hypotheses"][0]["verdict"] == "contradicted"


@pytest.mark.parametrize("change", [{"evidence_id": "unread"}, {"field": "unread"},
                                    {"metric": "fault_label"}, {"operator": "eval"},
                                    {"value": float("nan")}, {"value": None}, {"value": True}])
def test_claims_require_read_fields_and_compatible_explicit_predictions(change):
    row = evidence()
    item = {**claim(row["id"]), **change}
    with pytest.raises(ValueError):
        assess_hypotheses({row["id"]: summarize_table(row)}, [{"candidate_id": "candidate", "claims": [item]}])


def test_same_field_in_two_windows_is_never_silently_combined():
    first = table_observation(["speed"], [0, 1], [[1], [3]], source="stream", time_unit="seconds")
    second = table_observation(["speed"], [1, 2], [[3], [1]], source="stream", time_unit="seconds")
    summaries = {row["id"]: summarize_table(row) for row in (first, second)}
    claims = [claim(first["id"], field="speed"), claim(second["id"], field="speed")]
    result = assess_hypotheses(summaries, [{"candidate_id": "both_rise", "claims": claims}])
    assert [c["verdict"] for c in result["hypotheses"][0]["checks"]] == ["consistent", "contradicted"]


def test_unrepresentable_change_remains_unavailable():
    row = table_observation(["large"], [0, 1], [[-1e308], [1e308]], source="stream", time_unit="seconds")
    assert summarize_table(row)["columns"]["large"]["change"] is None
