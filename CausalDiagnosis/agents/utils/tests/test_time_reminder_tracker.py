"""The tracker of the time reminder (CausalDiagnosis/agents/utils/time_reminder.py): the one line it writes for every design, the
answers it reads, the clock it keeps, which never goes back, and the binding of one episode, which a thread of the runner reaches
and which leaves every request outside an episode or with the switch off as it was."""
import itertools
import json
import re
import threading
from types import SimpleNamespace

from CausalDiagnosis.agents.utils import time_reminder

LINE = re.compile(r"Time: cycle (\d+) of (\d+), (\d+) cycles left before the horizon\. (\d+) steps left\.")
HORIZON, MAX_STEPS = 60, 60


def _numbers(text):
    """(cycle, horizon, cycles left, steps left) of a line of the reminder."""
    found = LINE.fullmatch(text)
    assert found, text
    return tuple(int(g) for g in found.groups())


def _envelope(cycle, steps):
    """An answer of the rig's action server: the envelope, the whole text."""
    return json.dumps({"time": cycle, "steps_left": steps, "cycles_left": HORIZON - cycle, "open_work_orders": [], "episode_over": False,
                       "notifications": [], "result": {"rows": [1, 2]}}, indent=1)


def _receipt(cycle, steps):
    """An answer of a tool of the rows of AssetOpsBench: the tool's text, then the receipt line of the metering layer."""
    receipt = {"price": 2, "budget_left": 100, "steps_left": steps, "cycles_left": HORIZON - cycle, "cycle": cycle, "notifications": []}
    return "the readings of the sensors\n" + json.dumps(receipt, separators=(",", ":"))


def _config(on):
    return SimpleNamespace(time_reminder=on, horizon=HORIZON, max_steps=MAX_STEPS)


def test_the_time_reminder_line_is_one_line_with_the_cycles_left_before_the_horizon():
    for cycle, steps in ((0, MAX_STEPS), (7, 41), (HORIZON, 0)):
        text = time_reminder.line(cycle, HORIZON, steps)
        assert "\n" not in text and _numbers(text) == (cycle, HORIZON, HORIZON - cycle, steps)


def test_the_time_reminder_reads_the_envelope_and_the_receipt_line_and_no_other_answer():
    assert time_reminder.reading(_envelope(4, 50)) == (4, 50)
    assert time_reminder.reading(_receipt(9, 47)) == (9, 47)
    for other in ('{"candidates": [], "time": 3}', '{"steps_left": 3}', '{"time": true, "steps_left": 3}', '{"time": 2, "steps_left": 1.5}',
                  "a plain answer", "", "[1, 2]", None, 12):
        assert time_reminder.reading(other) is None, other


def test_the_time_reminder_clock_starts_at_cycle_0_with_every_step_left_and_never_goes_back():
    readings = [(2, 58), (5, 56), (5, 55), (9, 55), (12, 52)]
    for order in itertools.permutations(readings):
        tracker = time_reminder.Tracker(HORIZON, MAX_STEPS)
        seen = [_numbers(tracker.line())]
        assert seen[0] == (0, HORIZON, HORIZON, MAX_STEPS)
        for cycle, steps in order:
            tracker.read(_envelope(cycle, steps) if steps % 2 else _receipt(cycle, steps))
            tracker.read("an answer of the diagnostics server")
            seen.append(_numbers(tracker.line()))
        assert all(later[2] <= earlier[2] and later[3] <= earlier[3] for earlier, later in itertools.pairwise(seen)), order
        assert seen[-1] == (12, HORIZON, HORIZON - 12, 52)  # the latest answer, the one with the fewest steps left


def test_the_time_reminder_binds_one_tracker_per_episode_only_while_the_switch_is_on():
    assert time_reminder.tail() is None
    time_reminder.read(_envelope(3, 50))  # outside an episode a reading changes nothing
    with time_reminder.bound(_config(False)):
        time_reminder.read(_envelope(3, 50))
        assert time_reminder.tail() is None
    with time_reminder.bound(_config(True)):
        assert _numbers(time_reminder.tail()) == (0, HORIZON, HORIZON, MAX_STEPS)
        time_reminder.read(_receipt(6, 54))
        from_thread = []
        worker = threading.Thread(target=lambda: from_thread.append(time_reminder.tail()))
        worker.start()
        worker.join()
        assert from_thread == [time_reminder.tail()] and _numbers(from_thread[0]) == (6, HORIZON, HORIZON - 6, 54)
        with time_reminder.bound(_config(True)):
            assert _numbers(time_reminder.tail())[0] == 0  # a new episode starts its own clock
        assert _numbers(time_reminder.tail())[0] == 6  # and the binding before it comes back
    assert time_reminder.tail() is None
    with time_reminder.bound(SimpleNamespace(horizon=HORIZON, max_steps=MAX_STEPS)):  # a configuration without the field
        assert time_reminder.tail() is None
