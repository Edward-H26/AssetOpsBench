"""Actual MCP listings and paired driver checks using invented model replies."""

import asyncio
import json
import re

import pandas as pd
import pytest

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.frameworks.TwinFlow import episode_port, paired_pilot
from CausalDiagnosis.frameworks.TwinFlow.contract import declaration
from CausalDiagnosis.frameworks.TwinFlow.data import TwinFlowData
from CausalDiagnosis.frameworks.TwinFlow.server import build_server


def public():
    return {"task": {}, "knowledge": {}, "measurements": {
        "columns": ["A.Speed", "B.State"], "index": [0., 1.], "data": [[0., None], [1., None]]}}


def test_analysis_requires_exact_read_evidence_and_is_absent_from_raw_variant():
    async def run():
        app = build_server(public())
        tools = await app.list_tools()
        table = declaration().table({"twinflow": tools})
        assert table.tools["summarize_evidence"].role == "knowledge"
        assert table.tools["check_hypotheses"].role == "knowledge"
        async def call(tool, args):
            result = await app.call_tool(tool, args)
            return json.loads((result[0] if isinstance(result, tuple) else result)[0].text)
        assert "refused" in await call("summarize_evidence", {"evidence_id": "unread"})
        read = await call("read_measurements", {"columns": ["A.Speed", "B.State"]})
        identifier = read["observations"][0]["id"]
        summary = await call("summarize_evidence", {"evidence_id": identifier})
        assert summary["result"]["columns"]["A.Speed"]["change"] == 1
        hypotheses = [{"candidate_id": "rising", "claims": [{"evidence_id": identifier, "field": "A.Speed",
                         "metric": "change", "operator": "gt", "value": 0}]}]
        checks = await call("check_hypotheses", {"hypotheses": hypotheses})
        assert checks["result"]["hypotheses"][0]["verdict"] == "consistent"
        hypotheses[0]["claims"][0]["field"] = "A.PrivateFault"
        assert "refused" in await call("check_hypotheses", {"hypotheses": hypotheses})
        await call("submit_answer", {"answer": {"diagnoses": []}})
        assert "refused" in await call("summarize_evidence", {"evidence_id": identifier})
        raw = await build_server(public(), analysis_tools=False).list_tools()
        assert len(raw) == 5 and len(tools) == 9
        assert len(declaration(analysis_tools=False).table({"twinflow": raw}).tools) == 5
    asyncio.run(run())


def test_registered_predictions_precede_readings_and_keep_their_window():
    async def run():
        app = build_server(public())
        async def call(tool, args):
            result = await app.call_tool(tool, args)
            return json.loads((result[0] if isinstance(result, tuple) else result)[0].text)
        candidates = [{"candidate_id": name, "rationale": "A control prediction about net change.", "claims": [
            {"field": "A.Speed", "metric": "change", "operator": operator, "value": 0}]}
                      for name, operator in (("rise", "gt"), ("no_rise", "le"))]
        await call("get_task", {})
        plan = (await call("plan_evidence", {"hypotheses": candidates, "last_rows": 2}))["result"]
        assert plan["suggested_fields"][0]["field"] == "A.Speed"
        assert "refused" in await call("submit_answer", {"answer": {"diagnoses": []}})
        reading = await call("read_measurements", {"columns": ["A.Speed"], "last_rows": 1})
        wrong_window = reading["observations"][0]["id"]
        checked = (await call("check_planned_hypotheses", {"plan_id": plan["id"], "evidence_ids": [wrong_window]}))["result"]
        assert all(item["verdict"] == "undetermined" for item in checked["hypotheses"])
        assert "refused" in await call("plan_evidence", {"hypotheses": candidates, "last_rows": 2})
        reading = await call("read_measurements", {"columns": ["A.Speed"], "last_rows": 2})
        identifier = reading["observations"][0]["id"]
        checked = (await call("check_planned_hypotheses", {"plan_id": plan["id"], "evidence_ids": [identifier]}))["result"]
        assert [item["verdict"] for item in checked["hypotheses"]] == ["consistent", "contradicted"]
    asyncio.run(run())


def invented_data():
    data = TwinFlowData.__new__(TwinFlowData)
    data.cases = {"opaque": ("training", "private_scenario", 1)}
    data.partitions = {"dev": ["opaque"]}
    data.knowledge = {}
    data.manifest = {"revision": "invented", "scope": "invented", "files": []}
    measurements = pd.DataFrame({"A.Speed": [0., 1.]})
    labels = pd.DataFrame({"A.PrivateFault": [False, True]})
    data.frames = lambda split, name: (measurements, labels)
    return data


def reply(steps):
    return {"text": json.dumps({"why": "Check public predictions using read evidence.", "steps": steps})}


def test_shared_agent_can_check_predictions_using_identifiers_from_an_earlier_read(monkeypatch, tmp_path):
    from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: invented_data())
    messages_seen = []
    async def ask(messages, **kwargs):
        messages_seen.extend(messages)
        if len(messages_seen) == 1:
            return reply([{"tool": "get_task"}, {"tool": "read_measurements", "args": {"columns": ["A.Speed"]}}])
        identifier = re.search(r"evidence/table/[a-f0-9]{64}", messages[0]["content"])[0]
        return reply([{"tool": "summarize_evidence", "args": {"evidence_id": identifier}},
                      {"tool": "check_hypotheses", "args": {"hypotheses": [{"candidate_id": "rising", "claims": [
                          {"evidence_id": identifier, "field": "A.Speed", "metric": "change", "operator": "gt", "value": 0}]}]}},
                      {"tool": "submit_answer", "args": {"answer": {"diagnoses": []}}}])
    run = asyncio.run(run_dataset(discover()["twinflow"], {"root": tmp_path}, "dev", tmp_path / "run",
                                 ask=ask, max_turns=2, settings={"backend": "invented"}))
    assert run["status"] == "completed" and run["episodes"][0]["scores"]["exact_match"] is False
    assert "PrivateFault" not in json.dumps(messages_seen) and "private_scenario" not in json.dumps(messages_seen)
    episode = json.loads((tmp_path / "run/episode_00000/episode.json").read_text())
    assert episode["board"]["knowledge"]["check_hypotheses"][0]["result"]["hypotheses"][0]["verdict"] == "consistent"


def test_shared_agent_follows_a_registered_suggestion_then_checks_its_predictions(monkeypatch, tmp_path):
    from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: invented_data())
    count = 0
    async def ask(messages, **kwargs):
        nonlocal count
        count += 1
        text = messages[0]["content"]
        if count == 1:
            candidates = [{"candidate_id": name, "rationale": "An invented candidate prediction.", "claims": [
                {"field": "A.Speed", "metric": "change", "operator": operator, "value": 0}]}
                          for name, operator in (("rise", "gt"), ("no_rise", "le"))]
            return reply([{"tool": "get_task"}, {"tool": "plan_evidence", "args": {"hypotheses": candidates, "last_rows": 2}}])
        plan_id = re.search(r"analysis/read_plan/[a-f0-9]{64}", text)[0]
        if count == 2:
            field = re.search(r'"suggested_fields"\s*:\s*\[\s*\{\s*"field"\s*:\s*"([^"]+)"', text)[1]
            return reply([{"tool": "read_measurements", "args": {"columns": [field], "last_rows": 2}}])
        evidence_id = re.search(r"evidence/table/[a-f0-9]{64}", text)[0]
        return reply([{"tool": "check_planned_hypotheses", "args": {"plan_id": plan_id, "evidence_ids": [evidence_id]}},
                      {"tool": "submit_answer", "args": {"answer": {"diagnoses": []}}}])
    run = asyncio.run(run_dataset(discover()["twinflow"], {"root": tmp_path}, "dev", tmp_path / "run",
                                 ask=ask, max_turns=3, settings={"backend": "invented"}))
    assert run["status"] == "completed" and run["episodes"][0]["model_calls"] == 3
    assert run["episodes"][0]["scores"]["exact_match"] is False
    episode = json.loads((tmp_path / "run/episode_00000/episode.json").read_text())
    checked = episode["board"]["knowledge"]["check_planned_hypotheses"][0]["result"]
    assert [item["verdict"] for item in checked["hypotheses"]] == ["consistent", "contradicted"]


def test_paired_driver_uses_same_cases_and_limits_and_distinguishes_unrun_preparation(monkeypatch, tmp_path):
    monkeypatch.setattr(episode_port, "TwinFlowData", lambda root: invented_data())
    out = tmp_path / "paired"
    descriptor, inputs, protocol = paired_pilot.prepare(tmp_path, out, max_turns=1)
    assert protocol["status"] == "prepared" and protocol["preparation_model_calls"] == 0
    assert not (out / "comparison.json").exists()
    async def ask(messages, **kwargs):
        return reply([{"tool": "get_task"}, {"tool": "read_measurements", "args": {"columns": ["A.Speed"]}},
                      {"tool": "submit_answer", "args": {"answer": {"diagnoses": []}}}])
    report = asyncio.run(paired_pilot.run_pair(descriptor, inputs, out, protocol, ask))
    assert report["status"] == "completed" and report["model_calls"] == 2
    raw = json.loads((out / "raw_only/run.json").read_text())
    assisted = json.loads((out / "hypothesis_tools/run.json").read_text())
    assert raw["case_ids"] == assisted["case_ids"] == protocol["case_ids"]
    assert raw["max_turns"] == assisted["max_turns"] == 1
    assert raw["inputs"]["analysis_tools"] is False and assisted["inputs"]["analysis_tools"] is True
    assert "case_ids" not in report and "private_scenario" not in json.dumps(report)
