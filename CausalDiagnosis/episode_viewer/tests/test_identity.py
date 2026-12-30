"""Only invented local records. Exercise the default review without raw dataset access."""
import json

import pytest

from CausalDiagnosis.episode_viewer.explorer.declared_page import page


def _write(path, record):
    path.write_text(json.dumps(record), encoding="utf-8")


def _run(root, qa=False):
    folder = root / "episode_00000"
    folder.mkdir()
    task = {"qa_id": "example", "fact_id": "sensor"} if qa else {"case_id": "example"}
    task["question"] = "Inspect the device."
    response = json.dumps({"result": task})
    # The scripted task carries an extra policy absent from get_task.
    if not qa:
        task["replay_policy"] = "Reproduce the tool calls."
    args = {"answer": {"direct_answer": "12"}} if qa else {"root_cause": "pump"}
    calls = [{"tool": "get_task", "response": response},
             {"tool": "submit_answer" if qa else "submit_diagnosis", "tool_args": args,
              "response": '{"result":{"accepted":true}}'}]
    row = {"folder": folder.name, "case_id": "example", "end": "finish", "tool_calls": len(calls),
           "scores": {"quality": True}, "model_calls": 1}
    run = {"format": "declared_episode_run", "episodes": [row], "case_ids": [row["case_id"]],
           "dataset": "industryasseteqa_pdm" if qa else "faultarena", "status": "completed"}
    _write(root / "run.json", run)
    _write(folder / "task.json", task)
    _write(folder / "result.json", row)
    _write(folder / "episode.json", {"question": json.dumps(task), "answer": "My report", "trajectory": calls,
                                    "end": row["end"], "model_calls": 1})
    _write(folder / "trajectory.json", calls)
    (folder / "answer.txt").write_text("My report", encoding="utf-8")
    (folder / "hidden").mkdir()
    if qa:
        _write(folder / "hidden/episode.json", {"answer": args["answer"]})
    else:
        _write(folder / "hidden/replay.json", {"submission": args})
    return folder


@pytest.mark.parametrize("qa", [False, True])
@pytest.mark.parametrize("change", ["task", "question", "same length", "get_task", "answer", "order",
                                    "submission", "model calls", "end", "score type"])
def test_conflicting_episode_records_are_refused_without_dataset_access(tmp_path, qa, change):
    folder = _run(tmp_path, qa)
    assert "My report" in page(folder)
    if change == "answer":
        (folder / "answer.txt").write_text("Unrelated report", encoding="utf-8")
    elif change == "submission":
        if qa:
            _write(folder / "hidden/episode.json", {"answer": {"direct_answer": "13"}})
        else:
            _write(folder / "hidden/replay.json", {"submission": {"root_cause": "motor"}})
    else:
        paths = {"task": folder / "task.json", "order": tmp_path / "run.json",
                 "same length": folder / "trajectory.json", "score type": folder / "result.json"}
        path = paths.get(change, folder / "episode.json")
        value = json.loads(path.read_text(encoding="utf-8"))
        if change == "task":
            value["qa_id" if qa else "case_id"] = "other"
        elif change == "question":
            value["question"] = json.dumps({**json.loads(value["question"]), "question": "A different question"})
        elif change == "same length":
            value[0]["response"] = '{"result":{"question":"Same count, wrong call"}}'
        elif change == "get_task":
            value["trajectory"][0]["response"] = '{"result":{"question":"A different question"}}'
            _write(folder / "trajectory.json", value["trajectory"])
        elif change == "order":
            value["case_ids"] = ["other"]
        elif change == "model calls":
            value["model_calls"] = True
        elif change == "end":
            value["end"] = "error"
        else:
            value["scores"]["quality"] = 1
        _write(path, value)
    with pytest.raises(SystemExit):
        page(folder)


def test_the_answer_of_the_model_is_not_a_reference(tmp_path):
    folder = _run(tmp_path)
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    _write(folder / "result.json", {**result, "final_answer": "Model output"})
    shown = page(folder)
    assert "Model output" in shown and "No reference answer saved" in shown
    (folder / "hidden/reference.txt").write_text("Expert answer", encoding="utf-8")
    assert '<pre class="reference">\nExpert answer</pre>' in page(folder)


def test_an_older_task_can_be_identified_only_by_qa_id(tmp_path):
    folder = tmp_path / "one"
    folder.mkdir()
    _write(tmp_path / "run.json", {"format": "declared_episode_run"})
    _write(folder / "task.json", {"qa_id": "question7", "question": "What is the mean?"})
    _write(folder / "episode.json", {"trajectory": [], "answer": "12"})
    shown = page(folder)
    assert "question7" in shown and "What is the mean?" in shown
    assert '<pre class="final-text">\n12</pre>' in shown


@pytest.mark.parametrize("step, linked", [
    ({"status": "surprise", "observed": {"stands": "already read"}}, False),
    ({"status": "failed", "observed": None}, False),
    ({"status": "done", "tool": "recall"}, False),
    ({"status": "surprise", "observed": {"refused": "no budget"}}, True),
    ({"status": "done"}, True),
])
def test_only_executed_plan_steps_link_to_calls(tmp_path, step, linked):
    folder = _run(tmp_path)
    played = json.loads((folder / "episode.json").read_text(encoding="utf-8"))
    action = {"tool": "inspect", "args": {}, **step}
    played["plans"] = [{"steps": [action]}]
    played["trajectory"][0] = {"tool": action["tool"], "tool_args": {}, "response": '{"refused":"no budget"}'}
    _write(folder / "episode.json", played)
    _write(folder / "trajectory.json", played["trajectory"])
    assert ('data-index="0"' in page(folder)) is linked
