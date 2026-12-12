"""The time reminder through the driver: each of the three designs plays one scripted episode on the deterioration row and on its
arm, a copy of the preset with the switch time_reminder on, which no registered preset turns on, both pinned to the instant mode, every model call through
a local stand-in for the model server. On the arm every model request of the CausalDiagnosis design ends with the line of the reminder after an
empty line, and with the line, the cycles_left keys, the sentence of the briefing and the text of the reminder in the clock block
taken out, its requests of the arm are those of the row byte for byte. The line of each request states the clock of the latest
answer before it that states a clock, and the cycles left and the steps left that the lines state never increase. The two IBM
designs read no reminder: on the arm no request of theirs holds the line and no answer states cycles_left, and with the text of
the reminder in the clock block alone taken out, their requests of the arm are those of the row byte for byte.
No network, no model."""
import csv
import dataclasses
import importlib.util
import itertools
import json
import re
from pathlib import Path

import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path

if not Path(default_facts_path()).exists():
    pytest.skip("no data file in this clone, as ASSETS_WITHOUT_DATA=1 states", allow_module_level=True)
if importlib.util.find_spec("mcp") is None:
    pytest.skip("needs the mcp package", allow_module_level=True)

from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_causal_diagnosis_agent import (
    ScriptedPlanner,
    _planner_endpoint,
    act_now_on_assetopsbench,
)
from CausalDiagnosis.agents.utils import time_reminder
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import (
    briefing as rig_briefing,
)
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import (
    tool_contract as contract,
)
from CausalDiagnosis.experiments.episode_runners import run_episodes
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config
from CausalDiagnosis.experiments.episode_runners.run_episodes.model_backends import (
    RecordingBackend,
)
from CausalDiagnosis.experiments.episode_runners.tests.pinned_clock import pinned_preset
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.text_completion_route import (
    CompletionRoute,
)
from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests.test_plan_execute_driver import (
    DIAGNOSE,
    END_THE_TASK,
    ORDER_COOLER,
    PORTS,
    READ_PROFILE,
    _play,
    _script,
)
from CausalDiagnosis.utils.json_files import read_json

ROW, ARM = "deterioration", "deterioration with the time reminder"  # the row, and its copy with the switch on
CausalDiagnosis_AGENT = "causal"  # the one design that reads the reminder; the IBM designs (PORTS) read none
TASKS = [DIAGNOSE, ORDER_COOLER, READ_PROFILE, END_THE_TASK]
LINE = re.compile(r"Time: cycle (\d+) of (\d+), (-?\d+) cycles left before the horizon\. (\d+) steps left\.")
# what stands before the line in a request of the CausalDiagnosis agent, which RecordingBackend records without a kind: an empty line
SEPARATOR = "\n\n"
# the text of the reminder that the clock block of the profile states while the switch is on, as an answer quotes it
CLOCK_TEXT = re.compile(r',\s*"time_reminder":\s*' + re.escape(json.dumps(contract.time_reminder())))


def _requests(calls):
    """The model requests that an episode recorded, without the records of a count of tokens."""
    return [c for c in calls if c.get("kind") != "tokenize"]


def _without_reminder(call):
    """A request of the arm with every trace of the reminder taken out: the lines that a ReActXen scratchpad holds, each after one
    space, the line of the request after its separator, cycles_left in every answer, the sentence of the briefing and the text of the
    reminder in the clock block."""
    text = re.sub(" " + LINE.pattern, "", call["prompt"])
    text = re.sub(re.escape(SEPARATOR) + LINE.pattern, "", text)
    text = re.sub(r',\s*"cycles_left":\s*-?\d+', "", text)
    text = text.replace(" " + rig_briefing.REMINDER_SENTENCE, "")
    return re.sub(r',\s*"time_reminder":\s*"(?:[^"\\]|\\.)*"', "", text)


def _clock_of(text):
    """The (cycle, steps_left) that an answer states: the envelope of the rig, the whole answer, or the receipt line of the rows of
    AssetOpsBench, its last line; None for any other answer."""
    if not isinstance(text, str):
        return None
    for part in dict.fromkeys((text, text.rsplit("\n", 1)[-1])):
        try:
            data = json.loads(part)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("steps_left"), int) and isinstance(data.get("time", data.get("cycle")), int):
            return data.get("time", data.get("cycle")), data["steps_left"]
    return None


def _causal_play(folder, monkeypatch, args):
    planner = ScriptedPlanner(act_now_on_assetopsbench)
    server, _requests_seen = _planner_endpoint(planner)
    monkeypatch.setenv("API_KEY", "stand-in-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    base = f"http://127.0.0.1:{server.server_address[1]}/v1/"
    try:
        run_episodes.main([*args, "--agent", "causal", "--model", "vendor/stand-in-1.0", "--base-url", base, "--seeds", "1", "--no-grade",
                           "--out", str(folder / "run")])
    finally:
        server.shutdown()
    return next(p for p in (folder / "run").iterdir() if p.is_dir())


def _preset(folder, name):
    """The path of the row's preset in the pinned mode, with the time reminder on for the arm."""
    path = Path(pinned_preset(folder, ROW))
    if name == ARM:
        preset = json.loads(path.read_text(encoding="utf-8"))
        preset["switches"]["time_reminder"] = "on"
        path.write_text(json.dumps(preset, indent=2), encoding="utf-8")
    return str(path)


def _played(folder, design, preset):
    """One episode of a design on the row or on the arm in the pinned mode, with the events of the play in order: every answer fed to the time
    reminder with the line after it, and every model request with the line at its sending."""
    events = []
    read, generate, generate_with_usage = time_reminder.read, CompletionRoute.generate, RecordingBackend.generate_with_usage

    def logged_read(text):
        read(text)
        events.append(("answer", text, time_reminder.tail()))

    def logged_generate(self, prompt, *args, **kwargs):
        events.append(("request", prompt, time_reminder.tail()))
        return generate(self, prompt, *args, **kwargs)

    def logged_generate_with_usage(self, prompt, *args, **kwargs):
        events.append(("request", prompt, time_reminder.tail()))
        return generate_with_usage(self, prompt, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(time_reminder, "read", logged_read)
        mp.setattr(CompletionRoute, "generate", logged_generate)
        mp.setattr(RecordingBackend, "generate_with_usage", logged_generate_with_usage)
        args = ["--config", _preset(folder, preset), "--servers", "aob"]
        if design == "causal":
            run_dir = _causal_play(folder, mp, args)
        else:
            run_dir = _play(folder, mp, _script(design, TASKS), args, design)[0]
    ep_dir = run_dir / "seed000000"
    with open(run_dir / "scores.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and rows[0]["error"] == "", (design, preset, rows)
    return {"calls": read_json(ep_dir / "llm_calls.json"), "trajectory": read_json(ep_dir / "trajectory.json"), "events": events}


@pytest.fixture(scope="module")
def plays(tmp_path_factory):
    """The plays of the module, each played once on first use."""
    cache = {}

    def play(design, preset):
        if (design, preset) not in cache:
            cache[(design, preset)] = _played(tmp_path_factory.mktemp(f"{design}_{'arm' if preset == ARM else 'row'}"), design, preset)
        return cache[(design, preset)]
    return play


@pytest.mark.parametrize("design", (CausalDiagnosis_AGENT,))
def test_the_reminder_line_ends_every_request_of_our_design(plays, design):
    """TR3. On the arm, every model request of the CausalDiagnosis design ends with the line of the reminder after an empty line, and no request
    of the row holds a line."""
    arm, row = _requests(plays(design, ARM)["calls"]), _requests(plays(design, ROW)["calls"])
    assert arm and row
    placed = re.compile(re.escape(SEPARATOR) + LINE.pattern + r"\Z")
    unplaced = [(c.get("agent"), c.get("kind"), c["prompt"][-300:]) for c in arm if placed.search(c["prompt"]) is None]
    assert not unplaced, unplaced[0]
    assert not [c for c in row if LINE.search(c["prompt"])]
    assert LINE.fullmatch(time_reminder.line(3, 60, 55)) is not None


@pytest.mark.parametrize("design", (CausalDiagnosis_AGENT,))
def test_the_requests_with_the_time_reminder_come_back_byte_for_byte_without_its_line_its_keys_and_its_sentence(plays, design):
    """P3. With the line of the reminder, the cycles_left keys of the answers, the sentence of the briefing and the text of the
    reminder in the clock block taken out, the requests of the arm are those of the row byte for byte, made under the same agents
    and of the same kinds, and the row's answers do not state cycles_left."""
    arm, row = plays(design, ARM), plays(design, ROW)
    arm_requests, row_requests = _requests(arm["calls"]), _requests(row["calls"])
    assert [(c.get("agent"), c.get("kind")) for c in arm_requests] == [(c.get("agent"), c.get("kind")) for c in row_requests]
    assert [_without_reminder(c) for c in arm_requests] == [c["prompt"] for c in row_requests]
    assert not any('"cycles_left"' in str(t.get("response")) for t in row["trajectory"])


@pytest.mark.parametrize("design", (CausalDiagnosis_AGENT,))
def test_the_line_of_each_request_states_the_clock_of_the_latest_answer_and_never_goes_back(plays, design):
    """P4. Over the events of the arm's play, the clock starts at cycle 0 with every step left and takes the reading of each answer
    that states one with fewer steps left, or as many and a later cycle. After every answer the reminder's line is the line of that
    clock, and the last line of every request is the line at its sending, which is that clock. Every answer of a counted call that
    the trajectory holds with a clock reached the reminder, the clock moved before a request, and the cycles left and the steps left
    that the lines of the requests state never increase."""
    played, config = plays(design, ARM), dataclasses.replace(load_config(ROW)[1], time_reminder=True)
    clock, stated, readings = (0, config.max_steps), [], 0
    for event, text, tail in played["events"]:
        if event == "answer":
            if tail is None:  # an answer outside the binding of the episode, which no request of the episode reads
                continue
            found = _clock_of(text)
            readings += found is not None
            if found is not None and (found[1], -found[0]) < (clock[1], -clock[0]):
                clock = found
            assert tail == time_reminder.line(clock[0], config.horizon, clock[1])
            continue
        lines = list(LINE.finditer(text))
        assert lines and lines[-1].group(0) == tail == time_reminder.line(clock[0], config.horizon, clock[1])
        cycle, horizon, left, steps = map(int, lines[-1].groups())
        assert (horizon, left) == (config.horizon, config.horizon - cycle)
        stated.append((left, steps))
    assert stated and readings >= sum(_clock_of(t.get("response")) is not None for t in played["trajectory"]) > 0
    assert stated[-1][1] < config.max_steps
    assert all(a[0] >= b[0] and a[1] >= b[1] for a, b in itertools.pairwise(stated)), stated


@pytest.mark.parametrize("design", PORTS)
def test_an_ibm_design_reads_no_reminder_and_its_requests_differ_only_by_the_text_of_the_clock_block(plays, design):
    """On the arm, no model request of an IBM design holds the line of the reminder and no answer of its trajectory states
    cycles_left. The text of the reminder that the clock block of the profile states while the switch is on is the one trace of
    the arm in its requests: with that text alone taken out, the requests of the arm are those of the row byte for byte, made
    under the same agents and of the same kinds, so neither the line, nor cycles_left, nor the sentence of the briefing reaches
    them by another path."""
    arm, row = plays(design, ARM), plays(design, ROW)
    arm_requests, row_requests = _requests(arm["calls"]), _requests(row["calls"])
    assert arm_requests and row_requests
    assert not [c for c in arm_requests if LINE.search(c["prompt"])]
    assert not any('"cycles_left"' in str(t.get("response")) for t in arm["trajectory"])
    assert any(CLOCK_TEXT.search(c["prompt"]) for c in arm_requests)  # the text taken out does reach the requests of the arm
    assert [(c.get("agent"), c.get("kind")) for c in arm_requests] == [(c.get("agent"), c.get("kind")) for c in row_requests]
    assert [CLOCK_TEXT.sub("", c["prompt"]) for c in arm_requests] == [c["prompt"] for c in row_requests]
