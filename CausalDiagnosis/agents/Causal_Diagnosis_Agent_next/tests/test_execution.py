"""The loop, public-state checks, normalized answers and answer forms on a made-up declaration of unrelated tools whose public rules
this file states."""

import copy
import json
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.agent_options import Options
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.controller import AgentRunner
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.plan.plan_check import inspect_plan
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.plan.plan_schema import Plan, Step
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.working_memory.board import Board
from CausalDiagnosis.agents.utils.answer_forms import observations
from CausalDiagnosis.agents.utils.declaration import Declaration, ToolRow, Vocabulary
from CausalDiagnosis.agents.utils.tool_answers import read
from CausalDiagnosis.utils.public_rules.plan_rules import KindRules, Ledger, Needs, StepCost, Walk


class PackageRules(KindRules):
    def ledger(self, facts, flags, cards, task):
        if flags or cards:
            raise ValueError("the packages declare no binding flags or rule cards")
        return PackageLedger()


class PackageLedger(Ledger):
    """A public ledger that holds whether an observation was recorded and whether the episode is over."""

    def __init__(self):
        self.observed = False
        self.over = False

    def record(self, row, args, answer):
        self.over = self.over or answer.get("status", {}).get("over") is True
        if "refused" not in answer and "result" in answer and row.role == "observe":
            self.observed = self.observed or bool(answer.get("observations"))

    def status(self):
        return dict(time=None, time_limit=None, budget_left=None, steps_left=None, over=self.over)

    def limits(self):
        return ()

    def walk(self):
        return PackageWalk(copy.deepcopy(self))

    def open_targets(self):
        return {}

    def paid(self, series):
        return ()

    def pending(self):
        return []

    def verifies(self, row, args, targets):
        return False

    def verdict(self, pending, observations):
        return None

    def targets(self, candidate):
        return ()

    def verifying_call(self, targets):
        return None

    def ranges(self):
        return {}

    def sections(self, vocabulary):
        return []


class PackageWalk(Walk):
    def __init__(self, ledger):
        self.ledger, self.calls = ledger, 0

    def step(self, row, args):
        reasons = ("the episode is over",) if self.ledger.over else ()
        if row.requires_observation and not self.ledger.observed:
            reasons += ("inspect the package before filing the report",)
        self.calls += 1
        if row.role == "observe":
            self.ledger.observed = True
        return StepCost(0, 0, 1, False, reasons)

    def end(self):
        return () if self.ledger.observed else ("inspect the package before filing the report",)

    def needs(self, repairs):
        return Needs(0, 0, 0)

    def totals(self):
        return 0, 0, self.calls


def unrelated():
    rows = [ToolRow("read_manifest", "packages", "knowledge", facts=True),
            ToolRow("inspect_package", "packages", "observe", after=("read_manifest",)),
            ToolRow("file_report", "packages", "task", write="answer", commits=True, ends=True, after=("inspect_package",),
                    requires_observation=True, candidate=("report",))]
    return Declaration("packages", "maintenance_qa", None, Vocabulary("package", "package"), {row.name: row for row in rows},
                       {}, {}, (), {}, (), PackageRules(), None)


CONTROLLER = "CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.controller"


class Sessions:
    def __init__(self):
        self.calls = []
        self.tools = {"packages": [{"name": name, "description": "A package tool", "inputSchema": {
            "type": "object", "properties": {"report": {"type": "object"}} if name == "file_report" else {},
            "required": ["report"] if name == "file_report" else []}} for name in unrelated().rows]}

    async def call(self, server, tool, args):
        self.calls.append(tool)
        if tool == "inspect_package":
            answer = {"result": {"weight": 4}, "observations": [{"id": "package/a", "text": "weight 4"}]}
        else:
            answer = {"result": {}, "status": {"over": tool == "file_report"}}
        return json.dumps(answer), False


class Model:
    max_calls = 1
    takes_response_format = True

    def __init__(self, *steps):
        self.reply = json.dumps({"why": "Inspect the package.", "steps": steps})

    async def generate_with_usage(self, prompt, **kwargs):
        return {"text": self.reply}


async def run(sessions, *steps):
    @asynccontextmanager
    async def opened(paths):
        yield sessions

    with patch(f"{CONTROLLER}.open_sessions", opened):
        return await AgentRunner(Model(*steps), {}, unrelated()).run("Inspect the package.")


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_an_answer_guard_is_recorded_and_no_later_tool_runs(self):
        sessions = Sessions()
        guarded = {"refused": "the answer could not be read", "status": {}, "notifications": [], "observations": [],
                   "guard": "RuntimeError"}
        with patch(f"{CONTROLLER}.tool_answers.read", return_value=guarded):
            # the second read needs no earlier answer, so nothing but the end of the plan keeps it from running
            result = await run(sessions, {"tool": "read_manifest"}, {"tool": "read_manifest"}, {"tool": "inspect_package"})
        self.assertEqual(sessions.calls, ["read_manifest"])
        self.assertEqual(result.trajectory[0].guard, "RuntimeError")
        self.assertEqual(result.plans[0].steps[0].status, "surprise")
        self.assertIn("the answer of read_manifest could not be read", result.plans[0].steps[0].note)

    async def test_unrelated_tools_execute_without_qa_tool_names_or_payload_fields(self):
        sessions = Sessions()
        result = await run(sessions, {"tool": "read_manifest"}, {"tool": "inspect_package"},
                           {"tool": "file_report", "args": {"report": {"weight": 4}}})
        self.assertEqual(result.end, "finish", result.error)
        self.assertEqual(sessions.calls, ["read_manifest", "inspect_package", "file_report"])
        self.assertEqual(result.board["commitment"]["args"], {"report": {"weight": 4}})

    def test_check_projects_observation_but_changes_no_live_state(self):
        sessions, dec = Sessions(), unrelated()
        table = dec.table(sessions.tools)
        ledger = dec.rules.ledger(None, {}, (), "Inspect")
        board = Board(table, ledger, "Inspect", Options())
        before = copy.deepcopy(board.to_json(()))
        plan = Plan(None, "Inspect", [Step(name, args, {}, []) for name, args in [
            ("read_manifest", {}), ("inspect_package", {}), ("file_report", {"report": {}})]], [], "")
        checked = inspect_plan(plan, board, ledger, table, ())
        self.assertFalse(checked.problems)
        self.assertEqual(board.to_json(()), before)
        self.assertFalse(ledger.observed)
        self.assertEqual(len(checked.executable()), 3)

    def test_answer_reader_rejects_ambiguous_and_nonfinite_envelopes(self):
        for text in ('{"result":{},"result":1}', '{"result":NaN}', '{"result":{},"refused":"no"}',
                     '{"result":{},"observations":[3]}'):
            self.assertIn("refused", read(text, False))
        response = read('{"result":{"value":4}}\n{"steps_left":2,"cycle":7}', False)
        self.assertEqual(response["status"], {"steps_left": 2, "time": 7})
        self.assertEqual(response["result"], {"value": 4})

    def test_forms_keep_natural_text_and_numeric_range_evidence_distinct(self):
        rows, note = observations("records", [{"n": 1, "t": 0, "values": {"mass": 4}}], {"mass": (1, 3)})
        self.assertIsNone(note)
        self.assertEqual(rows[0]["id"], "obs/1/mass")
        self.assertFalse(rows[0]["inside_band"])
        self.assertIsNotNone(observations("records", [{"n": True, "t": 0, "values": {}}], {})[1])
        self.assertEqual(observations("text", "package ready", {})[0], [{"text": "package ready"}])
