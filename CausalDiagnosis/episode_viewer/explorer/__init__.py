"""Modules of this package, one per line:

cli
data
declared_page
raw_download
recompute
review_reference
server
shots
"""
import json
import math

DECLARED_FORMAT = "declared_episode_run"


class ReviewError(ValueError):
    """A reason the review cannot identify this reference, safe to show at the command line."""


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ReviewError("duplicate key in a JSON record")
    return obj


def _finite(text):
    number = float(text)
    if not math.isfinite(number):
        raise ReviewError("nonfinite number in a JSON record")
    return number


def record_json(text):
    return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_finite, parse_float=_finite)


def served_run(folder):
    """Declared runs have a private offline page. Legacy runs may have no run.json at all."""
    if folder.is_symlink() or not folder.is_dir():
        return False
    record = folder / "run.json"
    if record.is_symlink():
        return False
    try:
        if not record.exists():
            return True
        if not record.is_file():
            return False
        run = record_json(record.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(run, dict) and run.get("format") != DECLARED_FORMAT


def served_episode(folder):
    """Only a played episode in its own folder, never a link to another run."""
    calls = folder / "trajectory.json"
    return not folder.is_symlink() and folder.is_dir() and not calls.is_symlink() and calls.is_file()
