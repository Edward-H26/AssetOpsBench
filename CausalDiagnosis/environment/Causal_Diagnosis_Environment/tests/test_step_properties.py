"""Properties of the steps of an episode over seeded random action sequences (reads, waits with random timeouts, orders,
no_call steps with random thinking cycles, get_current_time and refused actions), played to the end of the episode in every
clock mode on a preset of the grid files with the failure card and on one without, and on the tiny asset of
CausalDiagnosis/datasets/tests/test_tiny_asset.py in the clock modes that its configuration takes: each notice is listed once, in
the answer of the step that logged it; in the instant mode every step but get_current_time takes exactly one cycle; and an
episode replayed from its actions gives the same answers; and a wait is bounded, accepted for every integer timeout of at
least one and refused for any other value. The presets come from the grid files, the tools from the tool contract
and every sensor group and component from the configuration, so that no name or count of one dataset enters a test."""
import copy
import dataclasses
import random

import pytest

from CausalDiagnosis.datasets.dataset_loader import recordings as records
from CausalDiagnosis.datasets.tests.conftest import tiny, tiny_data, tiny_recordings  # noqa: F401
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import tool_contract as contract
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.env import NO_CALL_ACTION, NOTIFYING_EVENTS, HydraulicRigEnv
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.layers.layer_2_real_time import CLOCK_MODES
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.tests.conftest import WAIT_REFUSAL

READ, WAIT, ORDER, TIME = "read_sensors", "wait_for_notification", "create_work_order", "get_current_time"
INSTANT = "instant"  # the clock mode in which every agent step takes one cycle
SEEDS = range(5)  # the random episodes of each configuration
MOST_READ_CYCLES = 3
MOST_TIMEOUT = 8
MOST_NO_CALL_THINK = 6  # a few cycles, so that a close or an alarm falls inside the thinking of some no_call steps
MISSING = object()  # a wait without the key timeout
BAD_TIMEOUTS = (MISSING, None, "", 0, -2, 2.5, "two", True, False)  # values that write no integer at or above 1
BAD_SHARE = 0.3  # the share of the waits drawn with a bad timeout
DIAGNOSED_SHARE = 0.7  # the share of the episodes that open with the true diagnosis, so that their orders are accepted


@dataclasses.dataclass
class Step:
    action: dict
    think: int
    logged: list  # the log entries that the step appended
    time_before: int
    steps_before: int
    answer: dict
    cost: float
    done: bool
    refused: object


def _grid_presets():
    """The configuration of the first preset of the grid files whose clock runs and whose failure card is on, and of the first
    whose clock runs and whose failure card is off."""
    from CausalDiagnosis.experiments.cluster_runs import grid_files
    from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config

    found = {}
    for name in grid_files.FILES:
        for entry in grid_files.presets(grid_files.HPC / name):
            config = load_config(entry.partition(":")[0])[1]
            if config.has_clock():
                found.setdefault(config.failure_on(), config)
    return [found[True], found[False]]


def _in_each_mode(config):
    """The configuration in each clock mode that it takes."""
    taken = []
    for mode in CLOCK_MODES:
        try:
            taken.append(dataclasses.replace(config, clock_mode=mode))
        except ValueError:  # a mode that the asset file gives no rate for
            pass
    return taken


@pytest.fixture
def configurations(world, tiny, tiny_recordings):
    """(label, cycles, blocks, configuration) of each case: the two presets of the grid files in every clock mode, and the tiny
    asset in each clock mode that its configuration takes."""
    cases = []
    for preset in _grid_presets():
        taken = _in_each_mode(preset)
        assert [c.clock_mode for c in taken] == list(CLOCK_MODES)
        cases += [(*world, c) for c in taken]
    cycles = records.load_cycles(tiny_recordings, tiny)
    tiny_modes = _in_each_mode(tiny.default_config())
    assert tiny_modes
    cases += [(cycles, records.build_blocks(cycles), c) for c in tiny_modes]
    for _cycles, _blocks, config in cases:
        assert {READ, WAIT, ORDER, TIME, contract.DIAGNOSIS_TOOL} <= set(contract.tools_of(contract.ACTION_SERVER, config.asset_id))
    return [(f"{c.asset_id} failure {'on' if c.failure_on() else 'off'} {c.clock_mode}", cycles, blocks, c) for cycles, blocks, c in cases]


def _random_step(rng, config):
    """A random action of the sequence and its thinking cycles."""
    kind = rng.randrange(6)
    if kind == 0:
        return {"type": READ, "sensor_group": rng.choice(list(config.sensor_groups)), "cycles": rng.randint(1, MOST_READ_CYCLES)}, 0
    if kind == 1:
        timeout = rng.choice(BAD_TIMEOUTS) if rng.random() < BAD_SHARE else rng.randint(1, MOST_TIMEOUT)
        return ({"type": WAIT} if timeout is MISSING else {"type": WAIT, "timeout": timeout}), 0
    if kind == 2:
        return {"type": ORDER, "component": rng.choice(list(config.components)), "prediction_id": "", "evidence_ids": []}, 0
    if kind == 3:
        return {"type": TIME}, 0
    if kind == 4:
        return {"type": NO_CALL_ACTION}, rng.randint(0, MOST_NO_CALL_THINK)
    return {"type": READ, "sensor_group": rng.choice(list(config.sensor_groups)), "cycles": 0}, 0  # refused


def _play(env, seed):
    """The steps of a seeded random episode played to its end."""
    rng = random.Random(seed)
    env.reset(seed)
    opening = [({"type": contract.DIAGNOSIS_TOOL, "diagnosis": dict(zip(env.config.components, env.initial)), "evidence_ids": []}, 0)]
    queued = opening if rng.random() < DIAGNOSED_SHARE else []
    played = []
    while not env.done:
        action, think = queued.pop() if queued else _random_step(rng, env.config)
        before, time, steps = len(env.log), env.time, env.steps
        answer, cost, done, info = env.step(copy.deepcopy(action), think)
        played.append(Step(action, think, env.log[before:], time, steps, answer, cost, done, info.get("refused")))
    return played


def _episodes(configurations):
    for label, cycles, blocks, config in configurations:
        env = HydraulicRigEnv(cycles, blocks, config)
        for seed in SEEDS:
            yield label, seed, (cycles, blocks, config), env, _play(env, seed)


def _key(event, t, fields):
    return event, t, fields.get("id"), fields.get("channel")


def test_each_notice_is_listed_once_in_the_answer_of_the_step_that_logged_it(configurations):
    """The notifying events over all answers of an episode, in order, equal the notifying entries that its steps logged, each
    once, and each stands in the answer of the step that logged it, the first answer returned after it. The sequences hold no_call
    steps that log a notice, so that the property covers the steps that answer no agent."""
    held = 0
    for label, seed, _world, _env, played in _episodes(configurations):
        held += sum(1 for s in played if s.action["type"] == NO_CALL_ACTION and any(
            e["step"] is None and e["event"] in NOTIFYING_EVENTS for e in s.logged))
        listed = [[_key(n["event"], n["t"], n) for n in s.answer["notifications"] if n["event"] in NOTIFYING_EVENTS] for s in played]
        logged = [[_key(e["event"], e["t_end"], e) for e in s.logged if e["step"] is None and e["event"] in NOTIFYING_EVENTS] for s in played]
        first = next((i for i, (a, b) in enumerate(zip(listed, logged)) if a != b), None)
        assert first is None, (label, seed, first, [s.action for s in played[max(0, first - 2):first + 1]], listed[first], logged[first])
    assert held, "no no_call step of the sequences logged a notice"


def test_every_step_but_get_current_time_takes_one_cycle_in_the_instant_mode(configurations):
    """In the instant mode every step but get_current_time moves the clock by exactly one cycle until the episode ends, waits,
    no_call steps and refusals included, and get_current_time by none. The step that ends the episode moves it by no more. The
    sequences hold waits of more than one cycle of timeout, no_call steps that think and refusals, so that each kind is covered."""
    instant = [case for case in configurations if case[3].clock_mode == INSTANT]
    assert {case[3].asset_id for case in instant} == {case[3].asset_id for case in configurations}
    kinds = set()
    for label, seed, _world, env, played in _episodes(instant):
        kinds |= {"long wait" for s in played if s.action["type"] == WAIT and not s.refused and type(s.action.get("timeout")) is int
                  and s.action["timeout"] > 1}
        kinds |= {"thinking no_call" for s in played if s.action["type"] == NO_CALL_ACTION and s.think > 0}
        kinds |= {"refusal" for s in played if s.refused}
        times = [s.time_before for s in played] + [env.time]
        for s, before, after in zip(played, times, times[1:]):
            expected = 0 if s.action["type"] == TIME else 1
            assert after - before == expected or (s.done and after - before < expected), (label, seed, s.action, before, after)
    assert kinds == {"long wait", "thinking no_call", "refusal"}, kinds


def test_an_episode_replayed_from_its_actions_gives_the_same_answers_and_log(configurations):
    """Replayed on a new environment from the same seed, the actions and thinking cycles of an episode, no_call steps and waits
    among them, give the same answers, charges, ends and refusals, and the same log."""
    for label, seed, (cycles, blocks, config), env, played in _episodes(configurations):
        again = HydraulicRigEnv(cycles, blocks, config)
        again.reset(seed)
        for i, s in enumerate(played):
            answer, cost, done, info = again.step(copy.deepcopy(s.action), s.think)
            assert (answer, cost, done, info.get("refused")) == (s.answer, s.cost, s.done, s.refused), (label, seed, i, s.action)
        assert again.log == env.log, (label, seed)


def test_a_wait_is_accepted_for_every_integer_timeout_of_at_least_one_and_refused_in_one_step_for_any_other(configurations):
    """The bound: a wait with an integer timeout n at or above 1 is accepted, waits at most n cycles and never passes the
    horizon; a wait with any other value, a missing, empty or None timeout among them, is refused with the one text; and either
    takes one step."""
    for label, seed, _world, env, played in _episodes(configurations):
        for s in (s for s in played if s.action["type"] == WAIT):
            timeout = s.action.get("timeout", MISSING)
            if type(timeout) is int and timeout >= 1:
                assert "refused" not in s.answer and 0 <= s.answer["result"]["waited"] <= timeout, (label, seed, s.action, s.answer)
                assert s.answer["time"] <= env.config.horizon, (label, seed, s.action)
            else:
                assert s.refused == s.answer["refused"] == WAIT_REFUSAL, (label, seed, s.action, s.answer)
            assert s.answer["steps_left"] == env.config.max_steps - s.steps_before - 1, (label, seed, s.action)
