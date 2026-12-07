"""Serve only a public measurement projection, never load private source labels."""

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from CausalDiagnosis.mcp_servers.utils.transcript_hooks import transcribed
from CausalDiagnosis.agents.utils.table_evidence import table_observation
from CausalDiagnosis.agents.utils.evidence_analysis import summarize_table, assess_hypotheses
from CausalDiagnosis.agents.utils.hypothesis_planning import plan_reads, assess_plan


def build_server(public, folder=None, *, analysis_tools=True):
    # Import structural checking alone. It does not read data or references.
    from .data import answer_pairs

    app = FastMCP("twinflow")
    observed, over = False, False
    evidence = {}
    plans, read_fields = {}, set()
    table = public["measurements"]

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_task() -> dict:
        """Read the diagnostic task and submission format. No repair or anomaly-detection score is supplied."""
        return {"result": public["task"]}

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def list_signals(prefix: str = "", offset: int = 0, limit: int = 32) -> dict:
        """List a page of measurement names filtered by component prefix.

        Start with a component prefix from public knowledge. Default page size is
        32, matching one measurement read; follow next_offset for further pages.
        """
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return {"refused": "offset must be a nonnegative integer"}
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return {"refused": "limit must be a positive integer"}
        names = [column for column in table["columns"] if column.startswith(prefix)]
        end = min(offset + limit, len(names))
        return {"result": names[offset:end], "total": len(names), "offset": offset,
                "next_offset": end if end < len(names) else None}

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def read_knowledge(component_type: str = "") -> dict:
        """Read public component types, possible fault types and structural hierarchy.

        Use a component_type key such as AMR to read only that type's definition.
        Empty text returns all public knowledge. Neither form exposes active faults.
        """
        if not component_type:
            return {"result": public["knowledge"]}
        types = public["knowledge"].get("component_type_knowledge", {})
        if component_type not in types:
            return {"refused": "unknown component_type", "available": sorted(types)}
        return {"result": {"component_type": component_type, "definition": types[component_type]}}

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def read_measurements(columns: list[str], last_rows: int = 8) -> dict:
        """Read 1 to 32 named signals for the last 1 to 64 available samples. Times are simulation seconds.

        Missing measurements stay null. This read neither advances time nor reveals injected fault values.
        Read measurements before submitting an answer.
        """
        nonlocal observed
        if over:
            return {"refused": "the episode is over"}
        if not columns or len(columns) > 32 or len(set(columns)) != len(columns) or not set(columns) <= set(table["columns"]):
            return {"refused": "select 1 to 32 unique names returned by list_signals"}
        if isinstance(last_rows, bool) or not isinstance(last_rows, int) or not 1 <= last_rows <= 64:
            return {"refused": "last_rows must be an integer from 1 to 64"}
        indices = [table["columns"].index(column) for column in columns]
        result = {"columns": columns, "simulationTime": table["index"][-last_rows:],
                  "values": [[row[index] for index in indices] for row in table["data"][-last_rows:]]}
        observation = table_observation(columns, result["simulationTime"], result["values"],
                                        source=f"{public.get('case_id', 'case')}/measurements", time_unit="seconds")
        evidence[observation["id"]] = observation
        read_fields.update(columns)
        observed = True
        return {"result": result, "observations": [observation]}

    if analysis_tools:
        @app.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
        def plan_evidence(hypotheses: list[dict], last_rows: int = 8) -> dict:
            """Register predictions before reading their fields and suggest distinguishing signals.

            Each candidate has candidate_id, rationale and nonempty claims.
            Each claim has field, metric, operator and value, without evidence_id.
            Use public knowledge to justify predictions. Fields must be available
            and unread in this episode. The window is the last 1 to 64 samples.
            The returned ID fixes predictions and the exact window. Ranked fields
            separate supplied predictions, not necessarily physical root causes.
            Read suggested fields with this same last_rows, then call
            check_planned_hypotheses with the plan ID and returned evidence IDs.
            """
            if over:
                return {"refused": "the episode is over"}
            if isinstance(last_rows, bool) or not isinstance(last_rows, int) or not 1 <= last_rows <= 64:
                return {"refused": "last_rows must be an integer from 1 to 64"}
            try:
                scope = {"source": f"{public.get('case_id', 'case')}/measurements", "time_unit": "seconds",
                         "times": table["index"][-last_rows:]}
                plan = plan_reads(hypotheses, table["columns"], scope)
                if any(claim["field"] in read_fields for candidate in plan["hypotheses"] for claim in candidate["claims"]):
                    raise ValueError("predictions must be registered before their fields are read")
                plans[plan["id"]] = plan
                return {"result": {**plan, "last_rows": last_rows}}
            except (TypeError, ValueError) as error:
                return {"refused": str(error)}

        @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
        def check_planned_hypotheses(plan_id: str, evidence_ids: list[str]) -> dict:
            """Check an immutable registered plan using named measurement evidence.

            Cite read IDs and the plan ID. Unread fields, other time grids or
            missing metrics stay undetermined. Thresholds cannot be edited here.
            The result checks predictions and does not verify root-cause truth.
            """
            if over:
                return {"refused": "the episode is over"}
            if plan_id not in plans:
                return {"refused": "cite a plan ID returned by plan_evidence"}
            if len(evidence_ids) != len(set(evidence_ids)) or any(key not in evidence for key in evidence_ids):
                return {"refused": "cite unique evidence IDs returned by read_measurements"}
            try:
                return {"result": assess_plan(plans[plan_id], {key: summarize_table(evidence[key]) for key in evidence_ids})}
            except ValueError as error:
                return {"refused": str(error)}

        @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
        def summarize_evidence(evidence_id: str) -> dict:
            """Summarize an exact measurement read by its evidence ID.

            Returns observed extrema, first/last observed changes, categorical
            transitions and missingness. Missing gaps are not filled. This does
            not read more data, advance time, or provide normality/fault labels.
            """
            if over:
                return {"refused": "the episode is over"}
            if evidence_id not in evidence:
                return {"refused": "cite an evidence ID returned by read_measurements"}
            return {"result": summarize_table(evidence[evidence_id])}

        @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
        def check_hypotheses(hypotheses: list[dict]) -> dict:
            """Compare candidate predictions against already read evidence.

            Each hypothesis has candidate_id and nonempty claims. Each claim
            has evidence_id, field, metric, operator and value. Metrics are
            minimum, maximum, change, first, last, observed, missing, transitions.
            Operators are eq, ne, lt, le, gt, ge. State candidate predictions
            before interpreting their checks. Every claim must cite a read ID
            and field. Unavailable metrics stay undetermined. Consistency is
            not root-cause correctness; no confidence or diagnosis score is given.
            """
            if over:
                return {"refused": "the episode is over"}
            try:
                summaries = {identifier: summarize_table(row) for identifier, row in evidence.items()}
                return {"result": assess_hypotheses(summaries, hypotheses)}
            except ValueError as error:
                return {"refused": str(error)}

    @app.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def submit_answer(answer: dict) -> dict:
        """Submit diagnoses as [{component: string, fault_type: string}] under answer.diagnoses after reading measurements.

        Use full nested component paths. Duplicate pairs are refused. An empty list is allowed.
        Any structurally valid answer ends the episode without revealing correctness or private labels.
        """
        nonlocal over
        if over:
            return {"refused": "the episode is over"}
        if not observed:
            return {"refused": "read_measurements must be answered before submission"}
        try:
            answer_pairs(answer)
        except ValueError as error:
            return {"refused": str(error)}
        over = True
        return {"result": {"accepted": True}, "status": {"over": True}}

    return transcribed(app, folder, "twinflow", keep_text=True)


def serve(path, folder, *, analysis_tools=True):
    build_server(json.loads(Path(path).read_text(encoding="utf-8")), Path(folder),
                 analysis_tools=analysis_tools).run(transport="stdio")
