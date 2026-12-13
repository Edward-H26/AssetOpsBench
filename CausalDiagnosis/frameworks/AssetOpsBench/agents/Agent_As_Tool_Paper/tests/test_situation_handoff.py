"""The handoff of a guided run without the CausalDiagnosis MCP (sub_agent_runtime.Runtime.guided): a request of the TaskAgent carries
the environment's reading of the situation, explain_situation's most likely level of each part with evidence identifiers to cite
(with_situation, situation_text), and the orders, the guards and the added steps follow the recorded diagnosis as on a run with
the MCP. A run without the guide tools and without the MCP keeps its requests and its plan as they are."""
import json
from types import SimpleNamespace

import pytest

from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import sub_agent_registry, sub_agent_runtime
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper import runner as runner_module, workflow

SITUATION = {"goal": "Find the condition level of each part.", "done": {"telemetry_rows_read": 5, "fields_read": 34, "diagnosis": None},
             "parts": {"cooler": {"levels": [3, 20, 100], "healthy_level": 100, "most_likely_level": 20},
                       "valve": {"levels": [73, 80, 90, 100], "healthy_level": 100, "most_likely_level": 100},
                       "pump": {"levels": [0, 1, 2], "healthy_level": 0, "most_likely_level": 0},
                       "accumulator": {"levels": [90, 100, 115, 130], "healthy_level": 130, "most_likely_level": 130}},
             "evidence_ids_you_can_cite": ["obs/2025-12-31T23:59:00/CE", "obs/2025-12-31T23:59:00/CP", "obs/2025-12-31T23:59:00/TS1",
                                           "obs/2025-12-31T23:58:00/CE"]}
UNREAD = {"done": {"telemetry_rows_read": 0, "fields_read": 0}, "evidence_ids_you_can_cite": [],
          "parts": {name: {key: value for key, value in part.items() if key != "most_likely_level"} for name, part in SITUATION["parts"].items()}}
GUIDE = {"task": [SimpleNamespace(name="get_asset_profile"), SimpleNamespace(name=sub_agent_runtime.SITUATION_TOOL)]}
PLAIN = {"task": [SimpleNamespace(name="get_asset_profile")]}


class Route:
    stop_reason = None

    def stopped(self):
        return self.stop_reason is not None


def runtime_on(definitions, answer=json.dumps(SITUATION), asset="hyd_1"):
    runtime = sub_agent_runtime.Runtime(Route(), None, definitions, None, None, example_asset=asset)
    calls = []

    def call_tool(agent, server, tool, arguments):
        calls.append((agent, server, tool, arguments, runtime._request))
        return answer
    runtime.call_tool = call_tool
    return runtime, calls


def diagnosed(runtime, **levels):
    runtime.trajectory.append({"tool": "submit_diagnosis", "response": "{}", "error": None,
                               "tool_args": {"cooler": 100, "valve": 100, "pump": 0, "accumulator": 130, **levels, "evidence_ids": "obs/1/f"}})


def test_the_situation_text_names_the_levels_the_identifiers_and_the_action_input():
    text = sub_agent_runtime.situation_text(json.dumps(SITUATION) + '\n{"receipt": {"steps_left": 50}}')
    assert text.splitlines() == [
        "submit the diagnosis cooler 20, valve 100, pump 0, accumulator 130 with the evidence obs/2025-12-31T23:58:00/CE and "
        "obs/2025-12-31T23:59:00/CE (most likely levels from the 34 reading fields read so far)",
        "Action Input of submit_diagnosis: cooler=20, valve=100, pump=0, accumulator=130, "
        "evidence_ids=obs/2025-12-31T23:58:00/CE,obs/2025-12-31T23:59:00/CE"]


def test_the_situation_text_with_one_identifier_names_it_alone():
    one = {**SITUATION, "evidence_ids_you_can_cite": ["obs/2025-12-31T23:59:00/CE"]}
    first = sub_agent_runtime.situation_text(json.dumps(one)).splitlines()[0]
    assert first.startswith("submit the diagnosis cooler 20, valve 100, pump 0, accumulator 130 with the evidence obs/2025-12-31T23:59:00/CE (")


def test_before_any_reading_the_situation_text_sends_the_reading_first():
    assert sub_agent_runtime.situation_text(json.dumps(UNREAD)) == sub_agent_runtime.SITUATION_UNREAD


@pytest.mark.parametrize("answer", ['{"error": "the episode is over"}', "not a situation"], ids=["error", "text"])
def test_an_answer_that_is_no_situation_is_kept_as_it_is(answer):
    assert sub_agent_runtime.situation_text(answer) == answer


@pytest.mark.parametrize("definitions, guided", [(GUIDE, True), (PLAIN, False), ({**GUIDE, sub_agent_registry.CAUSAL_SERVER: []}, False)],
                         ids=["the guide tools without the MCP", "control: neither", "control: with the MCP"])
def test_a_run_is_guided_where_its_task_server_lists_the_guide_and_no_mcp_is_listed(definitions, guided):
    runtime, _ = runtime_on(definitions)
    assert runtime.guided() == guided
    assert runtime.handoff_on() == (guided or sub_agent_registry.CAUSAL_SERVER in definitions)
    assert runtime.guarded() == runtime.handoff_on()


def test_the_switch_of_the_handoff_turns_the_guided_handoff_off_too(monkeypatch):
    monkeypatch.setattr(sub_agent_runtime, "HANDOFF", False)
    runtime, calls = runtime_on(GUIDE)
    assert not runtime.guided() and not runtime.guarded() and runtime.diagnosis_request() is None
    assert runtime.handed_off(sub_agent_runtime.TASK_AGENT, "Record the diagnosis.") == "Record the diagnosis." and calls == []


def test_a_request_of_the_task_agent_carries_the_situation_until_a_diagnosis_is_recorded():
    runtime, calls = runtime_on(GUIDE)
    request = runtime.handed_off(sub_agent_runtime.TASK_AGENT, "Record the diagnosis.")
    assert calls == [(sub_agent_runtime.SITUATION_CALLER, sub_agent_runtime.TASK_SERVER, sub_agent_runtime.SITUATION_TOOL, {},
                      sub_agent_runtime.SITUATION_REQUEST)]
    assert request.startswith("Record the diagnosis.\n\n" + sub_agent_runtime.SITUATION_INTRO)
    assert "Action Input of submit_diagnosis: cooler=20, valve=100, pump=0, accumulator=130, evidence_ids=obs/" in request
    assert runtime._request is None
    diagnosed(runtime, cooler=20)
    assert runtime.handed_off(sub_agent_runtime.TASK_AGENT, "End the task.") == "End the task." and len(calls) == 1


def test_a_run_without_the_guide_and_without_the_mcp_keeps_its_requests():
    runtime, calls = runtime_on(PLAIN)
    for agent in (sub_agent_runtime.TASK_AGENT, sub_agent_runtime.WO_AGENT):
        assert runtime.handed_off(agent, "Do it.") == "Do it."
    assert calls == [] and runtime.order_refusal({"asset_num": "hyd_1_valve"}) is None and runtime.finish_refusal() is None


def test_the_orders_and_the_guards_follow_the_recorded_diagnosis_on_a_guided_run():
    runtime, _ = runtime_on(GUIDE)
    assert "No diagnosis is recorded" in runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.")
    diagnosed(runtime, cooler=20)
    request = runtime.handed_off(sub_agent_runtime.WO_AGENT, "Order the repairs.")
    assert "hyd_1_cooler" in request and "hyd_1_valve" not in request and '"work_type": "CM"' in request
    assert "healthy level" in runtime.order_refusal({"asset_num": "hyd_1_valve"})  # the diagnosis holds the valve healthy
    assert runtime.order_refusal({"asset_num": "hyd_1_cooler"}) is None
    assert "hyd_1_cooler" in runtime.finish_refusal()  # finish is held while the cooler has no order
    assert runtime.order_step(lambda request: "ordered") == "ordered" and runtime.finish_refusal() is None


@pytest.mark.parametrize("definitions, expected", [
    (GUIDE, sub_agent_runtime.GUIDED_DIAGNOSIS_STEP), ({**PLAIN, sub_agent_registry.CAUSAL_SERVER: []}, sub_agent_runtime.DIAGNOSIS_STEP),
    (PLAIN, None)], ids=["guided", "with the MCP", "control: neither"])
def test_the_diagnosis_step_is_asked_while_no_diagnosis_is_recorded_and_the_episode_goes_on(definitions, expected):
    runtime, _ = runtime_on(definitions)
    assert runtime.diagnosis_request() == expected
    diagnosed(runtime)
    assert runtime.diagnosis_request() is None
    runtime, _ = runtime_on(definitions)
    runtime.route.stop_reason = "episode_over"
    assert runtime.diagnosis_request() is None


def test_plan_execute_adds_the_guided_diagnosis_step_before_the_first_work_order_step():
    servers = ("iot", "task", "fmsr", "wo")
    runtime, _ = runtime_on({**{server: [] for server in servers}, **GUIDE})
    runner = object.__new__(runner_module.PlanExecutePaperRunner)
    runner.specs = [s for s in sub_agent_registry.registration(servers, "rig") if s.kind == "react"]
    requests = []
    agents = [workflow.PlanAgent(runner_module.plan_agent(s)[0], "", [], (lambda request: requests.append(request) or "recorded")
                                 if s.name == sub_agent_runtime.TASK_AGENT else (lambda request: "")) for s in runner.specs]
    before = runner.diagnosis_step(runtime, agents)
    wo = next(agent for agent in agents if agent.name == runner_module.AGENT_HIVE["WOAgent"][0])
    iot = next(agent for agent in agents if agent.name == runner_module.AGENT_HIVE["IoTAgent"][0])
    assert before(workflow.Step("Read the rows.", "", iot, [])) is None and requests == []
    added = before(workflow.Step("Order the repairs.", "", wo, []))
    assert added == (sub_agent_runtime.GUIDED_DIAGNOSIS_STEP, sub_agent_runtime.TASK_AGENT, "recorded")
    assert requests == [sub_agent_runtime.GUIDED_DIAGNOSIS_STEP + "\n"]
    assert before(workflow.Step("Order again.", "", wo, [])) is None and len(requests) == 1  # once per run


def test_plan_execute_adds_no_step_on_a_run_without_the_guide_and_without_the_mcp():
    servers = ("iot", "task", "fmsr", "wo")
    runtime, _ = runtime_on({**{server: [] for server in servers}, **PLAIN})
    runner = object.__new__(runner_module.PlanExecutePaperRunner)
    runner.specs = [s for s in sub_agent_registry.registration(servers, "rig") if s.kind == "react"]
    assert runner.diagnosis_step(runtime, []) is None


def test_a_request_of_the_iot_agent_asks_for_every_field_on_a_guided_run_until_the_diagnosis():
    runtime, calls = runtime_on(GUIDE)
    request = runtime.handed_off(sub_agent_runtime.IOT_AGENT, "Read the telemetry of hyd_1.")
    assert request == f"Read the telemetry of hyd_1.\n{sub_agent_runtime.FULL_READ}\n" and calls == []
    assert runtime.handed_off(sub_agent_runtime.IOT_AGENT, request) == request  # never twice
    diagnosed(runtime, cooler=20)
    assert runtime.handed_off(sub_agent_runtime.IOT_AGENT, "List the sites.") == "List the sites."
    plain, _ = runtime_on(PLAIN)
    assert plain.handed_off(sub_agent_runtime.IOT_AGENT, "Read the telemetry of hyd_1.") == "Read the telemetry of hyd_1."


SPAN = "When the episode starts, the telemetry of hyd_1 holds the 5 rows recorded before it, from 2025-12-31T23:55:00 to 2025-12-31T23:59:00, one row per cycle."


def test_the_reading_step_is_asked_only_while_a_guided_run_has_read_no_row():
    unread, calls = runtime_on(GUIDE, answer=json.dumps(UNREAD))
    assert unread.reading_request(f"The question. {SPAN}") == f"{sub_agent_runtime.READ_STEP}\n{SPAN}\n" and len(calls) == 1
    assert unread.reading_request() == sub_agent_runtime.READ_STEP
    read, _ = runtime_on(GUIDE)
    assert read.reading_request() is None
    diagnosed(unread)
    assert unread.reading_request() is None and len(calls) == 2  # no call once a diagnosis is recorded
    plain, calls = runtime_on(PLAIN, answer=json.dumps(UNREAD))
    assert plain.reading_request() is None and calls == []


def test_an_order_the_diagnosis_calls_for_is_sent_with_the_arguments_of_its_request():
    runtime, _ = runtime_on(GUIDE)
    written = {"description": "Fix it", "asset_num": "hyd_1_cooler", "site_id": "MAIN", "priority": 1, "work_type": "CM",
               "wonum": "WO-12345", "aob_source": {"agent": "Diagnosis"}}
    assert runtime.held_order(written) is None  # no diagnosis yet: the environment answers the order
    diagnosed(runtime, cooler=20)
    held = runtime.held_order(written)
    assert held == sub_agent_runtime.order_arguments("cooler", "hyd_1_cooler", "MAIN")
    assert runtime.held_order({**held, "wonum": None, "notes": None}) is None  # the request's own arguments stay as they are
    assert runtime.held_order({**written, "asset_num": "hyd_1_valve"}) is None  # a healthy part: the guard answers it
    plain, _ = runtime_on(PLAIN)
    diagnosed(plain, cooler=20)
    assert plain.held_order(written) is None


def test_plan_execute_adds_the_reading_step_before_the_diagnosis_step_while_no_row_is_read():
    servers = ("iot", "task", "fmsr", "wo")
    runtime, _ = runtime_on({**{server: [] for server in servers}, **GUIDE}, answer=json.dumps(UNREAD))
    runner = object.__new__(runner_module.PlanExecutePaperRunner)
    runner.specs = [s for s in sub_agent_registry.registration(servers, "rig") if s.kind == "react"]
    asked = []
    agents = [workflow.PlanAgent(runner_module.plan_agent(s)[0], "", [], (lambda request, name=s.name: asked.append((name, request)) or "done"))
              for s in runner.specs]
    before = runner.diagnosis_step(runtime, agents)
    added = before(None)
    assert [step[0] for step in added[:2]] == [sub_agent_runtime.READ_STEP, sub_agent_runtime.GUIDED_DIAGNOSIS_STEP]
    assert [name for name, _ in asked[:2]] == [sub_agent_runtime.IOT_AGENT, sub_agent_runtime.TASK_AGENT]


def test_an_order_that_names_the_part_by_its_bare_name_is_held_to_the_diagnosis_too():
    runtime, _ = runtime_on(GUIDE)
    diagnosed(runtime, cooler=20)
    assert runtime.component_of_order({"asset_num": "cooler"}) == "cooler" == runtime.component_of_order({"asset_num": "hyd_1_cooler"})
    assert "healthy level" in runtime.order_refusal({"asset_num": "valve"})
    runtime.trajectory.append({"tool": "generate_work_order", "response": '{"work_order": {}}', "error": None, "tool_args": {"asset_num": "hyd_1_cooler"}})
    assert "already" in runtime.order_refusal({"asset_num": "cooler"})
