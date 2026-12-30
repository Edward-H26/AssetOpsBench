"""Both local ports, using the original declared runner and invented records only."""
import asyncio
import json
import shutil

import pytest

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.datasets.tests.test_declared_episodes import qa_inputs, release_inputs, reply
from CausalDiagnosis.episode_viewer.explorer import ReviewError, record_json
from CausalDiagnosis.episode_viewer.explorer.review_reference import _release_path, reference
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset


def _records(folder):
    return tuple(json.loads(path.read_text(encoding="utf-8")) for path in (
        folder.parent / "run.json", folder / "task.json", folder / "result.json"))


def _play(root, dataset, inputs, subset, steps):
    async def ask(messages, **kwargs):
        assert steps, "an unsupported case must not call a model"
        return reply(*steps)

    result = asyncio.run(run_dataset(discover()[dataset], inputs, subset, root / "run",
                                     ask=ask, settings={}, max_turns=1))
    assert result["status"] == ("completed" if steps else "incomplete")
    return root / "run/episode_00000", [f"{name}={path}" for name, path in inputs.items()]


@pytest.fixture(scope="module")
def scripted(tmp_path_factory):
    root = tmp_path_factory.mktemp("invented")
    steps = [{"tool": "get_task"}, {"tool": "inspect"},
             {"tool": "submit_diagnosis", "args": {"root_cause": "Model guess", "solution": "Model repair"}}]
    return _play(root, "faultarena", release_inputs(root), "train", steps)


def test_scripted_reference_is_distinct_from_the_submission_and_the_run_stays_intact(scripted):
    folder, inputs = scripted
    before = {path: path.read_bytes() for path in folder.parent.rglob("*") if path.is_file()}
    run, task, row = _records(folder)
    assert "Model guess" in (folder / "episode.json").read_text(encoding="utf-8")
    assert reference(folder, run, task, row, inputs) == {"root_cause": "private invented answer"}
    assert _records(folder) == (run, task, row)
    assert before == {path: path.read_bytes() for path in folder.parent.rglob("*") if path.is_file()}


def test_an_unsupported_episode_can_have_a_reference_without_any_calls_or_scores(tmp_path):
    folder, inputs = _play(tmp_path, "faultarena", release_inputs(tmp_path, images=True), "train", [])
    run, task, row = _records(folder)
    assert row["scores"] is None and row["end"] == "unsupported"
    assert reference(folder, run, task, row, inputs) == {"root_cause": "private invented answer"}


def test_qa_selects_only_the_reference_answers_and_binds_all_three_inputs(tmp_path):
    paths = qa_inputs(tmp_path)
    port = discover()["industryasseteqa_pdm"].load(paths)
    fact = port.dataset.public_fact(port.case_ids("dev")[0])
    answer = {"direct_answer": "12.5", "reasoning_answer": "The mean is 12.5.", "confidence": 0.8,
              "provenance": {"fact_id": fact["fact_id"], "features": ["reading_mean"]}}
    steps = [{"tool": "get_task"}, {"tool": "read_fact"}, {"tool": "submit_answer", "args": {"answer": answer}}]
    folder, inputs = _play(tmp_path, "industryasseteqa_pdm", paths, "dev", steps)
    records = _records(folder)
    assert reference(folder, *records, inputs) == {"direct_answer": "private_reference", "reasoning_answer": "private_reasoning"}
    for name, path in paths.items():
        changed = tmp_path / f"other={name}"
        changed.write_bytes(path.read_bytes() + b"\n")
        options = [f"{key}={changed if key == name else value}" for key, value in paths.items()]
        with pytest.raises(ReviewError, match="digests"):
            reference(folder, *records, options)


def test_explicit_local_inputs_are_required_even_if_the_run_names_a_location(scripted):
    folder, inputs = scripted
    records = _records(folder)
    for options in ([], inputs * 2, ["release="], ["unregistered=x"], ["release"], [*inputs, "extra=x"]):
        with pytest.raises(ReviewError):
            reference(folder, *records, options)


@pytest.mark.parametrize("change", [
    "running", "failed", "foreign dataset", "wrong kind", "wrong split", "duplicate case", "case order",
    "wrong folder", "wrong result", "wrong task", "calls", "code", "adapter_code", "inputs",
])
def test_a_reference_is_bound_to_the_original_run_and_episode(scripted, tmp_path, change):
    original, inputs = scripted
    folder = shutil.copytree(original.parent, tmp_path / "copy") / original.name
    run, task, row = _records(folder)
    if change in ("running", "failed"):
        run["status"] = change
    elif change == "foreign dataset":
        run["dataset"] = "unregistered"
    elif change == "wrong kind":
        run["kind"] = "maintenance_qa"
    elif change == "wrong split":
        run["subset"] = "test"
    elif change == "duplicate case":
        run["case_ids"] *= 2
        run["episodes"].append({**row, "folder": "episode_00001"})
    elif change == "case order":
        run["case_ids"] = ["example_b"]
    elif change == "wrong folder":
        row["folder"] = "episode_00001"
    elif change == "wrong result":
        row["scores"]["submitted"] = 1  # numerically equal to true, a different JSON type
    elif change == "wrong task":
        task["question"] = "Another question"
        episode = json.loads((folder / "episode.json").read_text(encoding="utf-8"))
        episode["question"] = json.dumps(task)
        (folder / "episode.json").write_text(json.dumps(episode), encoding="utf-8")
    elif change == "calls":
        row["tool_calls"] += 1
        run["episodes"][0] = row
    else:
        run[change][next(iter(run[change]))] = "changed"
    (folder.parent / "run.json").write_text(json.dumps(run), encoding="utf-8")
    (folder / "task.json").write_text(json.dumps(task), encoding="utf-8")
    (folder / "result.json").write_text(json.dumps(row), encoding="utf-8")
    with pytest.raises(ReviewError) as error:
        reference(folder, run, task, row, inputs)
    assert "private invented answer" not in str(error.value)


@pytest.mark.parametrize("change", ["contents", "symlink", "extra tool"])
def test_the_manifest_alone_does_not_authorize_a_changed_release(scripted, tmp_path, change):
    folder, _ = scripted
    source = folder.parent.parent / "release"
    release = shutil.copytree(source, tmp_path / "release")
    if change == "extra tool":
        (release / "tools/toolslist/extra.json").write_text("{}", encoding="utf-8")
    else:
        data = release / "data/all.jsonl"
        if change == "contents":
            data.write_bytes(data.read_bytes() + b"\n")
        else:
            data.rename(tmp_path / "outside.jsonl")
            data.symlink_to(tmp_path / "outside.jsonl")
    with pytest.raises(ReviewError):
        reference(folder, *_records(folder), [f"release={release}"])


def test_stale_in_memory_records_cannot_select_a_different_reference(scripted):
    folder, inputs = scripted
    run, task, row = _records(folder)
    task["case_id"] = "example_b"
    with pytest.raises(ReviewError, match="original files"):
        reference(folder, run, task, row, inputs)


@pytest.mark.parametrize("name", ["trajectory.json", "answer.txt"])
def test_existing_extracted_files_must_match_the_played_episode(scripted, tmp_path, name):
    original, inputs = scripted
    folder = shutil.copytree(original.parent, tmp_path / "copy") / original.name
    played = json.loads((folder / "episode.json").read_text(encoding="utf-8"))
    extracted = json.dumps(played["trajectory"]) if name == "trajectory.json" else played["answer"]
    (folder / name).write_text(extracted, encoding="utf-8")
    assert reference(folder, *_records(folder), inputs) == {"root_cause": "private invented answer"}
    (folder / name).write_text("[]", encoding="utf-8")
    with pytest.raises(ReviewError, match="records disagree"):
        reference(folder, *_records(folder), inputs)


@pytest.mark.parametrize("text", ['{"case":{"id":1,"id":1}}', '[NaN]', '[-Infinity]', '[Infinity]', '[1e400]'])
def test_ambiguous_or_nonfinite_json_is_rejected_even_in_nested_records(text):
    with pytest.raises(ReviewError):
        record_json(text)


@pytest.mark.parametrize("name", ["", ".", "..", "../elsewhere", "/etc/file", "data/../file", r"data\file",
                                  "C:member", "a\x00b", None])
def test_nonportable_release_names_are_rejected_before_looking_up_a_file(tmp_path, name):
    with pytest.raises(ReviewError, match="member name"):
        _release_path(tmp_path, name)


def test_release_paths_must_remain_in_the_original_directory(tmp_path):
    root = tmp_path / "release"
    folder = root / "tools"
    folder.mkdir(parents=True)
    member = folder / "one.json"
    member.write_text('{"charge":1.5}', encoding="utf-8")
    assert _release_path(root, "tools/one.json") == member
    assert record_json(member.read_text(encoding="utf-8")) == {"charge": 1.5}
    (root / "alias").symlink_to(folder, target_is_directory=True)
    with pytest.raises(ReviewError, match="symbolic link"):
        _release_path(root, "alias/one.json")


@pytest.mark.parametrize("name", ["loop", "loop/file.json"])
def test_a_symbolic_link_cycle_is_a_review_error(tmp_path, name):
    link = tmp_path / "loop"
    link.symlink_to(link)
    with pytest.raises(ReviewError, match="symbolic link"):
        _release_path(tmp_path, name)
