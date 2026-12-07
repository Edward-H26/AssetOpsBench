"""Prepare or run a paired development ablation of evidence-analysis tools."""

import argparse
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import code_identity, run_dataset, select_cases, write_json


VARIANTS = {"raw_only": "CausalDiagnosis.frameworks.TwinFlow.episode_port:load_raw",
            "hypothesis_tools": "CausalDiagnosis.frameworks.TwinFlow.episode_port:load"}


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
                "comparison_scope": "availability of summary and hypothesis-check tools, not an isolated signal-selection policy",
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
    report = {"format": "paired_tools_ablation", "subset": "dev", "selected": len(protocol["case_ids"]),
              "status": "running", "expected_variants": list(VARIANTS), "variants": {}, "model_calls": 0,
              "semantic_quality": None, "publication": "aggregate_only"}
    try:
        for variant, adapter in VARIANTS.items():
            selected_descriptor = replace(descriptor, adapter=adapter)
            result = await run_dataset(selected_descriptor, inputs, "dev", Path(out) / variant, ask=ask,
                              max_turns=protocol["max_turns"], settings={**protocol["settings"], "variant": variant},
                              case_ids=protocol["case_ids"])
            report["model_calls"] += sum(row["model_calls"] for row in result["episodes"])
            report["variants"][variant] = json.loads((Path(out) / variant / "summary.json").read_text())
        report["status"] = ("completed" if all(row["status"] == "completed" for row in report["variants"].values())
                            else "incomplete")
    except BaseException:
        report["status"] = "failed"
        raise
    finally:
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
