"""Recorded rig controls. Scripted actions are test fixtures, never agent inputs."""
from pathlib import Path

import pytest

from CausalDiagnosis.environment.Causal_Diagnosis_Environment.verifier import released_from_env, verify
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config, load_world
from CausalDiagnosis.experiments.episode_runners.run_episodes.planned_episodes import episode_plan
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv

CONFIGS = Path(__file__).parent / "configs"
HEALTHY = (100, 100, 0, 130)
START = {1: (100, 100, 2, 130), 2: (3, 100, 2, 130), 3: (100, 80, 1, 130),
         4: (100, 73, 2, 130), 5: (100, 100, 2, 115), 6: (100, 90, 1, 130),
         7: (100, 100, 1, 130), 8: HEALTHY}
FIELD = "CE_CoolingEfficiency_percent_1Hz_mean"
CITE = [f"obs/5/{FIELD}"]


@pytest.fixture(scope="module")
def world():
    _, cycles, blocks = load_world()
    return cycles, blocks


def act(env, kind, think=0, **args):
    reply, _, _, info = env.step(dict(type=kind, **args), think)
    assert "refused" not in info, info
    assert reply["steps_left"] == env.config.max_steps - env.steps
    return reply


def start(world, number, server=True):
    _, cfg = load_config(str(CONFIGS / f"local_eight_scn{number}.json"))
    cfg.diagnostics_server = server
    seed = int(number in (5, 6))
    ids = {1: [2007], 2: [2004]}.get(number)
    [(_, _, _, config)] = episode_plan(cfg, [seed], *world, ids)
    env = RecordedRigEnv(*world, config)
    env.reset(seed)
    assert tuple(env.initial) == START[number]
    assert config.has_clock() == (3 <= number <= 6)
    history = act(env, "read_recorded", tool="history", sensor_group="tier1", fields=[FIELD],
                  start=-5, end=0, offset=0, limit=5)
    assert history["result"]["cycles"] == [-5, -4, -3, -2, -1]
    assert history["result"]["observations"] == [1, 2, 3, 4, 5]
    return env


def diagnose(env):
    act(env, "submit_diagnosis", diagnosis=dict(zip(env.config.components, env.initial)), evidence_ids=CITE)


def order(env, component):
    return act(env, "create_work_order", component=component, prediction_id="", evidence_ids=CITE)


def events(env, kind):
    return [e for e in env.log if e["event"] == kind]


def finish(env, grade=None):
    act(env, "finish", summary="Scripted environment control")
    assert env.done
    # Only boolean outcomes are tested. This denominator is not a cost benchmark.
    verdict = verify(env.log, released_from_env(env), env.oracle(), 1.0, grade=grade)
    assert verdict["verified"], verdict.get("error")
    return verdict


@pytest.mark.parametrize("server", [False, True])
@pytest.mark.parametrize("number", range(1, 9))
def test_idle_receipt(world, number, server):
    env = start(world, number, server)
    for n in range(1, 4):
        reply = act(env, "no_call", think=1)
        assert reply["time"] == (n if 3 <= number <= 6 else 0)
        assert reply["steps_left"] == env.config.max_steps - 1 - n


@pytest.mark.parametrize("number,parts,passed", [(1, ["pump"], True), (2, ["pump"], False),
                                                (2, ["pump", "cooler"], True)])
def test_static_visit(world, number, parts, passed):
    env = start(world, number)
    diagnose(env)
    for component in parts:
        assert order(env, component)["result"]["work_order"]["status"] == "open"
    assert len(act(env, "no_call", think=5)["open_work_orders"]) == len(parts)
    assert not events(env, "work_order_closed")
    assert finish(env)["pass"] == passed
    assert env.time == 0 and len(events(env, "work_order_closed")) == len(parts)
    assert len({e["visit"] for e in events(env, "work_order_created")}) == 1


@pytest.mark.parametrize("include_accumulator", [False, True])
def test_new_dependency(world, include_accumulator):
    env = start(world, 3)
    diagnose(env)
    act(env, "no_call", think=2)
    [drop] = events(env, "scheduled_drop")
    assert (drop["component"], drop["t_start"]) == ("accumulator", 1)
    order(env, "valve")
    if include_accumulator:
        order(env, "accumulator")
    order(env, "pump")
    finish(env)
    assert [e["component"] for e in events(env, "order_ineffective")] == ([] if include_accumulator else ["pump"])
    assert (tuple(env.log[-1]["final"]) == HEALTHY) == include_accumulator


@pytest.mark.parametrize("number,failed", [(4, {"valve", "pump"}), (5, {"pump"})])
def test_deadline(world, number, failed):
    env = start(world, number)
    for _ in range(10):
        act(env, "no_call", think=1)
    assert env.done and env.log[-1]["reason"] == "failure"
    assert {(e["component"], e["t_start"]) for e in events(env, "failure")} == {(c, 9) for c in failed}


@pytest.mark.parametrize("number", [4, 5, 6])
def test_early_repair(world, number):
    env = start(world, number)
    diagnose(env)
    order(env, "accumulator" if number == 5 else "valve")
    order(env, "pump")
    if number in (5, 6):
        act(env, "no_call", think=7)
        [drop] = events(env, "scheduled_drop")
        assert (drop["component"], drop["t_start"]) == ("cooler", 3)
        order(env, "cooler")
    finish(env)
    assert not events(env, "failure")
    assert tuple(env.log[-1]["final"]) == HEALTHY


def test_plan_without_reinspection(world):
    env = start(world, 6)
    diagnose(env)
    order(env, "valve")
    order(env, "pump")
    assert not finish(env)["pass"]
    assert env.log[-1]["final"] == [20, 100, 0, 130]


@pytest.mark.parametrize("e18_separable,cited,correct", [(True, True, False), (False, True, True), (False, False, False)])
def test_declaration_gate(world, e18_separable, cited, correct):
    env = start(world, 7)
    act(env, "declare_insufficient_evidence", separating_test={"sensor_group": "tier1", "cycles": 1},
        evidence_ids=CITE if cited else [])
    # Inject labels to test the decision rule, never relabel the benchmark.
    verdict = finish(env, {"separable": False, "e18": {"separable": e18_separable}})
    assert verdict["abstention_cites_reading"] == cited
    assert verdict["abstention_correct"] == correct
    assert not verdict["pass"]


@pytest.mark.parametrize("extra", [False, True])
def test_healthy_control(world, extra):
    env = start(world, 8)
    diagnose(env)
    if extra:
        assert order(env, "pump")["result"]["work_order"]["status"] == "closed"
        assert events(env, "work_order_created")[0]["unnecessary"]
    assert finish(env)["pass"] == (not extra)


def test_close_and_new_drop_same_cycle(world):
    env = start(world, 6)
    diagnose(env)
    order(env, "valve")
    order(env, "pump")
    act(env, "no_call", think=9)
    order(env, "cooler")
    act(env, "no_call", think=5)
    assert [e["event"] for e in env.log if e.get("component") == "cooler" and e["t_start"] == 13] == [
        "work_order_closed", "scheduled_drop"]
    order(env, "cooler")
    finish(env)
    assert tuple(env.log[-1]["final"]) == HEALTHY


@pytest.mark.parametrize("when,failed", [(3, False), (4, True)])
def test_latest_standard_visit(world, when, failed):
    env = start(world, 4)
    diagnose(env)
    act(env, "no_call", think=when)
    order(env, "valve")
    order(env, "pump")
    finish(env)
    assert bool(events(env, "failure")) == failed
