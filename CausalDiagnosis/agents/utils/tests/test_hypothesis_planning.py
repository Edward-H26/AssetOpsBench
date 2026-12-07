"""Logical read selection and immutable prediction checks without hidden labels."""

import copy
from itertools import product

import pytest

from CausalDiagnosis.agents.utils.evidence_analysis import OPERATORS, summarize_table
from CausalDiagnosis.agents.utils.hypothesis_planning import disjoint, plan_reads, assess_plan
from CausalDiagnosis.agents.utils.table_evidence import table_observation


SCOPE = {"source": "stream", "time_unit": "seconds", "times": [0, 1, 2]}


def claim(field="speed", operator="gt", value=0, metric="change"):
    return dict(field=field, metric=metric, operator=operator, value=value)


def candidate(name, *claims):
    return {"candidate_id": name, "rationale": "A supplied measurement prediction for this candidate.", "claims": list(claims)}


def hypotheses():
    return [candidate("rise", claim()), candidate("no_rise", claim(operator="le"))]


@pytest.mark.parametrize("left,right,expected", [
    (claim(operator="gt"), claim(operator="le"), True),
    (claim(operator="ge"), claim(operator="le"), False),
    (claim(operator="ne"), claim(operator="eq"), True),
    (claim(operator="eq", value=1), claim(operator="lt", value=2), False),
    (claim(metric="last", operator="eq", value="Idle"), claim(metric="last", operator="eq", value="Moving"), True),
    (claim(metric="last", operator="ne", value=True), claim(metric="last", operator="ne", value=False), True),
])
def test_disjointness_respects_strict_boundaries_and_scalar_types(left, right, expected):
    assert disjoint(left, right) is expected
    assert disjoint(right, left) is expected


def test_numeric_separation_never_labels_overlapping_predicates_as_distinguishable():
    points = [-2, -1, -.5, 0, .5, 1, 2]
    predicates = [claim(operator=operator, value=value) for operator, value in product(OPERATORS, (-1, 0, 1))]
    for left, right in product(predicates, repeat=2):
        if disjoint(left, right):
            assert not any(OPERATORS[left["operator"]](point, left["value"]) and
                           OPERATORS[right["operator"]](point, right["value"]) for point in points)


def test_fields_are_ranked_by_distinguishable_pairs_without_any_readings():
    plans = [candidate("a", claim(), claim("state", "eq", "Idle", "last")),
             candidate("b", claim(operator="le"), claim("state", "eq", "Moving", "last")),
             candidate("c", claim())]
    result = plan_reads(plans, ["speed", "state", "unrelated"], SCOPE)
    assert [row["field"] for row in result["suggested_fields"]] == ["speed", "state"]
    assert [row["pair_count"] for row in result["suggested_fields"]] == [2, 1]
    assert result["unseparated_pairs"] == [["a", "c"]]
    assert result == plan_reads(plans, ["speed", "state"], SCOPE)


def test_exact_grid_source_and_units_are_required_and_unread_fields_remain_unknown():
    plan = plan_reads(hypotheses(), ["speed"], SCOPE)
    empty = assess_plan(plan, {})
    assert all(row["verdict"] == "undetermined" for row in empty["hypotheses"])
    assert empty["hypotheses"][0]["checks"][0]["evidence_id"] is None
    row = table_observation(["speed"], [0, 1, 2], [[0], [1], [2]], source="stream", time_unit="seconds")
    checked = assess_plan(plan, {row["id"]: summarize_table(row)})
    assert [item["verdict"] for item in checked["hypotheses"]] == ["consistent", "contradicted"]
    for source, unit, times in (("other", "seconds", [0, 1, 2]), ("stream", "hours", [0, 1, 2]),
                                ("stream", "seconds", [0, .5, 2])):
        wrong = table_observation(["speed"], times, [[0], [1], [2]], source=source, time_unit=unit)
        result = assess_plan(plan, {wrong["id"]: summarize_table(wrong)})
        assert all(item["verdict"] == "undetermined" for item in result["hypotheses"])


def test_missing_values_do_not_turn_registered_predictions_into_healthy_evidence():
    plan = plan_reads(hypotheses(), ["speed"], SCOPE)
    row = table_observation(["speed"], [0, 1, 2], [[None], [None], [None]], source="stream", time_unit="seconds")
    result = assess_plan(plan, {row["id"]: summarize_table(row)})
    assert all(item["verdict"] == "undetermined" for item in result["hypotheses"])
    changed = copy.deepcopy(plan)
    changed["hypotheses"][0]["claims"][0]["value"] = 100
    with pytest.raises(ValueError, match="changed after"):
        assess_plan(changed, {})


def test_self_contradiction_and_unavailable_fields_are_refused():
    with pytest.raises(ValueError, match="mutually exclusive"):
        plan_reads([candidate("a", claim(), claim(operator="le")), candidate("b", claim())], ["speed"], SCOPE)
    with pytest.raises(ValueError, match="available field"):
        plan_reads(hypotheses(), [], SCOPE)
