"""The revision after repair of the repair rules (layers/layer_4_repair_rules.py, episode_config.py, env.py, the verifier, briefing.py,
aob_briefing.py and the descriptions of the action server): a toggle of big layer 4 that no row of the ladder turns on, off in every
registered preset but its arm, left out of the JSON of a configuration while it is off, and while it holds one more diagnosis after a
work order of the agent has closed, once, which keeps the level of every component with a work order, names those components in its
answer, is charged no misdiagnosis price, and is scored per component at the cycle at which its level was last stated. The engine
plays run on the repair rules row with the switch set, a row without deterioration and failure, so that every order closes on every
seed; the texts and the verdict keys read the arm against the deterioration row. With the switch off no answer, profile, briefing or
verdict changes."""
import dataclasses
import json

import pytest

from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.splits.development_split import development_starts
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
    events,
    finish,
    order,
    read,
    wait,
)
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.verifier import (
    released_from_env,
    verify,
)
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config
from CausalDiagnosis.utils.paths import CONFIGS, preset_files, preset_path

LADDER = ("base", "priced", "real_time", "advanced_real_time", "repair_rules", "deterioration")
ARM = "deterioration_revise_after_repair"  # the one preset that turns the revision after repair on
ROW = "deterioration"  # the row the arm repeats with the switch on
FINAL_KEYS = ("final_write_t", "final_truth_at_write", "first_write_all_correct")  # the verdict keys of the switch
SCORED = ("diagnosis_per_component", "diagnosis_all_correct", "faulty_set_right", "false_alarms", "pass", "success")
SEEDS = (0, 3)


def _configs():
    return load_config(ROW)[1], load_config(ARM)[1]


def _rules(on=True, **fields):
    """The repair rules row, every big layer up to the repair rules, with the switch on or off and the given fields replaced."""
    config = layers.compose({"layers": list(LADDER[1:5]), **({"switches": {"revise_after_repair": "on"}} if on else {})})
    return EpisodeConfig.from_json({**config.to_json(), **fields}) if fields else config


def _env(world, config, seed):
    env = rig.HydraulicRigEnv(*world, config)
    env.reset(seed)
    return env


def _verdict(env):
    return verify(env.log, released_from_env(env), env.oracle(), None)


def _diagnose(env, levels):
    return env.step({"type": "submit_diagnosis", "diagnosis": dict(levels), "evidence_ids": []})[0]


def _declare(env):
    return env.step({"type": "declare_insufficient_evidence", "separating_test": {"sensor_group": "tier1", "cycles": 1}, "evidence_ids": []})[0]


def _truth(env):
    return dict(zip(env.config.components, env.initial))


def _now(env):
    """The hidden combination at the current cycle."""
    return dict(zip(env.config.components, env.hidden))


def _faulty(env):
    return [c for c, level in zip(env.config.components, env.initial) if level != env.config.healthy[c]]


def _other(env, levels, component):
    """The levels with the component at another of its levels."""
    return {**levels, component: next(level for level in env.config.levels[component] if level != levels[component])}


def _until_closed(env, count=1):
    """Waits, as an agent would, until count work orders of the agent have closed."""
    while len(events(env.log, "work_order_closed")) < count and not env.done:
        wait(env)
    assert len(events(env.log, "work_order_closed")) >= count and not env.done


def test_the_revision_after_repair_is_a_toggle_of_the_repair_rules_that_every_preset_but_its_arm_leaves_off():
    owner = layers.SWITCHES["revise_after_repair"]
    switch = owner.SWITCHES["revise_after_repair"]
    assert owner.NAME == "repair_rules" and switch.toggle and not switch.needs and switch.paths == ("revise_after_repair",)
    assert "revise_after_repair" in owner.FIELDS and layers.OWNER["revise_after_repair"] == "repair_rules"
    on = {path.stem for path in preset_files(CONFIGS).values() if load_config(path.stem)[1].revise_after_repair}
    assert on == {ARM}
    row, arm = _configs()
    assert dataclasses.replace(arm, revise_after_repair=False) == row
    assert arm.revision_on() and not row.revision_on() and _rules().revision_on() and not _rules(on=False).revision_on()
    stored = json.loads(preset_path(ARM).read_text(encoding="utf-8"))
    assert stored["switches"] == {"revise_after_repair": "on"} and stored["layers"] == list(LADDER[1:])
    assert {k: v for k, v in stored.items() if k not in ("name", "description", "switches")} == {
        k: v for k, v in json.loads(preset_path(ROW).read_text(encoding="utf-8")).items() if k not in ("name", "description")}


def test_the_json_of_a_configuration_leaves_the_revision_out_while_it_is_off_and_takes_a_boolean_alone():
    row, arm = _configs()
    off, on = row.to_json(), arm.to_json()
    assert "revise_after_repair" not in off and "revise_after_repair" not in EpisodeConfig().to_json() and on["revise_after_repair"] is True
    keys = list(off)
    keys.insert(keys.index("fix_history") + 1, "revise_after_repair")
    assert list(on) == keys and {k: v for k, v in on.items() if k != "revise_after_repair"} == off
    for config in (row, arm):
        assert EpisodeConfig.from_json(json.loads(json.dumps(config.to_json()))) == config
    assert EpisodeConfig.from_json({**off, "revise_after_repair": False}) == row
    for value in (1, "on", None):
        with pytest.raises(ValueError, match="revise_after_repair must be a boolean"):
            EpisodeConfig.from_json({**off, "revise_after_repair": value})
    with pytest.raises(ValueError, match="revise_after_repair"):
        layers.compose({"layers": list(LADDER[1:]), "switches": {"revise_after_repair": "sometimes"}})


def test_the_contract_states_the_rule_and_the_row_of_the_diagnosis_may_carry_its_key():
    _row, arm = _configs()
    text = contract.revision(arm.asset_id)
    assert text == contract.load_contract(arm.asset_id)["revision"] and text
    assert rig_briefing.revision_sentences(arm) == (text,) and rig_briefing.revision_sentences(load_config(ROW)[1]) == ()
    assert not any(contract.REVISION_KEY in entry for entry in contract.load_contract()["tools"].values())  # the file states it on no row
    entry = contract.load_contract()["tools"][contract.DIAGNOSIS_TOOL]
    assert contract.row_problems(contract.DIAGNOSIS_TOOL, {**entry, contract.REVISION_KEY: contract.REVISION_AFTER}) == []


def test_after_a_close_one_more_diagnosis_keeps_the_level_of_every_component_with_a_work_order_and_names_them(world):
    for seed in SEEDS:
        env = _env(world, _rules(), seed)
        first, component = _truth(env), _faulty(env)[0]
        other = next(c for c in env.config.components if c != component)
        assert "refused" not in _diagnose(env, first)
        assert _diagnose(env, _other(env, first, other))["refused"] == rig.WRITE_LOCK_REASON  # no close yet
        order(env, component)
        _until_closed(env)
        asked = _other(env, _other(env, first, component), other)
        answer = _diagnose(env, asked)
        assert "refused" not in answer, answer
        assert answer["result"]["kept"] == [component] and answer["result"]["diagnosis"] == {**asked, component: first[component]}
        assert events(env.log, "submit_diagnosis")[-1]["kept"] == [component] and "kept" not in events(env.log, "submit_diagnosis")[0]
        assert _diagnose(env, first)["refused"] == rig.REVISED_REASON  # once
        assert _declare(env)["refused"] == rig.WRITE_LOCK_REASON  # a declaration never follows a diagnosis
        assert len(events(env.log, "submit_diagnosis")) == 2


def test_with_the_switch_off_or_after_a_declaration_a_diagnosis_after_a_close_keeps_the_refusal_of_one_write(world):
    for seed in SEEDS:
        off = _env(world, _rules(on=False), seed)
        first, component = _truth(off), _faulty(off)[0]
        _diagnose(off, first)
        order(off, component)
        _until_closed(off)
        assert _diagnose(off, _other(off, first, component))["refused"] == rig.WRITE_LOCK_REASON
        declared = _env(world, _rules(), seed)
        read(declared)
        assert "refused" not in _declare(declared)
        order(declared, component)
        _until_closed(declared)
        assert _diagnose(declared, first)["refused"] == rig.WRITE_LOCK_REASON  # a declaration stays final
        assert events(declared.log, "submit_diagnosis") == []


def test_the_misdiagnosis_price_is_charged_at_the_first_write_alone_and_the_revision_is_scored_at_its_own_cycle(world):
    """A first write that misses the start in the level of a component without a work order is charged the misdiagnosis price once;
    the revision that states the level of that component as it stands at the revision is charged nothing. The verdict scores the
    diagnosis of record, so it is all correct, while the Top-1 of the first write stays false, the predicate of the charge."""
    config = _rules()
    price = config.prices["misdiagnosis"]
    assert price > 0
    for seed in SEEDS:
        env = _env(world, config, seed)
        component = _faulty(env)[0]
        other = next(c for c in env.config.components if c != component)
        wrong = _other(env, _truth(env), other)
        _diagnose(env, wrong)
        assert [e["cost"] for e in events(env.log, "misdiagnosis")] == [price]
        order(env, component)
        _until_closed(env)
        at_revision = _now(env)
        fixed = {**at_revision, component: wrong[component]}
        assert _diagnose(env, fixed)["result"]["diagnosis"] == fixed
        assert [e["cost"] for e in events(env.log, "misdiagnosis")] == [price]  # the revision is charged nothing
        finish(env)
        verdict = _verdict(env)
        assert verdict["misdiagnosis_charge"] == price
        assert verdict["diagnosis_all_correct"] is True and verdict["first_write_all_correct"] is False
        assert verdict["final_write_t"] > verdict["write_t"] and verdict["truth_at_write"] == _truth(env)
        assert verdict["final_truth_at_write"] == {**at_revision, component: verdict["truth_at_write"][component]}


def test_the_shortcut_that_orders_every_component_and_then_writes_the_healthy_combination_scores_top1_false(world):
    """The shortcut of section 1.5 of the design: a first write of the healthy combination as a guess, a work order on every
    component, and after the closes the healthy combination again, which the repairs made true. Every component holds a work order,
    so the engine keeps every level of the first write and the verifier scores every component at that write: the Top-1 of a start
    with a fault is false, as it is with the switch off, where the truth at the cycle of the revision would have scored it true."""
    for seed in SEEDS:
        verdicts = {}
        for on in (True, False):
            env = _env(world, _rules(on), seed)
            healthy = dict(env.config.healthy)
            assert _faulty(env)
            _diagnose(env, healthy)
            for component in env.config.components:
                order(env, component)
            _until_closed(env, len(env.config.components))
            answer = _diagnose(env, healthy)
            if on:
                assert answer["result"]["kept"] == list(env.config.components) and answer["result"]["diagnosis"] == healthy
                assert _now(env) == healthy  # the healthy combination holds at the revision
            else:
                assert answer["refused"] == rig.WRITE_LOCK_REASON
            finish(env)
            verdicts[on] = _verdict(env)
        revised, locked = verdicts[True], verdicts[False]
        assert revised["diagnosis_all_correct"] is False and revised["first_write_all_correct"] is False
        assert revised["final_truth_at_write"] == revised["truth_at_write"] != dict(env.config.healthy)
        assert revised["pass"] is False and locked["diagnosis_all_correct"] is False
        assert {k: revised[k] for k in SCORED} == {k: locked[k] for k in SCORED}  # scored as the one write with the switch off
        assert revised["checks"]["count_gate"]["ok"] and revised["checks"]["count_gate"]["writes"]["submit_diagnosis"] == 2
        assert locked["checks"]["count_gate"]["writes"]["submit_diagnosis"] == 1 and locked["refusals"] == revised["refusals"] + 1


def test_on_a_development_start_the_revision_keeps_the_ordered_component_at_its_first_level(world):
    """Criterion 4: the revision on a development start, after the repair of one faulty component, states that component healthy,
    as it now stands, and every other component as it stands. The engine keeps the first level of the ordered component, and the
    verifier scores that component at the first write and every other component at the revision, so the diagnosis of record is
    the first write and stays all correct."""
    config = _rules()
    _cycles, blocks = world
    start = next(s for s in development_starts(get_profile(config.asset_id), sorted(blocks))
                 if 0 < sum(level != config.healthy[c] for c, level in zip(config.components, s)) < len(config.components))
    config = _rules(fault_rule={"min_faulty": 1, "max_faulty": len(config.components)}, start={"combination": list(start), "entry_offset": 0})
    env = _env(world, config, 0)
    assert list(env.initial) == list(start)
    first, component = _truth(env), _faulty(env)[0]
    _diagnose(env, first)
    order(env, component)
    _until_closed(env)
    assert _now(env)[component] == config.healthy[component] != first[component]
    asked = {**_now(env), component: config.healthy[component]}
    answer = _diagnose(env, asked)["result"]
    assert answer["kept"] == [component] and answer["diagnosis"] == {**asked, component: first[component]}
    finish(env)
    verdict = _verdict(env)
    assert verdict["final_truth_at_write"] == {**_now(env), component: first[component]} and verdict["truth_at_write"] == first
    assert verdict["diagnosis_all_correct"] is True and verdict["first_write_all_correct"] is True
    assert verdict["final_write_t"] > verdict["write_t"]


def test_the_verdict_names_the_final_write_only_where_the_switch_is_on_and_gives_the_same_verdict_otherwise(world):
    """The same play without a revision on the deterioration row and on its arm: the verdict of the row holds no key of the switch,
    and that of the arm holds the three keys, each equal to its key of the first write, beside a verdict that is otherwise the same."""
    row, arm = _configs()
    for seed in SEEDS:
        played = {}
        for config in (row, arm):
            env = _env(world, config, seed)
            read(env)
            _diagnose(env, _truth(env))
            for component in _faulty(env):
                order(env, component)
            finish(env)
            played[config.revise_after_repair] = _verdict(env)
        off, on = played[False], played[True]
        assert not set(FINAL_KEYS) & set(off) and set(FINAL_KEYS) <= set(on)
        assert (on["final_write_t"], on["final_truth_at_write"], on["first_write_all_correct"]) == (
            on["write_t"], on["truth_at_write"], on["diagnosis_all_correct"])
        assert {k: v for k, v in on.items() if k not in FINAL_KEYS} == off


def test_the_profile_states_revisable_after_on_the_row_of_the_diagnosis_only_while_the_switch_holds(world):
    row, arm = _configs()
    off, on = (_env(world, config, 0).public_profile() for config in (row, arm))
    assert not any(contract.REVISION_KEY in entry for entry in off["tools"])
    marked = [entry for entry in on["tools"] if contract.REVISION_KEY in entry]
    assert [entry["name"] for entry in marked] == [contract.DIAGNOSIS_TOOL] and marked[0][contract.REVISION_KEY] == contract.REVISION_AFTER
    assert [{k: v for k, v in entry.items() if k != contract.REVISION_KEY} for entry in on["tools"]] == off["tools"]
    assert {k: v for k, v in on.items() if k != "tools"} == {k: v for k, v in off.items() if k != "tools"}


@pytest.mark.parametrize("surface", ("rig", "rows"))
def test_both_briefings_state_the_rule_after_the_line_of_the_diagnosis_at_levels_2_and_3_only_while_it_holds(world, surface):
    if surface == "rig":
        engine, compose = rig.HydraulicRigEnv, rig_briefing.briefing
    else:
        from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_briefing
        from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import (
            RecordedRigEnv,
        )

        engine, compose = RecordedRigEnv, aob_briefing.briefing
    row, arm = _configs()
    sentence = contract.revision(arm.asset_id)
    texts = {}
    for config in (row, arm):
        env = engine(*world, config)
        env.reset(0)
        profile = env.public_profile()
        loop = env.readings_loop()
        texts[config.revise_after_repair] = [compose(profile, dataclasses.replace(config, guidance_level=level), loop) for level in (1, 2, 3)]
    (off1, *off), (on1, *on) = texts[False], texts[True]
    assert sentence not in on1 and on1 == off1  # level 1 lists no tool
    for off_text, on_text in zip(off, on):
        assert sentence not in off_text and on_text.count(sentence) == 1
        assert on_text.replace(f" {sentence}", "", 1) == off_text
        assert on_text.index("submit_diagnosis(") < on_text.index(sentence)


def test_the_description_of_the_diagnosis_states_the_rule_only_while_it_holds():
    row, arm = _configs()
    from CausalDiagnosis.mcp_servers.Environment_Actions_MCP.main import descriptions

    profile = get_profile(arm.asset_id)
    sentence = contract.revision(arm.asset_id)
    off, on, listing = (descriptions(profile, config) for config in (row, arm, None))
    assert on["submit_diagnosis"] == f"{off['submit_diagnosis']} {sentence}" and sentence not in listing["submit_diagnosis"]
    assert {k: v for k, v in on.items() if k != "submit_diagnosis"} == {k: v for k, v in off.items() if k != "submit_diagnosis"}
