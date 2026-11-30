"""Aggregate records retain missing episodes without publishing private text."""

import json

import pytest

from CausalDiagnosis.experiments.episode_runners.declared_summary import main, summarize


def record():
    return {"format": "declared_episode_run", "dataset": "invented", "kind": "qa", "subset": "dev",
            "status": "failed", "publication": "aggregate_only", "case_ids": ["a", "b", "c"],
            "settings": {"base_url": "private_endpoint"},
            "episodes": [{"case_id": "a", "end": "finish", "scores": {"accepted": True, "quality": None,
                           "reference_answer": "private_answer", "reason": "private_reason"}},
                         {"case_id": "b", "end": "unsupported", "reason": "private_error", "scores": None}]}


def test_unscored_and_unrecorded_cases_stay_in_the_selected_denominator():
    result = summarize(record())
    assert result["selected"] == 3 and result["recorded"] == 2 and result["unrecorded"] == 1
    assert result["completion_rate"] == 1 / 3
    assert result["metrics"]["accepted"] == {"observed": 1, "missing": 2, "mean_observed": 1.0}
    assert result["metrics"]["quality"] == {"observed": 0, "missing": 3, "mean_observed": None}
    assert "private_" not in json.dumps(result)
    assert result["semantic_quality"] is None


@pytest.mark.parametrize("change", ["duplicate", "unknown", "nonfinite", "format"])
def test_invalid_records_are_refused_instead_of_becoming_aggregate_results(change):
    run = record()
    if change == "duplicate":
        run["episodes"].append(run["episodes"][0])
    elif change == "unknown":
        run["episodes"][0]["case_id"] = "absent"
    elif change == "nonfinite":
        run["episodes"][0]["scores"]["quality"] = float("nan")
    else:
        run["format"] = "recorded_levels"
    with pytest.raises(ValueError):
        summarize(run)


def test_aggregate_export_needs_no_inputs_endpoint_or_episode_files_and_preserves_existing_output(tmp_path):
    source = tmp_path / "run.json"
    source.write_text(json.dumps(record()), encoding="utf-8")
    out = tmp_path / "aggregate.json"
    assert main(["--run", str(tmp_path), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["selected"] == 3
    before = out.read_bytes()
    with pytest.raises(SystemExit):
        main(["--run", str(source), "--out", str(out)])
    assert out.read_bytes() == before
