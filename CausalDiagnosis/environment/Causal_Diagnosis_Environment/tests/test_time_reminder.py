"""The time reminder of the real-time clock (layers/layer_2_real_time.py, episode_config.py, env.py, briefing.py and the status of
the released evidence): a toggle of big layer 2 that no row of the ladder turns on and the loader refuses where no clock runs, off
in every registered preset, left out of the JSON of a configuration while it is off, and while it is on stated as
cycles_left after steps_left in every answer and in the status, as the contract's text in the clock block, and in one sentence of
level 1 of the rig's briefing, while the briefing of the AssetOpsBench servers, which the IBM rows read, states no reminder. With
those parts taken away the deterioration row with the switch on reads as the row itself, byte for byte."""
import dataclasses
import json

import pytest

from CausalDiagnosis.environment.Causal_Diagnosis_Environment import (
    briefing as rig_briefing,
)
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import env as rig
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import layers
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import (
    tool_contract as contract,
)
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import (
    EpisodeConfig,
)
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.tests.conftest import (
    order,
    read,
    submit_truth,
    wait,
)
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config
from CausalDiagnosis.utils.paths import CONFIGS, preset_files, preset_path

LADDER = ("base", "priced", "real_time", "advanced_real_time", "repair_rules", "deterioration")
ROW = "deterioration"  # a row with a clock
REMINDED = "deterioration with the time reminder"  # the same row with the switch on, which no preset is


def _configs():
    row = load_config(ROW)[1]
    return row, dataclasses.replace(row, time_reminder=True)


def _without_reminder(envelope):
    """An answer of the row with the switch on, with what the time reminder adds taken away: cycles_left, and the contract's text in the clock block of
    the profile that the opening answers."""
    out = {k: v for k, v in envelope.items() if k != "cycles_left"}
    result = out.get("result")
    if isinstance(result, dict) and isinstance(result.get("clock"), dict):
        out["result"] = {**result, "clock": {k: v for k, v in result["clock"].items() if k != "time_reminder"}}
    return out


def _answers(env, seed):
    """The answers of one scripted episode: the opening, a refused read, a read, a wait, the true diagnosis, an order on every
    faulty component and the finish, each step only while the episode runs."""
    answers = [env.reset(seed)]
    faulty = [c for c, level in zip(env.config.components, env.initial) if level != env.config.healthy[c]]
    steps = [lambda: env.step({"type": "read_sensors", "sensor_group": "no_such_group", "cycles": 1}), lambda: read(env),
             lambda: wait(env, 2), lambda: submit_truth(env), *(lambda c=c: order(env, c) for c in faulty),
             lambda: env.step({"type": "finish", "summary": "done"})]
    for step in steps:
        if env.done:
            break
        answers.append(step()[0])
    return answers


@pytest.mark.parametrize("k", range(len(LADDER)))
def test_the_loader_takes_the_time_reminder_only_on_a_row_with_a_clock(k):
    spec = {"layers": list(LADDER[1:k + 1]), "switches": {"time_reminder": "on"}}
    if not layers.compose({"layers": list(LADDER[1:k + 1])}).has_clock():
        with pytest.raises(ValueError, match="time_reminder needs a clock"):
            layers.compose(spec)
    else:
        assert layers.compose(spec).time_reminder is True, LADDER[k]
    assert (k >= 2) is layers.compose({"layers": list(LADDER[1:k + 1])}).has_clock()  # the rows base and priced run no clock


def test_the_time_reminder_loads_where_the_advanced_real_time_clock_alone_runs_the_clock_and_takes_a_boolean_alone():
    without_layer_2 = layers.compose({"layers": [n for n in LADDER[1:] if n != "real_time"], "switches": {"time_reminder": "on"}})
    assert without_layer_2.time_reminder is True and without_layer_2.clock_mode == "declared" and without_layer_2.has_clock()
    base = layers.compose({}).to_json()
    with pytest.raises(ValueError, match="time_reminder needs a clock"):
        EpisodeConfig.from_json({**base, "time_reminder": True})
    for value in (1, "on", None):
        with pytest.raises(ValueError, match="time_reminder must be a boolean"):
            EpisodeConfig.from_json({**load_config(ROW)[1].to_json(), "time_reminder": value})
    with pytest.raises(ValueError, match="time_reminder"):
        layers.compose({"layers": list(LADDER[1:]), "switches": {"time_reminder": "sometimes"}})


def test_the_time_reminder_is_a_toggle_of_the_real_time_clock_that_every_preset_leaves_off():
    owner = layers.SWITCHES["time_reminder"]
    switch = owner.SWITCHES["time_reminder"]
    assert owner.NAME == "real_time" and switch.toggle and not switch.needs and switch.paths == ("time_reminder",)
    assert "time_reminder" in owner.FIELDS and layers.OWNER["time_reminder"] == "real_time"
    assert not [path.stem for path in preset_files(CONFIGS).values() if load_config(path.stem)[1].time_reminder]
    stored = json.loads(preset_path(ROW).read_text(encoding="utf-8"))
    assert layers.compose({**stored, "switches": {**stored.get("switches", {}), "time_reminder": "on"}}) == _configs()[1]


def test_the_json_of_a_configuration_leaves_the_time_reminder_out_while_it_is_off_and_keeps_its_place_while_it_is_on():
    row, arm = _configs()
    off, on = row.to_json(), arm.to_json()
    assert "time_reminder" not in off and "time_reminder" not in EpisodeConfig().to_json() and on["time_reminder"] is True
    keys = list(off)
    keys.insert(keys.index("time_tools") + 1, "time_reminder")
    assert list(on) == keys and {k: v for k, v in on.items() if k != "time_reminder"} == off
    for config in (row, arm):
        assert EpisodeConfig.from_json(json.loads(json.dumps(config.to_json()))) == config
    assert EpisodeConfig.from_json({**off, "time_reminder": False}) == row


def test_the_clock_block_states_the_contract_text_of_the_time_reminder_last_and_only_while_it_is_on():
    row, arm = _configs()
    off, on = rig.clock_block(row), rig.clock_block(arm)
    assert "time_reminder" not in off and list(on)[-1] == "time_reminder" and {k: v for k, v in on.items() if k != "time_reminder"} == off
    text = contract.time_reminder(arm.asset_id)
    assert on["time_reminder"] == text == contract.load_contract(arm.asset_id)["time_reminder"]
    assert "time_reminder" not in contract.clock(arm.asset_id)  # the clock of the contract keeps its keys for every other preset
    assert all(part in text for part in ("cycle", "horizon", "steps left", "cycles_left", "steps_left")), text


def test_every_answer_states_cycles_left_after_steps_left_only_while_the_time_reminder_is_on(world):
    row, arm = _configs()
    for seed in (0, 3):
        off = _answers(rig.HydraulicRigEnv(*world, row), seed)
        on = _answers(rig.HydraulicRigEnv(*world, arm), seed)
        assert len(off) == len(on) and any("refused" in answer for answer in on)
        for answer in off:
            assert "cycles_left" not in answer
        for answer in on:
            keys = list(answer)
            assert keys[keys.index("steps_left") + 1] == "cycles_left" and answer["cycles_left"] == arm.horizon - answer["time"], answer
        assert [json.dumps(_without_reminder(answer)) for answer in on] == [json.dumps(answer) for answer in off]


def test_the_status_of_the_released_evidence_states_cycles_left_only_while_the_time_reminder_is_on(world, tmp_path):
    from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path
    from CausalDiagnosis.mcp_servers.Environment_Actions_MCP import (
        episode_state as episode,
    )

    released = {}
    row, arm = _configs()
    for name, config in ((ROW, row), (REMINDED, arm)):
        path = tmp_path / name / "episode.json"
        path.parent.mkdir()
        episode.start(path, 3, config, default_facts_path())
        released[name] = json.loads(episode.released_path(path).read_text(encoding="utf-8"))
    status, reminded = released[ROW]["status"], released[REMINDED]["status"]
    assert "cycles_left" not in status
    keys = list(reminded)
    assert keys[keys.index("steps_left") + 1] == "cycles_left" and reminded["cycles_left"] == arm.horizon - reminded["time"]
    assert {k: v for k, v in reminded.items() if k != "cycles_left"} == status
    assert "time_reminder" not in released[ROW]["rules"]["clock"] and released[REMINDED]["rules"]["clock"]["time_reminder"] == contract.time_reminder()


@pytest.mark.parametrize("surface", ("rig", "rows"))
def test_the_rig_briefing_states_the_time_reminder_in_one_sentence_of_level_1_only_while_it_is_on_and_the_rows_briefing_never(world, surface):
    if surface == "rig":
        engine, compose = rig.HydraulicRigEnv, rig_briefing.briefing
    else:
        from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_briefing
        from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import (
            RecordedRigEnv,
        )

        engine, compose = RecordedRigEnv, aob_briefing.briefing
    sentence = rig_briefing.REMINDER_SENTENCE
    row, arm = _configs()
    texts = {}
    for config in (row, arm):
        env = engine(*world, config)
        env.reset(0)
        profile = env.public_profile()
        loop = env.readings_loop()
        texts[config.time_reminder] = [compose(profile, dataclasses.replace(config, guidance_level=level), loop) for level in (1, 2, 3)]
    for off, on in zip(texts[False], texts[True]):
        assert sentence not in off
        if surface == "rows":  # the briefing of the AssetOpsBench servers keeps its bytes with the switch on, at every level
            assert on == off
            continue
        assert on.count(sentence) == 1
        level1 = on.split("\n\n", 1)[0]
        assert sentence in level1 and on.replace(f" {sentence}", "", 1) == off
    assert rig_briefing.reminder_sentences(row) == () and rig_briefing.reminder_sentences(arm) == (sentence,)
