"""Serve only a public measurement projection, never load private source labels."""

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from CausalDiagnosis.mcp_servers.utils.transcript_hooks import transcribed


def build_server(public, folder=None):
    # Import structural checking alone. It does not read data or references.
    from .data import answer_pairs

    app = FastMCP("twinflow")
    observed, over = False, False
    table = public["measurements"]

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_task() -> dict:
        """Read the diagnostic task and submission format. No repair or anomaly-detection score is supplied."""
        return {"result": public["task"]}

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def list_signals(prefix: str = "") -> dict:
        """List available measurement names, optionally filtered by component prefix."""
        return {"result": [column for column in table["columns"] if column.startswith(prefix)]}

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def read_knowledge() -> dict:
        """Read public component types, possible fault types and structural hierarchy, with no active fault labels."""
        return {"result": public["knowledge"]}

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
        observed = True
        return {"result": result, "observations": [{"id": "measurements/window", "text": json.dumps(result, allow_nan=False)}]}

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


def serve(path, folder):
    build_server(json.loads(Path(path).read_text(encoding="utf-8")), Path(folder)).run(transport="stdio")
