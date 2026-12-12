"""The measured association of every component with every channel of an asset, from its recordings, printed as one JSON
object (CausalDiagnosis/docs/adding-a-dataset.md, section The asset file).

    python -m CausalDiagnosis.evaluation.result_tables.knowledge_correlations [--asset-id ID] [--facts PATH]

The asset file declares under knowledge.indicates the channels that indicate each component, from the source that
knowledge.association_source names, and holds no measured value, since such a value comes from the recordings. This program
measures how far the development recordings show the declared associations, by one rule for any asset whose evidence kind
loads its data file as recorded levels. The cycles are the stable cycles of the development combinations, the recorded
combinations outside the test set. Two of them are comparable for a component when they hold different levels of it and the
same level of every other component. The value of a component and a channel is the number of comparable pairs whose cycle at
the more degraded level has the larger plain statistic of the channel, less the number whose cycle there has the smaller one,
over the number of comparable pairs, which is Somers' D of the reading given the position of the level in the degradation
order of the component. It is 1 or -1 when the levels separate the readings completely and 0 when the readings show no
direction, and a component without a comparable pair has no value. The table holds every component and every channel, marks
the channels that knowledge.indicates declares, and gives each component its agreement: the share of the pairs of a declared
and an undeclared channel in which the declared channel has the larger absolute value, a tie counting one half. No value reads
the declaration, the program applies no threshold, and it writes no file. The counts are integers and each value is one
division, so the printed table is the same on every platform.
"""
import argparse
import collections
import json
import sys
from pathlib import Path

from CausalDiagnosis.datasets.dataset_loader import evidence_kinds as kinds
from CausalDiagnosis.datasets.dataset_loader import recordings as records
from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.splits import development_split as split
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import episode_config


def development_cycles(profile, cycles, blocks):
    """The stable cycles of the development combinations, the recorded combinations that starts_of_test_set does not return,
    the fault-free one included, in grid order and in recording order within a block. A split that the recordings do not
    admit raises its SplitRefused."""
    by_index = {cycle.index: cycle for cycle in cycles}
    test = set(split.starts_of_test_set(profile, list(blocks)))
    return [by_index[i] for combination in profile.combinations() if combination in blocks and combination not in test
            for i in blocks[combination]]


def pair_counts(readings, ranks):
    """(the pairs whose cycle of the higher rank has the larger reading less the pairs where it has the smaller one, the pairs
    of different ranks) over every pair of the cycles whose readings and ranks are given in one order. A pair of equal readings
    counts in the second number alone."""
    balance = comparable = 0
    for i in range(len(ranks)):
        for j in range(i):
            if ranks[i] != ranks[j]:
                high, low = (i, j) if ranks[i] > ranks[j] else (j, i)
                balance += (readings[high] > readings[low]) - (readings[high] < readings[low])
                comparable += 1
    return balance, comparable


def association(profile, cycles, component, channel):
    """(value, comparable pairs) of a component and a channel over the given cycles. The cycles are grouped by the levels of
    every other component, the counts of pair_counts are summed over the groups, and the value is the summed balance over the
    summed pairs, None when no pair is comparable. The reading of a cycle is the plain statistic of the channel, and its rank
    the position of the level of the component in the degradation order of the component."""
    k = profile.components.index(component)
    feature = records.feature_name(channel, profile.plain_statistic(), profile)
    order = profile.degradation[component]
    groups = collections.defaultdict(list)
    for cycle in cycles:
        groups[cycle.combo[:k] + cycle.combo[k + 1:]].append(cycle)
    balance = comparable = 0
    for group in groups.values():
        readings = [cycle.features[feature] for cycle in group]
        group_balance, group_pairs = pair_counts(readings, [order.index(cycle.combo[k]) for cycle in group])
        balance += group_balance
        comparable += group_pairs
    return (balance / comparable if comparable else None), comparable


def agreement(declared_values, undeclared_values):
    """The share of the pairs of a declared and an undeclared value in which the declared value is the larger, a tie counting
    one half, None when either side is empty. The values are the absolute values of the channels of one component."""
    if not declared_values or not undeclared_values:
        return None
    halves = sum(2 * (d > u) + (d == u) for d in declared_values for u in undeclared_values)
    return halves / (2 * len(declared_values) * len(undeclared_values))


def table(profile, cycles):
    """{component: {"comparable_pairs", "agreement", "channels": {channel: {"declared", "value"}}}} over the given cycles, the
    development cycles of the asset, every component and every channel in the order of the profile. A channel is declared for
    a component when knowledge.indicates lists the component under it, and only the agreement reads the flag."""
    indicates = profile.knowledge["indicates"]
    out = {}
    for component in profile.components:
        rows, pairs = {}, 0
        for channel in profile.channels:
            value, pairs = association(profile, cycles, component, channel)
            rows[channel] = {"declared": component in indicates.get(channel, ()), "value": value}
        sides = {flag: [abs(row["value"]) for row in rows.values() if row["declared"] is flag and row["value"] is not None]
                 for flag in (True, False)}
        out[component] = {"comparable_pairs": pairs, "agreement": agreement(sides[True], sides[False]), "channels": rows}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Print the measured association of every component with every channel of an asset, "
                                             "from the stable cycles of its development combinations.")
    ap.add_argument("--asset-id", default=None, help="a registered asset profile, the default asset when omitted")
    ap.add_argument("--facts", default=None, help="the data file of the asset (default: its environment variable or its release file)")
    args = ap.parse_args(argv)
    profile = get_profile(args.asset_id or episode_config.DEFAULT_ASSET, engine=False)
    kind = kinds.kind_of(profile.evidence_kind)
    if kind is None or kind.part("loader") is not records.load_recordings:
        raise SystemExit(f"{profile.asset_id} is an asset of the evidence kind {profile.evidence_kind}, and the table measures only an "
                         "asset whose evidence kind loads its data file as recorded levels")
    path = Path(args.facts) if args.facts else records.default_facts_path(profile)
    try:
        cycles, blocks = records.load_recordings(path, profile)
        development = development_cycles(profile, cycles, blocks)
    except (records.DataFileError, split.SplitRefused) as e:
        raise SystemExit(str(e)) from None
    components = table(profile, development)
    print(json.dumps({"asset_id": profile.asset_id, "statistic": profile.plain_statistic(),
                      "development_combinations": len({cycle.combo for cycle in development}),
                      "development_cycles": len(development), "components": components}, indent=1))
    for component, row in components.items():
        if row["comparable_pairs"] == 0:
            print(f"{component} has no value: no two development cycles hold different levels of {component} and the same level "
                  "of every other component", file=sys.stderr)


if __name__ == "__main__":
    main()
