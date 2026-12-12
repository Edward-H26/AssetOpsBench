"""The measured association of every component with every channel (CausalDiagnosis/evaluation/result_tables/knowledge_correlations.py,
CausalDiagnosis/docs/adding-a-dataset.md, section The asset file), on recordings that write_recordings generates for the tiny asset
over two seeds and two fault rules, so that no test depends on one data file. The generator moves the mean of a channel by the
rank of each component that the channel indicates, so the declaration of the tiny asset names exactly the pairs with an effect.
A test asserts a relation, or a value that the formula gives by construction (-1, 0, one half, 1), and none asserts a value read
from a run. scipy.stats.somersd is the independent reference of the statistic. The command on hyd_1 and the reference on its
recordings need its data file."""
import copy
import dataclasses
import itertools
import json
import math
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
from scipy.stats import somersd

from CausalDiagnosis.datasets.dataset_loader import profile_registry as registry
from CausalDiagnosis.datasets.dataset_loader import recordings as records
from CausalDiagnosis.datasets.dataset_loader.profile_data import AssetProfile
from CausalDiagnosis.datasets.splits import development_split as split
from CausalDiagnosis.datasets.tests import conftest
from CausalDiagnosis.evaluation.result_tables import knowledge_correlations as measure
from CausalDiagnosis.utils.paths import ROOT, SRC

SEEDS = (0, 1)
# the fault rule of the tiny asset, and a wider one under which a component can show one level in every group of equal other
# levels of the development set
OWN_RULE, WIDE_RULE = None, {"min_faulty": 1, "max_faulty": 2}
WORLDS = [(seed, rule) for seed in SEEDS for rule in (OWN_RULE, WIDE_RULE)]
# a child process that serves an asset file under its asset id and runs the command, so that two processes can be compared
CHILD = ("import json, sys\n"
         "from CausalDiagnosis.datasets.dataset_loader.profile_data import AssetProfile\n"
         "from CausalDiagnosis.datasets.dataset_loader.profile_registry import register_profile\n"
         "from CausalDiagnosis.evaluation.result_tables import knowledge_correlations\n"
         "with open(sys.argv[1], encoding='utf-8') as f:\n"
         "    register_profile(AssetProfile.from_json(json.load(f), sys.argv[1]))\n"
         "knowledge_correlations.main(sys.argv[2:])\n")


def _profile(tiny_data, rule=OWN_RULE):
    data = copy.deepcopy(tiny_data)
    if rule is not None:
        data["sampler"]["fault_rule"] = rule
    return AssetProfile.from_json(data, "tiny asset")


@pytest.fixture(params=WORLDS, ids=[f"seed{seed}-{'own' if rule is None else 'wide'}_rule" for seed, rule in WORLDS])
def world(request, tmp_path, tiny_data):
    """(profile, data file) of the tiny asset under one seed of the generator and one fault rule."""
    seed, rule = request.param
    profile = _profile(tiny_data, rule)
    return profile, conftest.write_recordings(tmp_path / "cycles.jsonl", profile, seed)


def _env():
    return {**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT), str(SRC))), "PYTHONDONTWRITEBYTECODE": "1"}


def _measured(profile, path):
    """The table of the command over the development cycles of a data file."""
    cycles, blocks = records.load_recordings(path, profile)
    return measure.table(profile, measure.development_cycles(profile, cycles, blocks))


def _values(measured):
    """{(component, channel): value} of a table."""
    return {(c, s): row["value"] for c, entry in measured.items() for s, row in entry["channels"].items()}


def _declared(measured):
    """The (component, channel) pairs that a table marks declared."""
    return {(c, s) for c, entry in measured.items() for s, row in entry["channels"].items() if row["declared"]}


def _plain(profile, channel):
    return records.feature_name(channel, profile.plain_statistic(), profile)


def _rank(profile, component, combination):
    return profile.degradation[component].index(combination[profile.components.index(component)])


def _rewritten(source, target, change):
    """A copy of a data file with every record passed through change(record), which edits it in place, in the order of the file."""
    lines = []
    for line in Path(source).read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        change(record)
        lines.append(json.dumps(record))
    Path(target).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return Path(target)


def _mapped(source, target, names, function):
    """A copy of a data file with function applied to every feature of the given names."""
    def change(record):
        for feature in record["features"]:
            if feature["name"] in names:
                feature["value"] = function(feature["value"])
    return _rewritten(source, target, change)


def _with_reading(source, target, name, reading):
    """A copy of a data file whose feature of the given name holds reading(record) in every record."""
    def change(record):
        for feature in record["features"]:
            if feature["name"] == name:
                feature["value"] = reading(record)
    return _rewritten(source, target, change)


def _development(profile, path):
    """{combination: the indices of its stable cycles} of the development combinations, read with the split of the fork and not
    with the command."""
    _cycles, blocks = records.load_recordings(path, profile)
    test = set(split.starts_of_test_set(profile, list(blocks)))
    return {combination: block for combination, block in blocks.items() if combination not in test}


def _comparable_pairs(profile, development, component):
    """The pairs of stable development cycles that hold different levels of the component and the same level of every other one."""
    k = profile.components.index(component)
    return sum(len(development[a]) * len(development[b]) for a, b in itertools.combinations(development, 2)
               if a[k] != b[k] and a[:k] + a[k + 1:] == b[:k] + b[k + 1:])


def _printed(capsys, profile, *argv):
    """(the printed JSON object, the standard error) of the command on a profile served under its asset id."""
    registry.register_profile(profile)
    try:
        measure.main(["--asset-id", profile.asset_id, *argv])
    finally:
        registry.unregister_profile(profile.asset_id)
    out = capsys.readouterr()
    return json.loads(out.out), out.err


def _equals_the_reference(profile, cycles):
    """Inside every group of equal other levels with two ranks or more, the count of pair_counts equals Somers' D of scipy with the
    rank as the independent variable, and the value of association equals the mean of the group values weighted by the
    comparable pairs of the groups. Where every reading of a group is equal, the reference is 0, the value of the formula when
    every comparable pair is tied in the reading, since scipy gives nan for a table of one column."""
    for component, channel in itertools.product(profile.components, profile.channels):
        k = profile.components.index(component)
        groups = {}
        for cycle in cycles:
            groups.setdefault(cycle.combo[:k] + cycle.combo[k + 1:], []).append(cycle)
        weighted = pairs = 0
        for group in groups.values():
            ranks = [_rank(profile, component, cycle.combo) for cycle in group]
            if len(set(ranks)) < 2:
                continue
            readings = [cycle.features[_plain(profile, channel)] for cycle in group]
            balance, count = measure.pair_counts(readings, ranks)
            reference = 0.0 if len(set(readings)) < 2 else somersd(ranks, readings).statistic
            assert balance / count == pytest.approx(reference)
            weighted += reference * count
            pairs += count
        value, comparable = measure.association(profile, cycles, component, channel)
        assert comparable == pairs
        assert value is None if pairs == 0 else value == pytest.approx(weighted / pairs)


def test_the_pairs_and_the_agreement_give_their_values_by_construction():
    assert measure.pair_counts([3, 5], [0, 1]) == (1, 1) and measure.pair_counts([5, 3], [0, 1]) == (-1, 1)
    assert measure.pair_counts([4, 4], [0, 1]) == (0, 1)  # equal readings count among the comparable pairs alone
    assert measure.pair_counts([4, 9], [1, 1]) == (0, 0)  # equal ranks are no comparable pair
    assert measure.agreement([1], [1]) == 1 / 2 and measure.agreement([1], [0]) == 1 and measure.agreement([0], [1]) == 0
    assert measure.agreement([], [1]) is None and measure.agreement([1], []) is None


def test_the_command_prints_every_component_and_channel_of_a_second_asset(capsys, world):
    """The main of the command on the tiny asset, an asset other than hyd_1, through the entry point that ships: one object with
    the asset, the plain statistic, the development counts and a row for every component and every channel, declared on exactly
    the pairs of knowledge.indicates, with the comparable pairs that the development combinations give and the table itself."""
    profile, path = world
    printed, _err = _printed(capsys, profile, "--facts", str(path))
    development = _development(profile, path)
    assert printed["asset_id"] == profile.asset_id and printed["statistic"] == profile.plain_statistic()
    assert printed["development_combinations"] == len(development)
    assert printed["development_cycles"] == sum(len(block) for block in development.values())
    assert list(printed["components"]) == list(profile.components)
    assert all(list(entry["channels"]) == list(profile.channels) for entry in printed["components"].values())
    assert _declared(printed["components"]) == {(c, s) for s, named in profile.knowledge["indicates"].items() for c in named}
    assert {c: entry["comparable_pairs"] for c, entry in printed["components"].items()} == \
        {c: _comparable_pairs(profile, development, c) for c in profile.components}
    assert printed["components"] == _measured(profile, path)


@conftest.needs_data
def test_the_command_on_hyd_1_prints_a_row_for_every_component_and_channel():
    profile = registry.get_profile("hyd_1", engine=False)
    done = subprocess.run([sys.executable, "-m", "CausalDiagnosis", "evaluation", "knowledge-correlations", "--asset-id", profile.asset_id],
                          cwd=ROOT, env=_env(), capture_output=True, text=True, check=False, timeout=600)
    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    assert [(c, s) for c, entry in printed["components"].items() for s in entry["channels"]] == \
        list(itertools.product(profile.components, profile.channels))
    assert _declared(printed["components"]) == {(c, s) for s, named in profile.knowledge["indicates"].items() for c in named}
    assert all(isinstance(entry["comparable_pairs"], int) and "agreement" in entry for entry in printed["components"].values())


def test_the_cycles_of_the_test_combinations_change_no_value(world, tmp_path):
    profile, path = world
    test = set(split.starts_of_test_set(profile, list(records.load_recordings(path, profile)[1])))
    rng = random.Random(0)

    def noise(record):
        if records.combo_of(record["labels"], profile) in test:
            for feature in record["features"]:
                feature["value"] = rng.gauss(0, 1)

    assert test and _measured(profile, _rewritten(path, tmp_path / "noisy.jsonl", noise)) == _measured(profile, path)


def test_the_unstable_cycles_change_no_value(world, tmp_path):
    profile, path = world
    stable, rng, changed = profile.records["stable_flag_stable"], random.Random(0), []

    def noise(record):
        if record["labels"]["stable_flag"] != stable:
            changed.append(record["cycle_index"])
            for feature in record["features"]:
                feature["value"] = rng.gauss(0, 1)

    assert _measured(profile, _rewritten(path, tmp_path / "noisy.jsonl", noise)) == _measured(profile, path) and changed


@pytest.mark.parametrize("function", [lambda v: 4 * v, lambda v: math.exp(v / 50)], ids=["times_4", "exponential"])
def test_a_strictly_increasing_map_of_the_readings_changes_no_value(world, tmp_path, function):
    """The values read the order of the readings alone. Both maps keep every distinct reading of the fixture distinct, the factor 4
    exactly in floating point."""
    profile, path = world
    names = {_plain(profile, channel) for channel in profile.channels}
    assert _measured(profile, _mapped(path, tmp_path / "mapped.jsonl", names, function)) == _measured(profile, path)


def test_a_negated_channel_and_a_reversed_degradation_order_flip_the_sign_of_their_values(world, tmp_path):
    profile, path = world
    before = _measured(profile, path)

    def flipped(after, flips):
        """Whether the table after a change holds the values of the table before with the sign of the pairs of flips turned, and
        the same agreement."""
        for component, entry in after.items():
            assert entry["agreement"] == before[component]["agreement"]
            for channel, row in entry["channels"].items():
                old = before[component]["channels"][channel]["value"]
                assert row["value"] == (-old if old is not None and (component, channel) in flips else old)

    for channel in profile.channels:
        negated = _measured(profile, _mapped(path, tmp_path / f"{channel}.jsonl", {_plain(profile, channel)}, lambda v: -v))
        flipped(negated, {(c, channel) for c in profile.components})
    for component in profile.components:
        # a profile built past the validation, whose order no longer starts at the healthy level; the split reads the healthy
        # levels and the fault rule, so the development cycles stay the same
        reversed_order = dataclasses.replace(profile, degradation={**profile.degradation, component: profile.degradation[component][::-1]})
        flipped(_measured(reversed_order, path), {(component, s) for s in profile.channels})


def test_the_order_of_the_records_in_the_file_changes_no_value(world, tmp_path):
    profile, path = world
    lines = path.read_text(encoding="utf-8").splitlines()
    random.Random(0).shuffle(lines)
    shuffled = tmp_path / "shuffled.jsonl"
    shuffled.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert _measured(profile, shuffled) == _measured(profile, path)


def test_every_value_lies_between_minus_one_and_one_and_every_agreement_between_zero_and_one(world):
    measured = _measured(*world)
    values = [v for v in _values(measured).values() if v is not None]
    assert values and all(-1 <= v <= 1 for v in values)
    assert all(0 <= entry["agreement"] <= 1 for entry in measured.values() if entry["agreement"] is not None)


def test_a_reading_that_follows_the_rank_gives_one_a_constant_reading_zero_and_the_generated_pairs_rank_first(world, tmp_path):
    """A channel equal to the rank of a component plus an offset that rises with the cycle and stays below one step gives exactly
    1 for that component, and a constant channel exactly 0 for every component with comparable pairs. On the generated recordings
    every declared pair, the pairs with a generated effect, has a larger absolute value than every other pair of its component,
    so the agreement with the declaration that generated them is 1."""
    profile, path = world
    measured = _measured(profile, path)
    with_pairs = [c for c in profile.components if measured[c]["comparable_pairs"]]
    assert with_pairs
    for component in with_pairs:
        rows = measured[component]["channels"].values()
        assert min(abs(r["value"]) for r in rows if r["declared"]) > max(abs(r["value"]) for r in rows if not r["declared"])
        assert measured[component]["agreement"] == 1
    channel = next(iter(profile.channels))
    records_in_file = len(path.read_text(encoding="utf-8").splitlines())
    for component in with_pairs:
        def follows(record, component=component):
            return _rank(profile, component, records.combo_of(record["labels"], profile)) + record["cycle_index"] / (2 * records_in_file)
        followed = _measured(profile, _with_reading(path, tmp_path / f"{component}.jsonl", _plain(profile, channel), follows))
        assert followed[component]["channels"][channel]["value"] == 1
    constant = _measured(profile, _with_reading(path, tmp_path / "constant.jsonl", _plain(profile, channel), lambda _record: 1.0))
    assert all(constant[c]["channels"][channel]["value"] == (0 if constant[c]["comparable_pairs"] else None) for c in profile.components)


def test_the_values_do_not_read_the_declaration_and_a_wrong_declaration_lowers_the_agreement(world):
    """The same recordings under another knowledge.indicates give equal values, and only the flags and the agreement differ. The
    other declaration moves one component from a channel that it moves to one that it does not move, so the agreement of that
    component falls below 1."""
    profile, path = world
    measured = _measured(profile, path)
    indicates = profile.knowledge["indicates"]
    component = next(c for c in profile.components if measured[c]["comparable_pairs"])
    shown = next(s for s in profile.channels if component in indicates.get(s, ()))
    hidden = next(s for s in profile.channels if component not in indicates.get(s, ()))
    wrong = {}
    for channel in profile.channels:
        named = [c for c in indicates.get(channel, ()) if (channel, c) != (shown, component)] + ([component] if channel == hidden else [])
        if named:
            wrong[channel] = named
    data = profile.to_json()
    data["knowledge"]["indicates"] = wrong
    other = _measured(AssetProfile.from_json(data, "tiny asset, another declaration"), path)
    assert _values(other) == _values(measured)
    assert _declared(other) ^ _declared(measured) == {(component, shown), (component, hidden)}
    assert other[component]["agreement"] < measured[component]["agreement"] == 1


def test_the_reading_is_the_plain_statistic(world, tmp_path):
    """With the served statistics in the other order the values are those of a file whose plain statistic holds the statistic
    that now comes first."""
    profile, path = world
    served = profile.statistics["served"]
    assert len(served) > 1
    data = profile.to_json()
    data["statistics"]["served"] = served[::-1]
    other = AssetProfile.from_json(data, "tiny asset, served statistics reversed")

    def swapped(record):
        features = {feature["name"]: feature for feature in record["features"]}
        for channel in profile.channels:
            features[_plain(profile, channel)]["value"] = features[_plain(other, channel)]["value"]

    read = _values(_measured(other, path))
    assert read == _values(_measured(profile, _rewritten(path, tmp_path / "swapped.jsonl", swapped)))
    assert read != _values(_measured(profile, path))


@pytest.mark.parametrize("seed", SEEDS)
def test_a_component_without_a_comparable_pair_has_no_value_and_is_named(capsys, tmp_path, tiny_data, seed):
    """Under a fault rule that leaves a component one level in every group of equal other levels, that component has no value
    on any channel and no agreement, and the command names it on the standard error, while the others keep their values."""
    profile = _profile(tiny_data, WIDE_RULE)
    path = conftest.write_recordings(tmp_path / "cycles.jsonl", profile, seed)
    printed, err = _printed(capsys, profile, "--facts", str(path))
    development = _development(profile, path)
    without = {c for c in profile.components if _comparable_pairs(profile, development, c) == 0}
    assert without and without != set(profile.components)
    assert {line.split(" ", 1)[0] for line in err.splitlines()} == without
    for component, entry in printed["components"].items():
        empty = component in without
        assert all((row["value"] is None) == empty for row in entry["channels"].values())
        assert (entry["agreement"] is None) == empty and (entry["comparable_pairs"] == 0) == empty


def test_an_asset_of_another_evidence_kind_is_refused_by_the_name_of_its_kind(mounted_port):
    profile = registry.get_profile(conftest.PORT_ID, engine=False)
    with pytest.raises(SystemExit) as raised:
        measure.main(["--asset-id", conftest.PORT_ID])
    assert profile.evidence_kind in str(raised.value.code) and profile.asset_id in str(raised.value.code)


def test_a_refused_split_and_a_missing_data_file_end_the_command_with_their_own_messages(tmp_path, tiny_data):
    profile = _profile(tiny_data)
    component = profile.components[0]
    worst = profile.degradation[component][-1]
    kept = [line for line in conftest.write_recordings(tmp_path / "cycles.jsonl", profile).read_text(encoding="utf-8").splitlines()
            if records.combo_of(json.loads(line)["labels"], profile)[0] != worst]
    gap = tmp_path / "gap.jsonl"  # no record shows the worst level of the first component, so the split is refused
    gap.write_text("\n".join(kept) + "\n", encoding="utf-8")
    with pytest.raises(split.SplitRefused) as refused:
        split.starts_of_test_set(profile, list(records.load_recordings(gap, profile)[1]))
    absent = tmp_path / "absent.jsonl"
    with pytest.raises(records.DataFileError) as missing:
        records.load_recordings(absent, profile)
    registry.register_profile(profile)
    try:
        for facts, expected in ((gap, refused.value), (absent, missing.value)):
            with pytest.raises(SystemExit) as raised:
                measure.main(["--asset-id", profile.asset_id, "--facts", str(facts)])
            assert raised.value.code == str(expected)
    finally:
        registry.unregister_profile(profile.asset_id)


def test_every_group_value_equals_the_reference_of_scipy_and_the_value_their_weighted_mean(world):
    profile, path = world
    cycles, blocks = records.load_recordings(path, profile)
    _equals_the_reference(profile, measure.development_cycles(profile, cycles, blocks))


def test_a_channel_with_one_reading_in_every_record_gives_every_group_the_reference_zero(world, tmp_path):
    """The reference of a group whose readings are all equal, shown on recordings other than those of hyd_1: a copy of the data
    file whose first channel holds one reading in every record, so that every group of two ranks or more meets the branch of
    _equals_the_reference for a group of one reading, while every other channel is compared with scipy."""
    profile, path = world
    constant = _with_reading(path, tmp_path / "constant.jsonl", _plain(profile, next(iter(profile.channels))), lambda _record: 1.0)
    cycles, blocks = records.load_recordings(constant, profile)
    _equals_the_reference(profile, measure.development_cycles(profile, cycles, blocks))


@conftest.needs_data
def test_on_hyd_1_every_group_value_equals_the_reference_of_scipy():
    profile = registry.get_profile("hyd_1", engine=False)
    cycles, blocks = records.load_recordings(records.default_facts_path(profile), profile)
    _equals_the_reference(profile, measure.development_cycles(profile, cycles, blocks))


def test_two_runs_of_the_command_in_two_processes_print_the_same_bytes(tmp_path, tiny_data):
    profile = _profile(tiny_data)
    path = conftest.write_recordings(tmp_path / "cycles.jsonl", profile)
    asset = tmp_path / "asset.json"
    asset.write_text(json.dumps(profile.to_json()), encoding="utf-8")
    runs = [subprocess.run([sys.executable, "-c", CHILD, str(asset), "--asset-id", profile.asset_id, "--facts", str(path)], cwd=ROOT,
                           env={**_env(), "PYTHONHASHSEED": str(seed)}, capture_output=True, check=False, timeout=300) for seed in SEEDS]
    assert all(run.returncode == 0 for run in runs), runs[0].stderr
    assert runs[0].stdout and runs[0].stdout == runs[1].stdout
