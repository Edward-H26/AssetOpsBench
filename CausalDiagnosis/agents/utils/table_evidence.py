"""Immutable public evidence for mixed numeric, categorical and missing time-series values."""

import hashlib
import json
import math


def table_observation(columns, times, values, *, source, time_unit):
    """Describe exactly the served table; never infer normality or fill missing values.

    The identifier covers source, units, selected columns, times and values.
    Different selections remain separately citable, and identical reads keep an
    identifier. Coverage describes this read alone, not an asset's full history.
    """
    if not all(isinstance(item, str) and item.strip() for item in (source, time_unit)):
        raise ValueError("source and time_unit must be nonempty text")
    if not isinstance(columns, list) or not columns or not all(isinstance(c, str) and c.strip() for c in columns):
        raise ValueError("columns must be a nonempty list of names")
    if len(set(columns)) != len(columns):
        raise ValueError("column names must be unique")
    if not isinstance(times, list) or not times or not all(
            isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) for t in times):
        raise ValueError("times must be nonempty finite numbers")
    if any(left >= right for left, right in zip(times, times[1:])):
        raise ValueError("times must be unique and increasing")
    if not isinstance(values, list) or len(values) != len(times):
        raise ValueError("one value row is required per time")
    for row in values:
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValueError("each row must match columns")
        for value in row:
            if value is not None and not isinstance(value, (str, bool, int, float)):
                raise ValueError("values must be scalar numbers, text, booleans or null")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("nonfinite values must be explicitly represented as null")
    payload = {"source": source, "time_unit": time_unit, "columns": columns, "times": times, "values": values}
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return {"id": "evidence/table/" + hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "text": text, "series": source,
            "coverage": {"source": source, "time_unit": time_unit, "columns": list(columns),
                         "samples": len(times), "first": times[0], "last": times[-1],
                         "missing": {column: sum(row[i] is None for row in values) for i, column in enumerate(columns)}}}
