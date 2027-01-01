"""The public telemetry arm, using the recorded rig and the same seeds as the V2 runs."""
import pytest

from CausalDiagnosis.environment.Causal_Diagnosis_Environment import briefing
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.snapshot_monitor import SnapshotMonitor
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.verifier import episode_log
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_briefing
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config, load_world
from CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget import prepare
from CausalDiagnosis.environment.scripted_cases.peter_eight.test_eight import CONFIGS, FIELD, act, events


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    directory = tmp_path_factory.mktemp("alarm") / "configs"
    prepare(directory, snapshots=True)
    _, cycles, blocks = load_world()

    def create(number=6, *, server=True, panel=None, funded=True):
        _, config = load_config(str(directory / f"local_eight_scn{number}.json"))
        config.diagnostics_server = server
        if panel:
            config.snapshot_alarms.update(panel)
        if not funded:
            config.incident_budget = False
        env = RecordedRigEnv(cycles, blocks, config)
        env.reset(int(number in (5, 6)))
        return env
    return create


def read(env, t, fields, group="tier1"):
    return act(env, "read_recorded", tool="history", sensor_group=group, fields=fields,
               start=t, end=t + 1, offset=0, limit=1)["result"]


def test_opt_in_grid_preserves_static_files_and_rejects_conflicting_switches(tmp_path):
    dest = tmp_path / "arm"
    prepare(dest, snapshots=True, incident=False)
    for n in range(1, 9):
        name = f"local_eight_scn{n}.json"
        _, config = load_config(str(dest / name))
        if n in (1, 2, 7, 8):
            assert (dest / name).read_bytes() == (CONFIGS / name).read_bytes()
        else:
            assert config.snapshot_alarms["channels"] == config.sensor_groups["tier1"]
            assert not config.deterioration_alerts and not config.incident_budget
    with pytest.raises(ValueError, match="replace"):
        prepare(tmp_path / "bad", snapshots=True, alerts=True)


@pytest.mark.parametrize("number,grant", [(3, 2), (4, None), (5, 4), (6, 4)])
def test_same_events_with_or_without_server_and_without_reads(rig, number, grant):
    receipts = []
    for server in (False, True):
        env = rig(number, server=server)
        r = act(env, "no_call", think=6)
        assert r["budget_left"] == r["budget_total"] == (500 if grant else 300)
        assert r["observation_timing"]["latest_sample"] is None
        assert not events(env, "deterioration_alert") and not events(env, "incident_alert")
        assert [e["t_end"] for e in events(env, "budget_adjustment")] == ([grant] if grant else [])
        for e in r["notifications"]:
            if e["event"] == "alarm":
                assert env.record_values(e["t"])[e["channel"]] == e["value"]
                assert e["evidence_id"] == f"alarm/{e['t']}/{e['channel']}"
                assert {"component", "from_level", "to_level", "combination"}.isdisjoint(e)
        receipts.append(r)
    assert receipts[0] == receipts[1]


def test_s6_alert_is_immediate_citable_and_only_discounts_its_own_field(rig):
    env = rig(panel={"channels": ["CE"]})
    r = act(env, "wait_for_notification", timeout=15)
    notice, = r["notifications"]
    assert (notice["t"], notice["channel"], notice["value"]) == (3, FIELD, 27.7239)
    assert r["time"] == 4 and r["budget_left"] == 300
    assert r["observation_timing"]["last_alarm"] == 3
    assert not events(env, "read")
    grant, = act(env, "no_call", think=1)["notifications"]
    assert grant["alarm_ids"] == [notice["evidence_id"]] and grant["t"] == 4
    assert read(env, 3, [FIELD])["price"] == 0
    assert read(env, 3, [FIELD.replace("_mean", "_std")])["price"] == 1
    assert read(env, 4, [FIELD])["price"] == 1
    assert read(env, 3, sorted(env._group_fields("tier3")), "tier3")["price"] == 10
    assert read(env, 3, [FIELD])["price"] == 0
    assert env.budget_left() == 488
    summary = act(env, "summarize_changes_since", cycle=3)
    assert summary["result"]["alarms"][0]["value"] == notice["value"]
    assert summary["notifications"] == []
    valid = episode_log._released_identifiers({"events": env.public_events(), "observations": []}, [], env.profile)
    assert notice["evidence_id"] in valid
    # An alarm can support a statement but is not a tool observation for declaration credit.
    assert not episode_log._cites_reading([*env.log, {"event": "declare_insufficient_evidence",
                                                      "evidence_ids": [notice["evidence_id"]]}])


def test_forecast_does_not_pregrant_budget_or_release_future_values(rig):
    env = rig(panel={"channels": ["CE"]})
    before = env.budget_left()
    assert read(env, 3, [FIELD])["price"] == 1
    assert env.budget_left() == before - 1 and not events(env, "budget_adjustment")
    assert len(events(env, "alarm")) == 1
    assert read(env, 3, [FIELD])["price"] == 0
    assert act(env, "no_call", think=1)["budget_left"] == before + 199


def test_s6_repair_downtime_supplies_no_measurement(rig):
    env = rig(panel={"channels": ["CE"]})
    act(env, "submit_diagnosis", diagnosis=dict(zip(env.config.components, env.initial)), evidence_ids=[])
    act(env, "create_work_order", component="valve", prediction_id="", evidence_ids=[])
    act(env, "no_call", think=4)
    assert 3 in env.clock.stopped_cycles and not events(env, "alarm")
    notice, = act(env, "no_call", think=1)["notifications"]
    assert notice["t"] == 4 and notice["value"] == env.record_values(4)[FIELD]


@pytest.mark.parametrize("critical", [False, True])
def test_s6_close_and_unobserved_relapse_only_alarm_on_measured_escalation(rig, critical):
    env = rig(panel={"critical_low": {"CE": 25} if critical else {}})
    act(env, "submit_diagnosis", diagnosis=dict(zip(env.config.components, env.initial)), evidence_ids=[])
    for part in ("valve", "pump"):
        act(env, "create_work_order", component=part, prediction_id="", evidence_ids=[])
    first = act(env, "no_call", think=9)
    alert, = [n for n in first["notifications"] if n.get("channel") == FIELD]
    assert (alert["t"], alert["value"]) == (6, env.record_values(6)[FIELD])
    act(env, "create_work_order", component="cooler", prediction_id="", evidence_ids=[])
    reply = act(env, "no_call", think=5)
    assert [e["t_end"] for e in events(env, "scheduled_drop")] == [3, 13]
    same_cycle = [n for n in reply["notifications"] if n["t"] == 13]
    assert [n["event"] for n in same_cycle] == ["work_order_closed"] + (["alarm"] if critical else [])
    assert "Restoration has not been confirmed" in same_cycle[0]["message"]
    assert env.record_values(13)[FIELD] < 25 < alert["value"]
    if critical:
        assert same_cycle[1]["value"] == env.record_values(13)[FIELD]
        assert same_cycle[1]["trigger"] == "escalation"
    assert [e["t_end"] for e in events(env, "budget_adjustment")] == [7]


def test_alarm_edges_escalation_and_rearming(rig):
    env = rig(panel={"channels": ["CE"], "critical_low": {"CE": 25}})
    monitor = SnapshotMonitor(env.profile, env.normal_ranges, env.config.snapshot_alarms, True)
    sequence = [47.6, 30, 29, 24, 23, 47.6, 47.6, 26, 47.6, 47.6, 47.6, 30]
    emitted = [(t, a["trigger"]) for t, v in enumerate(sequence) for a in monitor.sample(t, {FIELD: v})]
    assert emitted == [(1, "first_crossing"), (3, "escalation"), (11, "rearmed")]
    act(env, "no_call", think=16)
    assert [(e["t_end"], e["severity"]) for e in events(env, "alarm")] == [(3, "warning"), (13, "critical")]
    assert env.budget_total() == 500


@pytest.mark.parametrize("level", [1, 2, 3])
def test_both_briefings_disclose_the_alarm_policy(rig, level):
    env = rig(funded=False)
    env.config.guidance_level = level
    for version in (briefing, aob_briefing):
        text = version.briefing(env.public_profile(), env.config, env.readings_loop())
        assert "Automatic monitoring" in text and "Only groups with a returned reading" not in text
        assert "sensor groups already read" not in text and "grant of 200" not in text
        assert "Silence does not establish recovery" in text


def test_invalid_rules(rig):
    config = rig().config
    config.deterioration_alerts = True
    with pytest.raises(ValueError, match="snapshot_alarms"):
        config.validate()
    config.deterioration_alerts = False
    config.snapshot_alarms["critical_low"] = {"CE": float("nan")}
    with pytest.raises(ValueError, match="finite"):
        config.validate()
    with pytest.raises(ValueError, match="outside"):
        rig(panel={"critical_low": {"CE": 50}})


def test_multiple_temperature_probes_alone_do_not_establish_a_new_incident(rig):
    env = rig(panel={"channels": ["TS1", "TS2", "CE"]})
    monitor = env._monitor
    baseline = {field: (low + high) / 2 for field, (low, high, _, _) in monitor.limits.items()}
    monitor.sample(0, baseline)
    temperatures = {k: v - 2 if k != FIELD else v for k, v in baseline.items()}
    assert len(monitor.sample(1, temperatures)) == 2
    monitor.sample(2, temperatures)
    assert not monitor.confirmed
    shifted = {**baseline, FIELD: 27}
    assert monitor.sample(3, shifted)[0]["channel"] == FIELD
    monitor.sample(4, shifted)
    assert monitor.confirmed == [f"alarm/3/{FIELD}"]
