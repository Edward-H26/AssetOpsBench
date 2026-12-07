"""Immutable identifiers and coverage for public mixed-type tables."""

import json

import pytest

from CausalDiagnosis.agents.utils.table_evidence import table_observation


def observe(columns=None, times=None, values=None, **kwargs):
    return table_observation(columns or ["speed", "state"], times or [1, 2],
                             values if values is not None else [[None, False], [2.5, "Idle"]],
                             source=kwargs.get("source", "recording"), time_unit=kwargs.get("time_unit", "seconds"))


def test_mixed_values_and_missingness_are_preserved_without_normality_claims():
    row = observe()
    assert json.loads(row["text"])["values"] == [[None, False], [2.5, "Idle"]]
    assert row["coverage"] == {"source": "recording", "time_unit": "seconds", "columns": ["speed", "state"],
                               "samples": 2, "first": 1, "last": 2, "missing": {"speed": 1, "state": 0}}
    assert "inside_band" not in row and "n" not in row


def test_identical_reads_are_stable_and_every_selection_dimension_changes_identity():
    first = observe()
    assert observe() == first
    variations = [observe(source="other"), observe(time_unit="hours"), observe(times=[2, 3]),
                  observe(columns=["other", "state"]), observe(values=[[None, False], [3.5, "Idle"]])]
    assert all(row["id"] != first["id"] for row in variations)


@pytest.mark.parametrize("columns,times,values", [
    (["a", "a"], [1], [[1, 2]]), (["a"], [1, 1], [[1], [2]]),
    (["a"], [2, 1], [[1], [2]]), (["a"], [True], [[1]]),
    (["a"], [float("inf")], [[1]]), (["a"], [1], [[float("nan")]]),
    (["a"], [1], [[{}]]), (["a"], [1], [[1, 2]]), (["a"], [1], []),
])
def test_invalid_tables_are_refused_instead_of_silently_reshaped(columns, times, values):
    with pytest.raises(ValueError):
        observe(columns, times, values)
