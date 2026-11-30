"""Summarize a declared run without exporting tasks, answers or episode traces."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path


def summarize(run):
    """Keep the selected denominator and report means only over measured scores."""
    if run.get("format") != "declared_episode_run":
        raise ValueError("expected a declared_episode_run record")
    selected, rows = run["case_ids"], run["episodes"]
    identifiers = [row["case_id"] for row in rows]
    if not selected or len(set(selected)) != len(selected):
        raise ValueError("selected case identifiers must be nonempty and unique")
    if len(set(identifiers)) != len(identifiers) or not set(identifiers) <= set(selected):
        raise ValueError("episode records must be unique members of the selected cases")
    metrics = {}
    for row in rows:
        for name, value in (row.get("scores") or {}).items():
            if value is not None and not isinstance(value, (int, float)):
                continue
            values = metrics.setdefault(name, [])
            if value is not None:
                if not math.isfinite(value):
                    raise ValueError("scores must be finite or null")
                values.append(value)
    ends = dict(Counter(row["end"] for row in rows))
    return {"format": "declared_episode_summary", "dataset": run["dataset"], "kind": run["kind"],
            "subset": run["subset"], "status": run["status"], "selected": len(selected),
            "recorded": len(rows), "unrecorded": len(selected) - len(rows), "ends": ends,
            "completion_rate": ends.get("finish", 0) / len(selected),
            "metrics": {name: {"observed": len(values), "missing": len(selected) - len(values),
                               "mean_observed": math.fsum(values) / len(values) if values else None}
                        for name, values in sorted(metrics.items())},
            "semantic_quality": None, "publication": run["publication"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="a run folder or its run.json")
    parser.add_argument("--out", type=Path, help="a new aggregate JSON file; otherwise print to standard output")
    args = parser.parse_args(argv)
    try:
        path = args.run / "run.json" if args.run.is_dir() else args.run
        report = summarize(json.loads(path.read_text(encoding="utf-8")))
        text = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.out:
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text)
        else:
            print(text, end="")
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
