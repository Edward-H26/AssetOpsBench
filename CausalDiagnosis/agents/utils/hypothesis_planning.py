"""Plan distinguishing reads from explicit predictions, without inspecting readings."""

import copy
from itertools import combinations

from .evidence_analysis import METRICS, OPERATORS, _identity, _numeric, assess_hypotheses
from .table_evidence import table_observation


def disjoint(left, right):
    """Whether two scalar predicates on one metric provably cannot both hold."""
    a, b = left["value"], right["value"]
    op_a, op_b = left["operator"], right["operator"]
    numeric = _numeric(a) and _numeric(b)
    if not numeric and type(a) is not type(b):
        return False
    if isinstance(a, bool):
        a, op_a = (not a, "eq") if op_a == "ne" else (a, op_a)
        b, op_b = (not b, "eq") if op_b == "ne" else (b, op_b)
    if op_a == "eq":
        return not OPERATORS[op_b](a, b)
    if op_b == "eq":
        return not OPERATORS[op_a](b, a)
    if not numeric or "ne" in (op_a, op_b):
        return False
    lower, upper = (a, op_a), (b, op_b)
    if op_a in ("lt", "le"):
        lower, upper = upper, lower
    if lower[1] not in ("gt", "ge") or upper[1] not in ("lt", "le"):
        return False
    return lower[0] > upper[0] or lower[0] == upper[0] and (lower[1] == "gt" or upper[1] == "lt")


def plan_reads(hypotheses, available_fields, scope):
    """Rank fields by candidate pairs with disjoint supplied predictions.

    This is a logical separation count, not estimated information gain, fault
    probability or causal knowledge. Identical/overlapping predictions receive
    no separation credit. Scope fixes source, units and the exact time grid.
    """
    if not isinstance(hypotheses, list) or len(hypotheses) < 2:
        raise ValueError("at least two candidate hypotheses are required")
    if not isinstance(scope, dict) or set(scope) != {"source", "time_unit", "times"}:
        raise ValueError("scope requires source, time_unit and times")
    table_observation(["scope"], scope["times"], [[None] for _ in scope["times"]],
                      source=scope["source"], time_unit=scope["time_unit"])
    available = set(available_fields)
    seen = set()
    for candidate in hypotheses:
        if not isinstance(candidate, dict) or set(candidate) != {"candidate_id", "rationale", "claims"}:
            raise ValueError("candidate requires candidate_id, rationale and claims")
        identifier = candidate["candidate_id"]
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen:
            raise ValueError("candidate_id must be nonempty and unique")
        seen.add(identifier)
        if not isinstance(candidate["rationale"], str) or not candidate["rationale"].strip():
            raise ValueError("state why the candidate predicts its claimed measurements")
        claims = candidate["claims"]
        if not isinstance(claims, list) or not claims:
            raise ValueError("candidate needs nonempty claims")
        for claim in claims:
            if not isinstance(claim, dict) or set(claim) != {"field", "metric", "operator", "value"}:
                raise ValueError("prediction requires field, metric, operator and value")
            if not all(isinstance(claim[key], str) and claim[key] for key in ("field", "metric", "operator")):
                raise ValueError("prediction selectors must be nonempty text")
            if claim["field"] not in available or claim["metric"] not in METRICS or claim["operator"] not in OPERATORS:
                raise ValueError("prediction needs an available field and supported metric/operator")
            # Reuse the checker's scalar and structure validation without a reading.
            assess_hypotheses({"unread": {"columns": {claim["field"]: {}}}},
                              [{"candidate_id": identifier, "claims": [{"evidence_id": "unread", **claim}]}])
            if not _numeric(claim["value"]) and (claim["operator"] not in ("eq", "ne") or claim["metric"] not in ("first", "last")):
                raise ValueError("categorical/Boolean predictions require first/last and eq/ne")
        for left, right in combinations(claims, 2):
            if (left["field"], left["metric"]) == (right["field"], right["metric"]) and disjoint(left, right):
                raise ValueError("one candidate contains mutually exclusive predictions")
    fields, unresolved = {}, []
    for left, right in combinations(hypotheses, 2):
        pair = [left["candidate_id"], right["candidate_id"]]
        separating = {a["field"] for a in left["claims"] for b in right["claims"]
                      if (a["field"], a["metric"]) == (b["field"], b["metric"]) and disjoint(a, b)}
        if not separating:
            unresolved.append(pair)
        for field in sorted(separating):
            fields.setdefault(field, []).append(pair)
    ranked = [{"field": field, "separated_pairs": pairs, "pair_count": len(pairs)} for field, pairs in fields.items()]
    ranked.sort(key=lambda row: (-row["pair_count"], row["field"]))
    result = {"hypotheses": copy.deepcopy(hypotheses), "scope": copy.deepcopy(scope),
              "suggested_fields": ranked, "unseparated_pairs": unresolved,
              "meaning": "logical separation of supplied predictions, not information gain or diagnosis correctness"}
    return {"id": _identity("read_plan", result), **result}


def assess_plan(plan, summaries):
    """Bind registered predictions to evidence with the exact planned scope."""
    if _identity("read_plan", {key: value for key, value in plan.items() if key != "id"}) != plan.get("id"):
        raise ValueError("read plan changed after registration")
    scope = plan["scope"]
    eligible = {key: value for key, value in summaries.items()
                if value["coverage"]["source"] == scope["source"]
                and value["coverage"]["time_unit"] == scope["time_unit"] and value.get("times") == scope["times"]}
    results = []
    for candidate in plan["hypotheses"]:
        checks = []
        for claim in candidate["claims"]:
            evidence_id = next((key for key, value in eligible.items() if claim["field"] in value["columns"]), None)
            if evidence_id is None:
                checks.append({**copy.deepcopy(claim), "evidence_id": None, "actual": None, "verdict": "undetermined",
                               "reason": "planned field has not been read for the exact planned time grid"})
            else:
                checked = assess_hypotheses(eligible, [{"candidate_id": candidate["candidate_id"],
                                                      "claims": [{"evidence_id": evidence_id, **claim}]}])
                checks.extend(checked["hypotheses"][0]["checks"])
        verdict = ("contradicted" if any(row["verdict"] == "contradicted" for row in checks) else
                   "consistent" if all(row["verdict"] == "consistent" for row in checks) else "undetermined")
        results.append({"candidate_id": candidate["candidate_id"], "rationale": candidate["rationale"],
                        "verdict": verdict, "checks": checks})
    result = {"plan_id": plan["id"], "hypotheses": results, "meaning": "registered prediction checks, not root-cause verification"}
    return {"id": _identity("planned_checks", result), **result}
