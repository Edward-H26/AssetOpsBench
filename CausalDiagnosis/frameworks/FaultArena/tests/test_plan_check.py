"""The plan check of the general agent against the replay that serves the calls, on an invented release."""

import itertools
import json
from types import SimpleNamespace

from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.agent_options import Options
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.plan.plan_check import check_plan
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.plan.plan_schema import Plan, Step
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.working_memory.board import Board
from CausalDiagnosis.frameworks.FaultArena.download import download_release
from CausalDiagnosis.frameworks.FaultArena.episode_port import load, make_episode
from CausalDiagnosis.frameworks.FaultArena.tests.test_release import fetcher, payloads

CASE, LIMITS = "example_a", {}
ANSWER = {"root_cause": "A hypothesis"}
NOTHING = {"type": "object", "properties": {}, "additionalProperties": False}
TOOLS = [{"name": "inspect", "category": "inspection"},
         {"name": "run_test", "category": "diagnostic"},
         {"name": "switch_off", "category": "operation", "state_change": {"power_status": "OFF"}},
         {"name": "replace_part", "category": "repair", "power_required": "OFF"},
         {"name": "submit_diagnosis", "category": "diagnosis",
          "parameters": {"type": "object", "properties": {"root_cause": {"type": "string"}}, "required": ["root_cause"]}}]


def port(folder):
    content = payloads()
    tools = [{"description": "An invented tool.", "parameters": NOTHING, **tool} for tool in TOOLS]
    for key in ("all", "train", "test"):
        records = [json.loads(line) for line in content[f"data/{key}.jsonl"].decode().split("\n")]
        for record in records:
            record.update(is_multimodal=False, image_paths=[])
            record["case"]["initial_states"] = {"power_status": "ON"}
            record["case"]["hidden_environment"] = [
                {"action_id": tool["name"], "match_tool": tool["name"], "match_args": {}, "observation": {"text": "An invented observation."}}
                for tool in TOOLS]
            record["case"]["golden_dag"] = {"mandatory_nodes": ["inspect"], "dependencies": {}}
        content[f"data/{key}.jsonl"] = "\n".join(map(json.dumps, records)).encode()
    for key in [key for key in content if key.startswith("tools/toolslist/")]:
        del content[key]
    content["tools/tools_schema.json"] = json.dumps({"tools": tools}).encode()
    content.update({f"tools/toolslist/{tool['name']}.json": json.dumps(tool).encode() for tool in tools})
    download_release(folder, fetch=fetcher(content))
    return load({"release": folder})


def served(port, calls):
    """Whether the replay answers every call of a plan and ends by its submission."""
    episode = make_episode(port.release, CASE, LIMITS)
    return all("refused" not in episode.call(*call) for call in calls) and episode.submission is not None


def refusals(port, calls):
    declaration = port.declaration(CASE)
    question = json.dumps(port.task(CASE, LIMITS))
    ledger = declaration.rules.ledger(None, {}, (), question)
    table = declaration.table({port.server: [SimpleNamespace(name=item["name"], description=item["description"], inputSchema=item["schema"])
                                             for item in port.specs]})
    steps = [Step(name, args, {}, []) for name, args in calls]
    return check_plan(Plan(None, "Inspect.", steps, [], ""), Board(table, ledger, question, Options()), ledger, table, ())


def test_no_plan_that_the_replay_plays_to_its_end_is_refused(tmp_path):
    made = port(tmp_path / "release")
    names = [tool["name"] for tool in TOOLS[:-1]]
    plans = [[("get_task", {}), *((name, {}) for name in middle), ("submit_diagnosis", ANSWER)]
             for length in range(len(names) + 1) for middle in itertools.permutations(names, length)]
    played = [calls for calls in plans if served(made, calls)]
    assert {name for calls in played for name, _args in calls} >= set(names)  # the replay plays a plan with every tool
    assert [calls for calls in played if refusals(made, calls)] == []


def test_a_submission_before_any_observation_is_refused_by_both(tmp_path):
    made = port(tmp_path / "release")
    calls = [("get_task", {}), ("submit_diagnosis", ANSWER)]
    assert not served(made, calls) and refusals(made, calls)
