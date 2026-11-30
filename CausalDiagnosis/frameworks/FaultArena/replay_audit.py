"""Check source action compatibility with the declared exact-argument replay.

This audit reads private annotations for input validation alone. It does not
choose actions, run an agent, change matching policy or measure model quality.
"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator

from CausalDiagnosis.debug.general_dataset.versions.v001.faultarena.data import FaultArenaRelease
from CausalDiagnosis.debug.general_dataset.versions.v001.faultarena.audit import audit_release
from .episode_port import tool_specs


def inspect_actions(case_id, actions, schemas):
    """Report identifiers and schema keywords without arguments or answer text."""
    signatures = defaultdict(list)
    errors = []
    for action in actions:
        name, args = action["match_tool"], action["match_args"]
        if name not in schemas:
            errors.append({"case_id": case_id, "action_id": action["action_id"], "tool": name,
                           "validator": "unknown_tool"})
            continue
        for error in Draft202012Validator(schemas[name]).iter_errors(args):
            errors.append({"case_id": case_id, "action_id": action["action_id"], "tool": name,
                           "validator": error.validator})
        signature = name, json.dumps(args, sort_keys=True, ensure_ascii=False, allow_nan=False)
        signatures[signature].append(action["action_id"])
    # Submission is validated as a terminal write, not selected from private actions.
    ambiguities = [{"case_id": case_id, "tool": tool, "action_ids": ids}
                   for (tool, _args), ids in signatures.items() if len(ids) > 1 and tool != "submit_diagnosis"]
    return errors, ambiguities


def audit_replay(release, subset):
    schemas = {item["name"]: item["schema"] for item in tool_specs(release)}
    selected = release.case_ids(subset)
    errors, ambiguities, actions = [], [], 0
    for case_id in selected:
        private = release.replay_case(case_id)["hidden_environment"]
        actions += len(private)
        invalid, ambiguous = inspect_actions(case_id, private, schemas)
        errors.extend(invalid)
        ambiguities.extend(ambiguous)
    return {"subset": subset, "selected": len(selected), "source_actions": actions,
            "schema_error_counts": dict(Counter(item["validator"] for item in errors)),
            "schema_errors": errors, "ambiguous_cases": len({item["case_id"] for item in ambiguities}),
            "ambiguous_signatures": ambiguities, "matching_policy": "exact_arguments",
            "compatible": not errors and not ambiguities, "official_matcher_parity": False,
            "model_calls": 0, "semantic_quality": None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--split", choices=("train", "test"), default="train")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        source = audit_release(args.release)
        if any(item["problem"] != "cyclic DAG" for item in source["problems"]):
            raise ValueError("release has structural errors; inspect its source audit first")
        report = audit_replay(FaultArenaRelease(args.release), args.split)
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
        print(json.dumps({key: report[key] for key in ("subset", "selected", "source_actions", "schema_error_counts",
                                                      "ambiguous_cases", "compatible", "model_calls")}))
        return 0 if report["compatible"] else 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
