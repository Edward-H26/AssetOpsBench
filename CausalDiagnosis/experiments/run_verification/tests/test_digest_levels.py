"""The digests of the level without the diagnostics server: the texts and the scripted families compose every preset again by
the driver's switch and keep the digests of that level under keys that carry the switch's marker after the family. A text or a
listing that only that level reads moves its marked keys and no twin, a text of the level with the server moves no marked key,
the process episodes of the level end as their twins end, and the composition, the start and the preset lists differ from the
level with the server in nothing but the field of the server."""
import dataclasses
import json

import pytest

from CausalDiagnosis.experiments.run_verification import invariant_digests as asset_digests
from CausalDiagnosis.experiments.run_verification.invariant_digests import digest
from CausalDiagnosis.experiments.run_verification.tests.test_invariant_digests import default_facts_path, needs_data
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import digest_families as families


def narrow(monkeypatch, process):
    """presets() narrowed to its first name in both modules, process_presets() to the given names and the scripted family to one
    seed, as the digest tests keep their computations short."""
    first = asset_digests.presets()[:1]
    for module in (asset_digests, families):
        monkeypatch.setattr(module, "presets", lambda: first)
        monkeypatch.setattr(module, "SCRIPTED_SEEDS", 1)
    monkeypatch.setattr(asset_digests, "process_presets", lambda: list(process))
    return first[0]


def computed(chosen):
    """The digests of the chosen families through compute(), the function main() calls."""
    return asset_digests.compute(default_facts_path(), chosen)[0]


def moved(before, after):
    return sorted(key for key in after if before.get(key) != after[key])


@needs_data
def test_t1_a_text_that_only_the_level_without_the_server_reads_moves_marked_keys_alone(monkeypatch):
    """The evidence forms that the briefing names without the diagnostics server are read by no key of the level with it: a
    planted value of them moves keys of the texts family, and each key it moves is a key of the level without the server."""
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment import briefing

    narrow(monkeypatch, [])
    before = computed(("texts",))
    monkeypatch.setattr(briefing, "ACTION_EVIDENCE_FORMS", "planted evidence forms")
    changed = moved(before, computed(("texts",)))
    assert changed
    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    assert all(key.startswith(f"texts.{word}.") for key in changed), changed


@needs_data
def test_t2_a_text_that_only_the_level_with_the_server_reads_moves_no_marked_key(monkeypatch):
    """The mirror of T1: the evidence forms of the briefing with the diagnostics server move keys, none of the level without it."""
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment import briefing

    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    narrow(monkeypatch, [])
    before = computed(("texts",))
    monkeypatch.setattr(briefing, "EVIDENCE_FORMS", "planted evidence forms")
    changed = moved(before, computed(("texts",)))
    assert changed and not [key for key in changed if key.startswith(f"texts.{word}.")], changed


@needs_data
def test_t3_the_agent_texts_of_the_level_follow_the_system_prompt_without_the_server(monkeypatch):
    """A sentence planted in the system prompt that the agent reads without the diagnostics server moves the four agent texts of
    the level without the server and none of the four of the level with it."""
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent import prompts

    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    parts = ("system", "orientation", "planning", "summary")
    narrow(monkeypatch, [])
    before = computed(("texts",))
    monkeypatch.setattr(prompts, "SYSTEM_PROMPT_WITHOUT_SERVER", prompts.SYSTEM_PROMPT_WITHOUT_SERVER + " A planted sentence.")
    after = computed(("texts",))
    assert [part for part in parts if after[f"texts.{word}.agent.{part}"] == before[f"texts.{word}.agent.{part}"]] == []
    assert [part for part in parts if after[f"texts.agent.{part}"] != before[f"texts.agent.{part}"]] == []


@needs_data
def test_t4_a_task_tool_that_the_listing_without_the_server_leaves_out_moves_the_marked_keys_of_the_rows_alone(monkeypatch):
    """The level that a task entry of the contract of the rows declares decides the listing without the diagnostics server
    alone: the first task call of the rows plan whose entry is served on every row, declared for the rows with the server
    instead, moves the marked replies of the rows and the marked tool listing of the task server, and no key of the level with
    the server."""
    from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_name
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as contract

    name = narrow(monkeypatch, [])
    config = asset_digests.preset(name)
    healthy = tuple(config.healthy[component] for component in config.components)
    tool = next(tool for server, tool, _arguments in families.rows_plan(config, healthy)
                if server == contract.TASK_SERVER and contract.entries(server)[tool]["level"] == contract.EVERY_ROW)
    before = computed(("scripted", "texts"))
    monkeypatch.setitem(contract.load_contract()["tools"][contract.TASK_SERVER][tool], "level", contract.WITH_MCP)
    changed = moved(before, computed(("scripted", "texts")))
    assert changed
    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    assert all(key.startswith((f"scripted.{word}.", f"texts.{word}.")) for key in changed), changed
    assert f"scripted.{word}.rows.{name}.{episode_name(0)}.replies" in changed
    assert f"texts.{word}.rows.tools.{name}.{contract.TASK_SERVER}" in changed
    assert f"texts.rows.tools.{name}.{contract.TASK_SERVER}" not in changed


def play_record(argv, run):
    """What a play of the driver leaves in its run folder: the preset, whether the arguments of the level without the server
    were given, the servers of run.json, the rows of scores.csv and, per seed, each entry of trajectory.json as its server, its
    tool and whether it holds an error."""
    from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_folder, read_rows

    rows = read_rows(run)
    entries = {row["seed"]: [[step["server"], step["tool"], step["error"] is not None]
                             for step in json.loads((episode_folder(run, row) / "trajectory.json").read_text(encoding="utf-8"))]
               for row in rows}
    return {"name": argv[argv.index("--config") + 1], "level": all(flag in argv for flag in asset_digests.WITHOUT_SERVER),
            "servers": json.loads((run / "run.json").read_text(encoding="utf-8"))["servers"], "rows": rows, "entries": entries}


def plan_of(name, servers):
    """The pairs of server and tool of the scripted wiring plan that the servers of a run give, in order."""
    from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.scripted_wiring_check import ScriptedBackend

    return [[server, tool] for _task, server, tool, _arguments in ScriptedBackend(servers, get_profile(asset_digests.preset(name).asset_id)).steps]


def ends_as_its_twin(twin, level):
    """The relation END between a play of a preset without the switch and its play with it, for every seed: no error and the same
    end reason, finisher and refusals in both rows, each trajectory the plan of its own servers to its last step, and the entries
    of the level those of the twin on the servers that the level registers, its last entry without an error."""
    assert twin["rows"] and len(twin["rows"]) == len(level["rows"]), (len(twin["rows"]), len(level["rows"]))
    for a, b in zip(twin["rows"], level["rows"]):
        ta, tb = twin["entries"][a["seed"]], level["entries"][b["seed"]]
        cells = {key: (a[key], b[key]) for key in ("seed", "error", "end_reason", "finish_by", "runner_end", "refusals")}
        assert (a["seed"] == b["seed"] and a["error"] == b["error"] == "" and a["end_reason"] == b["end_reason"] != ""
                and a["finish_by"] == b["finish_by"] and a["refusals"] == b["refusals"]), cells
        assert [entry[:2] for entry in ta] == plan_of(twin["name"], twin["servers"]), cells
        assert [entry[:2] for entry in tb] == plan_of(level["name"], level["servers"]), cells
        assert tb and tb == [entry for entry in ta if entry[0] in level["servers"]] and not tb[-1][2], (cells, ta, tb)


@needs_data
def test_t5_the_process_episodes_of_the_level_replay_and_end_as_their_twins_end(monkeypatch):
    """The scripted family played through the server processes at both levels: two computations give equal keys of the level
    without the server, each episode of that level ends as its twin ends, and a value of the state file that is no clock moves
    the key of that file at both levels and no other key."""
    from CausalDiagnosis.experiments.episode_runners import run_episodes
    from CausalDiagnosis.experiments.episode_runners.run_folder_layout import STATE_FILE, episode_name

    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    process = asset_digests.process_presets()[:1]
    narrow(monkeypatch, process)
    monkeypatch.setattr(families.ROWS, "scripted", lambda facts, flags=(): {})
    plays, driver = [], run_episodes.main

    def recorded(argv):
        run = driver(argv)
        plays.append(play_record(argv, run))
        return run

    monkeypatch.setattr(run_episodes, "main", recorded)
    first = computed(("scripted",))
    monkeypatch.setattr(run_episodes, "main", driver)
    second = computed(("scripted",))
    marked = sorted(key for key in second if key.startswith(f"scripted.{word}."))
    assert marked and {key: first.get(key) for key in marked} == {key: second[key] for key in marked}
    twins, levels = [play for play in plays if not play["level"]], [play for play in plays if play["level"]]
    assert [play["name"] for play in twins] == [play["name"] for play in levels] == process
    for twin, level in zip(twins, levels):
        ends_as_its_twin(twin, level)
    written = run_episodes.play_one_episode.update_state

    def with_a_value(state_path, **fields):
        written(state_path, **fields, **({"control_value": 1} if "episode_ended_at" in fields else {}))

    monkeypatch.setattr(run_episodes.play_one_episode, "update_state", with_a_value)
    key = f"{process[0]}.{episode_name(0)}.{STATE_FILE}"
    assert moved(second, computed(("scripted",))) == sorted([f"scripted.{key}", f"scripted.{word}.{key}"])


def test_p1_the_level_is_its_preset_with_the_fields_that_the_drivers_switch_changes():
    """preset(name) is the preset as load_config composes it, and under the driver arguments of the level the same preset with
    the fields in which the driver's composition with them differs from its composition without them, each with the value of
    the composition with them: on every preset the field of the diagnostics server alone, off."""
    from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config
    from CausalDiagnosis.experiments.episode_runners.run_episodes import command_line

    flags = asset_digests.WITHOUT_SERVER

    def composed(name, extra):
        return command_line.configure(command_line.build_parser().parse_args(["--config", name, *extra]))[1]

    def apart(a, b):
        return {field.name: getattr(b, field.name) for field in dataclasses.fields(b) if getattr(a, field.name) != getattr(b, field.name)}

    for name in asset_digests.presets():
        twin, level = asset_digests.preset(name), asset_digests.preset(name, flags)
        assert twin.to_json() == load_config(name)[1].to_json(), name
        a, b = twin.to_json(), level.to_json()
        assert {key for key in {**a, **b} if a.get(key) != b.get(key)} == {"diagnostics_server"} and b["diagnostics_server"] is False, name
        driver = apart(composed(name, ()), composed(name, flags))
        assert driver and apart(twin, level) == driver, (name, driver)


def test_p2_the_marker_is_the_destination_of_the_drivers_switch_and_a_reserved_preset_name(tmp_path, monkeypatch):
    from CausalDiagnosis.experiments.episode_runners import run_configuration
    from CausalDiagnosis.experiments.episode_runners.run_episodes import command_line
    from CausalDiagnosis.utils.paths import CONFIGS

    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    parser = command_line.build_parser()
    assert getattr(parser.parse_args(list(asset_digests.WITHOUT_SERVER)), word) is True
    assert getattr(parser.parse_args([]), word) is False
    assert word in asset_digests.RESERVED_PRESET_NAMES
    for name in asset_digests.RESERVED_PRESET_NAMES:
        folder = tmp_path / name
        folder.mkdir()
        (folder / f"{name}.json").write_bytes((CONFIGS / "layer_presets" / "base.json").read_bytes())
        monkeypatch.setattr(run_configuration, "CONFIGS", folder)
        with pytest.raises(SystemExit, match=name):
            asset_digests.presets()


@needs_data
def test_p3_every_marked_key_has_its_twin_and_only_the_level_free_keys_and_the_file_of_the_server_have_none(monkeypatch):
    """With the marker taken out the keys of the level without the server are keys of the level with it, and the keys of that
    level that have no such key are those that no level computes (the program's own, outside scripted_episodes and level_texts)
    and those of the file that the diagnostics server alone writes."""
    from CausalDiagnosis.experiments.episode_runners.run_configuration import load_world
    from CausalDiagnosis.experiments.episode_runners.run_folder_layout import PREDICTIONS_FILE

    word = asset_digests.marker(asset_digests.WITHOUT_SERVER)
    narrow(monkeypatch, asset_digests.process_presets()[:1])
    out = computed(("scripted", "texts"))
    _facts, cycles, blocks = load_world(None)
    of_a_level = {*asset_digests.scripted_episodes(default_facts_path()), *asset_digests.level_texts((cycles, blocks), {}, default_facts_path())}
    unmarked = {key for key in out if key.split(".")[1] != word}
    twins = {key.replace(f".{word}.", ".", 1) for key in out if key.split(".")[1] == word}
    server_file = {key for key in unmarked if key.startswith("scripted.") and key.endswith(f".{PREDICTIONS_FILE}")}
    assert twins and twins <= unmarked, sorted(twins - unmarked)
    assert unmarked - twins == (unmarked - of_a_level) | server_file


@needs_data
def test_p4_the_start_does_not_read_the_level(monkeypatch):
    """The start, the schedule, the hazard table and the fix history of every preset and every start seed are those of its level
    with the server, so rows with and without the server play the same starts."""
    from CausalDiagnosis.experiments.episode_runners.run_configuration import load_world

    flags = asset_digests.WITHOUT_SERVER
    _facts, cycles, blocks = load_world(None)
    twin = asset_digests.start_digests((cycles, blocks), {})
    compose = asset_digests.preset
    monkeypatch.setattr(asset_digests, "preset", lambda name: compose(name, flags))
    assert asset_digests.start_digests((cycles, blocks), {}) == twin


@needs_data
def test_p5_the_plays_of_the_rows_follow_the_listing_of_each_level(tmp_path, monkeypatch):
    """On every preset and at both levels the episode of the rows plays the plan of the rows filtered by the listing of its
    configuration, to the finish of the plan, and the calls without the server are calls with it."""
    from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_name
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import tools_for

    flags = asset_digests.WITHOUT_SERVER
    plans, plan = [], families.rows_plan
    monkeypatch.setattr(families, "rows_plan", lambda config, hidden: plans.append(plan(config, hidden)) or plans[-1])
    for name in asset_digests.presets():
        played = {}
        for label, config in (("twin", asset_digests.preset(name)), ("level", asset_digests.preset(name, flags))):
            replies = families.play_rows(config, 0, default_facts_path(), tmp_path / name / label / episode_name(0))["replies"]
            calls = [(server, tool) for server, tool, _text, _error in replies]
            listed = [(server, tool) for server, tool, _arguments in plans[-1] if tool in tools_for(server, config)]
            assert calls and calls[-1] == tuple(plans[-1][-1][:2]) and calls == listed, (name, label, calls, listed)
            played[label] = calls
        assert set(played["level"]) <= set(played["twin"]), name


@needs_data
def test_p6_an_episode_of_the_rows_at_the_level_replays_byte_for_byte(tmp_path):
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment.layers import layer_2_real_time as real_time
    from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_name

    name = next(name for name in asset_digests.presets() if real_time.thinking(asset_digests.preset(name), 1))
    config = asset_digests.preset(name, asset_digests.WITHOUT_SERVER)
    first = families.play_rows(config, 0, default_facts_path(), tmp_path / "a" / episode_name(0))
    second = families.play_rows(config, 0, default_facts_path(), tmp_path / "b" / "c" / episode_name(0))
    assert {rel: digest(value) for rel, value in first.items()} == {rel: digest(value) for rel, value in second.items()}


def test_p7_the_preset_lists_do_not_depend_on_the_level(monkeypatch):
    flags = asset_digests.WITHOUT_SERVER
    today = asset_digests.process_presets(), families.aob_presets()
    compose = asset_digests.preset
    for module in (asset_digests, families):
        monkeypatch.setattr(module, "preset", lambda name: compose(name, flags))
    assert (asset_digests.process_presets(), families.aob_presets()) == today


def test_p8_a_preset_file_that_no_code_names_composes_at_the_level(tmp_path, monkeypatch):
    from CausalDiagnosis.experiments.episode_runners import run_configuration
    from CausalDiagnosis.utils.paths import CONFIGS, preset_files

    for path in preset_files(run_configuration.CONFIGS).values():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    base = json.loads((CONFIGS / "layer_presets" / "base.json").read_text(encoding="utf-8"))
    (tmp_path / "added_preset.json").write_text(json.dumps({**base, "name": "added_preset"}), encoding="utf-8")
    monkeypatch.setattr(run_configuration, "CONFIGS", tmp_path)
    assert "added_preset" in asset_digests.presets()
    assert asset_digests.preset("added_preset", asset_digests.WITHOUT_SERVER).diagnostics_server is False
