"""The handoff on a guided row without the CausalDiagnosis MCP, through the driver (sub_agent_runtime.Runtime.guided): a request of
the TaskAgent carries the environment's reading of the situation, the orders follow the recorded diagnosis under the guards of
the runtime, and each port adds its diagnosis step and its order step, with a scripted stand-in for the model. No network, no model."""
import csv
import importlib.util
import json
from pathlib import Path

import pytest

from CausalDiagnosis.utils.json_files import read_json
from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path

if not Path(default_facts_path()).exists():
    pytest.skip("no data file in this clone, as ASSETS_WITHOUT_DATA=1 states", allow_module_level=True)
if importlib.util.find_spec("mcp") is None:
    pytest.skip("needs the mcp package", allow_module_level=True)

from CausalDiagnosis.experiments.episode_runners import run_episodes
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.tests.scripted_endpoint import REVIEW_OK, ScriptedEndpoint, finish, step  # noqa: E402
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import sub_agent_runtime  # noqa: E402
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper.tests.test_plan_execute_paper import VALID, plan  # noqa: E402

MODEL = "granite-stand-in"
CITED = "obs/2025-12-31T23:59:00/TS1_Temperature_C_1Hz"
DIAGNOSIS = f"cooler=3, valve=100, pump=0, accumulator=130, evidence_ids={CITED}"
# an order as a model embellishes it: the runtime sends it with the arguments of its request (Runtime.held_order)
ORDER = json.dumps({"description": "Fix the cooler", "asset_num": "hyd_1_cooler", "site_id": "MAIN", "priority": 1, "work_type": "CM",
                    "wonum": "WO-12345", "aob_source": {"agent": "Diagnosis"}})
HEALTHY_ORDER = json.dumps({"description": "Repair the valve", "asset_num": "hyd_1_valve", "site_id": "MAIN", "priority": 2, "work_type": "CM"})


def _history_args():
    from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import default_sensor_groups

    sensors = list(map(get_profile("hyd_1").field_name, default_sensor_groups()["tier1"]))
    return json.dumps({"site_name": "MAIN", "asset_id": "hyd_1", "sensors": sensors, "limit": 5})


def _play(tmp_path, monkeypatch, script, agent):
    monkeypatch.setenv("API_KEY", "stand-in-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.delenv("CD_GUIDED_NO_MCP", raising=False)
    with ScriptedEndpoint(script, model=MODEL) as ep:
        run_episodes.main(["--config", "base", "--no-diagnostics", "--agent", agent, "--model", MODEL, "--base-url", ep.base_url,
                           "--seeds", "1", "--no-grade", "--out", str(tmp_path / "out")])
    run_dir = next(p for p in (tmp_path / "out").iterdir() if p.is_dir())
    with open(run_dir / "scores.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return run_dir, rows, ep


def _calls(run_dir):
    return [(t["agent"], t["tool"], t["error"] is None, t.get("guard")) for t in read_json(run_dir / "seed000000" / "trajectory.json")]


def test_agent_as_tool_diagnoses_from_the_situation_and_orders_what_the_diagnosis_calls_for(tmp_path, monkeypatch):
    script = [*step("I need the telemetry.", "IoTAgent", "request=read the recorded rows of hyd_1 at site MAIN"),
              *step("I need the history.", "history", _history_args()), *finish("The rows are read"), REVIEW_OK,
              *step("I need the diagnosis recorded.", "TaskAgent", "request=record the diagnosis"),
              *step("I submit the diagnosis.", "submit_diagnosis", DIAGNOSIS), *finish("The diagnosis is submitted"), REVIEW_OK,
              *step("I need an order on the valve.", "WOAgent", "request=create a work order on the valve"),
              *step("I order the valve.", "generate_work_order", HEALTHY_ORDER), *finish("The order was refused"), REVIEW_OK,
              *finish("The cooler is at level 3"), REVIEW_OK,
              *step("I order the cooler.", "generate_work_order", ORDER), *finish("The order is created"), REVIEW_OK]
    run_dir, rows, ep = _play(tmp_path, monkeypatch, script, "agent_as_tool")
    print(rows[0]["error"], rows[0]["end_reason"], _calls(run_dir), len(ep.script))
    assert rows[0]["error"] == "", rows[0]
    calls = _calls(run_dir)
    assert ("situation_handoff", "explain_situation", True, None) in calls
    assert ("TaskAgent", "submit_diagnosis", True, None) in calls
    assert ("WOAgent", "generate_work_order", False, sub_agent_runtime.ORDER_GUARD) in calls  # the valve is healthy in the diagnosis
    assert ("WOAgent", "generate_work_order", True, None) in calls  # the order step of the run orders the cooler
    calls_of = lambda agent: [c["prompt"] for c in read_json(run_dir / "seed000000" / "llm_calls.json") if c.get("agent") == agent]
    assert any(sub_agent_runtime.FULL_READ in p for p in calls_of("IoTAgent"))
    prompts = calls_of("TaskAgent")
    assert any(sub_agent_runtime.SITUATION_INTRO in p and "Action Input of submit_diagnosis: cooler=" in p for p in prompts)
    log = read_json(run_dir / "seed000000" / "hidden" / "log.json")
    assert [e["component"] for e in log if e["event"] == "work_order_created"] == ["cooler"]


def test_plan_execute_adds_the_diagnosis_step_from_the_situation_before_its_work_order_step(tmp_path, monkeypatch):
    plan_text = plan(("Read the recorded rows of hyd_1 at site MAIN.", "IoT Data Download", "None"),
                     ("Create the work orders that restore the unit.", "Work Order Management", "#S1"))
    script = [plan_text, VALID,
              *step("I need the history.", "history", _history_args()), *finish("The rows are read"), REVIEW_OK,
              # the step the runner adds before the work order step: the TaskAgent with the situation
              *step("I submit the diagnosis.", "submit_diagnosis", DIAGNOSIS), *finish("The diagnosis is submitted"), REVIEW_OK,
              *step("I order the valve.", "generate_work_order", HEALTHY_ORDER),
              *step("I order the cooler.", "generate_work_order", ORDER), *finish("The order is created"), REVIEW_OK,
              "The cooler was at level 3 and one work order restores it.\n(END OF RESPONSE)"]
    run_dir, rows, ep = _play(tmp_path, monkeypatch, script, "plan_execute")
    print(rows[0]["error"], rows[0]["end_reason"], _calls(run_dir), len(ep.script))
    assert rows[0]["error"] == "", rows[0]
    # the added step asks the situation twice: once for whether a row is read (reading_request), once for the request of the TaskAgent
    assert _calls(run_dir) == [("IoTAgent", "history", True, None), ("situation_handoff", "explain_situation", True, None),
                               ("situation_handoff", "explain_situation", True, None), ("TaskAgent", "submit_diagnosis", True, None),
                               ("WOAgent", "generate_work_order", False, sub_agent_runtime.ORDER_GUARD),
                               ("WOAgent", "generate_work_order", True, None)]
    record = read_json(run_dir / "seed000000" / "plan_execute_trajectory.json")
    added = [h for h in record["history"] if h.get("added")]
    assert [h["task_description"] for h in added] == [sub_agent_runtime.GUIDED_DIAGNOSIS_STEP]
    requests = [a["request"] for a in record["step_agents"]]
    assert sub_agent_runtime.FULL_READ in requests[0]
    assert sub_agent_runtime.SITUATION_INTRO in requests[1] and "Action Input of submit_diagnosis: cooler=" in requests[1]
    assert "hyd_1_cooler" in requests[2] and "names 1 faulty component(s)" in requests[2]  # the orders of the recorded diagnosis
    log = read_json(run_dir / "seed000000" / "hidden" / "log.json")
    assert [e["component"] for e in log if e["event"] == "work_order_created"] == ["cooler"]
    sent = [t for t in read_json(run_dir / "seed000000" / "trajectory.json") if t["tool"] == "generate_work_order" and t["error"] is None]
    assert sent[0]["tool_args"]["priority"] == 2 and sent[0]["agent_args"]["wonum"] == "WO-12345"
    assert rows[0]["end_reason"] == "finish" and ep.script == []
