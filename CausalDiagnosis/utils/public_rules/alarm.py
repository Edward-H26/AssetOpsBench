"""Project a public alarm event or receipt into the change-summary format."""


def alarm_record(event):
    when = event.get("first_t", event.get("t", event.get("t_end")))
    row = {"channel": event["channel"], "first_t": when}
    for key in ("value", "direction", "severity", "trigger", "threshold", "evidence_id"):
        if key in event:
            row[key] = event[key]
    return row
