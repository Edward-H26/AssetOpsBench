"""The guide tools of the AssetOpsBench rows without the CausalDiagnosis MCP, and the two rules that come with them.

On those rows the agents read the telemetry, yet they meet only bare numbers, the healthy normal ranges and the failure mode
names: nothing tells them what a level looks like or what is left to do. The task server then lists two more free reads:

- explain_situation() restates the goal, what the episode has done so far, the next step, every channel the agent has read in
  plain words (inside or outside its normal range and the parts it points to), the levels each part can take with the level
  whose typical reading is closest, and evidence identifiers the agent can cite;
- get_worked_examples() returns solved cases: the typical reading of every level of every part, and a few recorded conditions
  with their readings, their levels and the work orders that restore them.

Every number they show comes from the development conditions alone, the recorded combinations outside the test set of the
asset (CausalDiagnosis.datasets.splits.development_split), the same data the CausalDiagnosis MCP is fitted on, so neither
tool ever shows a recording of a condition an episode can start in. Neither holds a model of how the parts act together,
which only the MCP has.

The two rules: a diagnosis or a declaration must cite at least one reading the agent read in this episode, and finish waits
until a diagnosis or a declaration is recorded. Each refusal names what to do instead and counts as a step. The scoring does
not change.

enabled() switches all of it; CD_GUIDED_NO_MCP=0 turns it off, which gives the paper baseline of these rows again.
"""
import json
import os
import statistics

import numpy as np

from mcp.types import Tool, ToolAnnotations

from CausalDiagnosis.datasets.dataset_loader.evidence_source import band_field
from CausalDiagnosis.datasets.splits.development_split import starts_of_test_set

def enabled():
    """The switch, read at each call so that a test or a run can set CD_GUIDED_NO_MCP after the import."""
    return os.environ.get("CD_GUIDED_NO_MCP", "1") != "0"
HINT_SWITCH = "CD_NO_MCP_HINT"


def hint_enabled():
    """The switch of the classifier hint: explain_situation, whose most_likely_level names a level per part, and the rule that a
    diagnosis waits for it after the latest read. Off by default (CD_NO_MCP_HINT unset or 0), so a row without the MCP gets the
    reference table of get_worked_examples alone and compares its readings with it itself; CD_NO_MCP_HINT=1 adds the hint."""
    return os.environ.get(HINT_SWITCH, "0") == "1"


SITUATION_TOOL, EXAMPLES_TOOL = "explain_situation", "get_worked_examples"
GUIDE_TOOLS = (SITUATION_TOOL, EXAMPLES_TOOL)  # every guide tool a row may list; listed_guide_tools() gives those of the switches


def listed_guide_tools():
    """The guide tools a row without the MCP lists: the reference table, and the classifier hint where its switch is on."""
    return GUIDE_TOOLS if hint_enabled() else (EXAMPLES_TOOL,)
WORKED_CASES = 4  # the recorded conditions get_worked_examples shows, one per number of faulty parts where it can
CITED_IDS = 6  # the evidence identifiers explain_situation and a refusal list
SIGNIFICANT = 4  # the digits of every value the tools show


def guided(config):
    """Whether the episode of the meter configuration plays the guide tools and their rules: a row without the MCP."""
    episode = getattr(config, "episode", None)
    return enabled() and episode is not None and not episode.diagnostics_server


def _short(value):
    return float(f"{value:.{SIGNIFICANT}g}")


def descriptions(noun="rig"):
    return {
        SITUATION_TOOL: (f"Explain the current situation in plain words: the goal, what is done so far, the next step to take, every "
                         f"channel you have read with its value, its normal range and the parts it points to, the levels each part can "
                         f"take with the level whose typical reading is closest to yours, and evidence identifiers you can cite. Call it "
                         f"after reading the telemetry and whenever you are unsure what to do next. Free, takes no time."),
        EXAMPLES_TOOL: (f"Worked examples from past recorded conditions of this {noun}: the typical reading of every condition level of every "
                        "part, and solved cases with their readings, their correct levels and the work orders that restored them. Use "
                        "them to judge the levels of your readings before you submit a diagnosis. Free, takes no time."),
    }


def tool_definitions(noun="rig"):
    """The MCP definitions of the two guide tools, which take no argument."""
    worded = descriptions(noun)
    return [Tool(name=name, description=worded[name], inputSchema={"type": "object", "properties": {}},
                 annotations=ToolAnnotations(readOnlyHint=True)) for name in listed_guide_tools()]


# ----- the development data -----

LDA_RIDGE = 1e-6  # chosen by five-fold cross-validation over the development conditions alone


class Library:
    """What the guide tools show of an asset, from its development conditions alone: the typical reading of every level of
    every part on the channels that indicate the part, and the worked cases."""

    def __init__(self, engine):
        profile, source = engine.profile, engine.source
        self.profile = profile
        self.components = tuple(profile.components)
        self.channels = tuple(profile.channels)
        self.fields = {c: band_field(c, profile) for c in self.channels}  # channel -> engine field of the plain statistic
        recorded = [tuple(k) for k in engine.blocks]
        test = {tuple(k) for k in starts_of_test_set(profile, recorded)}
        self.development = sorted(k for k in recorded if k not in test)
        cap = getattr(source, "cap", None)
        rows = {}
        for key in self.development:
            indices = sorted(engine.blocks[key])[:cap] if cap else sorted(engine.blocks[key])
            rows[key] = [source.served_values(i, self.channels) for i in indices]
        self.rows = rows
        values = {f: [r[f] for rs in rows.values() for r in rs] for f in self.fields.values()}
        self.spread = {f: (statistics.pstdev(v) or 1.0) for f, v in values.items()}
        indicates = profile.knowledge["indicates"]
        self.indicating = {c: [s for s in self.channels if c in indicates.get(s, ())] for c in self.components}
        self.points_to = {s: list(indicates.get(s, ())) for s in self.channels}
        self.levels = {c: list(profile.levels[c]) for c in self.components}
        self.healthy = {c: profile.healthy[c] for c in self.components}
        self._fit_classifier(rows)
        self.typical = {}  # (component, level) -> {channel: median of the plain statistic}
        for i, c in enumerate(self.components):
            for level in self.levels[c]:
                chosen = [r for k, rs in rows.items() if k[i] == level for r in rs]
                if chosen:
                    self.typical[(c, level)] = {s: statistics.median(r[self.fields[s]] for r in chosen) for s in self.indicating[c]}

    def _fit_classifier(self, rows):
        """One linear discriminant per part over every served statistic of every channel: the mean of each level and the pooled
        covariance within the levels, on the standardized readings of the development conditions (LDA_RIDGE keeps it invertible)."""
        first = next(iter(rows.values()))[0]
        self.all_fields = sorted(f for f, v in first.items() if isinstance(v, (int, float)))
        keys = [k for k, rs in rows.items() for _ in rs]
        X = np.array([[r[f] for f in self.all_fields] for rs in rows.values() for r in rs], dtype=float)
        self._mu, self._sd = X.mean(0), X.std(0) + 1e-9
        Z = (X - self._mu) / self._sd
        self._centroids, self._covariance, self._inverses = {}, {}, {}
        for i, c in enumerate(self.components):
            labels = np.array([k[i] for k in keys])
            present = [level for level in self.levels_of(c) if (labels == level).any()]
            self._centroids[c] = {level: Z[labels == level].mean(0) for level in present}
            within = sum((Z[labels == level] - self._centroids[c][level]).T @ (Z[labels == level] - self._centroids[c][level])
                         for level in present) / len(Z)
            self._covariance[c] = within + LDA_RIDGE * np.eye(len(self.all_fields))

    def levels_of(self, component):
        return list(self.profile.levels[component])

    def likely_level(self, component, means):
        """The most likely level of the part from the read means (the part's discriminant on the fields that were read), with
        the number of fields it used; None where no field was read."""
        read = tuple(j for j, f in enumerate(self.all_fields) if f in means)
        if not read:
            return None, 0
        key = (component, read)
        if key not in self._inverses:
            self._inverses[key] = np.linalg.inv(self._covariance[component][np.ix_(read, read)])
        inverse = self._inverses[key]
        z = (np.array([means[self.all_fields[j]] for j in read]) - self._mu[list(read)]) / self._sd[list(read)]
        def distance(level):
            d = z - self._centroids[component][level][list(read)]
            return float(d @ inverse @ d)
        return min(self._centroids[component], key=distance), len(read)

    def cases(self):
        """Up to WORKED_CASES development conditions, the healthy one first where it is a development condition, then one with
        one, two and three faulty parts, each the first in grid order with a set of faulty parts not shown yet."""
        healthy = tuple(self.healthy[c] for c in self.components)
        def faulty(k):
            return tuple(c for c, level in zip(self.components, k) if level != self.healthy[c])
        chosen, seen = [], set()
        for wanted in range(len(self.components) + 1):
            for k in self.development:
                if len(faulty(k)) == wanted and faulty(k) not in seen:
                    chosen.append(k)
                    seen.add(faulty(k))
                    break
            if len(chosen) == WORKED_CASES:
                break
        return chosen, faulty


_LIBRARIES = {}


def library_of(engine):
    """The library of the engine's asset, built once per asset and world."""
    key = (engine.config.asset_id, id(engine.blocks))
    if key not in _LIBRARIES:
        _LIBRARIES[key] = Library(engine)
    return _LIBRARIES[key]


# ----- the readings an episode released -----

def released(observations):
    """{engine field: [values]} of every reading the agent read, in reading order, and {engine field: last cycle}."""
    values, last = {}, {}
    for o in observations:
        for field, value in o["values"].items():
            if isinstance(value, (int, float)):
                values.setdefault(field, []).append(value)
                last[field] = o["t"]
    return values, last


def agent_field(field, plain):
    """The record field an agent reads for an engine field: the bare field for the plain statistic."""
    return field.removesuffix(f"_{plain}")


def citable(observations, config, limit=CITED_IDS):
    """Evidence identifiers of readings the agent read, as it writes them, newest first, at most limit."""
    plain = config.statistics[0]
    ids = []
    for o in reversed(observations):
        for field in o["values"]:
            if field.endswith(f"_{plain}"):
                ident = f"obs/{config.timeline.timestamp(o['t'])}/{agent_field(field, plain)}"
                if ident not in ids:
                    ids.append(ident)
            if len(ids) >= limit:
                return ids
    return ids


def cites_a_reading(rewritten):
    """Whether evidence identifiers, as the layer rewrote them, cite a reading the agent read: obs/<n>/<field>."""
    for identifier in rewritten or ():
        parts = identifier.split("/", 2) if isinstance(identifier, str) else []
        if len(parts) == 3 and parts[0] == "obs" and parts[1].isdigit():
            return True
    return False


def evidence_refusal(observations, config):
    if not observations:
        return ("a diagnosis must cite at least one reading you read in this episode, and you have read none: read the telemetry "
                "with iot history first" + (f", then call {SITUATION_TOOL}" if hint_enabled() else ""))
    return ("a diagnosis must cite at least one reading you read in this episode, as obs/<timestamp>/<field> exactly as the row "
            f"shows them, for example {', '.join(citable(observations, config, 3))}" + (f"; {SITUATION_TOOL} lists more" if hint_enabled() else ""))


FINISH_REFUSAL = (f"finish waits for a diagnosis or a declaration of insufficient evidence: compare your readings with "
                  f"{EXAMPLES_TOOL}, submit_diagnosis with one level per part citing your readings, create the work orders, then finish; "
                  f"{SITUATION_TOOL} says what is left")


def finish_refusal():
    """FINISH_REFUSAL, without the pointer to explain_situation where the hint is off."""
    return FINISH_REFUSAL if hint_enabled() else FINISH_REFUSAL.rsplit(";", 1)[0]


SITUATION_REFUSAL = (f"submit_diagnosis waits for {SITUATION_TOOL} after your latest telemetry read: call it, check the "
                     "most_likely_level and the out-of-range channels of each part against the levels you chose, then submit")
ORDER_REFUSALS = 2  # the finishes refused for missing work orders, after which a finish ends the episode as the agent asks


def situation_after_last_read(engine):
    """Whether the agent called explain_situation after its latest telemetry read (the engine's read and aob_read entries)."""
    seen = False
    for entry in engine.log:
        if entry.get("event") == "read":
            seen = False
        elif entry.get("event") == "aob_read" and entry.get("tool") == SITUATION_TOOL:
            seen = True
    return seen


def ordered_components(engine):
    """The parts a work order of the episode named, open or already closed (the engine's work_order_created entries)."""
    return {e.get("component") for e in engine.public_events() if e.get("event") == "work_order_created"}


def missing_orders(engine):
    """The parts the recorded diagnosis puts below their healthy level that no work order names yet."""
    diagnosis = _recorded_diagnosis(engine)
    if not diagnosis:
        return []
    lib = library_of(engine)
    ordered = ordered_components(engine)
    return [c for c in lib.components if diagnosis.get(c) != lib.healthy[c] and c not in ordered]


def orders_refusal(engine, config):
    """The refusal of a finish whose diagnosis still lacks work orders, at most ORDER_REFUSALS times, else None."""
    missing = missing_orders(engine)
    refused = sum(1 for e in engine.log if e.get("event") == "aob_read" and e.get("tool") == "finish")
    if not missing or refused >= ORDER_REFUSALS:
        return None
    return ("finish waits for the work orders of your diagnosis: "
            + "; ".join(f"generate_work_order with asset_num {config.child_asset(c)}, site_id {config.site}, work_type CM" for c in missing)
            + ". Order nothing for a healthy part, then finish.")


# ----- the answers -----

def situation(engine, config, observations):
    """The answer of explain_situation."""
    lib = library_of(engine)
    plain = config.statistics[0]
    bands = engine.normal_ranges
    values, _last = released(observations)
    means = {f: statistics.mean(v[-5:]) for f, v in values.items()}  # the newest five readings of each field
    channels, out_of_range = [], {c: [] for c in lib.components}
    for s in lib.channels:
        field = lib.fields[s]
        if field not in means:
            continue
        band = bands.get(field)
        state = "inside"
        if band is not None and means[field] < band["low"]:
            state = "below"
        elif band is not None and means[field] > band["high"]:
            state = "above"
        name = agent_field(field, plain)
        row = {"field": name, "value": _short(means[field]), "state": f"{state} its normal range", "points_to": lib.points_to[s]}
        if band is not None:
            row["normal_range"] = [_short(band["low"]), _short(band["high"])]
        channels.append(row)
        if state != "inside":
            for c in lib.points_to[s]:
                out_of_range[c].append(name)
    parts = {}
    for c in lib.components:
        likely, used = lib.likely_level(c, means)
        part = {"levels": lib.levels[c], "healthy_level": lib.healthy[c], "child_asset": config.child_asset(c),
                "read_channels_out_of_range": out_of_range[c]}
        if likely is not None:
            part["most_likely_level"] = likely
        parts[c] = part
    fields_read = sum(1 for f in lib.all_fields if f in means)
    diagnosis = _recorded_diagnosis(engine)
    orders = [{"component": e.get("component"), "status": "created"} for e in engine.public_events() if e.get("event") == "work_order_created"]
    ordered = ordered_components(engine)
    done = {"telemetry_rows_read": len({o["t"] for o in observations}), "fields_read": len(means),
            "diagnosis": diagnosis, "declared_insufficient_evidence": bool(getattr(engine, "declared", False)),
            "work_orders": [{"component": o.get("component"), "status": o.get("status")} for o in orders],
            "steps_left": engine.envelope()["steps_left"]}
    return {"goal": (f"Find the condition level of each part ({', '.join(lib.components)}) from the telemetry, submit one diagnosis "
                     "citing the readings it rests on, create one work order (work_type CM) on the child asset of every part below its "
                     "healthy level and on no other part, then finish."),
            "done": done, "next_step": _next_step(lib, means, diagnosis, ordered, engine, config),
            "read_channels": channels, "parts": parts,
            "how_to_read_this": ("most_likely_level is the level whose past recorded conditions read most like your readings, over "
                                 f"the {fields_read} of {len(lib.all_fields)} reading fields you have read: read every sensor of the "
                                 "asset for the best estimate. It is right for most parts in most past conditions, least often for "
                                 f"the accumulator; check it against the out-of-range channels and {EXAMPLES_TOOL}."),
            "evidence_ids_you_can_cite": citable(observations, config)}


def _recorded_diagnosis(engine):
    for entry in reversed(engine.public_events()):
        if entry.get("event") == "submit_diagnosis":
            return entry.get("diagnosis")
    return None


def _next_step(lib, means, diagnosis, ordered, engine, config):
    if not means:
        return ("Read the telemetry: call iot history on the asset for the recorded rows, naming the sensors you need, then call "
                f"{SITUATION_TOOL} again.")
    if diagnosis is None and not getattr(engine, "declared", False):
        return (f"Compare your readings with {EXAMPLES_TOOL}, then call submit_diagnosis with one level per part from its list of levels "
                "and evidence_ids from evidence_ids_you_can_cite.")
    if diagnosis is not None:
        missing = [c for c in lib.components if diagnosis.get(c) != lib.healthy[c] and c not in ordered]
        if missing:
            return ("Create one work order per part you diagnosed below healthy and not yet ordered: "
                    + "; ".join(f"generate_work_order with asset_num {config.child_asset(c)}, site_id {config.site}, work_type CM"
                                for c in missing) + ". Order nothing for a healthy part.")
    return "Call finish with a summary of the diagnosis and the work orders."


def worked_examples(engine, config):
    """The answer of get_worked_examples."""
    lib = library_of(engine)
    plain = config.statistics[0]
    typical = {c: {str(level): {agent_field(lib.fields[s], plain): _short(v) for s, v in lib.typical[(c, level)].items()}
                   for level in lib.levels[c] if (c, level) in lib.typical}
               for c in lib.components}
    chosen, faulty = lib.cases()
    cases = []
    for k in chosen:
        rows = lib.rows[k][:5]
        reading = {agent_field(lib.fields[s], plain): _short(statistics.mean(r[lib.fields[s]] for r in rows)) for s in lib.channels}
        cases.append({"readings_mean_of_5_rows": reading,
                      "correct_diagnosis": dict(zip(lib.components, k)),
                      "work_orders_that_restored_it": [config.child_asset(c) for c in faulty(k)] or "none, every part was healthy"})
    return {"source": "past recorded conditions of this asset, none of them the condition of this episode",
            "healthy_levels": lib.healthy,
            "typical_reading_by_level": typical,
            "how_to_use": ("For each part, find the level whose typical reading is closest to your readings on that part's channels. "
                           "A part at its healthy level needs no work order. The cooler is told apart by the cooling efficiency and "
                           "the temperatures; the valve, pump and accumulator share pressure, flow and efficiency channels, so compare "
                           "all of them together and with the solved cases."),
            "solved_cases": cases}


def reply_text(answer):
    return json.dumps(answer, separators=(",", ":"), ensure_ascii=False)  # compact: the answers are long for a small model's context
