"""The step cap of a question on the declared runner: the split file states it and the server of the question enforces it."""

import asyncio
import json

import pytest

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.datasets.tests.test_declared_episodes import qa_inputs, reply
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset
from CausalDiagnosis.frameworks.IndustryAssetEQA.cli import main
from CausalDiagnosis.frameworks.IndustryAssetEQA.evaluation import check_answer

DATASET = discover()["industryasseteqa_pdm"]
TASK, READ = {"tool": "get_task"}, {"tool": "read_fact"}


def answer_of(port):
    fact = port.dataset.public_fact(port.case_ids("dev")[0])
    return {"direct_answer": "12.5", "reasoning_answer": "The released mean is 12.5.", "confidence": 0.8,
            "provenance": {"fact_id": fact["fact_id"], "features": ["reading_mean"]}}


def submit(answer):
    return {"tool": "submit_answer", "args": {"answer": answer}}


def play(inputs, out, replies, max_turns=None):
    replies, prompts = iter(replies), []

    async def ask(messages, **kwargs):
        prompts.append(messages[0]["content"])
        return next(replies)

    return asyncio.run(run_dataset(DATASET, inputs, "dev", out, ask=ask, max_turns=max_turns, settings={})), prompts


def test_the_split_command_asks_for_the_cap_and_writes_it(tmp_path):
    inputs = qa_inputs(tmp_path)
    command = ["split", "--facts", str(inputs["facts"]), "--qa", str(inputs["qa"]), "--out"]
    with pytest.raises(SystemExit):
        main([*command, str(tmp_path / "none.json")])
    assert not (tmp_path / "none.json").exists()
    hashes = set()
    for cap in (4, 5):
        inputs["split"] = tmp_path / f"split_{cap}.json"
        main([*command, str(inputs["split"]), "--max-steps", str(cap)])
        assert json.loads(inputs["split"].read_text(encoding="utf-8"))["max_steps"] == cap
        hashes.add(DATASET.load(inputs).identity()["split"])
    assert len(hashes) == 2


@pytest.mark.parametrize("cap", [None, 0, -1, True, 1.5, "3"])
def test_a_split_without_a_usable_cap_is_refused(tmp_path, cap):
    inputs = qa_inputs(tmp_path)
    manifest = json.loads(inputs["split"].read_text(encoding="utf-8"))
    del manifest["max_steps"]
    inputs["split"].write_text(json.dumps(manifest if cap is None else {**manifest, "max_steps": cap}), encoding="utf-8")
    with pytest.raises(ValueError, match="max_steps"):
        play(inputs, tmp_path / "run", [])
    assert not (tmp_path / "run").exists()


def test_an_answer_on_the_last_step_counts_and_one_after_it_does_not(tmp_path):
    for cap, end in ((3, "finish"), (2, "episode_over")):
        folder = tmp_path / str(cap)
        folder.mkdir()
        inputs = qa_inputs(folder, max_steps=cap)
        answer = answer_of(DATASET.load(inputs))
        run, _ = play(inputs, folder / "run", [reply(TASK, READ), reply(submit(answer))])
        row = run["episodes"][0]
        assert (row["end"], row["tool_calls"]) == (end, cap)
        assert row["scores"]["structure_ok"] is row["scores"]["provenance_ok"] is (end == "finish")


def test_a_question_is_scored_by_the_answer_that_its_server_accepted(tmp_path):
    inputs = qa_inputs(tmp_path)
    port = DATASET.load(inputs)
    case_id = port.case_ids("dev")[0]
    run, _ = play(inputs, tmp_path / "run", [reply(TASK, READ, submit(answer_of(port)))])
    folder = tmp_path / "run/episode_00000"
    assert run["episodes"][0]["scores"] == port.evaluate(case_id, None, folder)
    unopened = port.evaluate(case_id, None, tmp_path / "no_session")
    assert not unopened["structure_ok"] and unopened["direct_numeric_match"] is None


def test_a_refused_submission_says_why(tmp_path):
    inputs = qa_inputs(tmp_path)
    port = DATASET.load(inputs)
    wrong = {**answer_of(port), "confidence": 2, "provenance": {"fact_id": "unknown", "features": ["unknown"]}}
    report = check_answer(wrong, port.dataset.public_fact(port.case_ids("dev")[0]))
    issues = [*report["structure_issues"], *report["provenance_issues"]]
    _, prompts = play(inputs, tmp_path / "run", [reply(TASK, READ), reply(submit(wrong)), reply(submit(wrong))], max_turns=3)
    assert issues and all(issue in prompts[2] for issue in issues)
