"""Audit real pinned inputs against upstream label/event functions; optionally smoke-test MCP."""

import argparse
import asyncio
import importlib.util
from importlib.machinery import SourceFileLoader
import json
from pathlib import Path

from .data import SCENARIOS, event_ends
from .episode_port import TwinFlowPort


async def smoke(port, folder):
    from CausalDiagnosis.agents.utils.mcp_sessions import open_sessions
    case = port.case_ids("test")[0]
    folder.mkdir(parents=True, exist_ok=False)
    launcher = folder / "launcher.py"
    launcher.write_text(port.launch(case, folder, {"budget": None, "max_tool_calls": None}), encoding="utf-8")
    async with open_sessions({port.server: launcher}) as sessions:
        # Join the actual listing to the declaration used by the agent.
        table = port.declaration(case).table(sessions.tools)
        async def call(name, args):
            text, error = await sessions.call(port.server, name, args)
            if error:
                raise ValueError(f"MCP error in {name}")
            return json.loads(text)
        await call("get_task", {})
        refused = await call("submit_answer", {"answer": {"diagnoses": []}})
        signals = await call("list_signals", {})
        observed = await call("read_measurements", {"columns": signals["result"][:2], "last_rows": 2})
        accepted = await call("submit_answer", {"answer": {"diagnoses": []}})
        passed = ("refused" in refused and bool(observed.get("observations"))
                  and accepted.get("status", {}).get("over") is True)
        if not passed:
            raise ValueError("MCP smoke did not satisfy observation and submission contract")
    return {"passed": passed, "listed_tools": len(table.tools), "model_calls": 0,
            "synthetic_answer": True, "semantic_quality": None}


def audit(root):
    port = TwinFlowPort({"root": Path(root)})
    # Only execute the verified, pinned upstream evaluator. Its __main__ block does not run.
    # Store downloaded code as text so repository source scanners do not treat
    # this ignored upstream reference as an implementation module of the fork.
    path = Path(root) / "scripts/evaluate_methods.py.txt"
    loader = SourceFileLoader("twinflow_upstream_audit", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)
    totals = {"scenarios": 0, "samples": 0, "label_parity": True, "event_endpoint_parity": True,
              "cases": {split: len(port.case_ids(split)) for split in SCENARIOS},
              "model_calls": 0, "semantic_quality": None, "official_metric_parity": None,
              "chronological_sort_scenarios": 0, "raw_endpoint_time_parity": True}
    for split, scenarios in SCENARIOS.items():
        for scenario in scenarios:
            import pandas as pd
            measurements, labels = port.data.frames(split, scenario)
            faults = pd.read_parquet(Path(root) / "data" / split / scenario / "faults.parquet")
            raw_labels = upstream.extract_fault_labels(faults, scenario)
            raw_times = {faults.index[position] for position, _ in upstream.diagnosis_events(raw_labels)}
            totals["chronological_sort_scenarios"] += int(not faults.index.is_monotonic_increasing)
            expected = upstream.extract_fault_labels(faults.sort_index(), scenario)
            totals["label_parity"] &= labels.equals(expected)
            expected_ends = sorted({position for position, _ in upstream.diagnosis_events(expected)})
            totals["event_endpoint_parity"] &= event_ends(labels) == expected_ends
            totals["raw_endpoint_time_parity"] &= raw_times == {measurements.index[i] for i in event_ends(labels)}
            totals["scenarios"] += 1
            totals["samples"] += len(measurements)
    totals["valid"] = totals["label_parity"] and totals["event_endpoint_parity"]
    totals["revision"] = port.data.manifest["revision"]
    totals["partitions"] = {name: {"scenarios": len(port.data.split[name]), "cases": len(port.case_ids(name))}
                            for name in ("train", "dev", "test")}
    totals["scenario_disjoint"] = not bool(set(port.data.split["train"]) & set(port.data.split["dev"]))
    return port, totals


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--smoke-out", type=Path, help="new local episode folder for a real MCP smoke with an invented answer")
    args = parser.parse_args(argv)
    port, report = audit(args.root)
    if args.smoke_out:
        report["mcp_smoke"] = asyncio.run(smoke(port, args.smoke_out))
    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(text)
    print(text, end="")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
