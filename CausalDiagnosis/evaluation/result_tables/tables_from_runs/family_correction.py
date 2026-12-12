from CausalDiagnosis.utils.csv_rows import as_float
from CausalDiagnosis.evaluation.metrics.table_statistics import binomial_bar, holm
from CausalDiagnosis.evaluation.metrics.table_statistics import rounded as _r  # the one rounding rule of a table cell, which mcp_metrics shares
from . import cell_statistics, episode_selection


# the readings of a registered comparison, reversed when it holds in the other direction
READINGS = ("holds", "reversed", "does not hold", "not run", "uninformative")
RANDOM_POLICY = "random"  # the uniform random reference policy of design.REFERENCE_POLICIES, whose passes on the same episodes are the floor of pass


def add_holm(rows, metric, alpha):
    """Holm over the p values of the primary metric of one table. A test that was not run, a row without a p value whose status says
    why (row_status), enters at p = 1, the registered counting.not_played; the other rows without a p value stay unmarked."""
    indexed = [(i, as_float(r.get(f"{metric}_p"))) for i, r in enumerate(rows)]
    tested = [(i, p) for i, p in indexed if p is not None]
    unrun = sum(1 for (_, p), r in zip(indexed, rows) if p is None and r.get("status"))
    corrected = holm([p for _, p in tested] + [1.0] * unrun, alpha) if tested or unrun else {"adjusted": [], "reject": []}
    for (i, _), adjusted, reject in zip(tested, corrected["adjusted"], corrected["reject"]):
        rows[i]["holm_p"] = _r(adjusted, 6)
        rows[i]["reject"] = reject
    return rows


def registered_size(ctx, family):
    """The registered number of tests of a family of the registered file."""
    return cell_statistics.registered_of(ctx)["families"][family]["size"]


def two_sided_reading(row, metric):
    """The reading of a two-sided registered test (READINGS without reversed): uninformative at the floor of its reference, not run
    without a decision, holds when Holm rejects, whose direction the sign of the difference gives (<metric>_sign), and does not
    hold otherwise."""
    difference = as_float(row.get(f"{metric}_diff"))
    row[f"{metric}_sign"] = "" if difference is None else "below zero" if difference < 0 else "above zero" if difference > 0 else "zero"
    if row.get("at_floor") is True:
        return "uninformative"
    decision = row.get(f"{metric}_reject")
    if decision in (None, "") or difference is None:
        return "not run"
    return "holds" if decision else "does not hold"


def holm_joint(parts, alpha, size=None):
    """Holm over the tests of several (rows, measures) parts as one family: every tested measure gets <measure>_holm_p and
    <measure>_reject, and every row the number of tests the family counted (family_tests). With a registered size the family has
    that many tests whatever is present, a test that was not run entering with a p value of one, so a missing row never makes the
    correction milder; a family with more tests than its size is refused. Parts let one family hold rows of different measures, as
    a group of primary that joins two families does (corrected_family)."""
    tested = [(row, m, as_float(row.get(f"{m}_p"))) for rows, measures in parts for row in rows for m in measures]
    tested = [(row, m, p) for row, m, p in tested if p is not None]
    if size is not None and len(tested) > size:
        raise ValueError(f"{len(tested)} tests in a family registered with {size}")
    padding = [1.0] * ((size or 0) - len(tested))
    corrected = holm([p for _, _, p in tested] + padding, alpha) if tested or padding else {"adjusted": [], "reject": []}
    for (row, m, _), adjusted, reject in zip(tested, corrected["adjusted"], corrected["reject"]):
        row[f"{m}_holm_p"], row[f"{m}_reject"] = _r(adjusted, 6), reject
    for rows, _ in parts:
        for row in rows:
            row["family_tests"] = len(tested) if size is None else size
    return parts


def holm_over(rows, measures, alpha, size=None):
    """Holm over the tests of measures on rows as one family, holm_joint with one part."""
    holm_joint([(rows, measures)], alpha, size)
    return rows


def reading(row, measures, signs=None):
    """The reading of a registered comparison (READINGS): uninformative when its reference is at the floor, not run while a test is
    missing, holds when every difference lies on the registered side of its measure (signs, +1 above zero by default, -1 below) and
    every Holm decision rejects, reversed when every difference lies on the other side and every decision rejects, and does not hold
    otherwise."""
    if row.get("at_floor") is True:
        return "uninformative"
    differences = [as_float(row.get(f"{m}_diff")) for m in measures]
    confirmed = [row.get(f"{m}_reject") for m in measures]
    if None in differences or any(c in (None, "") for c in confirmed):
        return "not run"
    sides = [d * (signs or {}).get(m, 1) for d, m in zip(differences, measures)]
    if all(confirmed) and all(s > 0 for s in sides):
        return "holds"
    if all(confirmed) and all(s < 0 for s in sides):
        return "reversed"
    return "does not hold"


def untested(row):
    """A row of a read below the fraction of record: no registered test and no Holm decision, so its p values, decisions and the
    counts of its family stay empty and its reading says not run."""
    for key in list(row):
        if key.endswith(("_p", "_holm_p", "_reject")) or key in ("family_tests", "holds", "reversed"):
            row[key] = ""
    if "reading" in row:
        row["reading"] = "not run"
    return row


def random_episodes(episodes):
    """The episodes of the uniform random reference policy that the floor of a comparison reads: played in the gym mode at the main
    level of every setting of its preset (episode_selection.at_main_levels), as POLICIES reads the reference policies. The policy
    plays the rig's action server whatever surface the row it is paired with plays, so the surface is no part of its start."""
    return [e for e in episodes if e.get("mode") == "gym" and e.get("agent") == RANDOM_POLICY and episode_selection.at_main_levels(e)]


def start_of(episode):
    """The start of an episode on its preset, on which an episode of a reference row meets its partner of the random policy: the
    config, the seed and the scenario."""
    return episode.get("config"), episode.get("seed"), episode.get("scenario_id") or ""


def floor_cells(reference, random, ctx=None):
    """The floor of a comparison: the reference's verified passes k of its n episodes and whether the row is at the floor, where the
    comparison is reported as uninformative. Each episode of the reference meets the episode of the uniform random reference policy
    on its start (random, random_episodes; start_of), so the passes of the random policy count over the same n episodes, once for
    every episode that a pooled row pools. The row is at the floor when k lies below the smallest count that an exact one-sided
    binomial test at the registered level separates from those passes (binomial_bar), and at every count when no count of n
    separates. An episode of the reference that the random policy did not play stops the table and names its start, since its
    floor is unknown. Empty without an episode."""
    played = cell_statistics.with_metric(reference, "pass")
    if not played:
        return {"reference_pass_k": 0, "reference_pass_n": 0, "at_floor": ""}
    partners = {start_of(e): e for e in random}
    missing = sorted({start_of(e) for e in played if start_of(e) not in partners}, key=str)
    if missing:
        rows = ", ".join(sorted({str(e.get("agent")) for e in played}))
        raise SystemExit(f"the floor of {rows} pairs each of its episodes with the episode of the random policy on the same start (config, seed, "
                         f"scenario), and {len(missing)} of its starts have none, the first {missing[0]}: play the reference policy {RANDOM_POLICY} on them "
                         "before the tables are built")
    k = int(sum(cell_statistics.value(e, "pass") for e in played))
    chance = int(sum(cell_statistics.value(partners[start_of(e)], "pass") or 0 for e in played))
    bar = binomial_bar(len(played), chance, cell_statistics.registered_of(ctx or {})["level"])
    return {"reference_pass_k": k, "reference_pass_n": len(played), "at_floor": bar is None or k < bar}
