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


def start(world, number, server=True, *, full=False):
    _, cfg = load_config(str(CONFIGS / f"local_eight_scn{number}.json"))
    cfg.diagnostics_server = server
    seed = int(number in (5, 6))
    ids = {1: [2007], 2: [2004]}.get(number)
    [(_, _, _, config)] = episode_plan(cfg, [seed], *world, ids)
    env = RecordedRigEnv(*world, config)
    env.reset(seed)
    assert tuple(env.initial) == START[number]
    assert config.has_clock() == (3 <= number <= 6)
    group = "tier3" if full else "tier1"
    fields = sorted(env._group_fields(group)) if full else [FIELD]
    history = act(env, "read_recorded", tool="history", sensor_group=group, fields=fields,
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


@pytest.mark.parametrize("incident", [False, True])
def test_close_and_new_drop_same_cycle(world, incident):
    env = start(world, 6, full=incident)
    env.config.deterioration_alerts = incident
    env.config.rearm_alarms = env.config.incident_budget = incident
    diagnose(env)
    order(env, "valve")
    order(env, "pump")
    act(env, "no_call", think=9)
    order(env, "cooler")
    outcome = act(env, "no_call", think=5)
    closed = [n for n in outcome["notifications"] if n["event"] == "work_order_closed"]
    assert len(closed) == 1 and closed[0]["component"] == "cooler"
    assert "Restoration has not been confirmed by this notice." in closed[0]["message"]
    assert "combination_after" not in closed[0]
    assert all(n["event"] != "scheduled_drop" for n in outcome["notifications"])
    assert [e["event"] for e in env.log if e.get("component") == "cooler" and e["t_start"] == 13] == [
        "work_order_closed", "scheduled_drop"]
    if incident:
        assert [e["t_end"] for e in events(env, "deterioration_alert")] == [3, 13]
        assert [n["event"] for n in outcome["notifications"] if n["t"] == 13][:2] == [
            "work_order_closed", "deterioration_alert"]
        # The incident occurs during downtime at t=3, before sampling resumes at t=6.
        assert [e["t_end"] for e in events(env, "budget_adjustment")] == [3]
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


@pytest.mark.parametrize("server", [False, True])
@pytest.mark.parametrize("boundary", ["finish", "read", "cap"])
@pytest.mark.parametrize("number,parts", [(1, ["pump"]), (2, ["pump", "cooler"]), (7, ["pump"]), (8, ["pump"])])
def test_static_board_tracks_visit_without_a_clock(world, server, number, parts, boundary):
    """Use the static AOB response shape and compare the board to the independent engine."""
    import json
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan import Plan, Step, step_problems
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board.board import Board
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.causal_diagnosis_agent_surface import AobSurface

    env = start(world, number, server)
    diagnose(env)
    surface = AobSurface()
    board = Board(clock_runs=False, server=server)
    board.set_profile(env.public_profile())
    surface.max_steps = env.config.max_steps
    surface.calls = env.steps
    board.diagnosis = {"diagnosis": dict(zip(env.config.components, env.initial)), "evidence_ids": CITE}
    assert "a work order closes as it is created" not in surface.prompt_tools

    def receive(kind, tool, body, reply, **fields):
        text = json.dumps(body)
        if number in (1, 2):
            text += "\n" + json.dumps(dict(steps_left=reply["steps_left"], budget_left=reply["budget_left"], price=0))
        data = surface.parse(kind, tool, text, board, **fields)
        board.note_step(kind, data)
        board.update_status(data)
        if kind == "order":
            board.add_order(data["result"], "")
        assert [o["id"] for o in board.open_orders()] == [o["id"] for o in reply["open_work_orders"]]

    for component in parts:
        reply = order(env, component)
        oid = reply["result"]["work_order"]["id"]
        receive("order", "generate_work_order", {"wonum": oid, "status": "WAPPR"}, reply,
                component=component, prediction_id="", evidence=[])
    receive("no_call", "no_call", {}, act(env, "no_call"))
    assert not board.closed_orders
    if number in (1, 2):
        assert "visit is open" in board._order_lines()[0]
        assert "wo/wo-1 on the pump closed" not in board._render_timeline()
    assert not step_problems(Plan(None, "end", [Step("finish")]), board)
    if boundary == "cap":
        while not env.done:
            receive("no_call", "no_call", {}, act(env, "no_call"))
        assert env.log[-1]["reason"] == "max_steps"
    else:
        if boundary == "read":
            reply = act(env, "read_recorded", tool="history", sensor_group="tier1", fields=[FIELD],
                        start=-5, end=0, offset=0, limit=5)
            receive("read", "history", {"observations": []}, reply, sensor_group="tier1", cycles=5)
            assert not board.open_orders()
        receive("finish", "finish", {}, act(env, "finish", summary="control"))
    assert all(o["status"] == "closed" and o["closed_t"] == 0 for o in board.orders.values())
    assert "wo/wo-1 on the pump closed" in board._render_timeline()
    assert not board.closed_orders  # no invented notifications or ranking refresh


@pytest.mark.parametrize("number", [1, 2, 7, 8])
def test_static_catalog_and_idle_choices(world, number):
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.controller import CausalLoopRunner
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.offered_steps import offered_steps
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board.board import Board
    from CausalDiagnosis.experiments.episode_runners.run_episodes.agent_runs import causal_surface
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.causal_diagnosis_agent_surface import AOB_SERVERS
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_briefing, aob_tool_contract

    env = start(world, number, False, full=True)
    profile = env.public_profile()
    brief = aob_briefing._level2(profile, env.config, aob_tool_contract.row_of(env.config))
    assert "No current state is shown here.\nCondition levels:" in brief
    surface = causal_surface(env.config.asset_id, {"kind": "memory"})
    runner = CausalLoopRunner(None, dict.fromkeys(AOB_SERVERS), surface=surface)
    board = runner.board = Board(clock_runs=False, server=False)
    board.set_profile(profile)
    board.status.update(recorded_from=-5, recorded_until=-1, steps_left=50)
    board.add_reading(dict(sensor_group="tier3", served=events(env, "read")[0]["served"]))
    board.set_candidates([dict(levels=dict(zip(env.config.components, env.initial)), failure_mode_ids=[])])

    def available():
        return [x.step.tool for x in offered_steps(board, runner.table, runner.forms, None, True, runner._unverified_reason)]

    assert "submit_diagnosis" in available()
    assert "read_sensors" not in available()
    board.diagnosis = {"diagnosis": dict(zip(env.config.components, env.initial)), "evidence_ids": CITE}
    if number == 8:
        assert "create_work_order" not in available()
    else:
        assert "create_work_order" in available()
        diagnose(env)
        board.add_order(order(env, "pump")["result"], "")
        assert ("create_work_order" in available()) == (number == 2)
    assert "finish" in available()


def test_newest_static_sample_survives_backfill_and_cached_miss():
    import asyncio
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.controller import CausalLoopRunner
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan import Step
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.standing import NOTHING_NEW, Standing
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board.board import Board
    from CausalDiagnosis.experiments.episode_runners.run_episodes.agent_runs import causal_surface
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.causal_diagnosis_agent_surface import AOB_SERVERS

    runner = CausalLoopRunner(None, dict.fromkeys(AOB_SERVERS), surface=causal_surface("hyd_1", {"kind": "memory"}))
    board = runner.board = Board(clock_runs=False, server=False)
    board.set_profile({"sensor_groups": {"tier1": ["CE"]}, "normal_ranges": {FIELD: {"low": 10, "high": 20}}})
    for n, t, value in [(1, -1, 15), (2, -5, 30)]:
        board.add_reading({"sensor_group": "tier1", "served": [{"n": n, "t": t, "values": {FIELD: value}}]})
    assert "cycle -1: 0 of 1" in board._render_outside()
    step = Step("read_sensors", {"sensor_group": "tier1", "cycles": 1}, expect={"outside": ["CE"]})
    assert runner._judge_reading(step, None, {}, None).status == "done"
    blocked = asyncio.run(runner._stand_read(step, None, Standing(NOTHING_NEW, "already read")))
    assert blocked.status == "surprise" and blocked.observed["new_observations"] == 0
    assert "No new reading was taken" in blocked.note
    assert len(board.evidence) == 2 and board.diagnosis is None


def test_declaration_candidate_is_separate_and_only_changes_start(world):
    import json
    original, candidate = [json.loads((CONFIGS / filename).read_text(encoding="utf-8"))
                           for filename in ("local_eight_scn7.json", "development_s7_joint.json")]
    assert original["start"]["combination"] == [100, 100, 1, 130]
    assert candidate["start"]["combination"] == [100, 73, 0, 115]
    assert candidate["allowed"] == [candidate["start"]["combination"]]
    for key in ("name", "description", "allowed"):
        original.pop(key)
        candidate.pop(key)
    original["start"].pop("combination")
    candidate["start"].pop("combination")
    assert original == candidate
    _, cfg = load_config(str(CONFIGS / "development_s7_joint.json"))
    env = RecordedRigEnv(*world, cfg)
    env.reset(0)
    assert tuple(env.initial) == (100, 73, 0, 115) and not cfg.has_clock()


@pytest.mark.parametrize("budget", [300, 600])
def test_budget_grid_changes_only_dynamic_budget(tmp_path, world, budget):
    from CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget import prepare

    directory = tmp_path / "configs"
    prepare(directory, budget)
    for n in range(1, 9):
        name = f"local_eight_scn{n}.json"
        _, initial = load_config(str(CONFIGS / name))
        _, cfg = load_config(str(directory / name))
        if budget == 300 or not initial.has_clock():
            assert (directory / name).read_bytes() == (CONFIGS / name).read_bytes()
        else:
            assert initial.budget == 300
            initial.budget = budget
            initial.incident_budget = False  # grants require the 300 starting limit
            assert vars(initial) == vars(cfg)
        if initial.has_clock():
            seed = int(n in (5, 6))
            [(_, _, _, config)] = episode_plan(cfg, [seed], *world, None)
            env = RecordedRigEnv(*world, config)
            env.reset(seed)
            assert env.budget_left() == env.public_profile()["budget"] == budget
            reply = act(env, "read_recorded", tool="history", sensor_group="tier1", fields=[FIELD],
                        start=-5, end=0, offset=0, limit=5)
            assert reply["budget_left"] == budget - 5


@pytest.mark.parametrize("budget", [300, 600])
def test_alarm_grid_preserves_questions_and_static_presets(tmp_path, budget):
    from CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget import prepare
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import EpisodeConfig
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_briefing import _receipt_sentence
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment.layers import row_of

    prepare(tmp_path / "grid", budget, rearm=True, incident=False, alerts=False)
    for n in range(1, 9):
        name = f"local_eight_scn{n}.json"
        _, initial = load_config(str(CONFIGS / name))
        _, cfg = load_config(str(tmp_path / "grid" / name))
        if not initial.has_clock():
            assert (tmp_path / "grid" / name).read_bytes() == (CONFIGS / name).read_bytes()
            assert "rearm_alarms" not in cfg.to_json()
        else:
            initial.incident_budget = initial.deterioration_alerts = False
            assert cfg.to_json() == dict(initial.to_json(), budget=budget, rearm_alarms=True)
            assert EpisodeConfig.from_json(cfg.to_json()) == cfg
            text = _receipt_sentence(cfg, row_of(cfg))
            assert "3 consecutive" in text and "once per channel" not in text


@pytest.mark.parametrize("rearm, incident", [(False, False), (True, False), (True, True)])
def test_s3_recurrence_after_full_repair(world, rearm, incident):
    _, cfg = load_config(str(CONFIGS / "local_eight_scn3.json"))
    cfg.rearm_alarms = rearm
    cfg.incident_budget = incident
    cfg.deterioration_alerts = False  # isolate channel rearming from the independent monitor
    [(_, _, _, config)] = episode_plan(cfg, [0], *world, None)
    env = RecordedRigEnv(*world, config)
    env.reset(0)
    act(env, "no_call", think=4)
    assert not events(env, "alarm")
    act(env, "read_recorded", tool="history", sensor_group="tier3", fields=sorted(env._group_fields("tier3")),
        start=-5, end=0, offset=0, limit=5)
    diagnose(env)
    act(env, "no_call", think=8 - env.time)
    for component in ("valve", "pump", "accumulator"):
        order(env, component)
    act(env, "no_call", think=20 - env.time)
    assert tuple(env.hidden) == HEALTHY
    before = env.budget_left()
    reply = act(env, "wait_for_notification", timeout=3)
    alarms = [x for x in reply["notifications"] if x.get("event") == "alarm"]
    assert env.budget_left() == before + (200 if incident else 0)
    if incident:
        assert [e["t_end"] for e in events(env, "budget_adjustment")] == [1, 21]
        assert reply["budget_left"] == 700 - env.prices_paid
        grant, = [e for e in reply["notifications"] if e.get("event") == "budget_adjustment"]
        assert grant["remaining_budget"] == reply["budget_left"] and "component" not in grant
    assert all("component" not in x and "to_level" not in x and "value" not in x for x in alarms)
    assert (env.time, len(alarms)) == ((22, 13) if rearm else (23, 0))
    assert all(x["t"] == 21 for x in alarms)
    assert len({x["channel"] for x in alarms}) == len(alarms)
    assert not act(env, "no_call")["notifications"]


def test_alarm_rearming_requires_normal_samples_not_elapsed_time(world, monkeypatch):
    env = start(world, 3)
    env.config.rearm_alarms = True
    env._alarm_paid = env._paid_sensors()
    env._alarm_checked = len(env.clock.played)
    env._normal_runs.clear()
    probe = env._alarm_paid[0]

    def alarms(played, since, paid):
        return [{"channel": probe, "first_t": t} for t, index in played if index == 1 and probe in paid]

    monkeypatch.setattr(env.source, "alarms", alarms)
    # Repeated abnormal, two normal readings with a stop, then three normal readings.
    env.clock.played.extend(enumerate([1, 1, 0, None, 0, 1, 0, 0, 0, 1], start=10))
    before = len(events(env, "alarm"))
    env._record_alarms()
    env._record_alarms()
    assert [e["t_end"] for e in events(env, "alarm")[before:]] == [10, 19]
    env.reset(0)
    assert not env._normal_runs and not env._alarm_paid


def test_incident_grid(tmp_path, world):
    from CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget import prepare

    prepare(tmp_path / "grid", 300, rearm=True, incident=True, alerts=False)
    for n in range(1, 9):
        path = tmp_path / "grid" / f"local_eight_scn{n}.json"
        _, cfg = load_config(str(path))
        assert cfg.incident_budget == (3 <= n <= 6)
        if not cfg.incident_budget:
            assert path.read_bytes() == (CONFIGS / path.name).read_bytes()
    _, cfg = load_config(str(tmp_path / "grid/local_eight_scn3.json"))
    [(_, _, _, config)] = episode_plan(cfg, [0], *world, None)
    env = RecordedRigEnv(*world, config)
    env.reset(0)
    reply = act(env, "no_call", think=4)
    assert reply["budget_left"] == 500
    grant, = reply["notifications"]
    assert grant["event"] == "budget_adjustment" and grant["t"] == 1
    assert grant["previous_balance"] == 300 and grant["remaining_budget"] == 500
    for _ in range(2):
        act(env, "read_recorded", tool="history", sensor_group="tier3", fields=sorted(env._group_fields("tier3")),
            start=-5, end=0, offset=0, limit=5)
    act(env, "no_call", think=18)
    assert [e["t_end"] for e in events(env, "budget_adjustment")] == [1]
    assert env.budget_left() == 500 - env.prices_paid
    env.reset(0)
    assert env.budget_left() == 300


def test_incident_wakes_wait_while_order_is_queued(world):
    _, cfg = load_config("deterioration")
    cfg.incident_budget = cfg.rearm_alarms = True
    env = RecordedRigEnv(*world, cfg)
    env.reset(5)
    act(env, "read_recorded", tool="history", sensor_group="tier3", fields=sorted(env._group_fields("tier3")),
        start=-5, end=0, offset=0, limit=5)
    diagnose(env)
    act(env, "no_call", think=6)
    before = order(env, "cooler")["budget_left"]
    reply = act(env, "wait_for_notification", timeout=5)
    assert reply["open_work_orders"][0]["status"] == "open"
    notice, = reply["notifications"]
    assert notice["event"] == "budget_adjustment" and notice["t"] == 8
    assert reply["budget_left"] == before + 200 and env.time == 9
    assert "component" not in notice and "to_level" not in notice
    assert not act(env, "no_call")["notifications"]


@pytest.mark.parametrize("alerts", [False, True])
def test_incident_grants_cap_does_not_silence_new_incidents(world, alerts):
    env = start(world, 3)
    env.config.deterioration_alerts = alerts
    # Synthetic transitions exercise the grant cap independently of the maintenance schedule.
    for t in (1, 5, 9):
        env._affected.discard("accumulator")
        env._record([dict(event="scheduled_drop", component="accumulator", t=t, from_level=130, to_level=115)])
    assert [e["t_end"] for e in events(env, "budget_adjustment")] == [1, 5]
    assert [e["t_end"] for e in events(env, "incident_alert")] == ([] if alerts else [9])
    assert [e["t_end"] for e in events(env, "deterioration_alert")] == ([1, 5, 9] if alerts else [])
    notices = [m["event"] for m in env.notifications() if m["t"] == 9]
    assert notices == ["deterioration_alert" if alerts else "incident_alert"]
    assert env.envelope()["budget_total"] == 700
    assert env.budget_left() == 700 - env.prices_paid


@pytest.mark.parametrize("incident", [True, False])
def test_worsening_wakes_wait_without_monitoring_or_extra_grants(tmp_path, world, incident):
    from CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget import prepare
    prepare(tmp_path / "grid", 300, rearm=incident, incident=incident, alerts=True)
    for n in range(1, 9):
        name = f"local_eight_scn{n}.json"
        _, cfg = load_config(str(tmp_path / "grid" / name))
        assert cfg.deterioration_alerts == (3 <= n <= 6)
        if not cfg.has_clock():
            assert (tmp_path / "grid" / name).read_bytes() == (CONFIGS / name).read_bytes()
    _, cfg = load_config(str(tmp_path / "grid/local_eight_scn3.json"))
    [(_, _, _, config)] = episode_plan(cfg, [0], *world, None)
    env = RecordedRigEnv(*world, config)
    env.reset(0)
    for t in (1, 11, 21):
        reply = act(env, "wait_for_notification", timeout=15)
        assert env.time == t + 1
        alert, = [n for n in reply["notifications"] if n["event"] == "deterioration_alert"]
        assert alert["t"] == t and not {"component", "from_level", "to_level", "cause"}.intersection(alert)
        assert reply["budget_left"] == (500 if incident else 300)
        assert not act(env, "no_call")["notifications"]
    assert len(events(env, "budget_adjustment")) == int(incident)


def test_expiring_emergency_repair_notifies_without_grant(world):
    env = start(world, 3)
    env.config.deterioration_alerts = env.config.incident_budget = env.config.rearm_alarms = True
    diagnose(env)
    act(env, "create_work_order", component="valve", mode="emergency", prediction_id="", evidence_ids=CITE)
    act(env, "no_call", think=14)
    assert [e["t_end"] for e in events(env, "emergency_expired")] == [12]
    assert [e["t_end"] for e in events(env, "deterioration_alert")] == [1, 11, 12]
    assert [e["t_end"] for e in events(env, "budget_adjustment")] == [1]


@pytest.mark.parametrize("drop,phase", [(1, "open"), (3, "open"), (4, "in_repair"), (5, None), (6, None)])
def test_alert_phase_survives_a_batch_of_cycles(world, drop, phase):
    env = start(world, 6)
    env.config.deterioration_alerts = True
    env.clock.schedule = [dict(t=drop, component="cooler", to_level=20)]
    diagnose(env)
    order(env, "pump")
    reply = act(env, "no_call", think=7)
    alert, = [n for n in reply["notifications"] if n["event"] == "deterioration_alert"]
    assert alert["orders_at_alert"] == ({"wo-1": phase} if phase else {})
    assert alert["last_close_before_alert"] == (None if phase else {"id": "wo-1", "cycle": 5})
    assert not reply["open_work_orders"]
    assert reply["observation_timing"] == dict(latest_sample=-1, last_close=5, last_deterioration=drop)
    history = reply["recent_events"]
    assert "t=0 agent step=2 submit_diagnosis" in history
    assert "t=0 agent step=3 wo-1 pump open" in history
    began = history.index("t=3 env wo-1 in_repair")
    close = history.index("t=5 env wo-1 pump closed")
    change = history.index(f"t={drop} env deterioration alert")
    if phase == "open":
        assert change < began
    elif phase == "in_repair":
        assert began < change < close
    else:
        assert close < change
    followup = act(env, "no_call")
    assert not followup["notifications"]
    assert followup["recent_events"] == history
    for cycle in [2, 6, 1]:
        reply = act(env, "read_recorded", tool="history", sensor_group="tier1", fields=[FIELD],
                    start=cycle, end=cycle+1, offset=0, limit=1)
        assert reply["observation_timing"]["latest_sample"] == (2 if cycle == 2 else 6)
        assert reply["recent_events"][-1].endswith(f"read tier1 newest sample t={cycle}")
    repeated = act(env, "read_recorded", tool="history", sensor_group="tier1", fields=[FIELD],
                   start=1, end=2, offset=0, limit=1)
    assert repeated["recent_events"][-1].endswith("newest sample t=1 (repeat)")
    assert repeated["observation_timing"]["latest_sample"] == 6


def test_v2_defaults_and_fixed_budget_control(tmp_path):
    from CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget import prepare

    prepare(tmp_path / "default")
    prepare(tmp_path / "fixed", incident=False)
    for number in range(1, 9):
        name = f"local_eight_scn{number}.json"
        _, original = load_config(str(CONFIGS / name))
        _, fixed = load_config(str(tmp_path / "fixed" / name))
        assert (tmp_path / "default" / name).read_bytes() == (CONFIGS / name).read_bytes()
        if 3 <= number <= 6:
            assert original.budget == 300
            assert original.incident_budget and original.deterioration_alerts and original.rearm_alarms
            assert vars(fixed) == dict(vars(original), incident_budget=False)
        else:
            assert not (original.incident_budget or original.deterioration_alerts or original.rearm_alarms)
            assert (tmp_path / "fixed" / name).read_bytes() == (CONFIGS / name).read_bytes()


@pytest.mark.parametrize("server", [False, True])
def test_credits_reach_receipts_before_charges_and_persist_without_repeating(world, server):
    env = start(world, 3, server)
    assert env.envelope()["budget_total"] == 300
    before = env.budget_left()
    # Thinking crosses the cycle 1 incident before this follow-up read is charged.
    reply = act(env, "read_recorded", think=3, tool="history", sensor_group="tier3",
                fields=sorted(env._group_fields("tier3")), start=-5, end=0, offset=0, limit=5)
    notices = [msg for msg in reply["notifications"] if msg["event"] in ("deterioration_alert", "budget_adjustment")]
    assert [msg["event"] for msg in notices] == ["deterioration_alert", "budget_adjustment"]
    assert all(msg["t"] == 1 for msg in notices)
    assert notices[1]["remaining_budget"] == before + 200
    assert reply["budget_total"] == 500
    assert reply["budget_left"] == 500 - env.prices_paid < notices[1]["remaining_budget"]
    followup = act(env, "get_current_time")
    for field in ("budget_total", "budget_left"):
        assert followup[field] == followup["result"][field] == reply[field]
    assert not followup["notifications"]
    assert followup["recent_events"].count("t=1 env budget +200") == 1
    env.reset(0)
    assert env.envelope()["budget_total"] == env.budget_left() == 300
