"""Deterministic descriptions and hypothesis checks over already served public evidence."""

import copy
import hashlib
import json
import math

from .table_evidence import table_observation


def _identity(kind, value):
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return f"analysis/{kind}/" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def summarize_table(observation):
    """Summarize observed values without filling gaps, thresholds or normality claims."""
    try:
        payload = json.loads(observation["text"])
        checked = table_observation(payload["columns"], payload["times"], payload["values"],
                                    source=payload["source"], time_unit=payload["time_unit"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("expected a valid immutable table observation") from error
    if checked["id"] != observation.get("id"):
        raise ValueError("evidence identifier does not match its table")
    columns = {}
    for position, column in enumerate(payload["columns"]):
        values = [row[position] for row in payload["values"]]
        served = [(t, value) for t, value in zip(payload["times"], values) if value is not None]
        kinds = {"numeric" if _numeric(value) else "boolean" if isinstance(value, bool) else "categorical"
                 for _, value in served}
        kind = next(iter(kinds)) if len(kinds) == 1 else "mixed" if kinds else "missing"
        result = {"kind": kind, "observed": len(served), "missing": len(values) - len(served),
                  "first": {"time": served[0][0], "value": served[0][1]} if served else None,
                  "last": {"time": served[-1][0], "value": served[-1][1]} if served else None}
        if kind == "numeric":
            delta = served[-1][1] - served[0][1] if len(served) >= 2 else None
            if isinstance(delta, float) and not math.isfinite(delta):
                delta = None
            result.update(minimum=min(value for _, value in served), maximum=max(value for _, value in served),
                          change=delta, change_basis="first and last observed values; no imputation")
        if kind in ("boolean", "categorical"):
            adjacent = [(left, right) for left, right in zip(values, values[1:]) if left is not None and right is not None]
            result.update(transitions=sum(left != right for left, right in adjacent) if adjacent else None,
                          adjacent_observed_pairs=len(adjacent))
        columns[column] = result
    result = {"evidence_id": checked["id"], "coverage": copy.deepcopy(checked["coverage"]),
              "times": copy.deepcopy(payload["times"]), "columns": columns}
    return {"id": _identity("summary", result), **result}


OPERATORS = {"eq": lambda a, b: a == b, "ne": lambda a, b: a != b,
             "lt": lambda a, b: a < b, "le": lambda a, b: a <= b,
             "gt": lambda a, b: a > b, "ge": lambda a, b: a >= b}
METRICS = frozenset(("minimum", "maximum", "change", "first", "last", "observed", "missing", "transitions"))


def assess_hypotheses(summaries, hypotheses):
    """Check caller-supplied predictions, not causes or private reference labels.

    Each claim identifies its exact evidence and field. Missing or unavailable
    metrics remain undetermined. All thresholds come from the caller, never
    from fault labels or an invented reference range.
    """
    if not isinstance(hypotheses, list) or not hypotheses:
        raise ValueError("hypotheses must be a nonempty list")
    results, identifiers = [], set()
    for hypothesis in hypotheses:
        if not isinstance(hypothesis, dict) or set(hypothesis) != {"candidate_id", "claims"}:
            raise ValueError("each hypothesis requires candidate_id and claims")
        identifier, claims = hypothesis["candidate_id"], hypothesis["claims"]
        if not isinstance(identifier, str) or not identifier.strip() or identifier in identifiers:
            raise ValueError("candidate_id must be nonempty and unique")
        identifiers.add(identifier)
        if not isinstance(claims, list) or not claims:
            raise ValueError("each hypothesis needs at least one claim")
        checks = []
        for claim in claims:
            if not isinstance(claim, dict) or set(claim) != {"evidence_id", "field", "metric", "operator", "value"}:
                raise ValueError("each claim requires evidence_id, field, metric, operator and value")
            evidence, field, metric, operator, expected = (claim[key] for key in
                                                         ("evidence_id", "field", "metric", "operator", "value"))
            if not all(isinstance(key, str) and key for key in (evidence, field, metric, operator)):
                raise ValueError("claim selectors must be nonempty text")
            if evidence not in summaries or field not in summaries[evidence]["columns"]:
                raise ValueError("claim must cite an already read evidence identifier and field")
            if metric not in METRICS or operator not in OPERATORS:
                raise ValueError("unknown metric or comparison operator")
            if not isinstance(expected, (str, bool, int, float)) or isinstance(expected, float) and not math.isfinite(expected):
                raise ValueError("claim value must be finite numeric, Boolean or categorical")
            column = summaries[evidence]["columns"][field]
            actual = column.get(metric)
            if metric in ("first", "last") and actual is not None:
                actual = actual["value"]
            if actual is None:
                verdict = "undetermined"
            else:
                numeric = _numeric(actual) and _numeric(expected)
                if not numeric and (type(actual) is not type(expected) or operator not in ("eq", "ne")):
                    raise ValueError("ordered comparisons need numbers; equality needs compatible scalar types")
                verdict = "consistent" if OPERATORS[operator](actual, expected) else "contradicted"
            checks.append({**copy.deepcopy(claim), "actual": actual, "verdict": verdict})
        verdict = ("contradicted" if any(row["verdict"] == "contradicted" for row in checks) else
                   "consistent" if all(row["verdict"] == "consistent" for row in checks) else "undetermined")
        results.append({"candidate_id": identifier, "verdict": verdict, "checks": checks})
    result = {"hypotheses": results, "meaning": "consistency of supplied predictions, not diagnosis correctness"}
    return {"id": _identity("hypotheses", result), **result}
