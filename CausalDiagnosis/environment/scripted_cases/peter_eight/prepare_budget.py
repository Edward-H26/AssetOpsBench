"""Prepare a separate development grid. Keep the checked-in presets unchanged."""
import argparse
import json
from pathlib import Path

from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config

CONFIGS = Path(__file__).parent / "configs"


def prepare(output, dynamic_budget=None, *, rearm=None, incident=None, alerts=None, snapshots=False):
    """Generate the V2 grid or explicit controls without changing the source files."""
    if dynamic_budget not in (None, 300, 600):
        raise ValueError("choose 300 or 600 for this comparison")
    if incident and (dynamic_budget == 600 or rearm is False):
        raise ValueError("incident mode needs --dynamic-budget 300 --rearm-alarms")
    if snapshots:
        if alerts:
            raise ValueError("snapshot alarms replace deterioration alerts")
        alerts = False
    output.mkdir(parents=True, exist_ok=False)
    for n in range(1, 9):
        source = CONFIGS / f"local_eight_scn{n}.json"
        target = output / source.name
        _, config = load_config(str(source))
        if not config.has_clock() or all(value is None for value in (dynamic_budget, rearm, incident, alerts)):
            target.write_bytes(source.read_bytes())
            continue
        preset = json.loads(source.read_text(encoding="utf-8"))
        switches = preset.setdefault("switches", {})
        budget = config.budget if dynamic_budget is None else dynamic_budget
        switches["budget"] = budget
        flags = {"rearm_alarms": config.rearm_alarms if rearm is None else rearm,
                 "deterioration_alerts": config.deterioration_alerts if alerts is None else alerts}
        flags["incident_budget"] = (config.incident_budget and budget == 300 and flags["rearm_alarms"]
                                    if incident is None else incident)
        for key, enabled in flags.items():
            switches[key] = "on" if enabled else "off"
        if snapshots:
            switches["snapshot_alarms"] = "on"
        target.write_bytes((json.dumps(preset, indent=2) + "\n").encode("utf-8"))
        _, actual = load_config(str(target))
        if (actual.budget != budget or bool(actual.snapshot_alarms) != snapshots
                or any(getattr(actual, key) != flag for key, flag in flags.items())):
            raise ValueError(f"unexpected environment switches for {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dynamic-budget", type=int, choices=(300, 600),
                        help="Initial budget on clocked rows. 600 selects a fixed budget.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rearm-alarms", action=argparse.BooleanOptionalAction)
    parser.add_argument("--incident-budget", action=argparse.BooleanOptionalAction,
                        help="Defaults to on with 300 and rearmed alarms. Disable for fixed-budget comparisons.")
    parser.add_argument("--deterioration-alerts", action=argparse.BooleanOptionalAction)
    parser.add_argument("--snapshot-alarms", action="store_true",
                        help="Use monitored telemetry in place of direct notices about hidden deterioration.")
    args = parser.parse_args()
    prepare(args.output, args.dynamic_budget, rearm=args.rearm_alarms, incident=args.incident_budget,
            alerts=args.deterioration_alerts, snapshots=args.snapshot_alarms)
