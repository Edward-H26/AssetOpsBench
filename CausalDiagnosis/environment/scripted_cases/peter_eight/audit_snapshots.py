"""Paired alarm coverage checks with no model, reads, repairs or hidden inputs to the monitor."""
from collections import Counter
import json

from CausalDiagnosis.environment.Causal_Diagnosis_Environment import layers
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_world
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv


def rig(world, *, drop=False, faults=(1, 2)):
    cfg = layers.compose({
        "layers": ["priced", "real_time", "advanced_real_time"],
        "switches": {"snapshot_alarms": "on", "rearm_alarms": "on", "incident_budget": "on", "budget": 300},
    })
    cfg.fault_rule = {"min_faulty": faults[0], "max_faulty": faults[1]}
    if drop:
        cfg.schedule = {"mode": "seeded", "components": 1, "first_drop": [3, 3], "interval": 10}
    return RecordedRigEnv(*world, cfg)


def observe(env, seed, duration):
    env.reset(seed)
    env.step({"type": "no_call"}, think_cycles=duration)
    if env.time != duration:
        raise RuntimeError(f"Unexpected observation window at seed {seed}")
    alarms = {(e["t_end"], e["channel"], e["direction"], e["severity"]) for e in env.log if e["event"] == "alarm"}
    credits = {e["t_end"] for e in env.log if e["event"] == "budget_adjustment"}
    return alarms, credits


def audit(world):
    stable, changed = rig(world), rig(world, drop=True)
    other, healthy = rig(world, faults=(3, 4)), rig(world, faults=(0, 0))
    funding = {}
    groups = {}
    for label, env in (("healthy", healthy), ("one_or_two", stable), ("three_or_four", other)):
        count = len(env.candidates) * 5
        funded = later_alarm = 0
        for seed in range(count):
            baseline, grants = observe(env, seed, 60)
            funded += bool(grants)
            later_alarm += any(t > 0 for t, *_ in baseline)
            if env is not stable:
                continue
            alerts, credits = observe(changed, seed, 8)
            if env.start_of(seed) != changed.start_of(seed) or env.initial != changed.initial:
                raise RuntimeError(f"Unmatched start at seed {seed}")
            # Use hidden labels only here, offline, to stratify the two public event traces.
            drop, = [e for e in changed.log if e["event"] == "scheduled_drop" and e["from_level"] != e["to_level"]]
            part = drop["component"]
            if drop["t_end"] != 3 or drop["from_level"] != changed.config.healthy[part]:
                raise RuntimeError(f"Unexpected transition at seed {seed}")
            new = alerts - baseline
            for key in (part, "total"):
                groups.setdefault(key, Counter()).update(
                    starts=1, any_at_3=any(t == 3 for t, *_ in alerts),
                    additional_at_3=any(t == 3 for t, *_ in new),
                    additional_by_7=any(3 <= t <= 7 for t, *_ in new),
                    credit_at_4=4 in credits - grants,
                    credit_by_7=any(4 <= t <= 7 for t in credits - grants))
        funding[label] = {"starts": count, "any_credit": funded, "any_alarm_after_startup": later_alarm}
    return {"unchanged_60_cycles": funding, "new_fault_at_3": groups}


if __name__ == "__main__":
    _, cycles, blocks = load_world()
    print(json.dumps(audit((cycles, blocks)), sort_keys=True, indent=2))
