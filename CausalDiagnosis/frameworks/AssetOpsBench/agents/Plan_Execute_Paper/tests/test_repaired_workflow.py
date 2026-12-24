"""The readers of the repaired variant without a run: the reader of a plan by the numbers of its steps, beside the released reader on
the plans that both read whole, and the reader of a list in brackets."""
import json

import pytest

from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.react_tool_adapter import read_list
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper import workflow
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper.tests.test_plan_execute_paper import plan

AGENTS = [workflow.PlanAgent(name, "", [], None) for name in ("A", "B", "C")]
PLANS = [plan(*((f"Do thing {i}.", AGENTS[i % 3].name, f"#S{i}" if i else "None") for i in range(n))) for n in range(1, 8)]


def _read(reader, text):
    return [(s.description, s.expected_output, s.agent.name) for s in reader(text, AGENTS)]


@pytest.mark.parametrize("written", PLANS)
def test_both_readers_read_the_same_steps_of_a_whole_plan(written):
    assert _read(workflow.numbered_plan_steps, written) == _read(workflow.plan_steps, written) != []


@pytest.mark.parametrize("written", PLANS)
def test_a_plan_that_the_reply_repeats_up_to_any_cut_is_read_once(written):
    whole = _read(workflow.numbered_plan_steps, written)
    assert all(_read(workflow.numbered_plan_steps, f"{written}\n{written[:end]}") == whole for end in range(len(written) + 1))
    assert len(_read(workflow.plan_steps, f"{written}\n{written}")) == 2 * len(whole)  # the control


@pytest.mark.parametrize("written", PLANS)
def test_the_lines_of_a_step_are_read_without_their_numbers_below_its_task(written):
    whole = _read(workflow.numbered_plan_steps, written)
    for n in range(1, len(whole) + 1):
        for name in ("Agent", "ExpectedOutput"):
            assert _read(workflow.numbered_plan_steps, written.replace(f"#{name}{n}:", f"#{name}:")) == whole
        assert len(_read(workflow.plan_steps, written.replace(f"#Agent{n}:", "#Agent:"))) == len(whole) - 1  # the control


def test_a_step_without_a_task_or_an_agent_is_left_out_and_an_unknown_agent_is_the_first():
    written = "#Task1: one\n#Agent1: B\n#Task2: two\n#Agent3: C\n#Task4: four\n#Agent4: Z\n#Dependency4"
    assert _read(workflow.numbered_plan_steps, written) == [("one", "", "B"), ("four", "", "A")]
    assert workflow.numbered_plan_steps("no plan", AGENTS) == workflow.numbered_plan_steps("#Agent: A", AGENTS) == []


def test_every_step_reads_the_steps_before_it():
    for written in PLANS:
        assert [s.context for s in workflow.numbered_plan_steps(written, AGENTS)] == [list(range(i)) for i in range(written.count("#Task"))]


def test_the_list_between_the_brackets_is_the_json_list_else_the_comma_items_without_their_quotes():
    for items in ([], ["a"], ["a", "b, c"], ["PS1_Pressure_bar", "x y"], [1, 2.5]):
        assert read_list(json.dumps(items)[1:-1]) == items
    assert read_list("'a', 'b'") == read_list("a, b") == read_list('"a", b') == read_list('a,"b"') == ["a", "b"]
