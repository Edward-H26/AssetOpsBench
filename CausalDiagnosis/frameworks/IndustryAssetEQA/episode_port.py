"""The port of the maintenance questions on the declared episode runner."""

import json
from pathlib import Path

from CausalDiagnosis.utils.paths import ROOT

from .contract import declaration
from .data import QADataset
from .episode import STATE_FILE, no_call, read_state
from .evaluation import check_answer, direct_numeric_match
from .runner import digest
from .splits import select_split

# the folder of the server's state in the folder of an episode, whose own episode.json is the record of the agent
HIDDEN = "hidden"


class QAPort:
    server = "maintenance_qa"

    def __init__(self, inputs):
        self.inputs = inputs
        self.dataset = QADataset.load(inputs["facts"], inputs["qa"])
        self.split = json.loads(inputs["split"].read_text(encoding="utf-8"))

    def case_ids(self, subset):
        return select_split(self.dataset, self.inputs["facts"], self.inputs["qa"], self.split, subset)

    def task(self, case_id, limits):
        if any(value is not None for value in limits.values()):
            raise ValueError("QA takes no tool-call or price budget; its split file states the step cap")
        return self.dataset.task(case_id)

    def unsupported(self, case_id, *, supports_images=False):
        return None

    def validate_case(self, case_id, limits):
        self.task(case_id, limits)

    def declaration(self, case_id):
        return declaration()

    def launch(self, case_id, folder, limits):
        import mcp

        paths = [str(ROOT), str(Path(mcp.__file__).resolve().parents[1])]
        return (f"import sys\nsys.path[:0] = {paths!r}\n"
                "from pathlib import Path\n"
                "from CausalDiagnosis.frameworks.IndustryAssetEQA.data import QADataset\n"
                "from CausalDiagnosis.frameworks.IndustryAssetEQA.declared_episode import DeclaredEpisode\n"
                "from CausalDiagnosis.frameworks.IndustryAssetEQA.server import build_server\n"
                f"dataset = QADataset.load({str(self.inputs['facts'])!r}, {str(self.inputs['qa'])!r})\n"
                f"folder = Path({str(folder)!r})\n"
                f"(folder / {HIDDEN!r}).mkdir(exist_ok=True)\n"
                f"episode = DeclaredEpisode(dataset, {case_id!r}, folder / {HIDDEN!r}, {self.split['max_steps']!r})\n"
                "build_server(episode, folder).run(transport='stdio')\n")

    def no_call_entry(self, case_id, folder):
        return lambda: no_call(folder / HIDDEN)

    def evaluate(self, case_id, episode, folder):
        """The cells of the answer that the server accepted, also when no session opened the server."""
        state = folder / HIDDEN
        answer = read_state(state)["answer"] if (state / STATE_FILE).exists() else None
        return {**check_answer(answer, self.dataset.public_fact(case_id)),
                "direct_numeric_match": direct_numeric_match(answer, self.dataset.reference(case_id)),
                "semantic_quality": None, "semantic_quality_reason": "no semantic judge configured"}

    def identity(self):
        return {key: digest(path) for key, path in self.inputs.items()}


def load(inputs):
    return QAPort(inputs)
