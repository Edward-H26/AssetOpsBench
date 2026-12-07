"""Prepare or run a paired development ablation of evidence-analysis tools."""

import argparse
import asyncio
from dataclasses import replace
import json
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.experiments.episode_runners.declared_summary import summarize
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import code_identity, run_dataset, select_cases, write_json


VARIANTS = {"raw_only": "CausalDiagnosis.frameworks.TwinFlow.episode_port:load_raw",
            "hypothesis_tools": "CausalDiagnosis.frameworks.TwinFlow.episode_port:load"}


def collect_variant(folder, cases):
    """Recover aggregates and observed requests without exporting case content."""
    path = Path(folder) / "run.json"
    if not path.exists():
        return {"status": "not_started", "selected": len(cases), "recorded": 0, "unrecorded": len(cases),
                "completion_rate": 0.0, "metrics": {}, "model_calls": 0, "model_calls_complete": True}, {}
    run = json.loads(path.read_text(encoding="utf-8"))
    if run["case_ids"] != cases:
        raise ValueError("variant case selection differs from the prepared pair")
    report = summarize(run)
    if report["status"] == "running":
        report["status"] = "interrupted"
    rows = {row["case_id"]: row for row in run["episodes"]}
    count = 0
    for index, case in enumerate(cases):
        recorded = rows.get(case, {}).get("model_calls", 0)
        if isinstance(recorded, bool) or not isinstance(recorded, int) or recorded < 0:
            raise ValueError("invalid recorded request count")
        calls_path = Path(folder) / f"episode_{index:05d}" / "llm_calls.json"
        if calls_path.exists():
            calls = json.loads(calls_path.read_text(encoding="utf-8"))
            if not isinstance(calls, list):
                raise ValueError("request records must be a list")
            recorded = max(recorded, len(calls))
        count += recorded
    report.update(model_calls=count, model_calls_complete=report["status"] in ("completed", "incomplete"))
    return report, rows


def paired_scores(raw, assisted, selected):
    """Differences use only matched measured scores; all other pairs stay missing."""
    metrics = {}
    for case in selected:
        left, right = raw.get(case, {}).get("scores") or {}, assisted.get(case, {}).get("scores") or {}
        for name in left.keys() | right.keys():
            a, b = left.get(name), right.get(name)
            if not all(value is None or isinstance(value, (int, float)) for value in (a, b)):
                continue
            differences = metrics.setdefault(name, [])
            if a is not None and b is not None:
                if not math.isfinite(a) or not math.isfinite(b):
                    raise ValueError("paired scores must be finite or null")
                difference = b - a
                if not math.isfinite(difference):
                    raise ValueError("paired difference is not representable")
                differences.append(difference)
    return {name: {"paired_observed": len(values), "missing": len(selected) - len(values),
                   "mean_difference": math.fsum(values) / len(values) if values else None}
            for name, values in sorted(metrics.items())}


def prepare(root, out, *, limit=None, max_turns=None, settings=None):
    descriptor = discover()["twinflow"]
    inputs = {"root": Path(root)}
    port = descriptor.load(inputs)
    cases = select_cases(port, "dev", None, limit)
    for case in cases:
        port.validate_case(case, {"budget": None, "max_tool_calls": None})
    identity = port.identity()
    identity.pop("analysis_tools", None)
    protocol = {"format": "twinflow_tools_ablation", "subset": "dev", "case_ids": cases,
                "inputs": identity, "variants": VARIANTS, "max_turns": max_turns,
                "settings": settings or {}, "status": "prepared", "preparation_model_calls": 0,
                "code": code_identity(), "adapter_code": descriptor.source_identity(),
                "comparison_scope": "availability of evidence analysis and registered-read planning tools, not a learned signal-selection policy",
                "semantic_quality": None}
    Path(out).mkdir(parents=True, exist_ok=False)
    write_json(Path(out) / "protocol.json", protocol)
    return descriptor, inputs, protocol


async def run_pair(descriptor, inputs, out, protocol, ask):
    """Both variants get the same selected cases, model settings and request cap."""
    if not isinstance(protocol["max_turns"], int) or isinstance(protocol["max_turns"], bool) or protocol["max_turns"] < 1:
        raise ValueError("a positive max_turns is required")
    if code_identity() != protocol["code"] or descriptor.source_identity() != protocol["adapter_code"]:
        raise ValueError("runtime source changed after preparation")
    if protocol.get("variants") != VARIANTS or protocol.get("subset") != "dev":
        raise ValueError("variant definitions or subset changed after preparation")
    cases = protocol.get("case_ids")
    if not isinstance(cases, list) or not cases or not all(isinstance(case, str) for case in cases) or len(set(cases)) != len(cases):
        raise ValueError("prepared case selection must be nonempty and unique")
    report = {"format": "paired_tools_ablation", "subset": "dev", "selected": len(protocol["case_ids"]),
              "status": "running", "expected_variants": list(VARIANTS), "variants": {}, "model_calls": 0,
              "semantic_quality": None, "publication": "aggregate_only"}
    try:
        for variant, adapter in VARIANTS.items():
            selected_descriptor = replace(descriptor, adapter=adapter)
            await run_dataset(selected_descriptor, inputs, "dev", Path(out) / variant, ask=ask,
                              max_turns=protocol["max_turns"], settings={**protocol["settings"], "variant": variant},
                              case_ids=protocol["case_ids"])
        report["status"] = "finished"
    except BaseException as error:
        report["status"] = "interrupted" if isinstance(error, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)) else "failed"
        raise
    finally:
        collected = {}
        for variant in VARIANTS:
            try:
                report["variants"][variant], collected[variant] = collect_variant(Path(out) / variant, protocol["case_ids"])
            except Exception as error:
                # Best-effort collection must not replace the original run error.
                report.setdefault("collection_errors", {})[variant] = type(error).__name__
        report["model_calls"] = sum(row["model_calls"] for row in report["variants"].values())
        report["model_calls_complete"] = (len(report["variants"]) == len(VARIANTS)
                                           and all(row["model_calls_complete"] for row in report["variants"].values()))
        report["call_count_scope"] = "persisted request records; unrecorded in-flight requests are not counted"
        try:
            report["paired_metrics"] = paired_scores(collected.get("raw_only", {}), collected.get("hypothesis_tools", {}), protocol["case_ids"])
        except Exception as error:
            report.setdefault("collection_errors", {})["paired_metrics"] = type(error).__name__
            report["paired_metrics"] = {}
        if report["status"] == "finished":
            report["status"] = ("completed" if not report.get("collection_errors") and len(report["variants"]) == len(VARIANTS) and
                                all(row["status"] == "completed" for row in report["variants"].values()) else "incomplete")
        write_json(Path(out) / "comparison.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--max-turns", type=int)
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument("--api-key-env", default="API_KEY")
    args = parser.parse_args(argv)
    try:
        if args.max_turns is not None and args.max_turns < 1:
            raise ValueError("max-turns must be positive")
        if args.base_url:
            url = urlsplit(args.base_url)
            if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("base-url must be an HTTP endpoint without embedded credentials, query or fragment")
        if not args.prepare_only:
            if not all((args.model, args.base_url, args.max_turns)):
                raise ValueError("model, base-url and max-turns are required; use --prepare-only without an endpoint")
            if not os.environ.get(args.api_key_env):
                raise ValueError(f"set the environment variable {args.api_key_env}")
        settings = {"model": args.model, "base_url": args.base_url, "api_key_env": args.api_key_env, "temperature": 0.0}
        descriptor, inputs, protocol = prepare(args.root, args.out, limit=args.limit, max_turns=args.max_turns, settings=settings)
        if args.prepare_only:
            print(json.dumps({"status": "prepared", "selected": len(protocol["case_ids"]), "model_calls": 0,
                              "semantic_quality": None}))
            return 0
        from CausalDiagnosis.agents.utils.chat_model import ChatModel
        async def run():
            model = ChatModel(args.model, args.base_url, os.environ[args.api_key_env], 0.0)
            try:
                return await run_pair(descriptor, inputs, args.out, protocol, model)
            finally:
                await model.close()
        report = asyncio.run(run())
        print(json.dumps({"status": report["status"], "selected": report["selected"]}))
        return 0 if report["status"] == "completed" else 1
    except (ValueError, KeyError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
