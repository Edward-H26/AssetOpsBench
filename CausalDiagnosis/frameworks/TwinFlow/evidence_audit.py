"""Exercise summary and prediction checks on development windows without a model."""

import argparse
import asyncio
import json
from pathlib import Path

from CausalDiagnosis.agents.utils.mcp_sessions import open_sessions
from .episode_port import TwinFlowPort


async def audit(root, out):
    port = TwinFlowPort({"root": Path(root)})
    cases = port.case_ids("dev")
    if not cases:
        raise ValueError("development partition is empty")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    report = {"format": "development_evidence_audit", "selected": len(cases), "checked": 0,
              "registered_plans": 0, "suggested_reads_followed": 0, "window_mismatch_controls": 0,
              "hypotheses_checked": 0, "verdicts": {"consistent": 0, "contradicted": 0, "undetermined": 0},
              "model_calls": 0, "synthetic_submission": True, "hypothesis_checks_use_reference_labels": False,
              "semantic_quality": None, "publication": "aggregate_only", "valid": False}
    for number, case in enumerate(cases):
        folder = out / f"episode_{number:05d}"
        folder.mkdir()
        launcher = folder / "launcher.py"
        launcher.write_text(port.launch(case, folder, {"budget": None, "max_tool_calls": None}), encoding="utf-8")
        async with open_sessions({port.server: launcher}) as sessions:
            table = port.declaration(case).table(sessions.tools)
            if not {"summarize_evidence", "check_hypotheses"} <= table.tools.keys():
                raise ValueError("analysis tools are missing from the actual server listing")
            async def call(name, args):
                text, error = await sessions.call(port.server, name, args)
                if error:
                    raise ValueError(f"transport or schema error in {name}")
                return json.loads(text)
            await call("get_task", {})
            refusal = await call("summarize_evidence", {"evidence_id": "unread"})
            if "refused" not in refusal:
                raise ValueError("server accepted an unread evidence reference")
            names = (await call("list_signals", {"limit": 2}))["result"]
            drafts = [{"candidate_id": name, "rationale": "A fixed control prediction for an unread public field.",
                       "claims": [{"field": names[0], "metric": "change", "operator": operator, "value": 0}]}
                      for name, operator in (("positive_net_change", "gt"), ("nonpositive_net_change", "le"))]
            plan = (await call("plan_evidence", {"hypotheses": drafts, "last_rows": 64}))["result"]
            selected = [item["field"] for item in plan["suggested_fields"]]
            if not selected:
                raise ValueError("complementary control predictions have no suggested read")
            report["registered_plans"] += 1
            if "refused" not in await call("submit_answer", {"answer": {"diagnoses": []}}):
                raise ValueError("a planning result incorrectly counted as a measurement")
            if len(plan["scope"]["times"]) > 1:
                short = await call("read_measurements", {"columns": selected, "last_rows": 1})
                premature = (await call("check_planned_hypotheses", {
                    "plan_id": plan["id"], "evidence_ids": [short["observations"][0]["id"]]}))["result"]
                if any(item["verdict"] != "undetermined" for item in premature["hypotheses"]):
                    raise ValueError("wrong-window evidence was treated as the planned read")
                report["window_mismatch_controls"] += 1
            reading = await call("read_measurements", {"columns": selected, "last_rows": 64})
            report["suggested_reads_followed"] += 1
            observation = reading["observations"][0]
            summary = (await call("summarize_evidence", {"evidence_id": observation["id"]}))["result"]
            if summary["evidence_id"] != observation["id"] or summary["coverage"] != observation["coverage"]:
                raise ValueError("summary lost source identity or coverage")
            # Fixed complementary net-change claims are a plumbing control, not
            # candidate fault causes or a data-driven signal-selection policy.
            hypotheses = [{"candidate_id": name, "claims": [{"evidence_id": observation["id"], "field": names[0],
                            "metric": "change", "operator": operator, "value": 0}]}
                          for name, operator in (("positive_net_change", "gt"), ("nonpositive_net_change", "le"))]
            result = (await call("check_hypotheses", {"hypotheses": hypotheses}))["result"]
            registered = (await call("check_planned_hypotheses", {
                "plan_id": plan["id"], "evidence_ids": [observation["id"]]}))["result"]
            values = [row[0] for row in reading["result"]["values"] if row[0] is not None]
            numeric = len(values) >= 2 and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values)
            expected = (["consistent", "contradicted"] if values[-1] > values[0] else ["contradicted", "consistent"]) if numeric else ["undetermined", "undetermined"]
            verdicts = [item["verdict"] for item in result["hypotheses"]]
            if verdicts != expected:
                raise ValueError("hypothesis verdict differs from the served measurements")
            if [item["verdict"] for item in registered["hypotheses"]] != expected:
                raise ValueError("registered prediction check differs from served measurements")
            if "refused" not in await call("plan_evidence", {"hypotheses": drafts, "last_rows": 64}):
                raise ValueError("predictions were registered after observing their fields")
            for verdict in verdicts:
                report["verdicts"][verdict] += 1
            report["hypotheses_checked"] += len(verdicts)
            accepted = await call("submit_answer", {"answer": {"diagnoses": []}})
            if accepted.get("status", {}).get("over") is not True:
                raise ValueError("synthetic submission did not end the smoke episode")
        report["checked"] += 1
    report["valid"] = report["checked"] == report["selected"]
    report["source_revision"] = port.data.manifest["revision"]
    report["purpose"] = "interface and summary checks only, not diagnosis effectiveness"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new local folder; raw evidence stays here")
    args = parser.parse_args(argv)
    report = asyncio.run(audit(args.root, args.out))
    text = json.dumps(report, indent=2) + "\n"
    (args.out / "aggregate.json").write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
