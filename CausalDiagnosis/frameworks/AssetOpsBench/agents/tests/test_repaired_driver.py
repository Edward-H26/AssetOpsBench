"""The repaired variant of the two paper-era agents through the driver (--repaired), over AssetOpsBench's servers behind the metering
layer with a scripted stand-in for SGLang's completion routes. Each repair plays beside its control, the same replies of the model
without the switch, and a run of the variant carries its name in run.json, in scores.csv and in the name of its folder, so that no
grid line and no line of the leaderboard takes it for the agent as released. No network, no model."""
import json

import pytest

from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests.test_plan_execute_driver import END_TASK, MODEL, PORTS, SCRIPT, _play, _script
from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests.test_agent_as_tool_driver import _history_args
from CausalDiagnosis.evaluation.result_tables import leaderboard
from CausalDiagnosis.evaluation.result_tables.tests.test_leaderboard import _as_run, _main_row
from CausalDiagnosis.experiments.cluster_runs import pending_grid_lines
from CausalDiagnosis.experiments.episode_runners import run_episodes
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.react_tool_adapter import one_line
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.tests.scripted_endpoint import REVIEW_OK, finish, step
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.text_completion_route import PAPER_DECODING
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper import workflow
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper.tests.test_plan_execute_paper import VALID, plan
from CausalDiagnosis.utils.json_files import read_json

ROW = ["--config", "base", "--no-diagnostics"]
BOTH = pytest.mark.parametrize("flags", [["--repaired"], []], ids=["repaired", "control: as released"])
END = ("end the task with the summary no repair was made", "TaskAgent", "TaskAgent", [("I need to end the task.", END_TASK, "summary=no repair was made")], None)
END_STEP = ("End the task with the summary no repair was made.", "TaskAgent")


def _calls(run_dir):
    return read_json(run_dir / "seed000000" / "trajectory.json")


@BOTH
@pytest.mark.parametrize("agent", PORTS)
def test_a_list_in_brackets_reaches_the_tool_as_the_list(tmp_path, monkeypatch, agent, flags):
    """A list for an array field, the sensors of history, and one for the evidence of a diagnosis: the variant calls both tools with
    the items, and the engine as released calls neither."""
    asked = json.loads(_history_args())
    evidence = ["obs/1/a", "obs/1/b"]
    tasks = [("read the history", "IoTAgent", "IoT Data Download",
              [("I need the history.", "history", f"site_name={asked['site_name']}, asset_id={asked['asset_id']}, sensors={json.dumps(asked['sensors'])}, limit=5")],
              "The history is read"),
             ("submit the diagnosis", "TaskAgent", "TaskAgent",
              [("I submit the diagnosis.", "submit_diagnosis", f"cooler=3, valve=100, pump=0, accumulator=130, evidence_ids={json.dumps(evidence)}")],
              "The diagnosis is submitted"), END]
    run_dir, rows, _, _ = _play(tmp_path, monkeypatch, _script(agent, tasks), [*ROW, *flags], agent)
    calls = {call["tool"]: call["tool_args"] for call in _calls(run_dir)}
    assert rows[0]["error"] == "" and rows[0]["end_reason"] == "finish", rows[0]
    if flags:
        assert list(calls) == ["history", "submit_diagnosis", "finish"]
        assert calls["history"]["sensors"] == asked["sensors"] and calls["submit_diagnosis"]["evidence_ids"] in (evidence, ",".join(evidence))
    else:
        assert list(calls) == ["finish"]


@BOTH
def test_the_planner_alone_may_write_past_the_papers_limit(tmp_path, monkeypatch, flags):
    _, rows, meta, ep = _play(tmp_path, monkeypatch, SCRIPT, [*ROW, *flags])
    limit = PAPER_DECODING["max_tokens"]
    planner, *others = [body["max_tokens"] for body in ep.completions()]
    assert rows[0]["error"] == "" and set(others) == {limit}
    assert planner == (workflow.REPAIRED_PLAN_TOKENS if flags else limit)
    assert meta["plan_execute"].get("plan_max_tokens") == (planner if flags else None)


@BOTH
def test_a_plan_with_an_agent_line_without_its_number_is_read_whole(tmp_path, monkeypatch, flags):
    written = plan(("List the IoT sites.", "IoT Data Download", "None"), ("List the IoT sites again.", "IoT Data Download", "None"), (*END_STEP, "None"))
    written = written.replace("#Agent2:", "#Agent:")
    sites = [*step("I need the sites.", "sites", "{}"), *finish("The sites are MAIN"), REVIEW_OK]
    script = [written, VALID, *sites, *sites, *step("I need to end the task.", END_TASK, "summary=no repair was made")]
    run_dir, rows, _, _ = _play(tmp_path, monkeypatch, script, [*ROW, *flags])
    record = read_json(run_dir / "seed000000" / "plan_execute_trajectory.json")
    assert record["plan"] == written
    if flags:
        assert record["plan_steps"] == 3 and [(c["agent"], c["tool"]) for c in _calls(run_dir)] == [
            ("IoTAgent", "sites"), ("IoTAgent", "sites"), ("TaskAgent", "finish")] and rows[0]["end_reason"] == "finish"
    else:
        assert record["plan_steps"] == 2 and "finish" not in [c["tool"] for c in _calls(run_dir)]


def _second_request(tmp_path, monkeypatch, flags, answer, dependency):
    """(the request of the second step, the records of the calls) of a plan whose first step calls sites and answers answer."""
    script = [plan(("List the IoT sites.", "IoT Data Download", "None"), (*END_STEP, dependency)), VALID,
              *step("I need the sites.", "sites", "{}"), *finish(answer), REVIEW_OK, *step("I need to end the task.", END_TASK, "summary=no repair was made")]
    run_dir, rows, _, _ = _play(tmp_path, monkeypatch, script, [*ROW, *flags])
    calls = _calls(run_dir)
    assert rows[0]["error"] == "" and [c["tool"] for c in calls] == ["sites", "finish"], rows[0]
    return calls[1]["task"], calls


@BOTH
def test_an_answer_after_the_label_reaches_the_step_that_depends_on_it(tmp_path, monkeypatch, flags):
    request, _ = _second_request(tmp_path, monkeypatch, flags, f"{workflow.ANSWER_LABEL} the plant has one site", "#S1")
    assert "Context:" in request and ("the plant has one site" in request) == bool(flags) and workflow.ANSWER_LABEL not in request


@BOTH
def test_a_step_is_shown_the_tool_results_of_the_steps_before_it(tmp_path, monkeypatch, flags):
    request, calls = _second_request(tmp_path, monkeypatch, flags, "The plant has one site", "None")
    assert (f"Context:\nThe plant has one site\n{one_line(calls[0]['response'])}\n" in request) == bool(flags) == ("Context:" in request)


@BOTH
@pytest.mark.parametrize("agent", PORTS)
def test_a_run_of_the_variant_carries_its_name(tmp_path, monkeypatch, agent, flags):
    run_dir, rows, meta, _ = _play(tmp_path, monkeypatch, _script(agent, [END]), [*ROW, *flags], agent)
    label = f"{agent}_repaired_{MODEL}" if flags else f"{agent}_{MODEL}"
    assert meta["agent"] == agent and meta["agent_label"] == rows[0]["agent"] == label and run_dir.name.startswith(f"base_{label}_")
    for block in (meta, meta[agent], meta["limits"]):
        assert block.get("repaired", False) is bool(flags)


def test_the_switch_is_refused_for_any_other_agent(tmp_path):
    for agent in set(run_episodes.AGENTS) - set(PORTS):
        with pytest.raises(SystemExit, match="--repaired names a variant of"):
            run_episodes.main([*ROW, "--agent", agent, "--repaired", "--out", str(tmp_path)])
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("agent", PORTS)
def test_a_run_of_the_variant_covers_its_own_grid_line_alone(agent):
    released, repaired = (pending_grid_lines.expected(f"--config base --agent {agent}{flag}") for flag in ("", " --repaired"))
    assert {key for key in released if released[key] != repaired[key]} == {"repaired"}
    assert pending_grid_lines.observed({}, "repaired") is False and pending_grid_lines.observed({"repaired": True}, "repaired") is True


@pytest.mark.parametrize("agent", PORTS)
def test_the_leaderboard_leaves_a_run_of_the_variant_out(agent):
    run = _as_run(_main_row(0, agent=run_episodes.agent_label_of(agent, "m", repaired=True)))
    assert leaderboard.classify(run) is None and leaderboard.left_out(run, {}, [], {}) == leaderboard.REPAIRED
    released = _as_run(_main_row(0, agent=run_episodes.agent_label_of(agent, "m")))
    assert leaderboard.classify(released) is not None
