"""The idle hook sends one no_call step only for an iteration that made no counted call, nothing outside an episode, and
the environment counts the no_call as a step that charges nothing and logs the event no_call. The answer of a no_call step
lists the notices of its own cycles, and no later answer lists them again; the driver's entry hands that answer to the hook's
inbox, from which the design that took the step reads it."""
import asyncio
import json
import random

import pytest

from CausalDiagnosis.agents.utils import idle_hook as idle
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.tests.conftest import events, order, read, submit_truth, wait


def test_the_hook_steps_only_for_an_idle_iteration_and_only_inside_an_episode():
    sent = []
    assert idle.iteration_end(False) is False  # no episode bound: nothing is sent
    with idle.bound(lambda: sent.append(1) or False):
        assert idle.iteration_end(True) is False and sent == []
        assert idle.iteration_end(False) is False and sent == [1]
        assert asyncio.run(idle.aiteration_end(False)) is False and sent == [1, 1]
    assert idle.iteration_end(False) is False and sent == [1, 1]


def test_the_hook_reports_the_end_the_environment_gave():
    with idle.bound(lambda: True):
        assert idle.iteration_end(False) is True


def test_the_inbox_hands_over_the_delivered_answers_in_order_once_and_only_inside_an_episode():
    """deliver then take returns the answers in the order delivered and empties the inbox, take outside an episode is empty,
    an answer delivered outside an episode is dropped, and bound starts an episode with an empty inbox and drops what is left."""
    idle.deliver("outside")
    assert idle.take() == []
    with idle.bound(lambda: False):
        assert idle.take() == []
        idle.deliver("first")
        idle.deliver("second")
        assert idle.take() == ["first", "second"] and idle.take() == []
        idle.deliver("left")
    assert idle.take() == []
    with idle.bound(lambda: False):
        assert idle.take() == []  # nothing of the earlier episode is left


def test_for_any_sequence_of_deliveries_and_takes_the_takes_joined_equal_the_deliveries():
    """The inbox as a property over seeded random sequences of deliver and take: the takes joined in order equal the delivered
    answers, and a take right after a take is empty."""
    for seed in range(200):
        rng = random.Random(seed)
        delivered, taken = [], []
        with idle.bound(lambda: False):
            for n in range(rng.randrange(1, 30)):
                if rng.random() < 0.6:
                    delivered.append(f"answer {n}")
                    idle.deliver(delivered[-1])
                else:
                    taken += idle.take()
                    assert idle.take() == [], seed
            taken += idle.take()
        assert taken == delivered, seed


def test_a_no_call_step_counts_a_step_charges_nothing_and_is_logged(make_env):
    env = make_env()
    env.reset(0)
    steps = env.steps
    _envelope, cost, _done, info = env.step({"type": "no_call"})
    assert env.steps == steps + 1 and cost == 0 and "refused" not in info
    assert env.log[-1]["event"] == "no_call" and env.log[-1]["cost"] == 0


def test_a_no_call_whose_thinking_reaches_the_horizon_is_logged_as_a_no_call_and_ends_the_episode(make_env):
    env = make_env(clock_mode="generation_time")
    env.reset(0)
    _envelope, cost, done, info = env.step({"type": "no_call"}, think_cycles=env.config.horizon + 10)
    # the no_call pays no price: what the step charged is the downtime and the penalties of the cycles its thinking played
    assert done and env.prices_paid == 0 and cost == env.ledger["downtime"] + env.ledger["penalties"] and "refused" not in info
    assert [e["event"] for e in env.log if e.get("event") in ("no_call", "refused")] == ["no_call"]
    assert env.log[-1]["event"] == "end" and env.log[-1]["reason"] == "horizon"


# ----- the notices of a no_call step -----

def _closed_inside_a_no_call(make_env):
    """An order on the cooler, then a no_call step whose thinking runs past the close of the order: the environment, the answer of
    the no_call step and the close event, which lies inside that thinking."""
    env = make_env(clock_mode="generation_time")
    env.reset(0)
    submit_truth(env)
    order(env, "cooler")
    created = env.time
    durations = env.config.durations
    think = durations["lead_time"]["cooler"] + durations["repair_downtime"]["cooler"] + 2
    no_call, _cost, _done, _info = env.step({"type": "no_call"}, think_cycles=think)
    closed = events(env.log, "work_order_closed")
    assert len(closed) == 1 and created < closed[0]["t_end"] <= no_call["time"], closed
    return env, no_call, closed[0]


def _closes(envelope):
    return [(n["id"], n["t"]) for n in envelope["notifications"] if n.get("event") == "work_order_closed"]


def _listed(envelope):
    """The notifications an answer lists, each as its JSON text, the stop message of an ended episode left out."""
    return [json.dumps(n, sort_keys=True) for n in envelope["notifications"] if n.get("event") != "end"]


@pytest.mark.parametrize("after", ["read", "wait"])
def test_the_notices_of_a_no_call_step_stay_in_its_own_answer(make_env, after):
    """The answer of the no_call step lists the close inside its thinking with the cycle of the close; the next call, a read or a
    wait, lists no event that the no_call answer listed, and the wait runs: it waits at least one cycle, as many as the clock
    moved."""
    env, no_call, close = _closed_inside_a_no_call(make_env)
    assert _closes(no_call) == [(close["id"], close["t_end"])]
    before = env.time
    answer = read(env)[0] if after == "read" else wait(env, 5)[0]
    assert not set(_listed(answer)) & set(_listed(no_call)), answer["notifications"]
    if after == "wait":
        assert 1 <= answer["result"]["waited"] == env.time - before, answer["result"]


def test_no_call_steps_in_a_row_each_list_only_the_notices_of_their_own_cycles(make_env):
    """No_call steps in a row: the second lists nothing that the first listed, the next read lists none of it either, and the log
    holds the event once."""
    env, first, close = _closed_inside_a_no_call(make_env)
    second = env.step({"type": "no_call"})[0]
    assert _closes(first) == [(close["id"], close["t_end"])]
    assert not set(_listed(second)) & set(_listed(first)), second["notifications"]
    assert not set(_listed(read(env)[0])) & set(_listed(first))
    assert len(events(env.log, "work_order_closed")) == 1


def test_a_counted_call_still_hands_its_notices_over_once(make_env):
    """The control of the rule: the same close inside the thinking of a counted call reaches that call's answer and no later one."""
    env = make_env(clock_mode="generation_time")
    env.reset(0)
    submit_truth(env)
    order(env, "cooler")
    durations = env.config.durations
    answer = env.step({"type": "read_sensors", "sensor_group": "tier1", "cycles": 1},
                      think_cycles=durations["lead_time"]["cooler"] + durations["repair_downtime"]["cooler"] + 2)[0]
    close = events(env.log, "work_order_closed")[0]
    assert _closes(answer) == [(close["id"], close["t_end"])]
    assert _closes(read(env)[0]) == []
