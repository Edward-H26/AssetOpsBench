"""The copy of a plan that the CausalDiagnosis controller hands to the trace of the episode, made inside the write of the trace
and so left out of the charge on the clock of the thinking time. A record handed to the trace as a function that makes its fields
is made after the open and before the close of the span of each write, and not at all outside an episode. Through the driver that
ships (run_episodes.main and play_one_episode, real server processes), on the generation_time preset with the CausalDiagnosis MCP,
a delay planted in every copy of a plan record that the controller makes leaves the charge: each write of a plan line of
trace.jsonl is one closed span of outside_calls.jsonl that holds the copy of its plan, and every counted call is charged less, by
at least the planted delays that lie in the time it charges, than the recomputation of test_outside_calls_driver.py gives from the
same files with the writes of the trace charged. The control: the trace holds every plan as plans.json holds it. Run folders go
under pytest's tmp_path, outside the repository."""
import copy
import importlib.util
import json
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import read_rows
from CausalDiagnosis.utils import episode_trace, outside_calls
from CausalDiagnosis.utils.json_files import read_json

needs_a_run = pytest.mark.skipif(not Path(default_facts_path()).exists() or importlib.util.find_spec("mcp") is None,
                                 reason="a run needs the data file of the rig and the mcp package")
DELAY = 0.3  # seconds slept in every copy of a plan record, far above the time of a write of the trace and of a service's credit


def test_a_record_handed_as_a_function_is_made_inside_the_span_of_each_write_and_not_at_all_outside_an_episode(tmp_path):
    """A function that copies a record and reads the monotonic clock before it waits: outside an episode no write calls it, and
    inside one each write calls it once, after the open and before the close of the one span of the ledger that times its line,
    and the lines hold the copies it made, so the merge of the two is the record as it ended."""
    made, wait = [], 0.002
    record = {"index": 1, "plan": {"steps": [{"kind": "read"}]}, "steps": []}

    def copied():
        made.append(time.monotonic())
        time.sleep(wait)
        return copy.deepcopy(record)
    episode_trace.started(episode_trace.PLAN, 0, copied)
    episode_trace.ended(episode_trace.PLAN, 0, copied)
    assert made == [] and not list(tmp_path.iterdir())
    with outside_calls.episode(tmp_path, ()), episode_trace.bound(tmp_path):
        episode_trace.started(episode_trace.PLAN, 0, copied)
        assert len(made) == 1, made
        record["steps"].append({"status": "done"})
        episode_trace.ended(episode_trace.PLAN, 0, copied)
    spans = [json.loads(text) for text in (tmp_path / outside_calls.NAME).read_text(encoding="utf-8").splitlines()]
    assert len(made) == len(spans) == 2 and [span["kind"] for span in spans] == [outside_calls.TRACE] * 2, (made, spans)
    assert all(span["open"] <= at < at + wait <= span["close"] for span, at in zip(spans, made)), (made, spans)
    assert episode_trace.records(tmp_path) == {"plan": [record]}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    """The CausalDiagnosis agent on the preset with the MCP, with DELAY slept in every copy of a plan record that the controller
    makes, whose monotonic readings are kept; a play that raised is kept as its error, so that its tests name it."""
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent import controller, episode_result

    from . import test_outside_calls_driver as driver_clock

    folder = tmp_path_factory.mktemp("plan_copy_play")
    copies = []
    with pytest.MonkeyPatch.context() as patch:
        def slowed(record, *args, **kwargs):
            if isinstance(record, episode_result.PlanRecord):
                began = time.monotonic()
                time.sleep(DELAY)
                copies.append((began, time.monotonic()))
            return asdict(record, *args, **kwargs)
        patch.setattr(controller, "asdict", slowed)
        try:
            return driver_clock._causal_play(folder / "causal", patch), list(copies)
        except (Exception, SystemExit) as exc:  # kept for the tests of the play
            return exc


def _episode(play):
    """The episode folder of the play, the spans of the writes of its trace and the copies of a plan made for them: those that
    begin before the end of its last write, since the copies of the plans that the end of the episode writes to plans.json come
    after it."""
    from . import test_trace_write_credit_driver as trace_credit

    if isinstance(play, BaseException):
        pytest.fail(f"the play of the CausalDiagnosis agent raised {type(play).__name__}: {play}")
    run_dir, copies = play
    assert read_rows(run_dir)[0]["error"] == "", read_rows(run_dir)[0]
    ep_dir = run_dir / "seed000000"
    spans = sorted((line["open"], line["close"]) for line in trace_credit._ledger(ep_dir) if line["kind"] == trace_credit.TRACE)
    last = max((end for _start, end in spans), default=float("-inf"))
    return ep_dir, spans, [(a, b) for a, b in copies if a < last]


@needs_a_run
def test_a_delay_inside_the_copy_of_a_plan_is_not_charged(play, monkeypatch):
    from . import test_trace_write_credit_driver as trace_credit

    ep_dir, _spans, copies = _episode(play)
    turns = trace_credit._turns(ep_dir, copies, monkeypatch)
    assert all(charged - charge >= planted - trace_credit.SLACK for charge, charged, planted in turns), turns
    assert sum(planted for _charge, _charged, planted in turns) >= DELAY  # the check met a copy in a charged time


@needs_a_run
def test_each_write_of_a_plan_line_is_one_closed_span_that_holds_the_copy_of_its_plan(play):
    """One copy for every plan line of trace.jsonl, each whole inside the span of one write and no two in the same span, while a
    write of a model call holds none."""
    ep_dir, spans, copies = _episode(play)
    lines = [json.loads(text) for text in (ep_dir / episode_trace.NAME).read_text(encoding="utf-8").splitlines()]
    plan_lines = sum(1 for line in lines if line["record"] == episode_trace.PLAN)
    held = [sum(1 for a, b in copies if start <= a and b <= end) for start, end in spans]
    assert len(spans) == len(lines) and len(copies) == plan_lines > 0, (len(spans), len(lines), len(copies), plan_lines)
    assert sorted(count for count in held if count) == [1] * plan_lines, (held, plan_lines)


@needs_a_run
def test_the_trace_holds_every_plan_as_plans_json_holds_it(play):
    ep_dir, _spans, _copies = _episode(play)
    assert episode_trace.records(ep_dir).get("plan", []) == read_json(ep_dir / "plans.json")["plans"]
