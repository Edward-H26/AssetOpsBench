"""Register read-only TwinFlow diagnosis on the shared declared runner."""

import json
from pathlib import Path

from CausalDiagnosis.utils.paths import ROOT
from .data import TwinFlowData, score


class TwinFlowPort:
    server = "twinflow"
    publication = "aggregate_only"

    def __init__(self, inputs, *, analysis_tools=True):
        self.data = TwinFlowData(inputs["root"])
        self.analysis_tools = analysis_tools

    def case_ids(self, subset):
        if subset not in self.data.partitions:
            raise ValueError("unknown split; use train, dev, test or source training")
        return list(self.data.partitions[subset])

    def task(self, case_id, limits):
        if any(value is not None for value in limits.values()):
            raise ValueError("TwinFlow declares no action or price budget; use the model request budget")
        if case_id not in self.data.cases:
            raise ValueError("unknown TwinFlow case")
        return {"case_id": case_id, "question":
                "An external alert selected this recorded window. Identify all active component/fault_type pairs "
                "at its final sample using measurements and public system knowledge. Read measurements before "
                "submitting. Nested components retain their full path, for example AMR_1.AMP. "
                "Submit answer as {diagnoses: [{component: string, fault_type: string}]}. "
                "An empty diagnoses list is allowed. A structurally valid submission ends the episode, "
                "independent of correctness. This is read-only diagnosis with an oracle alert, not anomaly "
                "detection or repair. Up to 64 recorded samples ending at the alert are available. "
                "Tool reads do not advance simulation time. The run's model request limit ends an unfinished episode."}

    def unsupported(self, case_id, *, supports_images=False):
        return None

    def validate_case(self, case_id, limits):
        self.task(case_id, limits)
        if not self.data.targets(case_id):
            raise ValueError("an alert case must contain an active target")

    def declaration(self, case_id):
        from .contract import declaration
        return declaration(analysis_tools=getattr(self, "analysis_tools", True))

    def launch(self, case_id, folder, limits):
        self.task(case_id, limits)
        folder = Path(folder)
        public = {**self.data.public(case_id), "task": self.task(case_id, limits)}
        path = folder / "public.json"
        with path.open("x", encoding="utf-8") as stream:
            json.dump(public, stream, allow_nan=False)
        import mcp
        paths = [str(ROOT), str(Path(mcp.__file__).resolve().parents[1])]
        # No raw dataset root, label path, selected target or evaluation function reaches this process.
        return (f"import sys\nsys.path[:0] = {paths!r}\n"
                "from CausalDiagnosis.frameworks.TwinFlow.server import serve\n"
                f"serve({str(path)!r}, {str(folder)!r}, analysis_tools={getattr(self, 'analysis_tools', True)!r})\n")

    def evaluate(self, case_id, episode, folder):
        held = episode.board.get("commitment")
        answer = held["args"].get("answer") if held and episode.end == "finish" else None
        return {**score(answer, self.data.targets(case_id)), "semantic_quality": None,
                "official_metric_parity": None}

    def identity(self):
        return {"revision": self.data.manifest["revision"], "scope": self.data.manifest["scope"],
                "files": {row["path"]: row["sha256"] for row in self.data.manifest["files"]},
                "split": getattr(self.data, "split", None),
                "analysis_tools": getattr(self, "analysis_tools", True),
                "protocol": "unique event-end alerts, all active pairs, 64-sample causal window"}


def load(inputs):
    return TwinFlowPort(inputs)


def load_raw(inputs):
    return TwinFlowPort(inputs, analysis_tools=False)
