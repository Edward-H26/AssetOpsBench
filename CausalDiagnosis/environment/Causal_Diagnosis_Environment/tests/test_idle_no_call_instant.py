"""The no_call step in the instant clock mode. Every agent step takes one cycle there, a no_call step included, and the thinking
time of a step is not charged, so a work order closes at the end of a step and never inside the thinking of one. The answer of
a no_call step lists the notices of its own cycle and no later answer lists them again, the rule that test_idle_no_call.py holds
in the generation_time mode, so a wait after it starts with nothing pending and takes its one cycle."""
import pytest

from CausalDiagnosis.environment.Causal_Diagnosis_Environment.tests.conftest import events, order, read, submit_truth, wait
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.tests.test_idle_no_call import _closes, _listed


def _no_call(env):
    return env.step({"type": "no_call"})[0]


def _read(env):
    return read(env)[0]


def _steps_up_to_the_close(make_env, step):
    """An order on the cooler in the instant mode, then step(env) until the log holds the close of the order: the environment, the
    answers of those steps and the close event, which the last step logs."""
    env = make_env(clock_mode="instant")
    env.reset(0)
    submit_truth(env)
    order(env, "cooler")
    start, answers = env.time, []
    while not events(env.log, "work_order_closed"):
        answers.append(step(env))
    assert [a["time"] for a in answers] == list(range(start + 1, start + 1 + len(answers))), "every step takes one cycle"
    return env, answers, events(env.log, "work_order_closed")[0]


@pytest.mark.parametrize("after", ["read", "wait"])
def test_the_notices_of_a_no_call_step_stay_in_its_own_answer_in_the_instant_mode(make_env, after):
    """The no_call step that logs the close lists it with the cycle of the close; the next call, a read or a wait, lists no close,
    and a wait moves the clock by exactly one cycle."""
    env, answers, close = _steps_up_to_the_close(make_env, _no_call)
    assert _closes(answers[-1]) == [(close["id"], close["t_end"])]
    before = env.time
    answer = read(env)[0] if after == "read" else wait(env, 5)[0]
    assert _closes(answer) == [], answer["notifications"]
    if after == "wait":
        assert env.time == before + 1 and answer["result"]["waited"] == 1, answer["result"]
    assert len(events(env.log, "work_order_closed")) == 1


def test_no_call_steps_in_a_row_each_list_only_the_notices_of_their_own_cycle_in_the_instant_mode(make_env):
    """No_call steps in a row: the step that logs the close lists it with the cycle of the close, the step after it and the next
    counted call list nothing that it listed, and the log holds the event once."""
    env, answers, close = _steps_up_to_the_close(make_env, _no_call)
    assert _closes(answers[-1]) == [(close["id"], close["t_end"])]
    later = _no_call(env)
    assert later["time"] > close["t_end"]
    assert not set(_listed(later)) & set(_listed(answers[-1])), later["notifications"]
    assert _closes(read(env)[0]) == []
    assert len(events(env.log, "work_order_closed")) == 1


def test_a_counted_call_hands_its_notices_over_once_in_the_instant_mode(make_env):
    """The control of the rule: the counted call that logs the close carries it with its cycle, no call before it does, and no
    call after it does."""
    env, answers, close = _steps_up_to_the_close(make_env, _read)
    assert [_closes(a) for a in answers] == [[]] * (len(answers) - 1) + [[(close["id"], close["t_end"])]]
    assert _closes(read(env)[0]) == []
    assert len(events(env.log, "work_order_closed")) == 1
