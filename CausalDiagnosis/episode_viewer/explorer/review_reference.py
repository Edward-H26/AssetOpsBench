"""Read one reference for a private, offline review of a finished declared run.

Only the reviewer supplies data locations. The original ports check their complete
local inputs, including release manifests and partitions. No launcher, module
name or data path from the run is used to open the reference.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import code_identity, load_port, select_cases

from . import ReviewError, record_json


def _release_path(root, name):
    """Check the release's portable paths before any of its files reach the port."""
    if not isinstance(name, str):
        raise ReviewError("invalid release member name")
    relative = PurePosixPath(name)
    if (not relative.parts or relative.is_absolute() or ".." in relative.parts
            or "\\" in name or ":" in name or "\x00" in name):
        raise ReviewError("invalid release member name")
    path = root.joinpath(*relative.parts)
    try:
        resolved = path.resolve()
    except RuntimeError:  # Python 3.12 raises this on a symbolic link cycle.
        raise ReviewError("a release member is behind a symbolic link") from None
    if resolved != path:
        raise ReviewError("a release member is behind a symbolic link")
    return path


def _same(left, right):
    # In a result row, false, zero and a missing measurement are distinct.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def _file(path):
    if path.is_symlink() or not path.is_file():
        raise ReviewError("reference review requires regular files without symbolic links")
    return path


def _record(path):
    return record_json(_file(path).read_text(encoding="utf-8"))


def _episode(folder, run, task, row):
    if folder.is_symlink() or folder.parent.is_symlink() or not folder.is_dir():
        raise ReviewError("expected an episode directory of the original run")
    if not all(isinstance(value, dict) and _same(value, _record(path)) for value, path in (
            (run, folder.parent / "run.json"), (task, folder / "task.json"), (row, folder / "result.json"))):
        raise ReviewError("run, task or result differs from the original files")
    if run.get("format") != "declared_episode_run" or run.get("status") not in ("completed", "incomplete"):
        raise ReviewError("a reference requires a finished declared run")
    cases, rows = run.get("case_ids"), run.get("episodes")
    if (not isinstance(cases, list) or not cases or not all(isinstance(case, str) and case.strip() for case in cases)
            or not isinstance(rows, list) or len(rows) != len(cases)):
        raise ReviewError("invalid case list or unfinished episode table")
    for index, (case, item) in enumerate(zip(cases, rows, strict=True)):
        if (not isinstance(item, dict) or item.get("folder") != f"episode_{index:05d}" or item.get("case_id") != case
                or not isinstance(item.get("end"), str) or not item["end"]):
            raise ReviewError("the episode table does not match the case order")
    if (run["status"] == "completed") != all(item["end"] == "finish" for item in rows):
        raise ReviewError("the run status disagrees with its episodes")
    if row.get("folder") != folder.name or not any(_same(item, row) for item in rows if item["folder"] == folder.name):
        raise ReviewError("the result does not match this episode in the run")
    if any(type(row.get(key)) is not int or row[key] < 0 for key in ("tool_calls", "model_calls")):
        raise ReviewError("invalid call counts in the result")
    trajectory, answer = folder / "trajectory.json", folder / "answer.txt"
    if row["end"] == "unsupported":
        if any(path.exists() or path.is_symlink() for path in (folder / "episode.json", trajectory, answer)):
            raise ReviewError("an unsupported case cannot have a played episode")
        if row.get("scores") is not None or row["tool_calls"] or row["model_calls"]:
            raise ReviewError("an unsupported case cannot have scores or calls")
    else:
        played = _record(folder / "episode.json")
        if (not isinstance(played.get("trajectory"), list) or not isinstance(row.get("scores"), dict)
                or len(played["trajectory"]) != row["tool_calls"] or played.get("end") != row["end"]
                or not _same(played.get("model_calls"), row["model_calls"]) or played.get("error") != row.get("error")
                or not _same(record_json(played["question"]), task)):
            raise ReviewError("the played episode disagrees with the task or result")
        # An offline copy can also carry extracted files. Do not bind an old
        # reference to a different trajectory or answer displayed from a copy.
        if (trajectory.exists() or trajectory.is_symlink()) and not _same(_record(trajectory), played["trajectory"]):
            raise ReviewError("the two trajectory records disagree")
        if (answer.exists() or answer.is_symlink()) and _file(answer).read_bytes() != played["answer"].encode("utf-8"):
            raise ReviewError("the two answer records disagree")
    return row["case_id"]


def _inputs(items, descriptor, identity):
    paths = {}
    for item in items:
        name, separator, value = item.partition("=")
        if not separator or not value.strip() or name not in descriptor.inputs or name in paths:
            raise ReviewError("supply each original --input NAME=PATH exactly once")
        paths[name] = Path(value)
    if set(paths) != set(descriptor.inputs):
        raise ReviewError("required --input names are " + ", ".join(descriptor.inputs))

    # Check the reviewer's input bytes before invoking a loader. The FaultArena
    # port then verifies the bytes of every member against this manifest.
    files = paths
    if descriptor.id == "faultarena":
        root = paths["release"]
        if root.is_symlink() or not root.is_dir():
            raise ReviewError("release must be the original local release directory")
        files = {"release_manifest": root / "source.json"}
    hashes = {}
    for name, path in files.items():
        with _file(path).open("rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    if hashes != identity:
        raise ReviewError("the input digests differ from the run")

    if descriptor.id == "faultarena":
        # The port also globs tools/toolslist. Unlisted tools must not enter this read.
        root = paths["release"].resolve()
        members = _record(files["release_manifest"])["files"]
        if not isinstance(members, dict):
            raise ReviewError("expected a mapping of release members")
        for name in members:
            _file(_release_path(root, name))
        tools = _release_path(root, "tools/toolslist")
        if any(path.relative_to(root).as_posix() not in members for path in tools.glob("*.json")):
            raise ReviewError("the release tool list is not bound to its manifest")
    return paths


def reference(folder: Path, run: dict, task: dict, row: dict, inputs: list[str]) -> dict | str:
    """Return only the reference answer of the selected case. Never write to the run."""
    if not inputs:
        raise ReviewError("provide the original local data using --input NAME=PATH")
    try:
        case = _episode(folder, run, task, row)
        dataset = run.get("dataset")
        if dataset not in ("faultarena", "industryasseteqa_pdm"):
            raise ReviewError("no local reference reader for this dataset")
        descriptor = discover()[dataset]
        if (run.get("kind") != descriptor.kind or run.get("code") != code_identity()
                or run.get("adapter_code") != descriptor.source_identity()):
            raise ReviewError("use the same runner and dataset adapter version that wrote the run")
        paths = _inputs(inputs, descriptor, run["inputs"])
        port = load_port(descriptor, paths)
        select_cases(port, run["subset"], run["case_ids"], None)
        if not _same(port.task(case, run["limits"]), task):
            raise ReviewError("the original dataset and the recorded task disagree")
        if port.identity() != run["inputs"]:
            raise ReviewError("the inputs changed during review")
        if dataset == "faultarena":
            answer = port.release.replay_case(case).get("final_answer")
            if (isinstance(answer, dict) and answer) or (isinstance(answer, str) and answer.strip()):
                return answer
        else:
            record = port.dataset.reference(case)
            answer = {key: record[key] for key in ("direct_answer", "reasoning_answer") if key in record}
            if answer and all(isinstance(text, str) and text.strip() for text in answer.values()):
                return answer
        raise ReviewError("no usable reference answer is recorded for this case")
    except ReviewError:
        raise
    except (OSError, ValueError, TypeError, LookupError, AttributeError, RecursionError, OverflowError):
        # The underlying exception can quote private identifiers, paths or input text.
        raise ReviewError("cannot verify the original run, local dataset and selected partition") from None
