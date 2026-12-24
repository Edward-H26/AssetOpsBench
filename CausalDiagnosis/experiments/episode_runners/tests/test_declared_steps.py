"""The steps and the checks of a declared run: a turn without a tool call takes one step of the episode on every dataset, and a port
whose rows or whose entry do not fit is refused before its run folder exists."""

import asyncio
import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from CausalDiagnosis.agents.utils import idle_hook
from CausalDiagnosis.agents.utils.declaration import DeclarationError
from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.datasets.tests.test_declared_episodes import qa_inputs, release_inputs, reply
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import main, run_dataset
from CausalDiagnosis.frameworks.IndustryAssetEQA.episode import read_state
from CausalDiagnosis.frameworks.IndustryAssetEQA.episode_port import QAPort
from CausalDiagnosis.frameworks.IndustryAssetEQA.runner import run_questions

QA, SCRIPTED = "industryasseteqa_pdm", "faultarena"
IDLE, CALL = {"text": "no plan"}, reply({"tool": "get_task"})
both = pytest.mark.parametrize("dataset", [QA, SCRIPTED])


def asking(replies, prompts=None):
    replies = iter(replies)

    async def ask(messages, **kwargs):
        if prompts is not None:
            prompts.append(messages[0]["content"])
        return next(replies)

    return ask


def play(dataset, root, replies, cap, max_turns=None):
    """One episode of an invented dataset under a step cap: its row, the steps and the calls that its server counted, its requests."""
    inputs, subset, limits = ((qa_inputs(root, max_steps=cap), "dev", {}) if dataset == QA
                              else (release_inputs(root), "train", {"max_tool_calls": cap}))
    prompts = []
    run = asyncio.run(run_dataset(discover()[dataset], inputs, subset, root / "run", ask=asking(replies, prompts),
                                  max_turns=max_turns, settings={}, **limits))
    assert idle_hook.no_call() is False  # the binding of the episode is gone
    folder = root / "run/episode_00000/hidden"
    if dataset == QA:
        state = read_state(folder)
        steps, calls = state["steps"], [item["tool"] for item in state["calls"] if "tool" in item]
    else:
        state = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
        steps, calls = state["status"]["calls"], [item["tool"] for item in state["trace"]]
    return SimpleNamespace(row=run["episodes"][0], steps=steps, calls=calls, prompts=prompts)


@both
@pytest.mark.parametrize("turns", [1, 3])
def test_every_turn_without_a_call_takes_one_step(tmp_path, dataset, turns):
    played = play(dataset, tmp_path, [IDLE] * turns, cap=10, max_turns=turns)
    assert played.row["end"] == "request_budget"
    assert (played.steps, played.calls) == (turns, [])


@both
def test_a_turn_with_a_call_takes_the_step_of_the_call_alone(tmp_path, dataset):
    played = play(dataset, tmp_path, [CALL], cap=10, max_turns=1)
    assert (played.steps, played.calls) == (1, ["get_task"])


@both
@pytest.mark.parametrize("replies", [[IDLE, IDLE, IDLE], [IDLE, CALL, IDLE], [CALL, IDLE, IDLE], [IDLE, IDLE, CALL]])
def test_calls_and_turns_without_a_call_end_the_episode_at_its_cap(tmp_path, dataset, replies):
    played = play(dataset, tmp_path, [*replies, IDLE], cap=len(replies))
    assert played.row["end"] == "episode_over"
    assert played.row["model_calls"] == played.steps == len(replies)
    assert played.calls == ["get_task"] * replies.count(CALL)


@both
def test_a_request_after_a_turn_without_a_call_states_the_steps_left(tmp_path, dataset):
    cap = 10
    played = play(dataset, tmp_path, [IDLE] * 3, cap=cap, max_turns=3)
    stated = [re.findall(r"steps_left\W+(\d+)", prompt)[-1:] for prompt in played.prompts]
    assert stated[1:] == [[str(cap - 1)], [str(cap - 2)]]


def test_a_question_without_a_call_ends_as_under_the_tool_loop_of_its_framework(tmp_path):
    cap = 3
    play(QA, tmp_path, [IDLE] * (cap + 1), cap)
    inputs = {name: tmp_path / f"{name}.jsonl" for name in ("facts", "qa")}
    qa_id = json.loads((tmp_path / "run/run.json").read_text(encoding="utf-8"))["case_ids"][0]
    asyncio.run(run_questions(inputs["facts"], inputs["qa"], [qa_id], tmp_path / "loop", sqlite=False,
                              ask=asking([IDLE] * (cap + 1)), settings={}, max_steps=cap))
    assert read_state(tmp_path / "run/episode_00000/hidden") == read_state(tmp_path / "loop/episode_00000")


def refused_everywhere(tmp_path, capsys, error, named):
    """A run and the validation command refuse the port by a sentence that holds the text, and no run folder exists."""
    inputs = qa_inputs(tmp_path)
    with pytest.raises(error, match=named):
        asyncio.run(run_dataset(discover()[QA], inputs, "dev", tmp_path / "run", ask=asking([]), settings={}))
    assert not (tmp_path / "run").exists()
    with pytest.raises(SystemExit):
        main(["--validate", "--dataset", QA, "--split", "dev", *(f"--input={name}={path}" for name, path in inputs.items())])
    assert re.search(named, capsys.readouterr().err)


def test_a_port_without_the_step_of_a_turn_without_a_call_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.delattr(QAPort, "no_call_entry")
    refused_everywhere(tmp_path, capsys, ValueError, f"{QA}.*no_call_entry")


@pytest.mark.parametrize("tool, keys, named", [
    ("read_fact", {"role": "watch"}, "read_fact states the role 'watch'"),
    ("submit_answer", {"write": "guess"}, "submit_answer states the write class 'guess'"),
    ("get_task", {"role": "knowledge"}, "get_task states facts"),
])
def test_a_row_that_does_not_fit_the_tool_contract_is_refused_by_name(tmp_path, monkeypatch, capsys, tool, keys, named):
    stated = QAPort.declaration

    def declaration(self, case_id):
        made = stated(self, case_id)
        return replace(made, rows={**made.rows, tool: replace(made.rows[tool], **keys)})

    monkeypatch.setattr(QAPort, "declaration", declaration)
    refused_everywhere(tmp_path, capsys, DeclarationError, named)
