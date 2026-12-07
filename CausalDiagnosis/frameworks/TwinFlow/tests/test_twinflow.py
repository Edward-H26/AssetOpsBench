"""Invented records verify semantics and boundaries, not real diagnosis quality."""

import asyncio
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.frameworks.TwinFlow.data import answer_pairs, check_frames, event_ends, fault_labels, score
from CausalDiagnosis.frameworks.TwinFlow.server import build_server


def test_labels_match_upstream_damping_and_missing_rules():
    frame = pd.DataFrame({"A.IncreasedDampingFault": [0, .1, .2, 0], "B.MotorFault": [0, 1, 1, 1]})
    labels = fault_labels(frame, "AMR_30pct_faults")
    assert labels.iloc[:, 0].tolist() == [False, False, True, False]
    assert event_ends(labels) == [2, 3]
    assert fault_labels(frame, "new_unknown_scenario").iloc[1, 0]
    frame.iloc[0, 0] = float("nan")
    with pytest.raises(ValueError, match="missing fault"):
        fault_labels(frame, "AMR_30pct_faults")


def test_simultaneous_endpoints_are_deduplicated_and_final_segment_is_retained():
    labels = pd.DataFrame({"A.F": [True, True, False, True], "B.G": [False, True, False, True]})
    assert event_ends(labels) == [1, 3]


def test_frames_refuse_label_join_misalignment_and_duplicate_time():
    measurements = pd.DataFrame({"A.Speed": [1., None]}, index=[0., 1.])
    faults = pd.DataFrame({"A.Fault": [0, 1]}, index=[0., 1.])
    check_frames(measurements, faults)
    with pytest.raises(ValueError, match="aligned"):
        check_frames(measurements, faults.set_axis([1., 2.]))
    with pytest.raises(ValueError, match="overlap"):
        check_frames(faults, faults)
    with pytest.raises(ValueError, match="unique"):
        check_frames(measurements.set_axis([0., 0.]), faults.set_axis([0., 0.]))


def test_pair_scoring_retains_nested_components_and_penalizes_extra_guesses():
    target = {("AMR_1.AMP", "MotorFault"), ("CC_2", "MotorFault")}
    answer = {"diagnoses": [{"component": "AMR_1.AMP", "fault_type": "MotorFault"},
                            {"component": "wrong", "fault_type": "MotorFault"}]}
    assert score(answer, target) == {"structure_ok": True, "exact_match": False,
                                     "pair_precision": .5, "pair_recall": .5}
    assert score(None, target)["exact_match"] is False
    answer["diagnoses"].append(answer["diagnoses"][0])
    with pytest.raises(ValueError, match="duplicate"):
        answer_pairs(answer)


def test_server_requires_measurements_but_never_checks_private_correctness():
    public = {"task": {"question": "diagnose"}, "knowledge": {"possible": "F"},
              "measurements": {"columns": ["A.Speed"], "index": [0., 1.], "data": [[None], [2.]]}}

    async def call():
        app = build_server(public)
        async def request(name, args):
            result = await app.call_tool(name, args)
            # FastMCP returns content and structured content for typed dictionary outputs.
            content = result[0] if isinstance(result, tuple) else result
            return json.loads(content[0].text)
        wrong = {"diagnoses": [{"component": "invented", "fault_type": "wrong"}]}
        assert "refused" in await request("submit_answer", {"answer": wrong})
        assert "refused" in await request("read_measurements", {"columns": ["A.Fault"]})
        result = await request("read_measurements", {"columns": ["A.Speed"], "last_rows": 2})
        assert result["result"]["values"] == [[None], [2.]]
        accepted = await request("submit_answer", {"answer": wrong})
        assert accepted == {"result": {"accepted": True}, "status": {"over": True}}
        assert "refused" in await request("submit_answer", {"answer": wrong})
    asyncio.run(call())


def test_registry_finds_port_and_fingerprints_manifest():
    descriptor = discover()["twinflow"]
    assert descriptor.inputs == ("root",)
    identity = descriptor.source_identity()
    assert "CausalDiagnosis/datasets/twinflow/source.json" in identity
    assert "CausalDiagnosis/datasets/twinflow/split.json" in identity
    with pytest.raises(ValueError, match="missing input"):
        descriptor.load({"root": "nonexistent-twinflow-input"})


def test_public_projection_excludes_future_rows_and_private_targets(tmp_path):
    from CausalDiagnosis.frameworks.TwinFlow.data import TwinFlowData
    from CausalDiagnosis.frameworks.TwinFlow.episode_port import TwinFlowPort
    data = TwinFlowData.__new__(TwinFlowData)
    measurements = pd.DataFrame({"A.Speed": list(range(100))}, index=list(range(100)))
    labels = pd.DataFrame({"A.MotorFault": [False] * 99 + [True]})
    data.cases, data.knowledge = {"opaque": ("test", "private_scenario", 70)}, {"possible": "MotorFault"}
    data.frames = lambda split, name: (measurements, labels)
    public = data.public("opaque")
    assert public["measurements"]["index"] == list(range(7, 71))
    assert "private_scenario" not in json.dumps(public)
    assert "targets" not in public and "faults" not in public
    port = TwinFlowPort.__new__(TwinFlowPort)
    port.data = data
    launcher = port.launch("opaque", tmp_path, {"budget": None, "max_tool_calls": None})
    assert "private_scenario" not in launcher and "faults.parquet" not in launcher
    assert set(json.loads((tmp_path / "public.json").read_text())) == {"case_id", "knowledge", "measurements", "task"}


def test_partition_and_budget_contracts():
    from CausalDiagnosis.frameworks.TwinFlow.episode_port import TwinFlowPort
    port = TwinFlowPort.__new__(TwinFlowPort)
    port.data = SimpleNamespace(partitions={"training": ["a"], "test": ["b"]}, cases={"a": (), "b": ()})
    assert port.case_ids("training") == ["a"]
    assert port.case_ids("test") == ["b"]
    with pytest.raises(ValueError, match="unknown split"):
        port.case_ids("dev")
    with pytest.raises(ValueError, match="budget"):
        port.task("a", {"budget": 1})


def test_sorting_moves_measurements_and_labels_together(monkeypatch, tmp_path):
    from CausalDiagnosis.frameworks.TwinFlow.data import TwinFlowData
    data = TwinFlowData.__new__(TwinFlowData)
    data.root, data._cache = tmp_path, None
    measurements = pd.DataFrame({"A.Speed": [20., 0., 10.]}, index=[2., 0., 1.])
    faults = pd.DataFrame({"A.Fault": [1, 0, 1]}, index=[2., 0., 1.])
    monkeypatch.setattr(pd, "read_parquet", lambda path: measurements if path.name == "measurements.parquet" else faults)
    served, labels = data.frames("test", "AMR_30pct_faults")
    assert served.index.tolist() == [0., 1., 2.]
    assert served["A.Speed"].tolist() == [0., 10., 20.]
    assert labels["A.Fault"].tolist() == [False, True, True]


def test_source_verification_rejects_changed_files(monkeypatch, tmp_path):
    import hashlib
    from CausalDiagnosis.datasets.twinflow import download_and_build as download
    expected = b"pinned input"
    manifest = tmp_path / "source.json"
    manifest.write_text(json.dumps({"files": [{"path": "input", "sha256": hashlib.sha256(expected).hexdigest()}]}))
    monkeypatch.setattr(download, "MANIFEST", manifest)
    (tmp_path / "input").write_bytes(expected)
    assert download.verify(tmp_path)["files"]
    (tmp_path / "input").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed pinned"):
        download.verify(tmp_path)


def test_development_partition_is_scenario_disjoint_and_source_bound(monkeypatch, tmp_path):
    from CausalDiagnosis.frameworks.TwinFlow import data
    manifest = json.loads(data.SPLIT_FILE.read_text())
    split = data.read_split(manifest["source_revision"])
    assert not set(split["train"]) & set(split["dev"])
    assert len(split["train"]) == 6 and len(split["dev"]) == 3
    assert all(name.endswith("_rep_3") for name in split["dev"])
    with pytest.raises(ValueError, match="source revision"):
        data.read_split("changed-source")
    manifest["dev"].append(manifest["train"][0])
    path = tmp_path / "split.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setattr(data, "SPLIT_FILE", path)
    with pytest.raises(ValueError, match="partition"):
        data.read_split(manifest["source_revision"])


def test_public_discovery_paginates_and_different_measurement_reads_have_distinct_ids():
    public = {"task": {}, "knowledge": {"component_type_knowledge": {"A": {"possible": "Fault"}}},
              "measurements": {"columns": ["A.Speed", "B.State"], "index": [0., 1.], "data": [[None, False], [2., "Idle"]]}}
    async def run():
        app = build_server(public)
        async def call(tool, args):
            result = await app.call_tool(tool, args)
            return json.loads((result[0] if isinstance(result, tuple) else result)[0].text)
        page = await call("list_signals", {"limit": 1})
        assert page["result"] == ["A.Speed"] and page["next_offset"] == 1 and page["total"] == 2
        page = await call("list_signals", {"limit": 1, "offset": 1})
        assert page["result"] == ["B.State"] and page["next_offset"] is None
        assert "refused" in await call("list_signals", {"limit": 0})
        assert (await call("read_knowledge", {"component_type": "A"}))["result"]["definition"] == {"possible": "Fault"}
        assert "refused" in await call("read_knowledge", {"component_type": "unknown"})
        first = await call("read_measurements", {"columns": ["A.Speed"]})
        second = await call("read_measurements", {"columns": ["B.State"]})
        repeated = await call("read_measurements", {"columns": ["A.Speed"]})
        assert first["observations"][0]["id"] != second["observations"][0]["id"]
        assert first["observations"] == repeated["observations"]
    asyncio.run(run())


def test_shared_agent_runs_the_new_port_and_keeps_completion_separate_from_quality(monkeypatch, tmp_path):
    from CausalDiagnosis.frameworks.TwinFlow import episode_port
    from CausalDiagnosis.frameworks.TwinFlow.data import TwinFlowData
    from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset
    data = TwinFlowData.__new__(TwinFlowData)
    data.cases = {"opaque": ("test", "private_scenario", 1)}
    data.partitions = {"test": ["opaque"]}
    data.knowledge = {"public": "component definitions"}
    data.manifest = {"revision": "invented", "scope": "invented", "files": []}
    measurements = pd.DataFrame({"A.Speed": [0., 1.]})
    labels = pd.DataFrame({"A.PrivateFault": [False, True]})
    data.frames = lambda split, scenario: (measurements, labels)
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: data)
    prompts = []
    async def ask(messages, **kwargs):
        prompts.extend(messages)
        return {"text": json.dumps({"why": "Read evidence and submit a test answer.", "steps": [
            {"tool": "get_task"}, {"tool": "read_measurements", "args": {"columns": ["A.Speed"]}},
            {"tool": "submit_answer", "args": {"answer": {"diagnoses": []}}}]})}
    result = asyncio.run(run_dataset(discover()["twinflow"], {"root": tmp_path}, "test", tmp_path / "run",
                                    ask=ask, max_turns=1, settings={"backend": "invented"}))
    assert result["status"] == "completed"
    assert result["episodes"][0]["scores"]["exact_match"] is False
    assert "PrivateFault" not in json.dumps(prompts) and "private_scenario" not in json.dumps(prompts)
