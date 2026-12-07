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
    arguments = {"description": f"Repair the {faulty}", "asset_num": child_asset(DEFAULT_ASSET, faulty),
                 "site_id": profile.text['fallback']['site'], "priority": 2, "work_type": "CM"}
    assert f"Action Input {json.dumps(arguments)}" in request and "work_type CM alone" in request
    assert "aob_source" not in request  # the sentence that was copied into work_type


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


# ----- the orders that the runtime answers itself, and its order step at the end of a run -----

def two_faulty(runtime, profile):
    """A recorded diagnosis with the first two components off their healthy level: (faulty, healthy)."""
    faulty, healthy = profile.components[:2], profile.components[2:]
    diagnose(runtime, {**{c: next(level for level in (0, 1, 2, 3) if level != profile.healthy[c]) for c in faulty},
                       **{c: profile.healthy[c] for c in healthy}})
    return faulty, healthy


def accepted_order(runtime, component):
    runtime.trajectory.append({"tool": "generate_work_order", "tool_args": {"asset_num": child_asset(DEFAULT_ASSET, component)},
                               "response": json.dumps({"work_order": {"wonum": "WO-1"}}), "error": None, "server": "wo"})


def guarded_call(runtime, component):
    """The runtime's own call_tool on an order of the component, with a server call that the test records."""
    sent = []
    runtime.route.check = lambda: None
    runtime.sessions = type("Sessions", (), {"call": lambda self, *a: sent.append(a)})()
    try:
        text = sub_agent_runtime.Runtime.call_tool(runtime, "WOAgent", "wo", "generate_work_order",
                                                   {"asset_num": child_asset(DEFAULT_ASSET, component)})
    except Exception:  # the stand-in has no loop, so an order that the guard lets pass fails at the server call
        text = None
    return text, sent


def test_an_order_on_a_component_that_the_diagnosis_holds_healthy_is_answered_by_the_runtime_without_a_call():
    runtime, profile = order_runtime()
    faulty, healthy = two_faulty(runtime, profile)
    text, sent = guarded_call(runtime, healthy[0])
    assert sent == [] and "holds the" in json.loads(text)["error"] and ", ".join(faulty) in json.loads(text)["error"]
    record = runtime.trajectory[-1]
    assert record["guard"] == sub_agent_runtime.ORDER_GUARD and record["response"] is None and record["error"] == text
    assert not any(r.get("server") == "wo" and r["response"] is not None for r in runtime.trajectory)  # no counted call


def test_a_second_order_on_a_component_is_answered_by_the_runtime_and_a_first_one_goes_to_the_server():
    runtime, profile = order_runtime()
    faulty, _ = two_faulty(runtime, profile)
    accepted_order(runtime, faulty[0])
    assert runtime.missing_orders() == [faulty[1]]
    text, _ = guarded_call(runtime, faulty[0])
    assert "has an accepted work order already" in json.loads(text)["error"] and faulty[1] in json.loads(text)["error"]
    assert runtime.order_refusal({"asset_num": child_asset(DEFAULT_ASSET, faulty[1])}) is None
    assert runtime.order_refusal(json.dumps({"asset_num": child_asset(DEFAULT_ASSET, faulty[1]).lower()})) is None
    request = runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order.")
    assert "1 of them still need(s) an order" in request and child_asset(DEFAULT_ASSET, faulty[0]) not in request


def test_the_runtime_answers_no_order_before_a_diagnosis_without_the_mcp_or_on_an_asset_it_does_not_know(monkeypatch):
    runtime, profile = order_runtime()
    assert runtime.order_refusal({"asset_num": child_asset(DEFAULT_ASSET, profile.components[0])}) is None
    two_faulty(runtime, profile)
    assert runtime.order_refusal({"asset_num": "NOT-AN-ASSET"}) is None
    monkeypatch.setattr(sub_agent_runtime, "HANDOFF", False)
    assert runtime.order_refusal({"asset_num": child_asset(DEFAULT_ASSET, profile.components[-1])}) is None


def test_the_order_step_runs_once_a_component_lacks_an_order_and_never_when_every_one_has_one():
    runtime, profile = order_runtime()
    asked = []
    assert runtime.order_step(lambda request: asked.append(request) or "done") is None  # no diagnosis yet
    faulty, _ = two_faulty(runtime, profile)
    assert runtime.order_step(lambda request: asked.append(request) or "done") == "done"
    assert asked == [sub_agent_runtime.ORDER_STEP + "\n"]
    for component in faulty:
        accepted_order(runtime, component)
    assert runtime.order_step(lambda request: asked.append(request) or "done") is None and len(asked) == 1
    assert "each has an accepted work order already" in runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order.")


def test_plan_execute_adds_the_order_step_before_the_summary_while_an_order_is_missing():
    before, requests, runtime, agents = added_step(("iot", "task", "wo", sub_agent_registry.CAUSAL_SERVER))
    runtime.example_asset = DEFAULT_ASSET
    two_faulty(runtime, get_profile(DEFAULT_ASSET))
    added = before(None)
    wo = runner_module.plan_agent(next(s for s in sub_agent_registry.SURFACES["rig"] if s.name == "WOAgent"))[0]
    assert added == (sub_agent_runtime.ORDER_STEP, wo, "") and requests == []
    assert before(None) is None  # once a run


def test_plan_execute_adds_both_steps_before_the_summary_when_the_plan_recorded_no_diagnosis():
    before, requests, runtime, agents = added_step(("iot", "task", "wo", sub_agent_registry.CAUSAL_SERVER))
    runtime.example_asset = DEFAULT_ASSET
    task = next(a for a in agents if a.name == sub_agent_runtime.TASK_AGENT)
    task.execute = lambda request: two_faulty(runtime, get_profile(DEFAULT_ASSET)) and "recorded" or "recorded"
    added = before(None)
    assert [step[0] for step in added] == [runner_module.DIAGNOSIS_STEP, sub_agent_runtime.ORDER_STEP]


def test_the_workflow_records_every_step_that_the_runner_adds(monkeypatch):
    monkeypatch.setattr(workflow, "summarize", lambda user_input, model: "answer")

    class Route:
        def agent(self, name):
            import contextlib
            return contextlib.nullcontext()
    agent = workflow.PlanAgent("A", "", [], lambda request: "step output")
    flow = workflow.Workflow("Q?", [agent], "m", Route(),
                             before=lambda step: None if step is not None else [("d", "TaskAgent", "x"), ("o", "WOAgent", "y")])
    flow.steps = [workflow.Step("one", "", agent)]
    flow.execute()
    assert [(h["task_number"], h["agent_name"], h.get("added", False)) for h in flow.history] == [
        (1, "A", False), (2, "TaskAgent", True), (2, "WOAgent", True), (2, workflow.SUMMARY_AGENT, False)]


def test_finish_is_held_while_an_order_is_missing_until_the_order_step_has_run():
    runtime, profile = order_runtime()
    assert runtime.finish_refusal() is None  # no diagnosis yet
    faulty, _ = two_faulty(runtime, profile)
    accepted_order(runtime, faulty[0])
    held = runtime.finish_refusal()
    assert child_asset(DEFAULT_ASSET, faulty[1]) in held and child_asset(DEFAULT_ASSET, faulty[0]) not in held
    assert runtime.finish_refusal() == held  # an agent that calls finish again at once is held again
    assert runtime.order_step(lambda request: "ordered") == "ordered"
    assert runtime.finish_refusal() is None  # once the order step has run, so that the run can always end


def test_finish_is_not_held_once_every_order_is_placed_or_without_the_mcp():
    runtime, profile = order_runtime()
    for component in two_faulty(runtime, profile)[0]:
        accepted_order(runtime, component)
    assert runtime.finish_refusal() is None
    runtime, profile = order_runtime(("wo", "task"))
    two_faulty(runtime, profile)
    assert runtime.finish_refusal() is None
