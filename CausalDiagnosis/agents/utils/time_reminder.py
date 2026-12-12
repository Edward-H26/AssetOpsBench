"""The time reminder of the CausalDiagnosis agent: while the small switch time_reminder of big layer 2 is on, every model request
of that agent ends with one line that states the clock of the latest answer before the request,

    Time: cycle t of H, N cycles left before the horizon. S steps left.

with N = H - t, and nothing else: no open order, no charge of the last turn, no failure countdown and no wall seconds. One
tracker per episode keeps that clock. The session block of CausalDiagnosis.agents.utils.mcp_sessions feeds it the text of every
answered tool call, and the driver's no_call entry feeds it the answer of every step without a tool call when it hands that
answer to the idle hook (CausalDiagnosis.agents.utils.idle_hook.deliver). The tracker reads the envelope of the rig's action
server, the whole answer, and the receipt line of the rows of AssetOpsBench, the last line of an answer, and leaves every other
answer unread, such as an answer of the diagnostics server or of a row without a receipt. It never takes from the idle hook's
inbox, so the design that took a step still reads its answer. The driver binds the tracker of the episode around the runner
(bound), and the binding is module-wide, so that a port that plays its steps in a thread reaches it, as the idle hook does.
Outside an episode, and on every configuration with the switch off, tail() is None and every request keeps its bytes.

The CausalDiagnosis agent places the line at the end of each user turn (Causal_Diagnosis_Agent/prompts.py), and no other design
places it."""
import json
import threading
from contextlib import contextmanager

LINE = "Time: cycle {cycle} of {horizon}, {left} cycles left before the horizon. {steps} steps left."
_TRACKER = None  # the tracker of the bound episode, None outside an episode and while the switch is off


def line(cycle, horizon, steps_left):
    """The line of the reminder, the same bytes for every design."""
    return LINE.format(cycle=cycle, horizon=horizon, left=horizon - cycle, steps=steps_left)


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def reading(text):
    """The (cycle, steps_left) that an answer states, or None: the envelope of the rig, which is the whole answer and holds time
    and steps_left, or the receipt line of the rows of AssetOpsBench, which is the last line of an answer and holds cycle and
    steps_left. An answer that states no steps left, or no cycle, is no reading."""
    if not isinstance(text, str):
        return None
    for part in dict.fromkeys((text, text.rsplit("\n", 1)[-1])):
        try:
            data = json.loads(part)
        except ValueError:
            continue
        if isinstance(data, dict):
            cycle, steps = data.get("time", data.get("cycle")), data.get("steps_left")
            if _whole(cycle) and _whole(steps):
                return cycle, steps
    return None


class Tracker:
    """The clock of one episode, which starts at cycle 0 with every step left. Every counted call takes one step, so the latest
    reading is the one with the fewest steps left, and of two readings with the same steps left the one with the later cycle; an
    answer that comes in late, after a later one, leaves the clock as it is, so the line never goes back."""

    def __init__(self, horizon, max_steps):
        self.horizon = horizon
        self._lock = threading.Lock()
        self._cycle, self._steps = 0, max_steps

    def read(self, text):
        found = reading(text)
        if found is None:
            return
        cycle, steps = found
        with self._lock:
            if (steps, -cycle) < (self._steps, -self._cycle):
                self._cycle, self._steps = cycle, steps

    def line(self):
        with self._lock:
            return line(self._cycle, self.horizon, self._steps)


@contextmanager
def bound(config):
    """Bind the tracker of an episode whose configuration turns the time reminder on, and none for any other, for the length of
    the block; the binding before it comes back when the block exits."""
    global _TRACKER
    before = _TRACKER
    _TRACKER = Tracker(config.horizon, config.max_steps) if getattr(config, "time_reminder", False) else None
    try:
        yield
    finally:
        _TRACKER = before


def read(text):
    """Feed the text of an answer to the tracker of the bound episode; nothing outside an episode or while the switch is off."""
    tracker = _TRACKER
    if tracker is not None:
        tracker.read(text)


def tail():
    """The line that ends the next model request of the bound episode, or None outside an episode or while the switch is off."""
    tracker = _TRACKER
    return None if tracker is None else tracker.line()
