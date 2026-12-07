"""The clock of the calls outside the environment through the driver that ships (run_episodes.main and play_one_episode, real server
processes): on a generation_time preset with the CausalDiagnosis MCP the CausalDiagnosis agent, Plan-Execute, Agent-As-Tool, the
MCP follower and the scripted wiring check each leave a ledger of outside calls, every stored think_seconds equals an independent
recomputation from transcript.jsonl, model_failures.jsonl and outside_calls.jsonl, each credited outside call lies inside the
time its design waited for it, the run checks pass, the texts that agents read name the waits on that row alone, the replay
repeats every charge and names the charge it cannot repeat without the ledger, and the harness finish at a cut and after the
last model call charges what the recomputation gives. A row without the MCP keeps no line of an outside call, its ledger
holding the writes of its trace alone, and its charges follow the clock of the starts, the services, the failed attempts and
those writes."""
import asyncio
import difflib
import importlib.util
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path

if not Path(default_facts_path()).exists():
    pytest.skip("no data file in this clone, as ASSETS_WITHOUT_DATA=1 states", allow_module_level=True)
if importlib.util.find_spec("mcp") is None:
    pytest.skip("needs the mcp package", allow_module_level=True)

from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_causal_diagnosis_agent import ScriptedPlanner, _planner_endpoint, act_now_on_assetopsbench
from CausalDiagnosis.agents.utils.mcp_sessions import open_sessions
from CausalDiagnosis.experiments.episode_runners import run_episodes
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config
from CausalDiagnosis.experiments.episode_runners.run_episodes import play_one_episode
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import COLUMNS, STATE_FILE, read_rows
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import CAUSAL_SERVER, RIG_SERVER
from CausalDiagnosis.experiments.episode_runners import attempt_error_classes as failures, cache_flush, wall_cut
from CausalDiagnosis.experiments.episode_runners.tests.test_harness_rule import FLUSHED, _main
from CausalDiagnosis.experiments.run_verification.replay_check import run_record_checks, run_replay
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.tests.scripted_endpoint import ScriptedEndpoint
from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests.test_plan_execute_driver import END_TASK, MODEL, _script
from CausalDiagnosis.mcp_servers.Environment_Actions_MCP import episode_state as episode
from CausalDiagnosis.mcp_servers.Environment_Actions_MCP.tests.test_outside_calls_clock import minus
from CausalDiagnosis.mcp_servers.utils import transcript
from CausalDiagnosis.utils import outside_calls
from CausalDiagnosis.utils.json_files import read_json

PRESET = "real_time"  # a generation_time preset whose configuration lists the diagnostics server
CLAUSE = "and on this row also of the time in which the agent waits for a call of the diagnostics server with no model request of its own open"
REWORDED_TIME = "the seconds between your calls, not counting the time you wait for a call of the diagnostics server,"
# the tasks of the ports: the profile, a ranking of the diagnostics server and the end, each in the form of the examples
TASKS = [("read the asset profile", "TaskAgent", "TaskAgent", [("I need the profile.", "get_asset_profile", "{}")], "The asset is hyd_1"),
         ("rank the candidate root causes", "CausalDiagnosisAgent", "CausalDiagnosisAgent", [("I need the ranking.", "rank_root_causes", "top_k=3")],
          "The ranking is read"),
         ("end the task with the summary no repair was made", "TaskAgent", "TaskAgent",
          [("I need to end the task.", END_TASK, "summary=no repair was made")], None)]


# ----- the independent recomputation of the clock -----
def _union(intervals):
    out = []
    for a, b in sorted((a, b) for a, b in intervals if b > a):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _uncovered(a, b, intervals):
    if b <= a:
        return 0.0
    return (b - a) - sum(max(0.0, min(b, y) - max(a, x)) for x, y in _union(intervals))


def _ledger(data, handover, e):
    """(spans, requests, traces) of the outside calls and the writes of the trace on record in the bytes data of a ledger, a span
    or a request still open taken up to e, the lines opened before the handover left out."""
    kept, traces = {}, []
    for line in map(json.loads, data.decode("utf-8").splitlines()):
        if line["kind"] == outside_calls.TRACE:  # one closed line per write
            if line["open"] >= handover:
                traces.append((line["open"], line["close"]))
            continue
        key = (line["kind"] == outside_calls.REQUEST, line["id"])
        if "open" in line and line["open"] >= handover:
            kept[key] = [line["open"], None]
        elif "close" in line and key in kept:
            kept[key][1] = line["close"]
    def up_to_e(requests):
        return [(a, e if b is None else b) for (is_request, _id), (a, b) in kept.items() if is_request == requests]
    return up_to_e(False), up_to_e(True), traces


def recomputed(ep_dir):
    """(charges, outside seconds, trace seconds) of every counted call of an episode folder from its transcript and its two
    ledgers alone, read up to the offsets that each stepped line names: |[u, e] less the first starts, the failed attempts, O minus
    M and the writes of the trace|, the cursor moved by the thread time of each service, never past its end."""
    lines = transcript.read(ep_dir)
    handover = next(line["mono"] for line in lines if line["kind"] == "handover")
    failures = (ep_dir / "model_failures.jsonl").read_bytes() if (ep_dir / "model_failures.jsonl").exists() else b""
    outside = (ep_dir / outside_calls.NAME).read_bytes() if (ep_dir / outside_calls.NAME).exists() else b""
    entries = {line["n"]: line for line in lines if line["kind"] == "enter"}
    u, started, starts, charges, left_out, traced, served = handover, set(), [], [], 0.0, 0.0, None
    for line in lines:
        if line["kind"] == "ready" and line.get("server") not in started:
            started.add(line.get("server"))
            if line.get("s_mono") is not None:
                c = max(0.0, min(line["r_mono"] - line["s_mono"], line["r_thread_cpu"] - line["s_thread_cpu"]))
                starts.append((line["s_mono"], line["s_mono"] + c))
        if line["kind"] != "call" or not line.get("stepped"):
            continue
        if served is not None:
            e0, f, thread0, thread1 = served
            g = max(0.0, min(f - e0, thread1 - thread0))
            u = max(u, min(f, max(e0, u) + g))
        entry = entries[line["enter_n"]]
        e = entry["mono"]
        failed = [(x["start"], x["next_start"]) for x in map(json.loads, failures[:line.get("failures_read", 0)].decode("utf-8").splitlines())]
        spans, requests, traces = _ledger(outside[:line["outside_read"]], handover, e) if "outside_read" in line else ([], [], [])
        plain = _uncovered(u, e, starts + failed)
        without_traces = _uncovered(u, e, starts + failed + minus(spans, requests))
        charge = _uncovered(u, e, starts + failed + minus(spans, requests) + traces)
        charges.append(charge)
        left_out += plain - without_traces
        traced += without_traces - charge
        u = max(u, e)
        served = (e, line["end_mono"], entry["thread_cpu"], line["end_thread_cpu"])
    return charges, left_out, traced


def assert_recomputed(ep_dir):
    state = episode.load_state(ep_dir / STATE_FILE)
    charges, left_out, traced = recomputed(ep_dir)
    assert state["think_seconds"] == pytest.approx(charges, abs=1e-6), ep_dir
    assert state.get("outside_seconds", 0.0) == pytest.approx(left_out, abs=1e-6)
    assert state.get("trace_seconds", 0.0) == pytest.approx(traced, abs=1e-6)
    return state


def spans_of(ep_dir, kind=outside_calls.CALL):
    """[(open line, close line)] of the ledger of an episode folder, of one kind, in the order of their open lines."""
    lines, _cursor = outside_calls.lines_since(ep_dir, 0)
    closes = {line["id"]: line for line in lines if "close" in line}
    return [(line, closes.get(line["id"])) for line in lines if "open" in line and line["kind"] == kind]


# ----- the plays -----
def _healthy_endpoint(patch):
    """The two requests that the driver itself sends to a model endpoint on a preset with the wall clock, the flush of the cache
    before an episode and the probe at a cut, answered as a healthy endpoint answers them, as in test_harness_rule.py."""
    patch.setattr(cache_flush, "flush_before_episode", lambda base_url, api_key=None: dict(FLUSHED))
    patch.setattr(failures, "endpoint_health", lambda *a, **k: {"ok": True, "status": 200, "error": None, "seconds": 0.0})
    patch.setattr(wall_cut, "cut_probe", lambda *a, **k: {"ok": True, "status": 200, "error": None, "seconds": 0.0, "cut_probes": 1})


def _causal_play(folder, monkeypatch, *args):
    """The causal agent on the surface that its grid lines play, the AssetOpsBench rows, against a scripted planner."""
    planner = ScriptedPlanner(act_now_on_assetopsbench)
    server, _requests = _planner_endpoint(planner)
    monkeypatch.setenv("API_KEY", "stand-in-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    _healthy_endpoint(monkeypatch)
    try:
        run_episodes.main(["--config", PRESET, "--agent", "causal", "--model", "vendor/stand-in-1.0", "--base-url",
                           f"http://127.0.0.1:{server.server_address[1]}/v1/", "--seeds", "1", "--no-grade", "--out", str(folder), *args])
    finally:
        server.shutdown()
    return next(p for p in Path(folder).iterdir() if p.is_dir())


def _port_play(folder, monkeypatch, agent):
    monkeypatch.setenv("API_KEY", "stand-in-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    _healthy_endpoint(monkeypatch)
    with ScriptedEndpoint(_script(agent, TASKS), model=MODEL) as endpoint:
        run_episodes.main(["--config", PRESET, "--agent", agent, "--model", MODEL, "--base-url", endpoint.base_url, "--seeds", "1",
                           "--no-grade", "--out", str(folder)])
    return next(p for p in Path(folder).iterdir() if p.is_dir()), endpoint


def _driver_play(folder, *args):
    run_episodes.main([*args, "--seeds", "1", "--no-grade", "--out", str(folder)])
    return next(p for p in Path(folder).iterdir() if p.is_dir()), None


@pytest.fixture(scope="module")
def plays(tmp_path_factory):
    """One episode of every design on the preset with the MCP, one of the scripted check on the same preset without it, and the
    runs whose clock leaves no wait out; a play that raised is kept as its error, so that its tests name it and no other
    play is repeated."""
    folder = tmp_path_factory.mktemp("outside_plays")
    with pytest.MonkeyPatch.context() as patch:
        def declared_port():
            _healthy_endpoint(patch)
            with ScriptedEndpoint(_script("plan_execute", TASKS), model=MODEL) as endpoint:
                return _driver_play(folder / "declared_port", "--config", "base", "--agent", "plan_execute", "--model", MODEL,
                                    "--base-url", endpoint.base_url)
        attempts = {
            "causal": lambda: (_causal_play(folder / "causal", patch), None),
            "plan_execute": lambda: _port_play(folder / "plan_execute", patch, "plan_execute"),
            "agent_as_tool": lambda: _port_play(folder / "agent_as_tool", patch, "agent_as_tool"),
            "mcp_follower": lambda: _driver_play(folder / "follower", "--config", PRESET, "--agent", "mcp_follower", "--servers", "aob"),
            "scripted": lambda: _driver_play(folder / "scripted", "--config", PRESET, "--agent", "scripted"),
            # the row without the MCP, played by the scripted check, whose plan then holds the action server's steps alone
            "no_mcp": lambda: _driver_play(folder / "no_mcp", "--config", PRESET, "--agent", "scripted", "--no-diagnostics"),
            # on the shipped path: a reference policy on the rig set of a run that lists the diagnostics server, a port on a
            # declared preset of the AssetOpsBench rows and the causal agent on the token clock bind nothing
            "oracle": lambda: _driver_play(folder / "oracle", "--config", PRESET, "--agent", "oracle"),
            "declared_port": declared_port,
            "tokens": lambda: (_causal_play(folder / "tokens", patch, "--config", "real_time_token_clock"), None),
        }
        runs = {}
        for name, attempt in attempts.items():
            try:
                runs[name] = attempt()
            except (Exception, SystemExit) as exc:  # kept for the tests of that play
                runs[name] = exc
    return _Plays(runs)


class _Plays(dict):
    """The plays by design, a play that raised failing the test that reads it."""

    def __getitem__(self, design):
        run = super().__getitem__(design)
        if isinstance(run, BaseException):
            pytest.fail(f"the play of {design} raised {type(run).__name__}: {run}")
        return run


WITH_MCP = ("causal", "plan_execute", "agent_as_tool", "mcp_follower", "scripted")
UNBOUND = ("no_mcp", "oracle", "declared_port", "tokens")  # runs whose clock leaves no wait out
# the clock block of run.json and the header of scores.csv as the tree before the build writes them
CLOCK_BLOCK_KEYS = {"model_failures", "credited_seconds", "uncredited_seconds", "uncharged_after_last_seconds", "cuts"}


@pytest.mark.parametrize("design", WITH_MCP)
def test_every_charge_of_every_design_equals_the_recomputation_from_the_files(plays, design):
    run_dir, _endpoint = plays[design]
    row = read_rows(run_dir)[0]
    assert row["error"] == "", row
    ep_dir = run_dir / "seed000000"
    calls = spans_of(ep_dir)
    assert calls and all(close is not None for _open, close in calls), calls  # every design called the diagnostics server
    assert_recomputed(ep_dir)


@pytest.mark.parametrize("design", ("causal", "plan_execute", "agent_as_tool", "mcp_follower"))
def test_each_outside_call_is_credited_within_the_wait_its_design_recorded(plays, design):
    """The seconds credited to each outside call, its span less the model requests inside it, lie above zero and at most the
    duration_ms that the trajectory of its design records around the same call, 1 ms given for the two clocks."""
    run_dir, _endpoint = plays[design]
    ep_dir = run_dir / "seed000000"
    _lines, _cursor = outside_calls.lines_since(ep_dir, 0)
    requests = [(o["open"], c["close"]) for o, c in spans_of(ep_dir, outside_calls.REQUEST) if c is not None]
    waits = [t["duration_ms"] for t in read_json(ep_dir / "trajectory.json") if t["server"] == CAUSAL_SERVER]
    credited = [sum(b - a for a, b in minus([(o["open"], c["close"])], requests)) for o, c in spans_of(ep_dir)]
    assert len(credited) == len(waits) > 0, (credited, waits)
    assert all(0.0 < seconds <= wait / 1000 + 0.001 for seconds, wait in zip(credited, waits)), (credited, waits)


@pytest.mark.parametrize("design", UNBOUND)
def test_a_run_whose_clock_leaves_no_wait_out_keeps_no_outside_call_and_the_clock_of_the_other_credits(plays, design):
    """The row without the MCP on the generation_time preset, a reference policy on the rig set of a run that lists the
    diagnostics server, a port on a declared preset of the AssetOpsBench rows and the causal agent on the token clock: no line of
    an outside call and no key of the outside calls in the state file, a ledger of the writes of the trace alone on the
    generation_time row whose agent writes a trace, and else no ledger and no new field of a transcript line, and on the wall
    clock the charges of the other credits and of the writes of the trace."""
    run_dir, _endpoint = plays[design]
    ep_dir = run_dir / "seed000000"
    assert read_rows(run_dir)[0]["error"] == ""
    kinds = {line["kind"] for line in outside_calls.lines_since(ep_dir, 0)[0]}
    assert kinds == ({outside_calls.TRACE} if design == "no_mcp" else set()), kinds  # the scripted check records its model calls
    state = assert_recomputed(ep_dir) if design in ("no_mcp", "oracle") else episode.load_state(ep_dir / STATE_FILE)
    assert not [key for key in ("outside_spans", "model_requests", "outside_seconds") if key in state]
    if not kinds:
        assert not (ep_dir / outside_calls.NAME).exists() and "outside_cursor" not in state
        assert not [line for line in transcript.read(ep_dir) if "outside_read" in line]


@pytest.mark.parametrize("design", (*WITH_MCP, *UNBOUND))
def test_the_header_of_scores_csv_and_the_clock_block_of_run_json_keep_their_fields(plays, design):
    run_dir, _endpoint = plays[design]
    with open(run_dir / "scores.csv", encoding="utf-8") as scores:
        assert scores.readline().rstrip("\n").split(",") == list(COLUMNS)
    assert set(read_json(run_dir / "run.json")["clock"]) == CLOCK_BLOCK_KEYS


@pytest.mark.parametrize("design", (*WITH_MCP, *UNBOUND))
def test_the_run_checks_of_the_ledger_pass(plays, design):
    run_dir, _endpoint = plays[design]
    meta = read_json(run_dir / "run.json")
    assert run_record_checks.outside_call_checks(run_dir / "seed000000", meta, design) == ([], [])


@pytest.mark.parametrize("design", ("causal", "plan_execute", "agent_as_tool"))
def test_the_model_requests_of_a_design_with_a_model_are_on_record(plays, design):
    """Every model call of llm_calls.json opened a request line, so run check (v) has its premise on the shipped path."""
    run_dir, _endpoint = plays[design]
    ep_dir = run_dir / "seed000000"
    assert len(spans_of(ep_dir, outside_calls.REQUEST)) >= len(read_json(ep_dir / "llm_calls.json")) > 0


@pytest.mark.parametrize("design", ("plan_execute", "agent_as_tool", "causal", "no_mcp"))
def test_the_texts_that_agents_read_name_the_waits_on_the_row_with_the_mcp_alone(plays, design):
    """The clause of the clock text stands in released.json and in the profile answer through the meter, and the reworded
    description of get_current_time in the prompts that list the task server's tools, on the generation_time row with the MCP;
    the row without the MCP holds neither."""
    run_dir, endpoint = plays[design]
    ep_dir = run_dir / "seed000000"
    timed = read_json(ep_dir / "released.json")["rules"]["clock"]["modes"]["generation_time"]
    assert (CLAUSE in timed) == (design != "no_mcp"), timed
    if endpoint is not None:
        profile = next(t for t in read_json(ep_dir / "trajectory.json") if t["tool"] == "get_asset_profile")
        assert CLAUSE in profile["response"]
        assert any(REWORDED_TIME in body["prompt"] for body in endpoint.completions())


@pytest.mark.parametrize("design", (*WITH_MCP, "no_mcp", "oracle"))
def test_the_replay_repeats_every_charge_and_every_listing(plays, design):
    run_dir, _endpoint = plays[design]
    result = run_replay.replay_run(run_dir)
    assert result["passed"] and result["listings_equal"], result["problems"]
    assert result["warnings"] == []


def test_a_replay_without_the_ledger_names_the_charges_it_cannot_repeat(plays, monkeypatch):
    run_dir, _endpoint = plays["plan_execute"]
    monkeypatch.setattr(outside_calls, "NAME", "a_ledger_that_is_not_fed.jsonl")
    result = run_replay.replay_run(run_dir)
    # the servers of the replay read no ledger, so the stepped lines they write lack the offset of the ledger and the charges move
    assert not result["passed"] and any("outside_read" in problem or "think_seconds" in problem for problem in result["problems"]), result["problems"]


def test_the_scripted_check_spans_each_call_of_the_diagnostics_server_with_the_start_of_its_process(plays, tmp_path):
    """The released executor opens one server process per call; under the wrapper of its call point each call of the
    diagnostics server is one span that holds the start of the process that served it, and the steps of the action server
    are no span. A run of the check on a declared preset writes no ledger."""
    run_dir, _endpoint = plays["scripted"]
    ep_dir = run_dir / "seed000000"
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.scripted_wiring_check import ScriptedBackend

    plan = ScriptedBackend((RIG_SERVER, CAUSAL_SERVER)).steps
    calls = spans_of(ep_dir)
    assert [o["tool"] for o, _c in calls] == [tool for _task, server, tool, _arguments in plan if server == CAUSAL_SERVER]
    ready = {line["pid"]: line for line in transcript.read(ep_dir) if line["kind"] == "ready" and line.get("server") == CAUSAL_SERVER}
    for opened, closed in calls:
        start = ready[closed["pid"]]
        assert opened["open"] <= start["s_mono"] <= start["r_mono"] <= closed["close"] and closed["outcome"] == "answered"
    run_episodes.main(["--config", "base", "--agent", "scripted", "--seeds", "1", "--no-grade", "--out", str(tmp_path / "declared")])
    declared = next(p for p in (tmp_path / "declared").iterdir() if p.is_dir())
    assert not (declared / "seed000000" / outside_calls.NAME).exists()


# ----- the harness finish on the shipped path (finish_episode, no_call_at, step) -----
def _stub_of(play):
    """A stand-in of run_causal that plays the coroutine play(sessions, backend) on real sessions of the episode's servers and
    returns what run_limited returns, as the controller would."""
    def run_causal(backend, launchers, question, options, surface=None):
        async def session_play():
            async with open_sessions(dict(launchers)) as sessions:
                return await play(sessions, backend)
        result, error, _seconds = run_episodes.run_limited(session_play, **play.limit)
        stand_in = SimpleNamespace(answer="no repair was made", error=error, end="cancelled" if error else "max_steps", end_reason="",
                                   trajectory=[], plans=[], surprises=[], revisions=0, fallbacks=0, mode_of_first_plan="", differential=[],
                                   model_calls=0, server=False, board={}, reader_faults=[], replaced_characters=[])
        return stand_in, error, 0.0
    return run_causal


def test_an_outside_call_open_at_a_cut_is_credited_up_to_the_stamp_of_the_harness_finish(tmp_path, monkeypatch):
    """A call of the diagnostics server that has not answered when the wall limit cuts the runner: its span closes at the
    cancellation, and the no_call step that the harness plays at the stamp of the cut is charged what the recomputation gives,
    the wait for the call left out."""
    from mcp import ClientSession

    answer = ClientSession.call_tool

    async def late(self, name, arguments=None, *args, **kwargs):
        if name == "get_episode_evidence":
            await asyncio.sleep(30.0)
        return await answer(self, name, arguments, *args, **kwargs)
    monkeypatch.setattr(ClientSession, "call_tool", late)

    async def play(sessions, backend):
        await sessions.call(RIG_SERVER, "get_asset_profile", {})
        await sessions.call(CAUSAL_SERVER, "get_episode_evidence", {"sensor_group": "all"})
    play.limit = {"limit_s": 25.0}  # well past the opening of the servers, well before the answer of the late call
    monkeypatch.setattr(run_episodes.agent_runs, "run_causal", _stub_of(play))
    run_dir = _main(tmp_path, monkeypatch, "--clock-mode", "generation_time")
    row = read_rows(run_dir)[0]
    assert row["wall_limit"] == "1" and row["finish_by"] == "harness", row
    ep_dir = run_dir / "seed000000"
    calls = spans_of(ep_dir)
    assert len(calls) == 1, calls
    (opened, closed), = calls
    assert closed["outcome"] == "cancelled"
    state = assert_recomputed(ep_dir)
    assert [a["type"] for a in state["actions"][-2:]] == ["no_call", "finish"]
    # the wait from the sending of the late call to the cut, which the no_call step at the stamp of the cut leaves out, less the
    # time from the stamp of the cut to the close of the span at the cancellation
    assert state["outside_seconds"] >= closed["close"] - opened["open"] - 1.0, (state["outside_seconds"], opened, closed)


def test_an_outside_call_after_the_last_model_call_leaves_the_charge_of_the_harness_finish_as_the_recomputation_gives(tmp_path, monkeypatch):
    """The last model call ends before a call of the diagnostics server, so the harness finish is stamped before that call and
    its no_call step is charged up to the stamp alone."""
    async def play(sessions, backend):
        await sessions.call(RIG_SERVER, "get_asset_profile", {})
        await asyncio.sleep(1.0)
        backend.calls.append({"prompt": "p", "reply": "r", "started_at": time.time() - 0.5, "ended_at": time.time()})
        await sessions.call(CAUSAL_SERVER, "get_episode_evidence", {"sensor_group": "all"})
    play.limit = {}
    monkeypatch.setattr(run_episodes.agent_runs, "run_causal", _stub_of(play))
    run_dir = _main(tmp_path, monkeypatch, "--clock-mode", "generation_time")
    ep_dir = run_dir / "seed000000"
    assert read_rows(run_dir)[0]["finish_by"] == "harness"
    assert len(spans_of(ep_dir)) == 1
    state = assert_recomputed(ep_dir)
    assert [a["type"] for a in state["actions"][-2:]] == ["no_call", "finish"] and state["think_seconds"][-2] > 0.5


# ----- the guard: no text that a model reads carries the wall time of an outside call -----

# executed by the launcher of the diagnostics server before main. Every line of the server's TIMING logger is kept in the record
# folder. DELAY: the first call of a tool of the server in the episode sleeps that many seconds before it answers, marked done in
# the record folder, since Plan-Execute starts a process per call. SHIFT: the start of the server and every call of its tools sleep
# that many seconds, a call inside the window that the server itself times (the worker _<tool> where the class has one, as
# rank_root_causes times _rank_root_causes for its TIMING line), so that every duration that a writer measures grows by it.
# CONTROL: every answer at a shorter level ends with the seconds its call took, rendered as the TIMING line renders them, the
# coarsest rendering that the scan reads, and the record folder keeps the number.
GUARD_HOOK = '''
import json as _json
import logging as _logging
import time as _time
from pathlib import Path as _Path

from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tools import causal_tools as _causal_tools
from CausalDiagnosis.mcp_servers.utils import response_levels as _levels

_RECORDS, _DELAY, _SHIFT, _CONTROL = _Path(@RECORDS@), @DELAY@, @SHIFT@, @CONTROL@
_TOOLS = ("get_episode_evidence", "rank_root_causes", "estimate_intervention_effect", "verify_outcome")
_MEASURED = []
_logging.getLogger("CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.timing").addHandler(
    _logging.FileHandler(_RECORDS / "timing.log", encoding="utf-8"))


def _shifted(name):
    original = getattr(_causal_tools.CausalTools, name)

    def call(self, *args, **kwargs):
        _time.sleep(_SHIFT)
        return original(self, *args, **kwargs)

    setattr(_causal_tools.CausalTools, name, call)


def _guarded(name):
    original = getattr(_causal_tools.CausalTools, name)

    def call(self, *args, **kwargs):
        started = _time.perf_counter()
        if _DELAY and not (_RECORDS / "delayed").exists():
            (_RECORDS / "delayed").write_text(name, encoding="utf-8")
            _time.sleep(_DELAY)
        result = original(self, *args, **kwargs)
        _MEASURED.append(_time.perf_counter() - started)
        return result

    setattr(_causal_tools.CausalTools, name, call)


if _SHIFT:  # the start sleeps inside the span of the opening, which lasts from the start of the process to the end of its listing
    _time.sleep(_SHIFT)
    for _name in _TOOLS:
        _shifted(f"_{_name}" if hasattr(_causal_tools.CausalTools, f"_{_name}") else _name)
for _name in _TOOLS:
    _guarded(_name)
_repeat_marked = _levels.repeat_marked


def _with_seconds(*args, **kwargs):
    answer, text, rest = _repeat_marked(*args, **kwargs)
    with (_RECORDS / "planted_seconds.jsonl").open("a", encoding="utf-8") as planted:
        planted.write(_json.dumps(_MEASURED[-1]) + "\\n")
    return answer, f"{text} (answered in {_MEASURED[-1]:.2f} s)", rest


if _CONTROL:
    _levels.repeat_marked = _with_seconds
'''
GUARD_LAUNCH_LINE = "from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.main import main"
GUARD_DESIGNS = ("causal", "plan_execute", "agent_as_tool")
# the tasks of the ports with a read of the time between the ranking and the end, so that a call of an action server, whose answer
# carries the cycle, follows the call of the diagnostics server and a model request follows it
GUARD_TASKS = [*TASKS[:2], ("read the current time", "TaskAgent", "TaskAgent", [("I need the time.", "get_current_time", "{}")], "The time is read"),
               TASKS[2]]
UNFED = "a_ledger_that_is_not_fed.jsonl"  # the ledger that the agent's process writes under the plant and no server reads
TIMING_LINE = re.compile(r"answered in (\d+\.\d+) s")
NUMBER = re.compile(r"-?\d+(\.\d+)?([eE][-+]?\d+)?")  # a needle that is a number, as json.dumps, repr and %.2f write one
# the seconds that a slowed twin adds beyond the longest outside duration of its play: far above the finest rendering of a duration
# that the scan reads (0.01 s, %.2f), so that no rendering of a duration of the twin equals one of the play
SHIFT_MARGIN = 1.0


def _guard_play(folder, design, delay=0.0, planted=False, control=False, shift=0.0):
    """One episode of a design with a model on the preset of the plays, with the guard's hook in the diagnostics server:
    (episode folder, the request bodies of the model in the order the endpoint received them, record folder). shift slows the
    start of the diagnostics server and every call of its tools by that many seconds (GUARD_HOOK). planted writes
    the ledger of the agent's process under another name, so that the servers read none, and leaves the reader of the driver's
    process out, which stamps the no_call steps of the ports (play_one_episode.no_call_entry) and would read the moved ledger,
    so that no reader credits the span and the clock charges it as thinking."""
    records = folder / "records"
    records.mkdir(parents=True)
    hook = folder / "hook.py"
    filled = GUARD_HOOK
    for name, value in (("@RECORDS@", str(records)), ("@DELAY@", delay), ("@SHIFT@", shift), ("@CONTROL@", control)):
        filled = filled.replace(name, repr(value))
    hook.write_text(filled, encoding="utf-8")
    original_launchers = play_one_episode.write_launchers

    def launchers(ep_dir, *args, **kwargs):
        paths = original_launchers(ep_dir, *args, **kwargs)
        launcher = Path(ep_dir) / f"{CAUSAL_SERVER}_server.py"
        text = launcher.read_text(encoding="utf-8")
        assert GUARD_LAUNCH_LINE in text
        launcher.write_text(text.replace(GUARD_LAUNCH_LINE, f"exec(compile(open({str(hook)!r}).read(), {str(hook)!r}, 'exec'))\n{GUARD_LAUNCH_LINE}"),
                            encoding="utf-8")
        return paths

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(play_one_episode, "write_launchers", launchers)
        if planted:
            patch.setattr(outside_calls, "NAME", UNFED)
            patch.setattr(episode, "read_outside_calls", lambda state, folder: None)
        patch.setenv("API_KEY", "stand-in-key")
        patch.setenv("NO_PROXY", "127.0.0.1,localhost")
        _healthy_endpoint(patch)
        arguments = ["--config", PRESET, "--seeds", "1", "--no-grade", "--out", str(folder / "runs")]
        if design == "causal":
            server, requests = _planner_endpoint(ScriptedPlanner(act_now_on_assetopsbench))
            try:
                run_episodes.main([*arguments, "--agent", "causal", "--model", "vendor/stand-in-1.0", "--base-url",
                                   f"http://127.0.0.1:{server.server_address[1]}/v1/"])
            finally:
                server.shutdown()
            bodies = [body for _path, body in requests]
        else:
            with ScriptedEndpoint(_script(design, GUARD_TASKS), model=MODEL) as endpoint:
                run_episodes.main([*arguments, "--agent", design, "--model", MODEL, "--base-url", endpoint.base_url])
            bodies = endpoint.completions()
    run_dir = next(p for p in (folder / "runs").iterdir() if p.is_dir())
    return run_dir / "seed000000", bodies, records


@pytest.fixture(scope="module")
def guard_plays(tmp_path_factory):
    """({(design, play): (episode folder, request bodies, record folder)}, the delay): for every design with a model a plain play,
    its repeat, a play whose first call of the diagnostics server waits one cycle of thinking inside its span, and that play with
    the planted unfed ledger, and the play of Plan-Execute with the control hook; then the slowed twin of the plain play of every
    design and of the control play, the same play with the start of the diagnostics server and every call of it slowed by the
    longest outside duration of its play plus SHIFT_MARGIN, so that every duration of the twin renders apart from those of its
    play. The delay is think_seconds_per_cycle of the preset, the least delay that must move the next cycle if it is charged. A
    play that raised is kept as its error, and so is the twin of such a play."""
    folder = tmp_path_factory.mktemp("guard_plays")
    delay = load_config(PRESET)[1].think_seconds_per_cycle
    plans = {(design, play): options for design in GUARD_DESIGNS for play, options in
             (("plain", {}), ("repeat", {}), ("delayed", {"delay": delay}), ("planted", {"delay": delay, "planted": True}))}
    plans[("plan_execute", "control")] = {"control": True}
    slowed = {(design, "slowed"): (design, "plain") for design in GUARD_DESIGNS}
    slowed[("plan_execute", "control_slowed")] = ("plan_execute", "control")
    runs = {}

    def keep_play(key, **options):
        try:
            runs[key] = _guard_play(folder / "_".join(key), key[0], **options)
        except (Exception, SystemExit) as exc:  # kept for the tests of that play
            runs[key] = exc

    for key, options in plans.items():
        keep_play(key, **options)
    for key, source in slowed.items():
        partner = runs[source]
        if isinstance(partner, BaseException):
            runs[key] = partner
        else:
            keep_play(key, shift=max(outside_seconds(partner[0], partner[2])) + SHIFT_MARGIN, **plans[source])
    return _Plays(runs), delay


def _texts(body):
    """Every string of a request body, in order: the texts that a model reads."""
    if isinstance(body, str):
        return [body]
    if isinstance(body, dict):
        return [text for value in body.values() for text in _texts(value)]
    if isinstance(body, list):
        return [text for value in body for text in _texts(value)]
    return []


def wall_time_needles(ep_dir, records):
    """[(source, needle)] of the durations of the outside calls of a played episode, each as its writer stores it: the
    duration_ms of every call of the diagnostics server in trajectory.json, the open and close readings of every span of the
    ledger with its length and its length less the model requests inside it, each length and each duration_ms also as the
    server's TIMING line renders seconds (%.2f), the numbers of the TIMING lines themselves, the seconds that the control hook
    planted in both renderings, and the key duration_ms, which a record serialized whole would carry."""
    needles = [("key", "duration_ms")]
    requests = [(o["open"], c["close"]) for o, c in spans_of(ep_dir, outside_calls.REQUEST) if c is not None]
    for kind in (outside_calls.CALL, outside_calls.OPENING):
        for opened, closed in spans_of(ep_dir, kind):
            needles.append((f"open of a {kind} span", json.dumps(opened["open"])))
            if closed is None:
                continue
            length = closed["close"] - opened["open"]
            credited = sum(b - a for a, b in minus([(opened["open"], closed["close"])], requests))
            needles += [(f"close of a {kind} span", json.dumps(closed["close"])), (f"length of a {kind} span", repr(length)),
                        (f"length of a {kind} span, %.2f", f"{length:.2f}"), (f"credited length of a {kind} span", repr(credited)),
                        (f"credited length of a {kind} span, %.2f", f"{credited:.2f}")]
    for step in read_json(ep_dir / "trajectory.json"):
        if step.get("server") == CAUSAL_SERVER and step.get("duration_ms") is not None:
            needles += [("duration_ms", json.dumps(step["duration_ms"])), ("duration_ms in seconds, %.2f", f"{step['duration_ms'] / 1000:.2f}")]
    if (records / "timing.log").exists():
        needles += [("TIMING line", number) for number in TIMING_LINE.findall((records / "timing.log").read_text(encoding="utf-8"))]
    if (records / "planted_seconds.jsonl").exists():
        for seconds in map(json.loads, (records / "planted_seconds.jsonl").read_text(encoding="utf-8").split()):
            needles += [("planted", json.dumps(seconds)), ("planted, %.2f", f"{seconds:.2f}")]
    return needles


def outside_seconds(ep_dir, records):
    """The durations in seconds of the outside calls of a played episode, from the sources of wall_time_needles: the length of
    every span of the ledger, the duration_ms of every call of the diagnostics server, the TIMING lines and the planted seconds."""
    seconds = [closed["close"] - opened["open"] for kind in (outside_calls.CALL, outside_calls.OPENING)
               for opened, closed in spans_of(ep_dir, kind) if closed is not None]
    seconds += [step["duration_ms"] / 1000 for step in read_json(ep_dir / "trajectory.json")
                if step.get("server") == CAUSAL_SERVER and step.get("duration_ms") is not None]
    if (records / "timing.log").exists():
        seconds += [float(number) for number in TIMING_LINE.findall((records / "timing.log").read_text(encoding="utf-8"))]
    if (records / "planted_seconds.jsonl").exists():
        seconds += list(map(json.loads, (records / "planted_seconds.jsonl").read_text(encoding="utf-8").split()))
    return seconds


def _needle_pattern(needle):
    """A number matches as a whole numeric token, with no digit or point before it and no digit after it, a key as written."""
    if NUMBER.fullmatch(needle):
        return re.compile(r"(?<![\d.])" + re.escape(needle) + r"(?!\d)")
    return re.compile(re.escape(needle))


def wall_time_hits(play, twin):
    """[(request index, source, needle, the text around it)] of the needles of a play found in its request bodies. A number counts
    where request i of the play holds it more often than request i of the twin, the same script played with other durations
    (assert_twins): a number of the prompt stands in both alike and is no hit, and a duration that the play carries is one more in
    the play, since the twin carries its own. A needle that is no number, the key, counts wherever it stands."""
    (ep_dir, bodies, records), twin_bodies = play, twin[1]
    needles = wall_time_needles(ep_dir, records)
    hits = []
    for i, body in enumerate(bodies):
        text = "\n".join(_texts(body))
        twin_text = "\n".join(_texts(twin_bodies[i])) if i < len(twin_bodies) else ""
        for source, needle in needles:
            pattern = _needle_pattern(needle)
            found = [(i, source, needle, text[max(0, m.start() - 80):m.end() + 80]) for m in pattern.finditer(text)]
            if not NUMBER.fullmatch(needle) or len(found) > len(pattern.findall(twin_text)):
                hits += found
    return hits


def assert_twins(play, twin):
    """The preconditions of a scan of play against twin, each failing under a message of its own apart from a hit: both sent as
    many requests and recorded the same cycles of thinking (ordinary thinking is charged as well, so a loaded machine can move
    them with no leak), and no number among the needles of one is a needle of the other, so that a duration that both carry
    renders apart."""
    (ep_dir, bodies, records), (twin_dir, twin_bodies, twin_records) = play, twin
    assert len(bodies) == len(twin_bodies), f"the plays sent {len(bodies)} and {len(twin_bodies)} requests"
    (cycles, seconds), (twin_cycles, twin_seconds) = _cycles_and_seconds(ep_dir), _cycles_and_seconds(twin_dir)
    assert cycles == twin_cycles, f"recorded cycles differ, charged seconds play {seconds} twin {twin_seconds}"
    numbers = [{needle for _source, needle in wall_time_needles(*folders) if NUMBER.fullmatch(needle)}
               for folders in ((ep_dir, records), (twin_dir, twin_records))]
    assert not numbers[0] & numbers[1], f"durations rendered alike in both plays: {sorted(numbers[0] & numbers[1])}"


@pytest.mark.parametrize("design", GUARD_DESIGNS)
def test_no_model_request_of_a_play_holds_the_wall_time_of_an_outside_call(guard_plays, design):
    """The scan: no request body of the plain play holds a duration of an outside call in any rendering of its writers more often
    than the same request of its slowed twin."""
    plays, _delay = guard_plays
    plain, slowed = plays[(design, "plain")], plays[(design, "slowed")]
    sources = {source for source, _needle in wall_time_needles(plain[0], plain[2])}
    assert {"duration_ms", "length of a call span"} <= sources and plain[1], sources  # the play called the server and the model
    assert_twins(plain, slowed)
    assert wall_time_hits(plain, slowed) == []


def test_a_wall_time_planted_in_a_tool_answer_is_found_by_the_scan(guard_plays):
    """The first red control: the seconds of a call of the diagnostics server appended to its answer, rendered as the TIMING line
    renders them, are found by the scan in a request body of Plan-Execute, against its slowed twin, which appends its own."""
    plays, _delay = guard_plays
    control, slowed = plays[("plan_execute", "control")], plays[("plan_execute", "control_slowed")]
    assert_twins(control, slowed)
    hits = wall_time_hits(control, slowed)
    assert any(source.startswith("planted") for _i, source, _needle, _text in hits), hits


def test_a_number_of_the_prompt_equal_to_a_wall_time_of_both_plays_is_no_hit_and_a_leak_beside_it_is_one(guard_plays):
    """The control of a number of the prompt, on the counting of wall_time_hits: the plain play of Plan-Execute scanned against
    itself, so that the number is a duration of both plays, with a duration of its call of the diagnostics server rendered as the
    TIMING line renders it written into every request as the two-decimal values of the few-shot examples stand there, gives no
    hit; the same number written once more into every request of the play, beside a twin that carries another number there as a
    slowed twin carries its own duration, is a hit in every request."""
    plays, _delay = guard_plays
    ep_dir, bodies, records = plays[("plan_execute", "plain")]
    number = next(needle for source, needle in wall_time_needles(ep_dir, records) if source == "duration_ms in seconds, %.2f")
    prompt = f"an illustrative value of the examples: {number}"
    in_both = (ep_dir, [[body, prompt] for body in bodies], records)
    assert wall_time_hits(in_both, in_both) == []
    leaked = (ep_dir, [[body, prompt, f"the call took {number} s"] for body in bodies], records)
    twin = (ep_dir, [[body, prompt, f"the call took {float(number) + SHIFT_MARGIN:.2f} s"] for body in bodies], records)
    hits = wall_time_hits(leaked, twin)
    assert {(i, needle) for i, _source, needle, _text in hits} == {(i, number) for i in range(len(bodies))}, hits


def _cycles_and_seconds(ep_dir):
    state = episode.load_state(ep_dir / STATE_FILE)
    return state["think_cycles"], state["think_seconds"]


def _request_after_the_first_outside_call(ep_dir):
    """Whether a call of an action server followed the end of the first call of the diagnostics server and a model request
    followed that call, from the readings of the ledger and of the transcript on the one monotonic clock of the host."""
    calls, requests = spans_of(ep_dir), spans_of(ep_dir, outside_calls.REQUEST)
    if not calls or calls[0][1] is None:
        return False
    lines = transcript.read(ep_dir)
    entries = {line["n"]: line for line in lines if line["kind"] == "enter"}
    stepped = [line["end_mono"] for line in lines
               if line["kind"] == "call" and line.get("stepped") and entries[line["enter_n"]]["mono"] >= calls[0][1]["close"]]
    return bool(stepped) and any(opened["open"] >= stepped[0] for opened, _closed in requests)


def _assert_same_requests(bodies, plain, name):
    """Every request body of the named play equals that of the plain play, the first that differs printed by the lines of its
    texts that differ, or by those of the whole body where the texts are equal."""
    for i, (body, other) in enumerate(zip(bodies, plain)):
        if body != other:
            diff = list(difflib.unified_diff(*("\n".join(_texts(b)).splitlines() for b in (other, body)), lineterm="", n=1))
            diff = diff or list(difflib.unified_diff(*(json.dumps(b, indent=1, sort_keys=True).splitlines() for b in (other, body)), lineterm="", n=1))
            pytest.fail(f"request {i} of the {name} play differs from the plain play:\n" + "\n".join(diff))
    assert len(bodies) == len(plain), (name, len(bodies), len(plain))


@pytest.mark.parametrize("design", GUARD_DESIGNS)
def test_wall_time_shifted_plays_hold_a_request_after_the_outside_call_and_a_repeat_sends_the_plain_requests(guard_plays, design):
    """The plain play calls an action server after the first call of the diagnostics server and the model after that call, so
    that a charged delay of that call would reach a request, and its repeat records the same cycles and sends the same requests,
    so that two plays can be compared."""
    plays, _delay = guard_plays
    (plain_dir, plain, _), (repeat_dir, repeat, _) = plays[(design, "plain")], plays[(design, "repeat")]
    assert _request_after_the_first_outside_call(plain_dir), [line for line in transcript.read(plain_dir) if line["kind"] == "call"]
    (cycles, seconds), (repeat_cycles, repeat_seconds) = _cycles_and_seconds(plain_dir), _cycles_and_seconds(repeat_dir)
    assert cycles == repeat_cycles, f"recorded cycles differ, charged seconds plain {seconds} repeat {repeat_seconds}"
    _assert_same_requests(repeat, plain, "repeat")


@pytest.mark.parametrize("design", GUARD_DESIGNS)
def test_wall_time_shifted_by_a_delay_inside_an_outside_call_leaves_every_model_request_byte_equal(guard_plays, design):
    """N2's property in the form of delayed plays: a wait of one cycle of thinking inside the first call of the diagnostics
    server is credited to that call in the ledger, every charge of the state file is the recomputation that leaves the outside
    spans out, the recorded cycles are those of the plain play and its repeat, and every request body is the plain play's."""
    plays, delay = guard_plays
    (plain_dir, plain, _), (repeat_dir, _, _) = plays[(design, "plain")], plays[(design, "repeat")]
    delayed_dir, delayed, records = plays[(design, "delayed")]
    (opened, closed), requests = spans_of(delayed_dir)[0], [(o["open"], c["close"]) for o, c in spans_of(delayed_dir, outside_calls.REQUEST) if c]
    assert opened["tool"] == (records / "delayed").read_text(encoding="utf-8"), opened
    assert sum(b - a for a, b in minus([(opened["open"], closed["close"])], requests)) >= delay, (opened, closed)
    assert_recomputed(delayed_dir)
    charged = {name: _cycles_and_seconds(folder) for name, folder in (("plain", plain_dir), ("repeat", repeat_dir), ("delayed", delayed_dir))}
    assert charged["delayed"][0] == charged["plain"][0] == charged["repeat"][0], f"recorded cycles differ, charged seconds by play {charged}"
    _assert_same_requests(delayed, plain, "delayed")


@pytest.mark.parametrize("design", GUARD_DESIGNS)
def test_wall_time_shifted_by_a_delay_charged_to_the_clock_moves_the_cycles_and_a_request(guard_plays, design):
    """The second red control: the delayed play with a ledger that no server reads, so that the span is charged as thinking,
    records other cycles than the plain play and sends a request body that differs."""
    plays, _delay = guard_plays
    (plain_dir, plain, _), (planted_dir, planted, records) = plays[(design, "plain")], plays[(design, "planted")]
    assert (records / "delayed").exists() and not (planted_dir / outside_calls.NAME).exists()
    assert _cycles_and_seconds(planted_dir)[0] != _cycles_and_seconds(plain_dir)[0]
    assert planted != plain
