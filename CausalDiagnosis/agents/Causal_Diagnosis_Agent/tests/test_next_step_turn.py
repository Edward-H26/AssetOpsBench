"""The next-step turn of the CausalDiagnosis agent (plan/offered_steps.py; CausalDiagnosis/docs/general-agent-plan.md, section The
check): after two turns in a row that made no counted call, the request asks for one step out of a list of steps that each make a
call on the board as it stands. The episode tests play the two shapes of an idle loop, (A) every plan restates a read whose
expectation the board fails ahead of its acts and (B) every plan holds steps that stand alone, and the idle plans that alternate or
never recur; on a tree without the turn they fail by their first assertion at the third turn of the first idle run. The property
tests hold the list, the request, the reader, the finish guard and the trigger against naive versions on boards built by random
sequences of the board's own operations. The module level reads only what exists on a tree without the turn, and the new names are
read inside the test bodies, so that such a tree fails by an assertion and not by an import."""
import contextlib
import contextvars
import copy
import json
import random
import re
from types import SimpleNamespace
from unittest import mock

import pytest

from CausalDiagnosis.agents.Causal_Diagnosis_Agent import agent_options, controller, prompts
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.agent_options import DEFAULT_EXPECTATION_TOLERANCE
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan import Plan, PlanError, check_plan, readers, reply_parser, rule_plan, standing
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.plan_schema import HANDLER_OF_TOOL, Step
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.standing import Walked
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.conftest import rig_surface
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_causal_diagnosis_agent import (
    _planner_endpoint, _play, _synthetic_board, _synthetic_board_without_server, advised_read, plan_json, reader_table)
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_standing_steps import (CEILING, EpisodePlanner, _reread_expect,
                                                                                     _shape_run)
from CausalDiagnosis.agents.utils.declaration import Table, ToolRow
from CausalDiagnosis.datasets.dataset_loader.profile_registry import ASSETS_DIR
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import CAUSAL_SERVER

_FLAGS = contextvars.ContextVar("idle_flags")
# the two answers of the diagnostics server that can keep an offered step from its call, in the words of the notes that the controller
# writes for them: an estimate that fails at a work order, and a verdict that refutes the repair at the finish
ANSWERS_THAT_KEEP_A_CALL = ("the estimate failed: ", " was refuted: ", "found the reading after the repair inconsistent with ")
# a numbered line of the offered steps of a next-step request: the number, the step in the JSON form of a plan step and the rank it follows
NUMBERED_STEP = re.compile(r"^(\d+)\. (\{.*\})(?: \(follow (\d+)\))?$", re.MULTILINE)
UNKNOWN = "no_such_name"  # a sensor group or a component that no profile holds, which the plan check refuses


# ----- what a test records of an episode -----

@contextlib.contextmanager
def _recorded_episodes():
    """Every episode that a controller plays inside the block, in the order its runs began, as {"plans": the plan records in turn
    order, "flags": the flag that each turn handed to the driver's idle hook, True for a turn with a counted call}. The hook is wrapped
    under the name by which the controller reads it (controller.aiteration_end), the name that the helper _idle_hook of the agent's
    tests replaces: the wrapper records the flag and passes the call on, so the no_call step of the driver still runs. A run keeps its
    flags in a context variable, so a hook never records into the list of another run."""
    episodes, hook, run = [], controller.aiteration_end, controller.CausalLoopRunner.run

    async def recording_hook(acted):
        _FLAGS.get().append(bool(acted))
        return await hook(acted)

    async def recording_run(self, question):
        episode = {"flags": [], "plans": []}
        episodes.append(episode)
        token = _FLAGS.set(episode["flags"])
        try:
            result = await run(self, question)
        finally:
            _FLAGS.reset(token)
        episode["plans"] = result.plans
        return result

    with mock.patch.object(controller, "aiteration_end", recording_hook), mock.patch.object(controller.CausalLoopRunner, "run", recording_run):
        yield episodes


def _idle_runs(flags):
    """The turns, by their place in the episode, whose two turns before both made no counted call."""
    return [i for i in range(2, len(flags)) if not flags[i - 2] and not flags[i - 1]]


def _assert_the_premise(episode, name):
    """Assertion 3, checked first so that a test cannot pass empty: every turn handed its flag to the hook, and the episode holds two
    idle turns in a row with a turn after them."""
    assert len(episode["flags"]) == len(episode["plans"]), (name, len(episode["flags"]), len(episode["plans"]))
    assert _idle_runs(episode["flags"]), f"{name}: no two turns in a row without a counted call have a turn after them: {episode['flags']}"


def _assert_offered_exactly_after_two_idle_turns(episode, name):
    """Assertion 1: a plan record holds offered exactly when the two turns before it made no counted call. A record without the key, as
    every record of a tree without the turn is, counts as null. The message names the first turn that breaks it."""
    due = set(_idle_runs(episode["flags"]))
    for i, record in enumerate(episode["plans"]):
        held = record.get("offered") is not None
        assert held == (i in due), (f"{name}: turn {record['index']} " + (
            "follows two turns without a counted call, and its record holds no offered steps" if i in due else
            "holds offered steps, while the two turns before it did not both go without a counted call"))


def _assert_every_usable_pick_made_a_call(episode, name):
    """Assertion 2: every next-step turn whose pick was usable made a counted call, or a note of its step names one of the two answers of
    the diagnostics server that can keep a step from its call."""
    for record, acted in zip(episode["plans"], episode["flags"]):
        picked = (record.get("offered") or {}).get("picked")
        if picked is None:
            continue
        notes = [step.get("note") or "" for step in record["steps"]]
        assert acted or any(answer in note for note in notes for answer in ANSWERS_THAT_KEEP_A_CALL), (
            f"{name}: turn {record['index']} picked step {picked} and made no counted call: {record['steps']}")


def _assert_no_idle_fixed_point(episodes):
    """No idle fixed point for a planner that answers the request, the premise first."""
    assert episodes
    for n, episode in enumerate(episodes, 1):
        _assert_the_premise(episode, f"episode {n}")
        _assert_offered_exactly_after_two_idle_turns(episode, f"episode {n}")
        _assert_every_usable_pick_made_a_call(episode, f"episode {n}")


# ----- planners that answer a next-step request -----

def offered_lines(prompt):
    """The numbered steps of a next-step request as (number, step, follow), or None for any other request. The request is known by the
    heading that prompts exports where the tree has it, so on a tree without the turn no request is one and a script plays the loop as
    it is."""
    heading = getattr(prompts, "NEXT_STEP_HEADING", None)
    if heading is None or heading not in prompt:
        return None
    return [(int(n), json.loads(step), int(follow) if follow else None) for n, step, follow in NUMBERED_STEP.findall(prompt[prompt.index(heading):])]


def first_line(lines, k):
    return lines[0][0]


def walking(lines, k):
    """At the k-th next-step request of an episode the entry k modulo the length of the list."""
    return lines[(k - 1) % len(lines)][0]


class Picking(EpisodePlanner):
    """A scripted planner that answers its k-th next-step request of an episode with the number that pick(lines, k) gives, and every
    other request as its script does, keeping the steps of its last plan reply for a pick that looks for its own steps, and the
    completion steps of the latest list where a test records them (_recorded_completions)."""

    def __init__(self, plans, pick=first_line, **script):
        super().__init__(plans, **script)
        self.pick, self.picks, self.last_steps, self.completions = pick, 0, [], []

    def generate(self, prompt, temperature=0.0):
        lines = offered_lines(prompt)
        if lines is None:
            if "No profile read yet" in prompt and "Your plan of turn" not in prompt:
                self.picks, self.last_steps = 0, []
            reply = super().generate(prompt, temperature)
            try:
                parsed = json.loads(reply)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, dict) and isinstance(parsed.get("steps"), list):  # a plan, not an orientation or a summary
                self.last_steps = parsed["steps"]
            return reply
        self.prompts.append(prompt)
        self.picks += 1
        return json.dumps({"why": "scripted: a step of the list", "step": self.pick(lines, self.picks)})


def _written_in(written, line):
    """Whether an offered line holds a step as written: the same tool, and every argument that the written step states stated alike."""
    return line.get("tool") == written.get("tool") and all((line.get("args") or {}).get(k) == v for k, v in (written.get("args") or {}).items())


def _own_then_completion_then_end(planner):
    """The pick of shape (B): the first listed step that the planner's own last plan holds, else the first listed completion step of
    the repair, the wait to the cycle that verifies it or the read that verifies it, else the step that ends the episode."""
    def pick(lines, k):
        for written in (planner.last_steps, planner.completions):
            number = next((n for n, line, _follow in lines if any(_written_in(step, line) for step in written)), None)
            if number is not None:
                return number
        return next((n for n, line, _follow in lines if HANDLER_OF_TOOL.get(line["tool"]) == "finish"), lines[0][0])
    return pick


@contextlib.contextmanager
def _recorded_completions(planner):
    """On a tree with the next-step turn, keeps on the planner the JSON lines of the completion steps that the latest list was built
    with (offered_steps.completion_steps, read through its module); on a tree without it, nothing."""
    try:
        from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan import offered_steps
    except ImportError:
        yield
        return
    built = offered_steps.completion_steps

    def recording(board, components=(), after_step=False):
        steps = built(board, components, after_step)
        planner.completions = [offered_steps.step_line(step) for step in steps]
        return steps

    with mock.patch.object(offered_steps, "completion_steps", recording):
        yield


def _rig_run(tmp_path, monkeypatch, planner):
    """The driver's command on the preset of _play, on the rig's own action server with the diagnostics server, on the development starts
    that the covering start cap keeps (_covering_cap); returns the episode folders."""
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_causal_diagnosis_agent import _covering_cap
    from CausalDiagnosis.experiments.episode_runners import run_episodes
    endpoint, _requests = _planner_endpoint(planner)
    monkeypatch.setenv("API_KEY", "stand-in-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    try:
        run_episodes.main(["--config", "static", "--agent", "causal", "--model", "vendor/stand-in-1.0", "--base-url",
                           f"http://127.0.0.1:{endpoint.server_address[1]}/v1/", "--seeds", "1", "--starts", "development", "--start-cap", str(_covering_cap()),
                           "--out", str(tmp_path / "run")])
    finally:
        endpoint.shutdown()
    run_dir = next(p for p in (tmp_path / "run").iterdir() if p.is_dir())
    return sorted(run_dir.glob("seed*"))


# ----- the red-first tests, one per shape -----

def _assert_the_board_fails_the_ceiling_in_the_first_idle_run(episode, name):
    """The premise of shape (A) up to the first turn that two idle turns precede: at every restated read the belief on the board holds
    more effective hypotheses than CEILING with the tolerance of the expectations, so the board fails the expectation."""
    first = _idle_runs(episode["flags"])[0]
    restated = [s for p in episode["plans"][:first] for s in p["steps"] if "effective_at_most" in (s.get("expect") or {})]
    effective = [(s.get("observed") or {}).get("effective_hypotheses") for s in restated]
    assert restated and all(e is not None and e > CEILING * (1 + DEFAULT_EXPECTATION_TOLERANCE) for e in effective), (name, effective)


def test_shape_a_a_standing_read_whose_expectation_fails_gives_way_to_a_step_of_the_list(tmp_path, monkeypatch):
    """Shape (A) through the driver's command on AssetOpsBench's servers: every plan restates the read with an expectation that the board
    fails, ahead of its acts (_reread_expect without leave_out); to a next-step request the planner picks the first listed step."""
    with _recorded_episodes() as episodes:
        folders = _shape_run(tmp_path, monkeypatch, Picking(_reread_expect(leave_out=False).plans), True)
    assert len(episodes) == len(folders)
    for n, episode in enumerate(episodes, 1):
        _assert_the_premise(episode, f"episode {n}")
        _assert_the_board_fails_the_ceiling_in_the_first_idle_run(episode, f"episode {n}")
    _assert_no_idle_fixed_point(episodes)


def _restating_after_the_diagnosis(prompt, call):
    """Shape (B): read as advised and diagnose rank 1, then every plan restates an opening read and the same diagnosis."""
    diagnose = {"tool": "submit_diagnosis", "args": {"candidate": 1}, "expect": {}, "evidence": []}
    if "Commitment: none" in prompt:
        return advised_read(prompt) or plan_json([diagnose])
    return plan_json([{"tool": "get_fix_history"}, diagnose])


@pytest.mark.parametrize("path", ["play", "driver"])
def test_shape_b_a_plan_of_standing_steps_alone_gives_way_to_a_step_of_the_list(tmp_path, monkeypatch, path):
    planner = Picking(_restating_after_the_diagnosis)
    planner.pick = _own_then_completion_then_end(planner)
    with _recorded_episodes() as episodes, _recorded_completions(planner):
        if path == "play":
            _play(tmp_path, planner, {}, development=True)
        else:
            assert _rig_run(tmp_path, monkeypatch, planner)
    _assert_no_idle_fixed_point(episodes)


def _second_commitment(prompt, call):
    """After a diagnosis of rank 1, every plan sends a diagnosis of rank 2, which the check refuses as a second commitment."""
    if "Commitment: none" in prompt:
        return advised_read(prompt) or plan_json([{"tool": "submit_diagnosis", "args": {"candidate": 1}, "expect": {}, "evidence": []}])
    return plan_json([{"tool": "submit_diagnosis", "args": {"candidate": 2}, "expect": {}, "evidence": []}])


def test_shape_b_a_second_commitment_that_the_check_refuses_gives_way_to_a_step_of_the_list(tmp_path):
    with _recorded_episodes() as episodes:
        _play(tmp_path, Picking(_second_commitment), {}, development=True)
    _assert_no_idle_fixed_point(episodes)


def _alternating(prompt, call):
    """Two plans that the check refuses whole, sent in turn: a read of a group and a work order on a component that no profile holds."""
    if call % 2:
        return plan_json([{"tool": "read_sensors", "args": {"sensor_group": UNKNOWN, "cycles": 1}, "expect": {}}])
    return plan_json([{"tool": "create_work_order", "args": {"component": UNKNOWN}, "expect": {}}])


def _never_recurring(prompt, call):
    """A plan whose first step the check refuses, so nothing of it runs, with a count in its later step that grows by one at every turn,
    so no two of its plans are equal."""
    return plan_json([{"tool": "read_sensors", "args": {"sensor_group": UNKNOWN, "cycles": 1}, "expect": {}},
                      {"tool": "wait_for_notification", "args": {"timeout": call}}])


@pytest.mark.parametrize("pick", [first_line, walking], ids=["first", "walking"])
@pytest.mark.parametrize("script", [_alternating, _never_recurring], ids=["alternate", "never_recur"])
def test_idle_plans_that_alternate_or_never_recur_give_way_to_a_step_of_the_list_at_the_third_turn(tmp_path, script, pick):
    """Idle plans that alternate, and idle plans that never recur, to which a rule keyed to an equal plan would never react: the
    next-step request still comes at the third turn of every idle run. With the walking pick every usable pick of these episodes made
    a counted call."""
    with _recorded_episodes() as episodes:
        _play(tmp_path, Picking(script, pick), {}, development=True)
    _assert_no_idle_fixed_point(episodes)


def test_a_planner_that_answers_every_request_with_a_plan_still_ends_at_the_step_cap_without_a_write(tmp_path, monkeypatch):
    """The other direction: the planner of the base test that never leaves the failed standing read out answers the next-step
    request with its plan too, which the reader refuses, so every such turn is idle, and the episode still ends at the step cap without
    a write: the turn adds no limit and ends no episode."""
    with _recorded_episodes() as episodes:
        folders = _shape_run(tmp_path, monkeypatch, _reread_expect(leave_out=False), True)
    assert folders and len(episodes) == len(folders)
    for ep_dir, episode in zip(folders, episodes):
        from CausalDiagnosis.utils.json_files import read_json
        plans = read_json(ep_dir / "plans.json")
        tools = [t["tool"] for t in read_json(ep_dir / "trajectory.json")]
        assert plans["end_reason"] != "finish" and "submit_diagnosis" not in tools and "generate_work_order" not in tools, ep_dir.name
        offered = [p["offered"] for p in episode["plans"] if p.get("offered") is not None]
        assert offered and all(o["steps"] and o["picked"] is None for o in offered), ep_dir.name
        _assert_offered_exactly_after_two_idle_turns(episode, ep_dir.name)


# ----- boards for the property tests -----

def _alarm(board, rng):
    fields = [f for group in board.profile["sensor_groups"].values() for f in group]
    board.add_notifications([{"event": "alarm", "channel": rng.choice(fields), "t": board.time}])
    return True


def _reading(board, rng):
    group = rng.choice(list(board.profile["sensor_groups"]))
    n = 1 + max((row.get("n") or 0 for row in board.evidence), default=0)
    values = {f"{field}_{statistic}": rng.uniform(0, 100) for field in board.profile["sensor_groups"][group] for statistic in board.profile["statistics"]}
    board.add_reading({"sensor_group": group, "served": [{"n": n, "t": board.time, "values": values}]})
    return True


def _opening(board, rng):
    kind = rng.choice(["profile", "fix_history", "failure_modes"])
    board.note_answered(kind, {"component": rng.choice(board.profile["components"])} if kind == "failure_modes" else {})
    return True


def _commitment(board, rng):
    if board.diagnosis is not None or board.declaration is not None or not board.candidates():
        return False
    board.diagnosis, board.commitment_observations = {"diagnosis": dict(rng.choice(board.candidates())["combination"]), "evidence_ids": []}, board.observations
    return True


def _declaration(board, rng):
    if board.diagnosis is not None or board.declaration is not None:
        return False
    test = {"sensor_group": rng.choice(list(board.profile["sensor_groups"])), "cycles": 1}
    board.declaration, board.commitment_observations = {"separating_test": test, "evidence_ids": []}, board.observations
    return True


def _order(board, rng):
    components = [c for c in board.profile["components"] if c not in {o["component"] for o in board.open_orders()}]
    if not components:
        return False
    component, durations = rng.choice(components), board.profile["durations"]
    close = board.time + durations["lead_time"][component] + durations["repair_downtime"][component]
    order = {"id": f"wo-{len(board.orders) + 1}", "component": component, "created_t": board.time, "expected_close_t": close, "status": "open"}
    board.add_order({"work_order": order}, rng.choice([f"est/{order['id']}", "pred/b1"]))
    board.status.setdefault("open_work_orders", []).append({"id": order["id"], "component": component, "expected_close_t": close})
    return True


def _close(board, rng):
    if not board.open_orders():
        return False
    order = rng.choice(board.open_orders())
    board.add_notifications([{"event": "work_order_closed", "id": order["id"], "component": order["component"], "t": board.time}])
    board.status["open_work_orders"] = [o for o in board.status.get("open_work_orders", []) if o["id"] != order["id"]]
    return True


def _verdict(board, rng):
    pending = board.pending_verifications()
    if not pending:
        return False
    board.add_verification({"prediction_id": rng.choice(pending)[0], "status": "verified", "consistent": rng.choice([True, False]), "message": "made up"})
    return True


def _cycle(board, rng):
    board.status["time"] = min(board.time + rng.randint(1, 3), board.horizon - 1)
    return True


def _budget(board, rng):
    board.status["budget_left"] = max(0, board.budget_left - rng.randint(1, 60))
    return True


def _steps(board, rng):
    board.status["steps_left"] = max(1, board.steps_left - rng.randint(1, 10))
    return True


# the six operations of the generated boards of tests/test_board_status.py and five more, each a state the board keeps
OPERATIONS = {"reading": _reading, "notification": _alarm, "opening": _opening, "commitment": _commitment, "order": _order, "verdict": _verdict,
              "declaration": _declaration, "close": _close, "cycle": _cycle, "budget": _budget, "steps": _steps}
SEEDS = range(120)


def _with_set_masses(board):
    """The synthetic ranking of the agent's tests holds no set_masses, which every ranking of the diagnostics server holds and the
    advice of a board after a declaration reads (Board.top_set): the mass of each faulty set, summed over its candidates."""
    if isinstance(board.ranking, dict) and "set_masses" not in board.ranking:
        masses = {}
        for candidate in board.ranking.get("candidates") or []:
            key = tuple(sorted(board.faulty_set(candidate["combination"])))
            masses[key] = masses.get(key, 0.0) + float(candidate.get("probability") or 0.0)
        board.ranking["set_masses"] = [{"faulty_set": list(key), "mass": mass} for key, mass in masses.items()]
    return board


def _generated_board(seed):
    """(board, the operations that built it): the synthetic board of the agent's tests, with or without the server and with or without
    a cycle after a close, after a random sequence of the board's own operations, its episode open."""
    rng = random.Random(seed)
    board = _synthetic_board(read_first=rng.random() < 0.5, second=rng.random() < 0.5) if rng.random() < 0.75 else _synthetic_board_without_server()
    board.clock_runs = rng.random() < 0.75
    _with_set_masses(board)
    # up to twice as many operations as there are kinds, so that an operation can follow one of every kind, a close its order
    done = [name for name in rng.choices(list(OPERATIONS), k=rng.randint(0, 2 * len(OPERATIONS))) if OPERATIONS[name](board, rng)]
    assert not board.over and board.time < board.horizon and board.steps_left >= 1
    return board, done


def _table_and_forms():
    table = reader_table()
    return table, readers.expectation_forms(table, ())


def _guard(board):
    """The finish guard of the controller asked on a board (controller.CausalLoopRunner._unverified_reason)."""
    return controller.CausalLoopRunner._unverified_reason(SimpleNamespace(board=board))


def _latest(board, seed):
    """The latest plan of a property test: none, or the rule's plan on the board, which lists steps of every kind it plans."""
    return None if seed % 2 else rule_plan(board, None, agent_options.CausalLoopOptions().reads)


def _offered(board, seed, table, forms):
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.offered_steps import offered_steps
    return offered_steps(board, table, forms, _latest(board, seed), bool(seed % 3), finish_held=_guard)


# ----- the property tests -----

def test_property_every_offered_step_passes_the_filter_on_the_board_it_was_built_on():
    table, forms = _table_and_forms()
    checked = 0
    for seed in SEEDS:
        board, done = _generated_board(seed)
        for entry in _offered(board, seed, table, forms):
            step = entry.step
            assert check_plan(Plan(follow=entry.follow, why="", steps=[step]), board) == [], (seed, done, step)
            assert step.kind != "recall" and standing(step, board, walked=Walked(candidates=board.candidates())) is None, (seed, done, step)
            assert step.tool != table.end_tool() or _guard(board) is None, (seed, done)
            checked += 1
    assert checked


def _every_key_table():
    """A table whose rows use every key of a declaration once (agents/utils/declaration.py ToolRow): a read under values with an
    omitted count and an argument under no key, a read of the opening under each, a commit write with candidate arguments, a repair
    write with a target, a wait, the write that ends the episode, a withheld row and an advice row."""
    def schema(*names):
        return {"type": "object", "properties": {name: {"type": "string"} for name in names}, "required": list(names)}
    rows = [ToolRow("look", "s", "observe", schema=schema("group", "span", "note"), values={"group": "groups"}, omitted={"span": "fixed:1"},
                    minimum={"span": 1}, answer="records", series="group"),
            ToolRow("learn", "s", "knowledge", schema=schema("part"), values={"part": "parts"}, each="part", orients=True, facts=True),
            ToolRow("judge", "s", "task", schema=schema("a", "b", "cites"), write="answer", commits=True, candidate=("a", "b"),
                    values={"a": "levels.a", "b": "levels.b"}, omitted={"a": "healthy.a", "b": "healthy.b"}, fills={"cites": "evidence"},
                    requires_observation=True),
            ToolRow("mend", "s", "act", schema=schema("part", "warrant"), write="repair", target="part", values={"part": "parts"},
                    fills={"warrant": "warrant"}, after=(("judge",),), words=("done",)),
            ToolRow("pause", "s", "task", schema=schema("until"), waits="until", omitted={"until": "fixed:1"}, sets="phase"),
            ToolRow("close", "s", "task", schema=schema("summary"), write="answer", ends=True, fills={"summary": "closing_summary"}),
            ToolRow("secret", "s", "observe", schema=schema("group"), values={"group": "groups"}, withheld=True),
            ToolRow("advise", "s", "advice", schema=schema("group"), values={"group": "groups"}, advice="ranking", call={"group": "group"})]
    return Table(None, {row.name: row for row in rows})


def _asset_facts():
    """The facts of two assets as the board holds a profile: the synthetic board's and the tiny asset's of the asset tests, whose sensor
    groups are its observation kinds."""
    tiny = json.loads((ASSETS_DIR / "tests" / "tiny_asset.json").read_text(encoding="utf-8"))
    groups = {kind: [tiny["channels"][c]["field"] for c in entry["channels"]] for kind, entry in tiny["observation_kinds"].items()}
    return [_synthetic_board().profile, {"components": tiny["components"], "levels": tiny["levels"], "healthy": tiny["healthy"], "sensor_groups": groups}]


def _as_every_key_facts(profile):
    """A profile in the paths of _every_key_table: its groups, its components as parts and the levels of its first two components."""
    first, second = profile["components"][:2]
    return {"groups": profile["sensor_groups"], "parts": profile["components"], "levels": {"a": profile["levels"][first], "b": profile["levels"][second]},
            "healthy": {"a": profile["healthy"][first], "b": profile["healthy"][second]}}


def _naive_forms(table, facts, ranks):
    """The declared forms by loops written here: for every row that a step can name, every combination of the legal values of its
    values arguments at their paths of the facts, the ranks for the candidate arguments of a commit write and the empty value of each."""
    out = []
    for name, row in table.tools.items():
        if row.role == "advice" or row.withheld:
            continue
        axes = [("candidate", list(ranks))] if row.commits and row.candidate else []
        for argument in (row.schema or {}).get("properties") or {}:
            if argument in row.fills or argument in row.omitted or argument in row.candidate or (argument not in row.values and argument != row.each):
                continue
            node = facts
            for key in (row.values[argument].split(".") if argument in row.values else ()):
                node = node.get(key) if isinstance(node, dict) else None
            values = list(node or []) if argument in row.values else []
            axes.append((argument, values + ([""] if argument == row.each else [])))
        combinations = [{}]
        for argument, values in axes:
            combinations = [{**combination, argument: value} for combination in combinations for value in values]
        out += [{"tool": name, "args": combination} for combination in combinations]
    return out


def _aob_table():
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_tool_table import LIVE_CASES, _live_table
    surface, preset, server = next(case for case in LIVE_CASES if case[0] == "aob" and case[2])
    return _live_table(surface, preset, server)[2]


def test_property_the_declared_forms_equal_a_naive_enumeration_on_three_tables_and_the_facts_of_two_assets():
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.offered_steps import declared_forms
    tables = {"rig": (reader_table(), lambda facts: facts), "aob": (_aob_table(), lambda facts: facts), "every key": (_every_key_table(), _as_every_key_facts)}
    for name, (table, facts_of) in tables.items():
        for profile in _asset_facts():
            for ranks in ([], [1], [1, 2, 3]):
                facts = facts_of(profile)
                board = SimpleNamespace(profile=facts, candidates=lambda ranks=ranks: [{"rank": r} for r in ranks])
                naive = _naive_forms(table, facts, ranks)
                assert declared_forms(board, table) == naive, (name, ranks)
                # the count of the product, read per row from the facts and the ranks
                assert len(naive) == sum(_count_of(row, facts, ranks) for row in table.tools.values()), (name, ranks)
    # the board before the profile holds no fact, so a row with values has no form and the argument of each keeps its empty value
    before = SimpleNamespace(profile=None, candidates=lambda: [])
    assert {form["tool"] for form in declared_forms(before, _every_key_table())} == {"learn", "pause", "close"}


def _count_of(row, facts, ranks):
    if row.role == "advice" or row.withheld:
        return 0
    count = len(ranks) if row.commits and row.candidate else 1
    for argument in (row.schema or {}).get("properties") or {}:
        if argument in row.fills or argument in row.omitted or argument in row.candidate:
            continue
        legal = facts
        for key in (row.values[argument].split(".") if argument in row.values else ()):
            legal = (legal or {}).get(key)
        count *= (len(legal or ()) if argument in row.values else 1 if argument == row.each else 1) + (argument == row.each and argument in row.values)
    return count


def test_property_the_list_is_not_empty_on_any_generated_board_whose_episode_is_open():
    table, forms = _table_and_forms()
    empty = [(seed, done) for seed in SEEDS for board, done in [_generated_board(seed)] if not _offered(board, seed, table, forms)]
    assert not empty, f"boards with an empty list, shortest first: {sorted(empty, key=lambda item: len(item[1]))[:3]}"


def test_property_before_the_profile_the_list_holds_the_steps_that_the_check_takes_there_and_no_completion_step():
    """Two turns in a row without a call can come before the profile is read, a refused plan and prose, so the list is also built on
    a board that holds no profile: it is not empty, every step of it passes the plan check on that board, which takes there only the
    reads of the opening and a finish, and none completes a repair, since no repair exists yet. The latest plan is none, or a plan
    of a step of every kind that the check refuses before the profile, kept or not."""
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.offered_steps import offered_steps
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.plan_schema import OPENING_KINDS, TOOL_OF_HANDLER
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board import Board

    table, forms = _table_and_forms()
    refused = Plan(follow=1, why="", steps=[Step(TOOL_OF_HANDLER["read"], {"sensor_group": UNKNOWN, "cycles": 1}),
                                            Step(TOOL_OF_HANDLER["diagnose"], candidate=1), Step(TOOL_OF_HANDLER["order"], {"component": UNKNOWN}),
                                            Step(TOOL_OF_HANDLER["wait"], {"timeout": 1})])
    for latest, kept in ((None, True), (refused, True), (refused, False)):
        board = Board()
        before = board.to_json()
        offered = offered_steps(board, table, forms, latest, kept, finish_held=_guard)
        assert offered and board.to_json() == before, (latest, kept)
        for entry in offered:
            assert check_plan(Plan(follow=entry.follow, why="", steps=[entry.step]), board) == [], entry
            assert entry.step.kind in OPENING_KINDS or entry.step.tool == table.end_tool(), entry


PLANNING_KINDS = ("idle", "other_idle", "never_recurs", "acting")


def _script_planner(planning, picks):
    """A planner of the trigger test that answers its k-th planning request after the opening by the kind planning[k] and its k-th next-step request
    by picks[k], each list read round: an idle plan that the check refuses, another kind of idle reply, prose, an idle plan that never
    recurs, an acting plan that reads a group, and to a next-step request an unusable reply or a usable pick that walks the list."""
    def plans(prompt, call):
        kind = planning[(call - 1) % len(planning)]
        if kind == "idle":
            return plan_json([{"tool": "read_sensors", "args": {"sensor_group": UNKNOWN, "cycles": 1}, "expect": {}}])
        if kind == "other_idle":
            return "No plan yet."
        if kind == "never_recurs":
            return _never_recurring(prompt, call)
        group = re.search(r"^Read prices per cycle: (\w+)", prompt, re.MULTILINE)
        return plan_json([{"tool": "read_sensors", "args": {"sensor_group": group.group(1) if group else UNKNOWN, "cycles": 1}, "expect": {}}])

    def pick(lines, k):
        return 0 if picks[(k - 1) % len(picks)] == "unusable" else walking(lines, k)
    return Picking(plans, pick)


@pytest.mark.parametrize("seed", range(6))
def test_property_a_record_holds_offered_exactly_when_the_two_turns_before_it_were_idle(tmp_path, seed):
    rng = random.Random(seed)
    planning = [rng.choice(PLANNING_KINDS) for _ in range(rng.randint(3, 6))]
    planning[:2] = [rng.choice(PLANNING_KINDS[:3]), rng.choice(PLANNING_KINDS[:3])]  # an idle run early in every script
    picks = [rng.choice(["unusable", "pick"]) for _ in range(rng.randint(1, 3))]
    with _recorded_episodes() as episodes:
        _play(tmp_path, _script_planner(planning, picks), {}, development=True)
    (episode,) = episodes
    _assert_the_premise(episode, f"script {planning} {picks}")
    _assert_offered_exactly_after_two_idle_turns(episode, f"script {planning} {picks}")
    assert all(p["offered"]["steps"] for p in episode["plans"] if p.get("offered") is not None), (planning, picks)


def _guard_of_the_base(board):
    """The finish guard in one piece, its question and its note together, as CausalLoopRunner._unverified_reason held it before the
    note moved to CausalLoopRunner._note_unverifiable: the oracle of that split."""
    pending, unverified = board.open_orders(), board.pending_verifications()
    if not pending and not unverified:
        return None
    if not board.clock_runs:
        for key, _closed_t in unverified:
            board.add_note(f"No cycle runs after the close of the orders citing {key} on this row, so it stays unverified.")
        return None
    tail = board.verifying_tail()
    if tail is None:
        return None
    last, first, group = board.time + tail.to_close, tail.first, board.verification_group(board.repaired())
    if pending and "wait" in board.unserved:
        return (f"finish before the close: the order on the {', '.join(o['component'] for o in pending)} closes at cycle {last}, so read "
                f"{group} for {max(1, tail.cycles // board.forward_read)} cycles, whose window plays to the close and verifies the repair, then finish")
    if pending:
        return (f"finish before the close: the order on the {', '.join(o['component'] for o in pending)} closes at cycle {last}, so wait to the "
                f"close and read {group} at or after cycle {first}, which verifies the repair, then finish")
    return f"finish before the verification: read {group} at or after cycle {first}, after the last close, which verifies the repair, then finish"


def test_property_the_split_of_the_finish_guard_changes_nothing():
    note = getattr(controller.CausalLoopRunner, "_note_unverifiable", None)
    assert note is not None, "the controller has no note of the finish guard of its own"
    notes = 0
    for seed in SEEDS:
        generated, done = _generated_board(seed)
        for clock_runs in (True, False):  # each board with a cycle after a close and without one, the branch of the note
            board = copy.deepcopy(generated)
            board.clock_runs = clock_runs
            asked, oracle = copy.deepcopy(board), copy.deepcopy(board)
            before = asked.to_json()
            assert _guard(asked) == _guard_of_the_base(oracle), (seed, done, clock_runs)
            assert asked.to_json() == before, (seed, done, clock_runs)  # the question changes no board
            note(SimpleNamespace(board=asked))
            assert asked.notes == oracle.notes, (seed, done, clock_runs)
            notes += len(oracle.notes) > len(board.notes)
    assert notes  # the generator reached boards on which the note is written


def test_property_building_the_list_changes_no_board_and_is_deterministic():
    table, forms = _table_and_forms()
    for seed in SEEDS:
        board, done = _generated_board(seed)
        before = board.to_json()
        first, second = _offered(board, seed, table, forms), _offered(board, seed, table, forms)
        assert [e.to_json() for e in first] == [e.to_json() for e in second] and board.to_json() == before, (seed, done)


def test_property_every_entry_reads_back_and_the_reader_takes_exactly_the_numbers_of_the_list():
    table, forms = _table_and_forms()
    counts = set()
    for seed in SEEDS:
        board, done = _generated_board(seed)
        offered = _offered(board, seed, table, forms)
        for entry in offered:
            steps, _notes = reply_parser.read_step(entry.to_json()["step"], 1, table, forms, board.profile)
            assert steps == [entry.step], (seed, done, entry)
        counts.add(len(offered))
    parse = reply_parser.parse_next_step
    for count in sorted(counts - {0}):
        for number in range(1, count + 1):
            assert reply_parser.read_reply(parse, f'Thinking. {{"why": "w {number}", "step": {number}}}', count) == (f"w {number}", number)
        for value in (0, -1, count + 1, True, False, 1.5, "1", None):
            with pytest.raises(PlanError):
                parse(json.dumps({"why": "w", "step": value}), count)
        for text in ('{"why": "w"}', "prose without an object", ""):
            with pytest.raises(PlanError):
                parse(text, count)
    # a reply that the endpoint cut at the token cap is not read
    runner = controller.CausalLoopRunner(llm=None, server_paths={CAUSAL_SERVER: "unused"}, surface=rig_surface())
    runner._cut = True
    assert runner._json_reply('{"why": "w", "step": 1}', parse, 1).reason == controller.CUT_REPLY


def _completion_of_the_base(board, chosen, preceded):
    """The steps after the orders of the rule's plan as plan/rule_controller.py wrote them in place before completion_steps took them
    over: the oracle of that move."""
    steps = []
    tail = board.completion(chosen, commit=False, after_step=preceded)
    if tail.first is not None and tail.first > board.time and "wait" not in board.unserved:
        steps.append(Step("wait_for_notification", {"timeout": tail.first - board.time}, {"no_event": ["alarm"]}, []))
    if tail.reads:
        cycles = max(1, tail.cycles // board.forward_read) if board.forward_read else 1
        steps.append(Step("read_sensors", {"sensor_group": board.verification_group(board.repaired(chosen)), "cycles": cycles}, {}, []))
    return steps


def test_property_the_completion_forms_are_the_steps_of_the_rule_s_plan():
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.offered_steps import completion_steps
    compared = 0
    for seed in SEEDS:
        board, done = _generated_board(seed)
        rng = random.Random(seed)
        for _ in range(3):
            chosen = rng.sample(board.profile["components"], rng.randint(0, 2))
            preceded = rng.random() < 0.5
            assert completion_steps(board, chosen, preceded) == _completion_of_the_base(board, chosen, preceded), (seed, done, chosen)
        # the plan of the rule that ends in a finish: a commitment, the orders, the completion steps and the finish (rule_controller)
        plan = rule_plan(board, None, agent_options.CausalLoopOptions().reads)
        kinds = [step.kind for step in plan.steps]
        head = next((i for i, kind in enumerate(kinds) if kind not in ("diagnose", "declare", "order")), len(kinds))
        if kinds and kinds[-1] == "finish" and set(kinds[head:-1]) <= {"wait", "read"}:
            orders = [step.args["component"] for step in plan.steps[:head] if step.kind == "order"]
            preceded = any(kind != "order" for kind in kinds[:head])
            assert plan.steps[head:-1] == _completion_of_the_base(board, orders, preceded), (seed, done)
            compared += 1
    assert compared


def test_property_the_next_step_request_begins_with_the_planning_request_up_to_the_end_of_the_board():
    turn = getattr(prompts, "next_step_turn", None)
    assert turn is not None, "prompts builds no next-step request"
    table, forms = _table_and_forms()
    for seed in SEEDS:
        board, done = _generated_board(seed)
        offered = _offered(board, seed, table, forms)
        planning = prompts.planning_turn(board, None)
        head = planning[:planning.index(board.render()) + len(board.render())]
        request = turn(board, None, offered, retry="r", not_run="n", stood=[(1, "get_fix_history", "s")])
        assert request.startswith(head) and prompts.NEXT_STEP_HEADING in request[len(head):], (seed, done)
        assert [n for n, _step, _follow in offered_lines(request)] == list(range(1, len(offered) + 1)), (seed, done)
        assert prompts.planning_turn(board, None) == planning  # the planning request is not touched
