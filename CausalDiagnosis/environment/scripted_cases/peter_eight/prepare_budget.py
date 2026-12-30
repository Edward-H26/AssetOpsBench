"""Prepare a separate development grid. Keep the checked-in presets unchanged."""
import argparse
import json
from pathlib import Path

from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config

CONFIGS = Path(__file__).parent / "configs"


def prepare(output, dynamic_budget, *, rearm=False, incident=False, alerts=False):
    if incident and (dynamic_budget != 300 or not rearm):
        raise ValueError("incident mode needs --dynamic-budget 300 --rearm-alarms")
    if dynamic_budget not in (300, 600):
        raise ValueError("choose 300 or 600 for this comparison")
    output.mkdir(parents=True, exist_ok=False)
    for n in range(1, 9):
        source = CONFIGS / f"local_eight_scn{n}.json"
        target = output / source.name
        _, config = load_config(str(source))
        if config.has_clock() and (alerts or rearm or dynamic_budget != config.budget):
            preset = json.loads(source.read_text(encoding="utf-8"))
            switches = preset.setdefault("switches", {})
            if dynamic_budget != config.budget:
                switches["budget"] = dynamic_budget
            if alerts:
                switches["deterioration_alerts"] = "on"
            if incident:
                switches["incident_budget"] = "on"
            if rearm:
                switches["rearm_alarms"] = "on"
            target.write_text(json.dumps(preset, indent=2) + "\n", encoding="utf-8")
        else:
            target.write_bytes(source.read_bytes())
        _, actual = load_config(str(target))
        if actual.budget != (dynamic_budget if config.has_clock() else config.budget):
            raise ValueError(f"unexpected budget for {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dynamic-budget", type=int, choices=(300, 600), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rearm-alarms", action="store_true")
    parser.add_argument("--incident-budget", action="store_true")
    parser.add_argument("--deterioration-alerts", action="store_true")
    args = parser.parse_args()
    prepare(args.output, args.dynamic_budget, rearm=args.rearm_alarms, incident=args.incident_budget, alerts=args.deterioration_alerts)
