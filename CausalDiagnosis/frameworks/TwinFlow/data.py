"""Private label processing and explicit public measurement projections."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from CausalDiagnosis.datasets.twinflow.download_and_build import verify


# Exactly the published scenarios at the pinned revision, all in upstream's damping exception.
SCENARIOS = {
    "training": tuple(f"{rate}_0pct_faults_rep_{rep}" for rate in (0, 1, 10) for rep in (1, 2, 3)),
    "test": tuple(f"{area}{multi}_30pct_faults" for area in ("AMR", "PAR", "VZ", "WA", "WE")
                  for multi in ("", "_multi_2")),
}
WINDOW_ROWS = 64
SPLIT_FILE = Path(__file__).resolve().parents[2] / "datasets/twinflow/split.json"


def read_split(revision):
    """A source-bound scenario partition chosen without inspecting case labels."""
    split = json.loads(SPLIT_FILE.read_text(encoding="utf-8"))
    if split.get("format") != 1 or split.get("source_revision") != revision:
        raise ValueError("split source revision does not match pinned data")
    for name in ("train", "dev", "test"):
        rows = split.get(name)
        if not isinstance(rows, list) or not rows or not all(isinstance(row, str) for row in rows) or len(set(rows)) != len(rows):
            raise ValueError(f"invalid scenario split: {name}")
    train, dev, test = (set(split[name]) for name in ("train", "dev", "test"))
    if train & dev or (train | dev) != set(SCENARIOS["training"]) or test != set(SCENARIOS["test"]):
        raise ValueError("train/dev must partition source training and preserve official test")
    return split


def fault_labels(faults, scenario):
    if faults.isna().any().any():
        raise ValueError("missing fault values; use upstream's prepared files")
    if not all(pd.api.types.is_numeric_dtype(dtype) or pd.api.types.is_bool_dtype(dtype) for dtype in faults.dtypes):
        raise ValueError("fault columns must be numeric or boolean")
    if not np.isfinite(faults.to_numpy(dtype=float)).all():
        raise ValueError("nonfinite fault values")
    labels = faults.ne(0)
    if scenario in sum(SCENARIOS.values(), ()):
        for column in faults:
            if column.rsplit(".", 1)[-1] == "IncreasedDampingFault":
                labels[column] &= faults[column].ne(0.1)
    return labels


def event_ends(labels):
    """Unique last-active sample positions of per-fault contiguous segments."""
    active = labels.to_numpy(dtype=bool)
    following = np.vstack((active[1:], np.zeros((1, active.shape[1]), dtype=bool)))
    return np.flatnonzero((active & ~following).any(axis=1)).tolist()


def check_frames(measurements, faults):
    if measurements.empty or not measurements.index.equals(faults.index):
        raise ValueError("nonempty measurements and aligned fault indexes are required")
    if not measurements.index.is_unique:
        raise ValueError("simulationTime must be unique")
    if not pd.api.types.is_numeric_dtype(measurements.index.dtype) or not np.isfinite(measurements.index).all():
        raise ValueError("simulationTime must be finite numeric seconds")
    for frame in (measurements, faults):
        if not frame.columns.is_unique or not all(isinstance(c, str) and "." in c for c in frame.columns):
            raise ValueError("unique component.property columns are required")
    # This source stores fault channels separately. Refuse an accidentally joined table.
    if set(measurements.columns) & set(faults.columns):
        raise ValueError("measurement columns overlap private fault columns")
    numeric = measurements.select_dtypes(include="number")
    if np.isinf(numeric.to_numpy(dtype=float)).any():
        raise ValueError("infinite measurements are not supported; missing measurements may remain missing")


class TwinFlowData:
    def __init__(self, root):
        self.root = Path(root)
        self.manifest = verify(root)
        self.split = read_split(self.manifest["revision"])
        self.knowledge = {name: json.loads((self.root / "prior_knowledge" / f"{name}.json").read_text(encoding="utf-8"))
                          for name in ("component_type_knowledge", "structural_hierarchy")}
        self.cases, self.partitions = {}, {}
        self._cache = None
        for split, scenarios in SCENARIOS.items():
            self.partitions[split] = []
            for scenario in scenarios:
                measurements, labels = self.frames(split, scenario)
                for position in event_ends(labels):
                    # Public IDs carry no component, fault type, scenario name or label count.
                    case = hashlib.sha256(f"{split}/{scenario}/{position}".encode()).hexdigest()[:24]
                    self.cases[case] = (split, scenario, position)
                    self.partitions[split].append(case)
        for subset in ("train", "dev"):
            scenarios = set(self.split[subset])
            self.partitions[subset] = [case for case in self.partitions["training"] if self.cases[case][1] in scenarios]

    def frames(self, split, scenario):
        key = (split, scenario)
        if self._cache is not None and self._cache[0] == key:
            return self._cache[1:]
        folder = self.root / "data" / split / scenario
        measurements = pd.read_parquet(folder / "measurements.parquet")
        faults = pd.read_parquet(folder / "faults.parquet")
        check_frames(measurements, faults)
        # Several upstream exports contain early out-of-order timestamps. Apply
        # the same permutation to both tables, without dropping or filling rows.
        measurements = measurements.sort_index()
        faults = faults.sort_index()
        labels = fault_labels(faults, scenario)
        self._cache = (key, measurements, labels)
        return measurements, labels

    def public(self, case):
        split, scenario, end = self.cases[case]
        measurements, _ = self.frames(split, scenario)
        window = measurements.iloc[max(0, end - WINDOW_ROWS + 1):end + 1]
        # pandas writes missing numeric, boolean and categorical values as JSON null.
        return {"case_id": case, "knowledge": self.knowledge,
                "measurements": json.loads(window.to_json(orient="split", double_precision=15))}

    def targets(self, case):
        split, scenario, end = self.cases[case]
        _, labels = self.frames(split, scenario)
        return {tuple(column.rsplit(".", 1)) for column in labels.columns[labels.iloc[end]]}


def answer_pairs(answer):
    """Structural acceptance is independent of private correctness."""
    if not isinstance(answer, dict) or set(answer) != {"diagnoses"} or not isinstance(answer["diagnoses"], list):
        raise ValueError("answer must contain diagnoses, a list of component/fault_type objects")
    pairs = []
    for row in answer["diagnoses"]:
        if not isinstance(row, dict) or set(row) != {"component", "fault_type"}:
            raise ValueError("each diagnosis requires component and fault_type")
        if not all(isinstance(value, str) and value.strip() for value in row.values()):
            raise ValueError("diagnosis values must be nonempty strings")
        pairs.append((row["component"], row["fault_type"]))
    if len(set(pairs)) != len(pairs):
        raise ValueError("duplicate diagnoses")
    return set(pairs)


def score(answer, targets):
    try:
        predicted = answer_pairs(answer)
    except ValueError:
        return {"structure_ok": False, "exact_match": False, "pair_precision": 0.0, "pair_recall": 0.0}
    overlap = len(predicted & targets)
    return {"structure_ok": True, "exact_match": predicted == targets,
            "pair_precision": overlap / len(predicted) if predicted else 0.0,
            "pair_recall": overlap / len(targets) if targets else 0.0}
