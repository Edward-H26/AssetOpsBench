"""Paired failure accounting preserves requests, missing scores and the original error."""

import asyncio
import json
from pathlib import Path

import pytest

from CausalDiagnosis.frameworks.TwinFlow import episode_port, paired_pilot
from .test_hypothesis_tools import invented_data


def record(cases, *, status, rows):
    return {"format": "declared_episode_run", "dataset": "invented", "kind": "recorded_diagnosis",
            "subset": "dev", "status": status, "case_ids": cases, "publication": "aggregate_only", "episodes": rows}


def row(case, score, calls):
    return {"case_id": case, "end": "finish", "model_calls": calls,
            "scores": {"exact_match": score, "semantic_quality": None}}


def write_variant(folder, data, call_counts):
    folder = Path(folder)
    folder.mkdir()
    (folder / "run.json").write_text(json.dumps(data))
    for index, count in enumerate(call_counts):
        episode = folder / f"episode_{index:05d}"
        episode.mkdir()
        (episode / "llm_calls.json").write_text(json.dumps([{"text": "local request content"}] * count))


def test_failed_second_variant_keeps_its_partial_requests_and_unscored_denominator(monkeypatch, tmp_path):
    data = invented_data()
    data.cases["second"] = data.cases["opaque"]
    data.partitions["dev"].append("second")
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: data)
    descriptor, inputs, protocol = paired_pilot.prepare(tmp_path, tmp_path / "pair", max_turns=8)
    cases = protocol["case_ids"]
    async def fake_run(selected_descriptor, selected_inputs, subset, out, **kwargs):
        if Path(out).name == "raw_only":
            write_variant(out, record(cases, status="completed", rows=[row(case, False, 1) for case in cases]), [1, 1])
        else:
            write_variant(out, record(cases, status="failed", rows=[row(cases[0], True, 2)]), [2, 3])
            raise RuntimeError("private failure detail")
    monkeypatch.setattr(paired_pilot, "run_dataset", fake_run)
    with pytest.raises(RuntimeError, match="private failure detail"):
        asyncio.run(paired_pilot.run_pair(descriptor, inputs, tmp_path / "pair", protocol, None))
    report = json.loads((tmp_path / "pair/comparison.json").read_text())
    assert report["status"] == "failed" and report["selected"] == 2
    assert report["model_calls"] == 7 and report["model_calls_complete"] is False
    failed = report["variants"]["hypothesis_tools"]
    assert failed["recorded"] == 1 and failed["unrecorded"] == 1 and failed["model_calls"] == 5
    assert report["paired_metrics"]["exact_match"] == {"paired_observed": 1, "missing": 1, "mean_difference": 1.0}
    assert report["paired_metrics"]["semantic_quality"]["mean_difference"] is None
    assert "private failure" not in json.dumps(report) and "local request content" not in json.dumps(report)


def test_failure_before_any_variant_run_retains_both_expected_groups(monkeypatch, tmp_path):
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: invented_data())
    descriptor, inputs, protocol = paired_pilot.prepare(tmp_path, tmp_path / "pair", max_turns=1)
    async def fail(*args, **kwargs):
        raise ValueError("preflight failed")
    monkeypatch.setattr(paired_pilot, "run_dataset", fail)
    with pytest.raises(ValueError, match="preflight failed"):
        asyncio.run(paired_pilot.run_pair(descriptor, inputs, tmp_path / "pair", protocol, None))
    report = json.loads((tmp_path / "pair/comparison.json").read_text())
    assert set(report["variants"]) == set(report["expected_variants"])
    assert all(item["status"] == "not_started" and item["unrecorded"] == 1 for item in report["variants"].values())
    assert report["paired_metrics"] == {} and report["model_calls"] == 0


def test_nonmatching_case_records_are_not_accepted_as_a_paired_result(tmp_path):
    write_variant(tmp_path / "run", record(["other"], status="completed", rows=[]), [])
    with pytest.raises(ValueError, match="case selection"):
        paired_pilot.collect_variant(tmp_path / "run", ["selected"])


def test_null_pair_scores_stay_missing_instead_of_becoming_zero():
    raw = {"a": row("a", True, 1), "b": row("b", False, 1)}
    assisted = {"a": row("a", None, 1)}
    report = paired_pilot.paired_scores(raw, assisted, ["a", "b"])
    assert report["exact_match"] == {"paired_observed": 0, "missing": 2, "mean_difference": None}


def test_malformed_partial_aggregate_does_not_mask_the_model_run_error(monkeypatch, tmp_path):
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: invented_data())
    descriptor, inputs, protocol = paired_pilot.prepare(tmp_path, tmp_path / "pair", max_turns=1)
    async def fail(selected_descriptor, selected_inputs, subset, out, **kwargs):
        broken = row(protocol["case_ids"][0], True, 1)
        broken["scores"] = ["malformed private content"]
        write_variant(out, record(protocol["case_ids"], status="failed", rows=[broken]), [1])
        raise RuntimeError("original model run error")
    monkeypatch.setattr(paired_pilot, "run_dataset", fail)
    with pytest.raises(RuntimeError, match="original model run error"):
        asyncio.run(paired_pilot.run_pair(descriptor, inputs, tmp_path / "pair", protocol, None))
    report = json.loads((tmp_path / "pair/comparison.json").read_text())
    assert report["status"] == "failed" and report["model_calls_complete"] is False
    assert "raw_only" in report["collection_errors"]
    assert "malformed private content" not in json.dumps(report)
