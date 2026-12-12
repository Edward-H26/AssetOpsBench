"""Registered ports share one driver, including an independently declared alias."""

import copy
import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest

from CausalDiagnosis.datasets.declared_episodes import EpisodeDataset, discover
from CausalDiagnosis.frameworks.FaultArena.episode_port import make_episode, score_trace
from CausalDiagnosis.frameworks.IndustryAssetEQA.data import QADataset
from CausalDiagnosis.frameworks.IndustryAssetEQA.splits import make_split
from CausalDiagnosis.frameworks.IndustryAssetEQA.tests.test_qa import records
from CausalDiagnosis.frameworks.FaultArena.download import download_release
from CausalDiagnosis.frameworks.FaultArena.data import FaultArenaRelease
from CausalDiagnosis.frameworks.FaultArena.tests.test_release import payloads, fetcher
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import main, run_dataset, validate_dataset
from CausalDiagnosis.utils.paths import PACKAGE, ROOT

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD3kAAAAASUVORK5CYII="


STEPS = 50  # a step cap that no episode of these tests reaches


@pytest.fixture
def anyio_backend():
    return "asyncio"


def qa_inputs(root, max_steps=STEPS):
    fact, question, _ = records()
    second = copy.deepcopy(fact)
    second.update(fact_id="fact_b", asset_id="asset_b")
    second_question = {**question, "qa_id": "question_b", "fact_id": "fact_b"}
    facts, qa, split = root / "facts.jsonl", root / "qa.jsonl", root / "split.json"
    facts.write_text("\n".join(map(json.dumps, (fact, second))), encoding="utf-8")
    qa.write_text("\n".join(map(json.dumps, (question, second_question))), encoding="utf-8")
    dataset = QADataset.load(facts, qa)
    manifest = make_split(dataset, facts, qa, max_steps=max_steps)
    split.write_text(json.dumps(manifest), encoding="utf-8")
    return {"facts": facts, "qa": qa, "split": split}


def release_inputs(root, *, images=False, cyclic=False):
    content = payloads(cycle=cyclic)
    all_cases = [json.loads(line) for line in content["data/all.jsonl"].decode().splitlines()]
    for record in all_cases:
        record["is_multimodal"], record["image_paths"] = images, ["images/example.png"] if images else []
        for action in record["case"]["hidden_environment"]:
            if action["match_tool"] == "report":
                action["match_tool"] = "submit_diagnosis"
            action["action_cost"] = 2 if action["match_tool"] == "inspect" else 0
            if images and action["match_tool"] == "inspect":
                action["observation"]["image_path"] = "images/example.png"
    for key, values in (("all", all_cases), ("train", all_cases[:1]), ("test", all_cases[1:])):
        content[f"data/{key}.jsonl"] = "\n".join(map(json.dumps, values)).encode()
    empty = {"type": "object", "properties": {}, "additionalProperties": False}
    tools = [{"name": "inspect", "description": "Read the public sample observation.", "parameters": empty, "category": "inspection", "cost": 2},
             {"name": "submit_diagnosis", "description": "Submit a diagnosis and finish.", "category": "diagnosis", "cost": 0,
              "parameters": {"type": "object", "properties": {"root_cause": {"type": "string"}, "solution": {"type": "string"}},
                             "required": ["root_cause", "solution"]}}]
    content["tools/tools_schema.json"] = json.dumps({"tools": tools}).encode()
    for key in [key for key in content if key.startswith("tools/toolslist/")]:
        del content[key]
    for tool in tools:
        content[f"tools/toolslist/{tool['name']}.json"] = json.dumps(tool).encode()
    if images:
        content["images/example.png"] = base64.b64decode(PNG)
    release = root / "release"
    download_release(release, fetch=fetcher(content), include_images=images)
    return {"release": release}


def reply(*steps):
    return {"text": json.dumps({"why": "Use the released measurements.", "steps": list(steps)})}


def test_discovery_lists_ports_without_loading_data_and_rejects_unknown_inputs(tmp_path, capsys):
    assert {"industryasseteqa_pdm", "faultarena"} <= discover().keys()
    assert main(["--list"]) == 0
    assert "industryasseteqa_pdm" in capsys.readouterr().out
    with pytest.raises(ValueError, match="requires exactly"):
        discover()["industryasseteqa_pdm"].load({"release": tmp_path})


def test_declared_port_preserves_the_existing_framework_command_and_cluster_identity():
    from CausalDiagnosis.__main__ import framework_commands
    from CausalDiagnosis.experiments.run_verification.run_identity_file_lists import lists_of

    assert framework_commands()["industryasseteqa"]["qa"] == "CausalDiagnosis.frameworks.IndustryAssetEQA.cli"
    assert lists_of("CausalDiagnosis/frameworks/IndustryAssetEQA/cluster/run_qa.sh") == ("cluster",)


def test_adapter_identity_covers_helpers_outside_the_data_descriptor_folder(tmp_path, monkeypatch):
    descriptor = tmp_path / "data_port"
    descriptor.mkdir()
    (descriptor / "episode.json").write_text("{}")
    package = tmp_path / "invented_adapter_pkg"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "episode_port.py").write_text("def load(inputs):\n    return inputs\n")
    helper = package / "helper.py"
    helper.write_text("VALUE = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    port = EpisodeDataset("invented", "qa", "invented_adapter_pkg.episode_port:load", ("facts",), descriptor)
    before = port.source_identity()
    helper.write_text("VALUE = 2\n")
    after = port.source_identity()
    helper_key = next(key for key in before if Path(key).name == "helper.py")
    descriptor_key = next(key for key in before if Path(key).name == "episode.json")
    assert before[helper_key] != after[helper_key]
    assert before[descriptor_key] == after[descriptor_key]


def test_registered_adapter_identity_includes_framework_metadata_with_portable_paths():
    identity = discover()["faultarena"].source_identity()
    assert "CausalDiagnosis/frameworks/FaultArena/__init__.py" in identity
    assert "CausalDiagnosis/datasets/faultarena/episode.json" in identity
    assert all(not name.startswith(("/", "\\")) and ":" not in name for name in identity)


PLAY = """
import asyncio, json, sys
from pathlib import Path
import CausalDiagnosis.agents.utils.chat_model
from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset

dataset, split, out, inputs = json.loads(sys.argv[1])

async def ask(messages, **kwargs):
    return {"text": "no plan"}

asyncio.run(run_dataset(discover()[dataset], {name: Path(path) for name, path in inputs.items()}, split, out, ask=ask, max_turns=1, settings={}))
"""
REPORT = """
import sys
for module in list(sys.modules.values()):
    print("loaded", getattr(module, "__file__", None), file=sys.stderr)
"""


def files_loaded_by(code, *args):
    """The files of the repository's own code that a process has loaded when the code ends, with an input that is at its end."""
    done = subprocess.run([sys.executable, "-c", code + REPORT, *args], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    paths = [Path(line.removeprefix("loaded ")) for line in done.stderr.splitlines() if line.startswith("loaded ")]
    return {path.relative_to(ROOT).as_posix() for path in paths if path.is_relative_to(PACKAGE) or path.is_relative_to(ROOT / "src")}


@pytest.mark.parametrize("dataset, split, make", [("industryasseteqa_pdm", "dev", qa_inputs), ("faultarena", "train", release_inputs)])
def test_a_run_hashes_every_file_of_the_repository_that_it_and_its_server_load(tmp_path, dataset, split, make):
    run = tmp_path / "run"
    inputs = {name: str(path) for name, path in make(tmp_path).items()}
    loaded = files_loaded_by(PLAY, json.dumps([dataset, split, str(run), inputs]))
    (tmp_path / "again").mkdir()
    launcher = (run / "episode_00000/launcher.py").read_text(encoding="utf-8")
    server = files_loaded_by(launcher.replace(str(run / "episode_00000"), str(tmp_path / "again")))
    record = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert loaded and server
    assert sorted((loaded | server) - set(record["code"]) - set(record["adapter_code"])) == []


def test_offline_validation_needs_no_endpoint_and_reports_selected_denominators(tmp_path):
    inputs = qa_inputs(tmp_path)
    report = validate_dataset(discover()["industryasseteqa_pdm"], inputs, "dev")
    assert report["valid"] and report["selected"] == report["validated"] == 1
    assert report["model_calls"] == 0 and report["semantic_quality"] is None
    args = ["--validate", "--dataset", "industryasseteqa_pdm", "--split", "dev"]
    for name, path in inputs.items():
        args.extend(["--input", f"{name}={path}"])
    assert main(args) == 0


@pytest.mark.anyio
@pytest.mark.parametrize("independent", [False, True])
async def test_registered_qa_and_an_independent_port_run_without_core_changes(tmp_path, monkeypatch, independent):
    inputs = qa_inputs(tmp_path)
    descriptor = discover()["industryasseteqa_pdm"]
    if independent:
        folder = tmp_path / "ports" / "another_qa"
        folder.mkdir(parents=True)
        (folder / "episode.json").write_text(json.dumps({"id": "another_qa", "kind": "maintenance_qa",
            "adapter": "independent_qa_port:load", "inputs": ["facts", "qa", "split"]}), encoding="utf-8")
        (tmp_path / "independent_qa_port.py").write_text(
            "from CausalDiagnosis.frameworks.IndustryAssetEQA.episode_port import QAPort\ndef load(inputs):\n    return QAPort(inputs)\n", encoding="utf-8")
        monkeypatch.syspath_prepend(str(tmp_path))
        descriptor = discover([tmp_path / "ports"])["another_qa"]
    port = descriptor.load(inputs)
    identifier = port.case_ids("dev")[0]
    fact = port.dataset.public_fact(identifier)
    answer = {"direct_answer": "12.5", "reasoning_answer": "The released mean is 12.5.", "confidence": 0.8,
              "provenance": {"fact_id": fact["fact_id"], "features": ["reading_mean"]}}
    prompts = []

    async def ask(messages, **kwargs):
        prompts.extend(messages)
        return reply({"tool": "get_task"}, {"tool": "read_fact"}, {"tool": "submit_answer", "args": {"answer": answer}})

    result = await run_dataset(descriptor, inputs, "dev", tmp_path / "run", ask=ask, max_turns=1, settings={"backend": "invented"}, limit=1)
    assert result["status"] == "completed"
    assert result["episodes"][0]["scores"]["provenance_ok"]
    assert "private_reference" not in json.dumps(prompts) and "private_label" not in json.dumps(prompts)
    assert result["adapter_code"]
    assert result["episodes"][0]["scores"]["semantic_quality"] is None
    if independent:
        assert result["dataset"] == "another_qa"


@pytest.mark.anyio
async def test_scripted_port_uses_the_same_driver_and_never_releases_reference_fields(tmp_path):
    inputs = release_inputs(tmp_path)
    prompts = []

    async def ask(messages, **kwargs):
        prompts.extend(messages)
        return reply({"tool": "get_task"}, {"tool": "inspect"},
                     {"tool": "submit_diagnosis", "args": {"root_cause": "A hypothesis", "solution": "A proposed repair"}})

    result = await run_dataset(discover()["faultarena"], inputs, "train", tmp_path / "run", ask=ask,
                               max_turns=1, settings={"backend": "invented"}, max_tool_calls=3)
    assert result["status"] == "completed", result
    scores = result["episodes"][0]["scores"]
    assert scores["submitted"] and scores["cost"] == 2
    assert scores["diagnosis_quality"] is None and not scores["official_matcher_parity"]
    assert "private invented answer" not in json.dumps(prompts)
    episode = json.loads((tmp_path / "run/episode_00000/episode.json").read_text())
    assert [item["tool"] for item in episode["trajectory"]] == ["get_task", "inspect", "submit_diagnosis"]


@pytest.mark.anyio
async def test_image_cases_stay_in_the_denominator_as_unsupported(tmp_path):
    inputs = release_inputs(tmp_path, images=True)

    async def never(*args, **kwargs):
        pytest.fail("an unsupported image case must not reach the text model")

    result = await run_dataset(discover()["faultarena"], inputs, "train", tmp_path / "run", ask=never,
                               max_turns=1, settings={"backend": "invented"})
    assert result["status"] == "incomplete" and len(result["case_ids"]) == 1
    assert result["episodes"][0]["end"] == "unsupported"
    summary = json.loads((tmp_path / "run/summary.json").read_text())
    assert summary["selected"] == summary["recorded"] == 1 and summary["ends"] == {"unsupported": 1}


@pytest.mark.anyio
async def test_images_enter_the_model_only_after_the_corresponding_tool_answers(tmp_path):
    inputs = release_inputs(tmp_path, images=True)
    prompts = []

    async def ask(messages, **kwargs):
        prompts.append(messages)
        if len(prompts) == 1:
            assert isinstance(messages[0]["content"], str) and PNG not in messages[0]["content"]
            return reply({"tool": "get_task"}, {"tool": "inspect"})
        content = messages[0]["content"]
        assert isinstance(content, list)
        images = [item for item in content if item["type"] == "image_url"]
        assert images == [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + PNG}}]
        assert PNG not in content[0]["text"] and "obs/2" in str(content)
        return reply({"tool": "submit_diagnosis", "args": {"root_cause": "A hypothesis", "solution": "A proposed repair"}})

    ask.supports_images = True
    result = await run_dataset(discover()["faultarena"], inputs, "train", tmp_path / "run", ask=ask,
                               max_turns=2, settings={"backend": "invented_multimodal"})
    assert result["status"] == "completed", result
    assert result["supports_images"] and "private invented answer" not in json.dumps(prompts)
    calls = json.loads((tmp_path / "run/episode_00000/llm_calls.json").read_text())
    assert "images" not in calls[0]["settings"]
    assert calls[1]["settings"]["images"][0]["observation_id"] == "obs/2"
    assert "data" not in calls[1]["settings"]["images"][0]


def test_cyclic_reference_is_not_repaired_or_given_a_trajectory_score(tmp_path):
    inputs = release_inputs(tmp_path, cyclic=True)
    release = FaultArenaRelease(inputs["release"])
    env = make_episode(release, "example_a", {})
    assert env.call("get_task", {})["result"]
    env.call("inspect", {})
    env.call("submit_diagnosis", {"root_cause": "guess", "solution": "repair"})
    score = score_trace(release.replay_case("example_a"), {"trace": env.trace, "submission": env.submission})
    assert not score["reference_dag_valid"] and score["mandatory_coverage"] is None
    assert score["precedence_satisfied"] is None


@pytest.mark.anyio
async def test_wrong_partition_or_input_identity_runs_no_model(tmp_path):
    inputs = qa_inputs(tmp_path)
    descriptor = discover()["industryasseteqa_pdm"]
    port = descriptor.load(inputs)

    async def never(*args, **kwargs):
        pytest.fail("invalid selection must not reach the model")

    with pytest.raises(ValueError, match="selected partition"):
        await run_dataset(descriptor, inputs, "dev", tmp_path / "wrong", ask=never, max_turns=1,
                          settings={}, case_ids=port.case_ids("test"))
    inputs["facts"].write_text(inputs["facts"].read_text() + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="hashes"):
        await run_dataset(descriptor, inputs, "dev", tmp_path / "drift", ask=never, max_turns=1, settings={})


@pytest.mark.anyio
async def test_every_selected_case_is_validated_before_any_episode_starts(tmp_path):
    inputs = qa_inputs(tmp_path)
    descriptor = discover()["industryasseteqa_pdm"]
    port = descriptor.load(inputs)
    identifiers = port.case_ids("dev") + port.case_ids("test")
    port.case_ids = lambda subset: identifiers
    checked = []

    def validate(case_id, limits):
        checked.append(case_id)
        if case_id == identifiers[-1]:
            raise ValueError("invented invalid case")

    port.validate_case = validate

    class Descriptor:
        def load(self, paths):
            return port

    async def never(*args, **kwargs):
        pytest.fail("a malformed later case must prevent all model requests")

    with pytest.raises(ValueError, match="invented invalid case"):
        await run_dataset(Descriptor(), inputs, "dev", tmp_path / "run", ask=never,
                          max_turns=1, settings={})
    assert checked == identifiers
    assert not (tmp_path / "run").exists()


@pytest.mark.anyio
@pytest.mark.parametrize("unusable", [0, 1, 40])
async def test_a_run_without_max_turns_has_no_request_limit(tmp_path, unusable):
    """Any number of unusable replies leaves the episode open, and a later usable one still finishes it."""
    inputs = qa_inputs(tmp_path)
    descriptor = discover()["industryasseteqa_pdm"]
    port = descriptor.load(inputs)
    fact = port.dataset.public_fact(port.case_ids("dev")[0])
    answer = {"direct_answer": "12.5", "reasoning_answer": "The released mean is 12.5.", "confidence": 0.8,
              "provenance": {"fact_id": fact["fact_id"], "features": ["reading_mean"]}}
    usable = reply({"tool": "get_task"}, {"tool": "read_fact"}, {"tool": "submit_answer", "args": {"answer": answer}})
    replies = iter([{"text": "no JSON"}] * unusable + [usable])

    async def ask(messages, **kwargs):
        return next(replies)

    result = await run_dataset(descriptor, inputs, "dev", tmp_path / "run", ask=ask, settings={"backend": "invented"}, limit=1)
    assert result["status"] == "completed" and result["max_turns"] is None
    assert result["episodes"][0]["model_calls"] == unusable + 1


def test_the_command_asks_for_no_max_turns(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MADE_UP_KEY", raising=False)
    with pytest.raises(SystemExit):
        main(["--dataset", "industryasseteqa_pdm", "--split", "dev", "--out", str(tmp_path / "run"), "--model", "made_up",
              "--base-url", "http://127.0.0.1:1/v1", "--api-key-env", "MADE_UP_KEY"])
    assert "set the environment variable MADE_UP_KEY" in capsys.readouterr().err
