"""The driver plays of the work order progress on the AssetOpsBench rows (CausalDiagnosis/docs/designs/waits-and-notices.md,
section 4.14): the presets they play, the checks every play shares, the record that each played episode leaves for the comparison
of two trees, and that comparison.

Each of the three designs plays, with and without the CausalDiagnosis MCP, every preset of play_presets and the base preset. Where
the environment variable RECORDS_VARIABLE names a folder, every played episode writes there, under
<design>/<with_mcp|without_mcp>/<preset>/<episode>/, its model requests in call order, each the fields of REQUEST_FIELDS that the
record of the call holds (requests.json), its verdict (verdict.json) and its hidden log (log.json), and each case a case.json that
lists its episodes. Two such folders, each written by the same plays on one tree, are compared by

    python -m CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.work_order_progress_plays BEFORE AFTER

which prints every difference and exits 0 only when both folders hold every case of the designs and presets, the same episodes in
each case, requests equal byte for byte in each episode of the base preset and an equal verdict and hidden log in each episode of
every preset.
The requests on the presets with a clock are recorded and not compared, since the progress of the work orders reaches them."""
import json
import math
import os
import sys
from pathlib import Path

from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.splits.development_split import development_starts, starts_of_test_set
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.clock.wall_clock import charges_wall_seconds
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.layers import LADDER
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.layers.layer_2_real_time import THINKING_MODES
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_world
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import HIDDEN
from CausalDiagnosis.experiments.run_verification.invariant_digests import preset, presets
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_layer import ROWS
from CausalDiagnosis.utils.json_files import read_json

RECORDS_VARIABLE = "WORK_ORDER_PLAY_RECORDS"  # the folder that the plays write their records to; unset, they write none
DESIGNS = ("agent_as_tool", "plan_execute", "causal")  # the three designs, by the --agent of the driver that plays each
MCP_FOLDERS = {True: "with_mcp", False: "without_mcp"}
BASE_PRESET = LADDER[0]  # the preset of the first row of the ladder, the row without a clock
# the request of a model call in the record of the driver (llm_calls.json): the fields that the text completion route of the ports
# writes before it sends the call (Agent_As_Tool_Paper/text_completion_route.CompletionRoute.generate), of which the recording
# backend of the CausalDiagnosis agent writes the prompt alone; the wall times, the day of the call and the reply side stay out
REQUEST_FIELDS = ("agent", "kind", "prompt", "stop", "max_tokens", "temperature", "model")
CASE_FILE = "case.json"
REQUESTS = "requests.json"
OUTCOME_FILES = ("verdict.json", "log.json")  # the files of the record of an episode compared on every preset
CREATED = "work_order_created"  # the event of the hidden log that an accepted order logs


def charges_thinking(config):
    """Whether the clock of the configuration charges thinking that a script fixes: a thinking mode that does not charge the wall
    seconds between two calls, which the load of the machine moves."""
    return config.clock_mode in THINKING_MODES and not charges_wall_seconds(config)


def play_presets():
    """The presets with a clock on which the plays show the work order progress: the row has a clock, the clock charges thinking
    that a script fixes, every component's order stays open past its own call (a lead time and a repair downtime that are not
    both zero), no failure can end an episode before its script does, and no anchored scenario fixes the starts, so that the
    development split widens them."""
    found = []
    for name in presets():
        config = preset(name)
        durations = config.durations
        if (ROWS[layer_contract.row_of(config)].clock and charges_thinking(config) and not config.failure_on() and config.anchors is None
                and all(durations["lead_time"][c] + durations["repair_downtime"][c] > 0 for c in config.components)):
            found.append(name)
    return found


def all_presets():
    """The base preset and the presets of play_presets: every preset that the plays record."""
    return [BASE_PRESET, *play_presets()]


def think_tokens(config):
    """The generated tokens of one cycle of thinking on the clock of the configuration, and none where the clock charges no thinking
    that a script fixes, as on the base preset: seconds_per_token is None outside the generated_tokens mode."""
    return math.ceil(config.think_seconds_per_cycle / config.seconds_per_token) if charges_thinking(config) else 0


def played_start(ep_dir):
    """The start that an episode played, as the reset of its hidden log names it."""
    return tuple(next(e for e in read_json(Path(ep_dir) / HIDDEN / "log.json") if e["event"] == "reset")["hidden"])


def assert_development(config, starts):
    """Every start played is a development start of the asset of the configuration and none is a start of its test set."""
    _facts, _cycles, blocks = load_world(asset_id=config.asset_id)
    profile = get_profile(config.asset_id)
    development = set(development_starts(profile, set(blocks)))
    test = set(starts_of_test_set(profile, set(blocks)))
    played = set(starts)
    assert played and played <= development and not played & test, (sorted(played - development), sorted(played & test))


def assert_one_after_the_other(config, ep_dir, components):
    """The episode created an order on each of the components, in that order, and where the clock charges thinking the second
    carries the thinking before it and starts while the first is still open."""
    created = [e for e in read_json(Path(ep_dir) / HIDDEN / "log.json") if e["event"] == CREATED]
    assert [e["component"] for e in created] == list(components), created
    if charges_thinking(config):
        first, second = created
        assert second["think_cycles"] > 0 and second["t_start"] < first["expected_close_t"], (first, second)


def requests_of(ep_dir):
    """The model requests of an episode, in call order: of each call the fields of REQUEST_FIELDS that its record holds."""
    return [{field: call[field] for field in REQUEST_FIELDS if field in call} for call in read_json(Path(ep_dir) / "llm_calls.json")]


def record(design, mcp, name, ep_dirs):
    """Write the records of the episodes of a case under the folder that RECORDS_VARIABLE names: for each episode folder its
    model requests (requests_of), its verdict and its hidden log, and the case file. Returns the folder of the case, or None
    when the variable is unset, which writes nothing."""
    root = os.environ.get(RECORDS_VARIABLE)
    if not root:
        return None
    case = Path(root) / design / MCP_FOLDERS[mcp] / name
    for ep_dir in map(Path, ep_dirs):
        folder = case / ep_dir.name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / REQUESTS).write_text(json.dumps(requests_of(ep_dir), indent=1), encoding="utf-8")
        for file in OUTCOME_FILES:
            (folder / file).write_bytes((ep_dir / HIDDEN / file).read_bytes())
    case.mkdir(parents=True, exist_ok=True)
    (case / CASE_FILE).write_text(json.dumps({"design": design, "mcp": mcp, "preset": name, "episodes": [Path(d).name for d in ep_dirs]}),
                                  encoding="utf-8")
    return case


def cases(root):
    """{(design, with the MCP, preset): [the folders of the case]} of a folder of records at any depth, so that a fetched run whose
    drivers each wrote their own folder is read whole; a case folder sits under its design and MCP folder."""
    found = {}
    for path in sorted(Path(root).rglob(CASE_FILE)):
        if path.parts[-4] in DESIGNS and path.parts[-3] in MCP_FOLDERS.values():
            case = read_json(path)
            found.setdefault((case["design"], case["mcp"], case["preset"]), []).append(path.parent)
    return found


def expected_cases():
    """Every case that the plays record: each design, with and without the MCP, on each preset of all_presets."""
    return {(design, mcp, name) for design in DESIGNS for mcp in MCP_FOLDERS for name in all_presets()}


def _shown(value):
    text = json.dumps(value)
    return text if len(text) <= 120 else text[:117] + "..."


def first_difference(before, after, path="$"):
    """Where two JSON values first differ, as the path and the two values there, a string by the offset of its first differing
    character; None where they are equal."""
    if type(before) is not type(after):
        return f"{path}: {_shown(before)} before, {_shown(after)} after"
    if isinstance(before, dict):
        for key in sorted(set(before) | set(after)):
            if key not in before or key not in after:
                return f"{path}.{key}: only {'after' if key not in before else 'before'}"
            found = first_difference(before[key], after[key], f"{path}.{key}")
            if found is not None:
                return found
        return None
    if isinstance(before, list):
        for index, (old, new) in enumerate(zip(before, after)):
            found = first_difference(old, new, f"{path}[{index}]")
            if found is not None:
                return found
        return None if len(before) == len(after) else f"{path}: {len(before)} items before, {len(after)} after"
    if isinstance(before, str) and before != after:
        at = next((i for i, (old, new) in enumerate(zip(before, after)) if old != new), min(len(before), len(after)))
        return f"{path} at character {at}: {_shown(before[at:at + 80])} before, {_shown(after[at:at + 80])} after"
    return None if before == after else f"{path}: {_shown(before)} before, {_shown(after)} after"


def file_difference(before, after, by_bytes):
    """Where two record files differ, None where they agree: the requests byte for byte, the verdict and the hidden log by their
    JSON values. Bytes that differ with equal values are a difference of the requests too."""
    if by_bytes and before.read_bytes() == after.read_bytes():
        return None
    found = first_difference(read_json(before), read_json(after))
    return "the bytes differ and the JSON values are equal" if found is None and by_bytes else found


def compare(before, after, expected):
    """(differences, episodes compared) of two folders of records: a line for an expected case that a folder lacks, for a case
    that is not expected, for a case that a folder holds more than once, for a case whose two folders list other episodes or none,
    and for each compared file of an episode that differs, with where it first differs: the requests on the base preset byte for
    byte, the verdict and the hidden log on every preset by their values. No difference, with at least one episode compared, means
    that the two trees played alike."""
    old, new = cases(before), cases(after)
    differences, compared = [] if expected else ["no case is expected"], 0
    for key in sorted(set(expected) | set(old) | set(new)):
        label = "/".join((key[0], MCP_FOLDERS[key[1]], key[2]))
        if key not in expected:
            differences.append(f"{label}: not a case of the plays")
        lacking = [side for side, found in (("before", old), ("after", new)) if key not in found]
        if lacking:
            differences.append(f"{label}: missing {' and '.join(lacking)}")
            continue
        repeated = [f"{len(found[key])} times {side}" for side, found in (("before", old), ("after", new)) if len(found[key]) > 1]
        if repeated:
            differences.append(f"{label}: found {' and '.join(repeated)}")
            continue
        (old_case,), (new_case,) = old[key], new[key]
        episodes = [read_json(case / CASE_FILE)["episodes"] for case in (old_case, new_case)]
        if episodes[0] != episodes[1] or not episodes[0]:
            differences.append(f"{label}: episodes {episodes[0]} before, {episodes[1]} after")
            continue
        files = (REQUESTS, *OUTCOME_FILES) if key[2] == BASE_PRESET else OUTCOME_FILES
        for episode in episodes[0]:
            compared += 1
            for file in files:
                found = file_difference(old_case / episode / file, new_case / episode / file, by_bytes=file == REQUESTS)
                if found is not None:
                    differences.append(f"{label}/{episode}/{file}: {found}")
    if not compared:
        differences.append("no episode was compared")
    return differences, compared


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print(__doc__)
        return 2
    expected = expected_cases()
    differences, compared = compare(Path(args[0]), Path(args[1]), expected)
    for line in differences:
        print("DIFFERENT", line)
    print(f"COMPARED {compared} episodes of {len(expected)} cases, {len(differences)} differences")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
