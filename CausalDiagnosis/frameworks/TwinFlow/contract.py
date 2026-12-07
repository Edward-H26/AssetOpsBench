"""Public read-only diagnosis rules, separate from private fault labels."""

import copy

from CausalDiagnosis.agents.utils.declaration import Declaration, ToolRow, Vocabulary
from CausalDiagnosis.utils.public_rules.plan_rules import KindRules, Ledger, Walk, Needs, StepCost


class DiagnosisRules(KindRules):
    def ledger(self, facts, flags, cards, task):
        if flags or cards:
            raise ValueError("Read-only diagnosis declares no binding flags or rule cards")
        return DiagnosisLedger()


class DiagnosisLedger(Ledger):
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
        return DiagnosisWalk(copy.deepcopy(self))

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


class DiagnosisWalk(Walk):
    def __init__(self, ledger):
        self.ledger, self.calls = ledger, 0

    def step(self, row, args):
        reasons = ("the episode is over",) if self.ledger.over else ()
        if row.requires_observation and not self.ledger.observed:
            reasons += ("read measurements before submitting",)
        self.calls += 1
        if row.role == "observe":
            self.ledger.observed = True
        return StepCost(0, 0, 1, False, reasons)

    def end(self):
        return () if self.ledger.observed else ("read measurements before submitting",)

    def needs(self, repairs):
        return Needs(0, 0, 0)

    def totals(self):
        return 0, 0, self.calls


def declaration(*, analysis_tools=True):
    rows = [ToolRow("get_task", "twinflow", "knowledge", facts=True),
            ToolRow("list_signals", "twinflow", "knowledge", after=("get_task",)),
            ToolRow("read_knowledge", "twinflow", "knowledge", after=("get_task",)),
            ToolRow("read_measurements", "twinflow", "observe", after=("get_task",)),
            ToolRow("submit_answer", "twinflow", "task", write="answer", commits=True,
                    ends=True, after=("read_measurements",), requires_observation=True, candidate=("answer",))]
    if analysis_tools:
        rows.extend([ToolRow("plan_evidence", "twinflow", "knowledge", after=("get_task",)),
                     ToolRow("check_planned_hypotheses", "twinflow", "knowledge", after=("plan_evidence", "read_measurements")),
                     ToolRow("summarize_evidence", "twinflow", "knowledge", after=("read_measurements",)),
                     ToolRow("check_hypotheses", "twinflow", "knowledge", after=("read_measurements",))])
    return Declaration("twinflow", "recorded_diagnosis", None,
                       Vocabulary("recorded diagnosis", "diagnosis",
                                  identifiers=(("evidence/table/<sha256>", "the exact served measurement selection"),)),
                       {row.name: row for row in rows}, {}, {}, (), {}, (), DiagnosisRules(), None)
