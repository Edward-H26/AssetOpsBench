"""The ranking that a request of the TaskAgent carries on a run with the CausalDiagnosis MCP (sub_agent_runtime.Runtime.with_ranking),
and the diagnosis step that Plan-Execute adds on such a run before a work order step or the summary when no diagnosis was recorded
(Plan_Execute_Paper.runner.PlanExecutePaperRunner.diagnosis_step). Every other run keeps its requests and its plan as they are."""
import json

import pytest

from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import sub_agent_registry, sub_agent_runtime
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper import runner as runner_module, workflow

RANKING = {"message": "top (alpha 3, beta 0) at 0.6", "candidates": [
    {"rank": 1, "combination": {"alpha": 3, "beta": 0}, "probability": 0.6, "evidence_ids": ["obs/1/f_mean"]},
    {"rank": 2, "combination": {"alpha": 3, "beta": 2}, "probability": 0.4, "evidence_ids": ["obs/1/f_mean", "obs/2/g_mean"]}]}


class Route:
    stop_reason = None

    def stopped(self):
        return self.stop_reason is not None


def runtime_on(servers, answer=json.dumps(RANKING)):
    runtime = sub_agent_runtime.Runtime(Route(), None, {server: [] for server in servers}, None, None)
    calls = []

    def call_tool(agent, server, tool, arguments):
        calls.append((agent, server, tool, arguments, runtime._request))
        return answer
    runtime.call_tool = call_tool
    return runtime, calls


def test_the_ranking_text_keeps_the_message_and_each_candidate_with_its_evidence():
    text = sub_agent_runtime.ranking_text("unchanged " + json.dumps(RANKING))
    assert text.splitlines() == ["top (alpha 3, beta 0) at 0.6",
                                 'rank 1: alpha 3, beta 0, probability 0.600, evidence_ids ["obs/1/f_mean"]',
                                 'rank 2: alpha 3, beta 2, probability 0.400, evidence_ids ["obs/1/f_mean", "obs/2/g_mean"]']


@pytest.mark.parametrize("answer", ['{"error": "no episode"}', "not a ranking"], ids=["error", "text"])
def test_an_answer_that_is_no_ranking_is_kept_as_it_is(answer):
    assert sub_agent_runtime.ranking_text(answer) == answer


@pytest.mark.parametrize("mcp", [True, False], ids=["with the MCP", "control: without it"])
def test_a_request_carries_the_ranking_only_on_a_run_with_the_mcp(mcp):
    servers = ("task", sub_agent_registry.CAUSAL_SERVER) if mcp else ("task",)
    runtime, calls = runtime_on(servers)
    request = runtime.with_ranking("Record the diagnosis.")
    if not mcp:
        assert request == "Record the diagnosis." and calls == []
        return
    assert calls == [(sub_agent_runtime.RANKING_CALLER, sub_agent_registry.CAUSAL_SERVER, sub_agent_runtime.RANKING_TOOL,
                      {"top_k": sub_agent_runtime.RANKING_TOP_K}, sub_agent_runtime.RANKING_REQUEST)]
    assert request.startswith("Record the diagnosis.\n\n" + sub_agent_runtime.RANKING_INTRO)
    assert 'rank 1: alpha 3, beta 0, probability 0.600, evidence_ids ["obs/1/f_mean"]' in request
    assert runtime._request is None


def test_only_an_accepted_diagnosis_or_declaration_counts_as_diagnosed():
    runtime, _ = runtime_on(("task",))
    runtime.trajectory.append({"tool": "submit_diagnosis", "response": '{"error": "refused"}', "error": '{"error": "refused"}'})
    runtime.trajectory.append({"tool": "get_asset_profile", "response": "{}", "error": None})
    assert not runtime.diagnosed()
    runtime.trajectory.append({"tool": "declare_insufficient_evidence", "response": "{}", "error": None})
    assert runtime.diagnosed()


def added_step(servers):
    """The runner's diagnosis step on these servers with stand-in agents: (before, the requests of the TaskAgent, runtime)."""
    runtime, _ = runtime_on(servers)
    runner = object.__new__(runner_module.PlanExecutePaperRunner)
    runner.specs = [s for s in sub_agent_registry.registration(servers, "rig") if s.kind == "react"]
    requests = []
    agents = [workflow.PlanAgent(runner_module.plan_agent(s)[0], "", [], (lambda request: requests.append(request) or "recorded")
                                 if s.name == sub_agent_runtime.TASK_AGENT else (lambda request: "")) for s in runner.specs]
    return runner.diagnosis_step(runtime, agents), requests, runtime, agents


def step_of(agents, name):
    agent = next(a for a in agents if a.name == runner_module.plan_agent(next(s for s in sub_agent_registry.SURFACES["rig"] if s.name == name))[0])
    return workflow.Step("a step", "", agent)


def test_plan_execute_adds_one_diagnosis_step_before_the_first_work_order_step_on_a_run_with_the_mcp():
    before, requests, _, agents = added_step(("iot", "task", "wo", sub_agent_registry.CAUSAL_SERVER))
    assert before(step_of(agents, "IoTAgent")) is None and requests == []
    added = before(step_of(agents, "WOAgent"))
    assert added == (runner_module.DIAGNOSIS_STEP, sub_agent_runtime.TASK_AGENT, "recorded")
    assert requests == [runner_module.DIAGNOSIS_STEP + "\n"]
    assert before(step_of(agents, "WOAgent")) is None and before(None) is None and len(requests) == 1  # once a run


def test_plan_execute_adds_the_diagnosis_step_before_the_summary_when_the_plan_recorded_none():
    before, requests, _, _ = added_step(("task", sub_agent_registry.CAUSAL_SERVER))
    assert before(None) == (runner_module.DIAGNOSIS_STEP, sub_agent_runtime.TASK_AGENT, "recorded") and len(requests) == 1


def test_plan_execute_adds_no_step_once_a_diagnosis_was_recorded_or_the_episode_is_over():
    before, requests, runtime, _ = added_step(("task", sub_agent_registry.CAUSAL_SERVER))
    runtime.trajectory.append({"tool": "submit_diagnosis", "response": "{}", "error": None})
    assert before(None) is None
    before, requests, runtime, _ = added_step(("task", sub_agent_registry.CAUSAL_SERVER))
    runtime.route.stop_reason = "episode_over"
    assert before(None) is None and requests == []


def test_plan_execute_adds_no_step_on_a_run_without_the_mcp():
    before, _, _, _ = added_step(("iot", "task", "wo"))
    assert before is None


def test_the_workflow_records_the_added_step_and_the_summary_reads_it(monkeypatch):
    seen = []
    monkeypatch.setattr(workflow, "summarize", lambda user_input, model: seen.append(user_input) or "answer")

    class Route:
        def agent(self, name):
            import contextlib
            return contextlib.nullcontext()
    agent = workflow.PlanAgent("A", "", [], lambda request: "step output")
    flow = workflow.Workflow("Q?", [agent], "m", Route(), before=lambda step: None if step is not None else ("added", "TaskAgent", "diagnosed"))
    flow.steps = [workflow.Step("one", "", agent)]
    flow.execute()
    assert [(h["task_number"], h["agent_name"], h.get("added", False)) for h in flow.history] == [
        (1, "A", False), (2, "TaskAgent", True), (2, workflow.SUMMARY_AGENT, False)]
    assert seen == ["Q?\n\nContext:\nstep output\ndiagnosed\n"]


# ----- the orders that a request of the WOAgent carries -----

from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile  # noqa: E402
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import DEFAULT_ASSET  # noqa: E402
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import child_asset  # noqa: E402


def order_runtime(servers=("wo", "task", sub_agent_registry.CAUSAL_SERVER)):
    runtime, _ = runtime_on(servers)
    runtime.example_asset = DEFAULT_ASSET
    return runtime, get_profile(DEFAULT_ASSET)


def diagnose(runtime, levels, accepted=True):
    runtime.trajectory.append({"tool": "submit_diagnosis", "tool_args": {**levels, "evidence_ids": "obs/1/x"},
                               "response": "{}", "error": None if accepted else "{}"})


def test_a_request_of_the_wo_agent_carries_the_orders_of_the_recorded_diagnosis_and_no_other():
    runtime, profile = order_runtime()
    faulty, *healthy = profile.components
    off = next(level for level in (0, 1, 2, 3) if level != profile.healthy[faulty])
    diagnose(runtime, {faulty: off, **{c: profile.healthy[c] for c in healthy}})
    request = runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.")
    assert request.startswith("Order the repairs.\n\n") and "1 faulty component(s)" in request
    assert f"the {faulty} at level {off}: asset_num {child_asset(DEFAULT_ASSET, faulty)}" in request
    assert all(child_asset(DEFAULT_ASSET, c) not in request for c in healthy)
    assert f"site_id {profile.text['fallback']['site']}, work_type CM" in request and "wo, human" in request


def test_a_diagnosis_at_the_healthy_levels_asks_for_no_order():
    runtime, profile = order_runtime()
    diagnose(runtime, dict(profile.healthy))
    assert "no work order is needed" in runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.")


def test_before_an_accepted_diagnosis_the_request_says_to_record_one_first():
    runtime, profile = order_runtime()
    diagnose(runtime, dict(profile.healthy), accepted=False)
    assert "No diagnosis is recorded in this episode yet" in runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.")


def test_a_request_of_the_wo_agent_is_left_as_it_is_without_the_mcp_or_with_the_handoff_off(monkeypatch):
    runtime, profile = order_runtime(("wo", "task"))
    diagnose(runtime, dict(profile.healthy))
    assert runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.") == "Order the repairs."
    runtime, _ = order_runtime()
    monkeypatch.setattr(sub_agent_runtime, "HANDOFF", False)
    assert runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.") == "Order the repairs."
    assert runtime.handed_off("IoTAgent", "Read.") == "Read."
