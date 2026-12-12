"""Expose a scripted episode with its public tool schemas over stdio MCP.

The record of the episode lies in its folder and is read and written back under one lock, so the server process that serves the
calls and the driver that sends the step of a turn without a call count the same steps."""

import asyncio
import json
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from CausalDiagnosis.utils.atomic_writes_and_locks import locked, write_json_atomically

STATE_FILE = "hidden/replay.json"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def no_call(folder):
    """The step of a turn without a call: one counted call without a price and without a line in the trace, unless the episode is
    over. Returns the status after it."""
    path = Path(folder) / STATE_FILE
    with locked(path):
        state = _read(path)
        status = state["status"]
        if not status["over"]:
            status["calls"] += 1
            if status["steps_left"] is not None:
                status["steps_left"] -= 1
                if status["steps_left"] == 0:
                    status.update(over=True, end_reason="call_limit")
            write_json_atomically(path, state)
    return status


def run_server(episode, folder):
    app = Server("scripted_case")
    path = Path(folder) / STATE_FILE

    def checkpoint():
        write_json_atomically(path, {"status": episode.status(), "trace": episode.trace, "submission": episode.submission})

    @app.list_tools()
    async def listing():
        return [Tool(name=item["name"], description=item["description"], inputSchema=item["schema"])
                for item in episode.tools.values()]

    @app.call_tool(validate_input=False)
    async def call(name, arguments):
        with locked(path):
            episode.resume(_read(path)["status"])
            result = episode.call(name, arguments or {})
            checkpoint()
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))]

    async def serve():
        with locked(path):
            checkpoint()
        async with stdio_server() as (read, write):
            await app.run(read, write, app.create_initialization_options())

    asyncio.run(serve())
