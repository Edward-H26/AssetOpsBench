"""Local, offline review of an episode of a declared run.

Only read the files of the selected episode and its run index. The page contains private
evaluation material by default. Nothing in a record is interpreted as markup, a script
or a path to follow. Only a tool response can supply an inline raster image.
"""
import base64
import binascii
import hashlib
import json
from html import escape
from pathlib import Path

from CausalDiagnosis.utils import machine_paths

from . import DECLARED_FORMAT, record_json

END_KEYS = ("end", "end_reason", "error", "reason")
IMAGES = ("image/png", "image/jpeg", "image/gif", "image/webp")
# why an episode ended, in words, by the reason of the environment or by the end of the runner; another value is shown as it is
ENDS = {
    "submitted": "The agent submitted its answer.",
    "finish": "The runner finished.",
    "call_limit": "The limit of tool calls was reached.",
    "budget": "The budget could not pay the next call.",
    "public_precondition": "A call broke a stated safety requirement.",
    "episode_over": "The environment ended the episode.",
    "request_budget": "The limit of model requests was reached.",
    "unsupported": "The case was not played, since the run does not support it.",
    "cancelled": "The run was cancelled.",
    "error": "The run stopped on an error.",
}

STYLE = """
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
body { display: flex; flex-direction: column; background: #fff; color: #1d2529;
  font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
code, pre, .key, .value, .list-tool, .step-tool { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
header { flex: none; max-height: 30vh; overflow: auto; padding: 14px 20px; border-bottom: 1px solid #d5dcdf; }
h1 { margin: 0; font-size: 17px; overflow-wrap: anywhere; }
h2 { margin: 0; font-size: 17px; overflow-wrap: anywhere; }
h3 { margin: 18px 0 6px; font-size: 13px; color: #5a676e; }
p { margin: 0; }
.muted, .count { color: #5a676e; font-size: 13px; font-weight: 400; }
.question { margin-top: 6px; white-space: pre-wrap; overflow-wrap: anywhere; }
main { flex: 1; min-height: 0; display: flex; }
nav { flex: none; width: 280px; overflow: auto; border-right: 1px solid #d5dcdf; }
nav ol { list-style: none; margin: 0; padding: 0; }
.list-step { display: flex; gap: 10px; align-items: baseline; width: 100%; padding: 8px 14px; border: 0; background: none;
  color: inherit; font: inherit; text-align: left; cursor: pointer; }
.list-step:hover { background: #f3f6f7; }
.list-step[aria-current=true] { background: #dcebef; }
.list-step:focus-visible, summary:focus-visible { outline: 2px solid #0b6275; outline-offset: -2px; }
.list-number { flex: none; min-width: 1.6em; color: #5a676e; font-size: 13px; text-align: right; }
.list-tool { flex: 1; min-width: 0; font-size: 13px; overflow-wrap: anywhere; }
.list-error { flex: none; color: #8f1d14; font-size: 13px; font-weight: 600; }
.steps { flex: 1; min-width: 0; overflow: auto; padding: 16px 20px 24px; }
.scripted .step:not(.current) { display: none; }
.step + .step { margin-top: 28px; }
.scripted .step + .step { margin-top: 0; }
dl { margin: 0; display: grid; grid-template-columns: minmax(80px, max-content) minmax(0, 1fr); gap: 4px 16px; font-size: 13px; }
.key { max-width: 280px; color: #5a676e; overflow-wrap: anywhere; }
.value { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.value img { max-width: 100%; }
pre { margin: 0; font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere; }
.error { padding: 10px 12px; background: #fdeeec; color: #8f1d14; }
details { margin-top: 18px; }
summary { color: #0b6275; font-size: 13px; cursor: pointer; }
details pre { margin-top: 8px; }
footer { flex: none; max-height: 34vh; overflow: auto; display: flex; gap: 32px; padding: 12px 20px; background: #e9f2f4; }
footer h2 { margin-bottom: 4px; font-size: 13px; }
.answer { flex: 3; min-width: 0; }
.ending { flex: 2; min-width: 0; overflow-wrap: anywhere; }
.review { width: clamp(290px, 32vw, 520px); flex: none; padding: 16px; border-left: 1px solid #d5dcdf;
  background: #f7f9fa; overflow: auto; overflow-wrap: anywhere; }
footer .answer h2:not(:first-child) { margin-top: 10px; }
.review h2 { font-size: 15px; }
.review h3 { margin: 14px 0 4px; }
.review details { margin-top: 10px; }
.review pre { padding: 8px; background: #fff; border: 1px solid #dfe6e9; }
.private { color: #87350f; font-size: 13px; font-weight: 600; }
.review .metric { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px;
  padding: 6px 0; font-size: 13px; border-bottom: 1px solid #dfe6e9; }
.metric span { min-width: 0; }
.metric strong { white-space: pre-wrap; }
.review a { color: #0b6275; }
@media (max-width: 1050px) { nav { width: 188px; } .review { width: 260px; } }
@media (max-width: 800px) {
  body { height: auto; min-height: 100%; }
  header { max-height: none; }
  main { flex-direction: column; }
  .steps { flex: none; }
  .review { width: auto; border: 0; border-top: 1px solid #d5dcdf; }
  nav { width: auto; max-height: 26vh; border-right: 0; border-bottom: 1px solid #d5dcdf; }
  footer { position: sticky; bottom: 0; max-height: 28vh; flex-direction: column; gap: 10px; }
  dl { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .value { margin-bottom: 8px; }
}
"""

SCRIPT = """
(function () {
  var rows = Array.from(document.querySelectorAll(".list-step"));
  var steps = Array.from(document.querySelectorAll(".step"));
  var at = 0;
  function show(n) {
    if (n < 0 || n >= steps.length) return;
    at = n;
    steps.forEach(function (step, k) { step.classList.toggle("current", k === n); });
    rows.forEach(function (row, k) { row.setAttribute("aria-current", k === n ? "true" : "false"); });
    document.querySelector(".steps").scrollTop = 0;
    rows[n].scrollIntoView({ block: "nearest" });
  }
  document.body.classList.add("scripted");
  rows.forEach(function (row, k) { row.addEventListener("click", function () { show(k); }); });
  document.querySelectorAll("a[data-index]").forEach(function (link) {
    link.addEventListener("click", function (event) {
      event.preventDefault();
      var index = Number(link.dataset.index);
      show(index);
      rows[index].focus({ preventScroll: true });
      steps[index].scrollIntoView({ block: "nearest" });
    });
  });
  document.addEventListener("keydown", function (event) {
    if (event.target.closest(".review, footer, details")) return;
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    show(at + (event.key === "ArrowDown" ? 1 : -1));
    if (rows.indexOf(document.activeElement) >= 0) rows[at].focus();
  });
  show(0);
})();
"""


def _read(path, kind=dict):
    """Missing is different from unreadable. A broken new record must never select an older record."""
    if path.is_symlink():
        raise SystemExit(f"refusing a link for {path.name}")
    if not path.exists():
        return None
    if not path.is_file():
        raise SystemExit(f"expected a file for {path.name}")
    try:
        text = path.read_bytes().decode("utf-8")
        if kind is str:
            return text
        value = record_json(text)
    except (OSError, ValueError, RecursionError) as error:
        raise SystemExit(f"cannot read {path.name}") from error
    if not isinstance(value, kind):
        raise SystemExit(f"invalid record in {path.name}")
    return value


def _object(value):
    return value if isinstance(value, dict) else {}


def run_record(folder):
    return _read(Path(folder).parent / "run.json") or {}


def is_declared(folder):
    return run_record(folder).get("format") == DECLARED_FORMAT


def _agree(label, left, right):
    # A false value in a score or an argument is different from the number zero.
    if json.dumps(left, sort_keys=True) != json.dumps(right, sort_keys=True):
        raise SystemExit(f"the {label} records disagree")


def _task_identity(folder, run, row, task, played, calls):
    """Check the fields actually recorded. A tool can omit e.g. the runner's replay policy."""
    sources = [task]
    if "question" in played:
        question = played["question"]
        encoded = _parsed(question)
        sources.append(encoded if isinstance(encoded, dict) else {"question": question})
    for call in calls:
        if call["tool"] == "get_task":
            reply = _object(_parsed(call.get("response")))
            if not call.get("error") and not reply.get("refused"):
                sources.append(_object(reply.get("result")))
    fields = {}
    for source in sources:
        for key in ("question", "fact_id", "task_type", "initial_states", "limits", "replay_policy"):
            if key in source:
                if key in fields:
                    _agree("task", fields[key], source[key])
                else:
                    fields[key] = source[key]
    ids = [obj[key] for obj in (row, played, *sources) for key in ("case_id", "qa_id") if key in obj]
    if "case_ids" in run:
        cases = run["case_ids"]
        if not isinstance(cases, list):
            raise SystemExit("invalid case list in run.json")
        index = next((i for i in range(len(cases)) if folder.name == f"episode_{i:05d}"), None)
        if index is None:
            raise SystemExit("episode folder is missing from the run order")
        ids.append(cases[index])
    if any(not isinstance(item, str) or not item.strip() or item != ids[0] for item in ids):
        raise SystemExit("inconsistent case identifiers")
    return ids[0] if ids else folder.name, fields.get("question")


def _records(folder, run):
    rows = run.get("episodes", [])
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise SystemExit("invalid episodes in run.json")
    matches = [row for row in rows if row.get("folder") == folder.name]
    if len(matches) > 1:
        raise SystemExit("duplicate episode in run.json")
    recorded = matches[0] if matches else {}
    result = _read(folder / "result.json") or {}
    task = _read(folder / "task.json") or {}
    if result.get("folder", folder.name) != folder.name:
        raise SystemExit("result.json belongs to a different folder")
    for key in recorded.keys() & result.keys():
        _agree("run and result", recorded[key], result[key])
    row = {**recorded, **result}
    played = _read(folder / "episode.json") or {}
    for key in ("end", "error", "model_calls"):
        if key in row and key in played:
            _agree("episode and result", row[key], played[key])
    calls = _read(folder / "trajectory.json", list)
    if calls is not None and "trajectory" in played:
        _agree("trajectory", calls, played["trajectory"])
    if calls is None:
        if "trajectory" in played:
            calls = played["trajectory"]
        elif row.get("tool_calls") == 0 or row.get("end") == "unsupported":
            calls = []
        else:
            raise SystemExit("missing tool calls for this episode")
    if not isinstance(calls, list) or not all(isinstance(call, dict) and isinstance(call.get("tool"), str) for call in calls):
        raise SystemExit("invalid tool calls for this episode")
    if "tool_calls" in row and (type(row["tool_calls"]) is not int or row["tool_calls"] != len(calls)):
        raise SystemExit("the recorded number of tool calls disagrees with the trajectory")
    answer = _read(folder / "answer.txt", str)
    if answer is None:
        answer = played.get("answer")
    elif "answer" in played:
        _agree("answer", answer, played["answer"])
    return task, row, played, calls, answer


def _parsed(text):
    """The object or list that an answer holds as JSON, None for any other text."""
    if isinstance(text, str):
        try:
            text = json.loads(text)
        except (ValueError, RecursionError):
            return None
    return text if isinstance(text, (dict, list)) else None


def _json(value, indent=None):
    return json.dumps(value, ensure_ascii=False, indent=indent)


def _raster(value):
    if not isinstance(value, dict) or value.get("type") != "image" or value.get("mime_type") not in IMAGES:
        return False
    if not isinstance(value.get("data"), str):
        return False
    try:
        data = base64.b64decode(value["data"], validate=True)
    except (ValueError, binascii.Error):
        return False
    kind = value["mime_type"]
    if kind == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith({"image/jpeg": b"\xff\xd8\xff", "image/gif": (b"GIF87a", b"GIF89a"),
                            "image/png": b"\x89PNG\r\n\x1a\n"}[kind])


def _rows(value, name="", *, images=False):
    """(dotted key, HTML of the value) of every leaf of nested objects and lists; a list of plain values is one leaf."""
    if images and _raster(value):
        yield name, f'<img alt="Image that the tool returned" src="data:{value["mime_type"]};base64,{escape(value["data"])}">'
    elif isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _rows(item, f"{name}.{key}" if name else str(key), images=images)
    elif isinstance(value, list) and any(isinstance(item, (dict, list)) for item in value):
        for n, item in enumerate(value):
            yield from _rows(item, f"{name}.{n}" if name else str(n), images=images)
    else:
        yield name, escape(value if isinstance(value, str) else _json(value))


def _table(value, *, images=False):
    return "<dl>" + "".join(f'<dt class="key">{escape(key)}</dt><dd class="value">{shown}</dd>' for key, shown in _rows(value, images=images)) + "</dl>"


def _text(text, name="text"):
    """A text as it is. A browser drops a newline that follows the opening tag, so the tag brings its own."""
    return f'<pre class="{name}">\n{escape(text)}</pre>'


def _arguments(value):
    return _table(value) if isinstance(value, (dict, list)) and value else '<p class="muted">None</p>' if not value else _text(str(value))


def _response(value):
    if value is None or value == "":
        return '<p class="muted">Nothing returned</p>'
    parsed = _parsed(value)
    return _table(parsed, images=True) if parsed else _text(value if isinstance(value, str) else _json(value))


def _error_text(value):
    return machine_paths.shorten(value if isinstance(value, str) else _json(value))


def _accepted(call):
    """Whether the answer of a call accepts a submission, which the environment says in one of two ways."""
    if call.get("tool") not in ("submit_answer", "submit_diagnosis") or call.get("error") or call.get("guard"):
        return False
    answer = _object(_parsed(call.get("response")))
    result = _object(answer.get("result"))
    status = _object(answer.get("status"))
    if answer.get("refused") or answer.get("error") or result.get("refused") or result.get("accepted") is False:
        return False
    return result.get("accepted") is True or (status.get("over") is True and status.get("end_reason") == "submitted")


def _number(calls, n):
    step = calls[n].get("step")
    return n + 1 if step is None else step


def _answer(calls):
    """The fields of the accepted submission, or the sentence that none was accepted."""
    accepted = next((n for n in reversed(range(len(calls))) if _accepted(calls[n])), None)
    if accepted is not None:
        return _arguments(calls[accepted].get("tool_args"))
    tried = [str(_number(calls, n)) for n, call in enumerate(calls) if str(call.get("tool")).startswith("submit")]
    if tried:
        return f"<p>No answer was accepted. The agent last tried to submit at step {escape(tried[-1])}.</p>"
    return "<p>No answer was submitted.</p>"


def _ending(calls, row):
    """Why the episode ended: the reason of the environment in the last answer that says the episode is over, else the end that the
    runner recorded, then both as recorded."""
    statuses = [_object(_object(_parsed(call.get("response"))).get("status")) for call in calls]
    environment = next((status.get("end_reason") for status in reversed(statuses) if status.get("over")), None)
    if environment is None and row.get("end") == "episode_over" and any(map(_accepted, calls)):
        environment = "submitted"
    codes = [(name, value) for name, value in (("environment", environment), ("runner", row.get("end"))) if value is not None]
    if not codes:
        return "<p>The run recorded no end of this episode.</p>"
    told = ENDS.get(str(codes[0][1]))
    parts = [f"<p>{told}</p>"] if told else []
    parts.append('<p class="muted">' + ", ".join(f"{name}: <code>{escape(str(value))}</code>" for name, value in codes) + "</p>")
    parts += [f"<p>{escape(_error_text(row[key]))}</p>" for key in ("reason", "end_reason", "error") if row.get(key)]
    return "".join(parts)


def _step(call, number, index):
    record = dict(call)
    error = record.get("error")
    if error:
        record["error"] = _error_text(error)
    parts = [f'<section class="step" id="call-{index}"><h2>{escape(number)}. <span class="step-tool">{escape(str(call.get("tool")))}</span></h2>',
             f'<p class="muted">Server <code>{escape(str(call.get("server")))}</code></p>',
             f'<h3>Arguments</h3><div class="arguments">{_arguments(call.get("tool_args"))}</div>']
    if error:
        parts.append(f'<h3>Error</h3>{_text(record["error"], "error")}')
    refused = _object(_parsed(call.get("response"))).get("refused")
    if refused:
        parts.append('<h3 class="private">Request refused</h3>')
    parts.append(f'<h3>Response</h3><div class="response">{_response(call.get("response"))}</div>')
    parts.append(f'<details><summary>Raw record</summary>{_text(_json(record, 2), "raw")}')
    return "".join(parts) + "</details></section>"


def _details(label, value):
    text = value if isinstance(value, str) else _json(value, 2)
    return f"<details><summary>{escape(label)}</summary>{_text(machine_paths.shorten(text), 'record')}</details>"


def _plan_links(plans, calls):
    """Match only unique executed (tool, arguments) pairs. A planning turn can have zero or many calls."""
    def key(tool, args):
        return (tool, json.dumps(args, sort_keys=True)) if isinstance(tool, str) and isinstance(args, dict) else None

    actual, planned = {}, {}
    for i, call in enumerate(calls):
        actual.setdefault(key(call.get("tool"), call.get("tool_args")), []).append(i)
    for n, plan in enumerate(plans):
        for step in _object(plan).get("steps") or []:
            if _object(step).get("status") not in ("done", "failed", "surprise"):
                continue
            # A standing observation can break an expectation without a new call.
            # Older plans omit the observed field. An explicit null marks no reply.
            observed = step.get("observed", {})
            if step.get("tool") == "recall" or not isinstance(observed, dict) or "stands" in observed:
                continue
            planned.setdefault(key(step.get("tool"), step.get("args")), []).append(n)
    links = {}
    for pair, indices in planned.items():
        if pair and len(indices) == 1 and len(actual.get(pair, [])) == 1:
            links.setdefault(indices[0], []).append(actual[pair][0])
    return links


def _history(folder, played, calls):
    parts = []
    plans = played.get("plans") or []
    if not isinstance(plans, list) or any(not isinstance(p, dict) or not isinstance(p.get("steps", []), list) for p in plans):
        raise SystemExit("invalid planning history")
    links = _plan_links(plans, calls)
    for n, plan in enumerate(plans):
        refs = " ".join(f'<a href="#call-{i}" data-index="{i}">Call {escape(str(_number(calls, i)))}</a>'
                        for i in links.get(n, []))
        problems = [name.replace("_", " ") for name in ("surprise", "parse_errors", "check_problems", "cut", "guard")
                    if _object(plan).get(name)]
        label = f"Plan {n + 1}" + (" · " + ", ".join(problems) if problems else "")
        parts.append(_details(label, plan))
        parts.append(refs or '<small>No unique call match</small>')
    for name, label in (("plan_execute_trajectory.json", "Plan-Execute history"), ("react_trajectory.json", "Agent handoffs")):
        record = _read(folder / name, (list, dict))
        if record:
            parts.append(_details(label, record))
    for i, log in enumerate(_read(folder / "llm_calls.json", list) or [], 1):
        fields = {k: v for k, v in _object(log).items() if k in ("turn", "agent", "kind", "response", "reply", "error") and v is not None}
        if fields:
            parts.append(_details(f"Model record {i}", fields))
    for field in ("surprises", "differential"):
        if played.get(field):
            parts.append(_details(field.capitalize(), played[field]))
    if not parts:
        return '<p class="muted">No planning or model records saved.</p>'
    return '<p class="muted">Plans and calls have separate numbering. Links use unique tool and argument matches.</p>' + "".join(parts)


def _scores(scores):
    if not isinstance(scores, dict) or not scores:
        return '<p class="muted">No scores recorded.</p>'
    parts = []
    for key, value in scores.items():
        label = escape(key.replace("_", " "))
        if isinstance(value, (list, dict)):
            parts.append(_details(key, value))
        else:
            text = "Not scored" if value is None else value if isinstance(value, str) else _json(value)
            parts.append(f'<div class="metric"><span>{label}</span><strong>{escape(text)}</strong></div>')
    return "".join(parts)


def _review(folder, row, played, calls, expected, *, verified):
    """Read known records, never an arbitrary file tree, launcher or path supplied by a log."""
    hidden = folder / "hidden"
    if expected is not None:
        text = expected if isinstance(expected, str) else _json(expected, 2)
        source = "Verified against the original inputs" if verified else "Saved in this episode"
        answer = f'<p class="muted">{source}</p>' + _text(text, "reference")
    else:
        answer = ('<p class="muted">No reference answer saved. Export again with --input and the original local dataset '
                  'to include the answer for this case.</p>')
    items = [_details("Episode result", row)]
    for name in ("replay.json", "episode.json"):
        record = _read(hidden / name)
        if record is not None:
            for call in calls:
                if not _accepted(call):
                    continue
                args = _object(call.get("tool_args"))
                if call["tool"] == "submit_diagnosis" and name == "replay.json" and "submission" in record:
                    _agree("accepted submission", record["submission"], args)
                if call["tool"] == "submit_answer" and name == "episode.json" and "answer" in record:
                    _agree("accepted submission", record["answer"], args.get("answer"))
            items.append(_details(f"Environment record · {name}", record))
    return (f'<aside class="review" aria-label="Private episode review"><h2>Episode review</h2>'
            f'<h3>Reference answer</h3>{answer}<h3>Scores</h3>{_scores(row.get("scores"))}'
            f'<h3>Decision history</h3>{_history(folder, played, calls)}<h3>Records</h3>{"".join(items)}</aside>')


def _reference(folder, task, row):
    candidates = [source.get(key) for source in (row, task) for key in ("reference_answer", "gold")]
    candidates.append(_read(folder / "hidden/reference.json", (dict, str)))
    candidates.append(_read(folder / "hidden/reference.txt", str))
    saved = [value for value in candidates if value not in (None, "", {})]
    if not saved:
        return None
    for other in saved[1:]:
        _agree("reference answer", saved[0], other)
    return saved[0]


def page(folder, inputs=()):
    folder = Path(folder)
    run = run_record(folder)
    if run.get("format") != DECLARED_FORMAT:
        raise SystemExit("expected a declared episode")
    task, row, played, calls, answer = _records(folder, run)
    case, question = _task_identity(folder, run, row, task, played, calls)
    if question is None:
        question = "The run recorded no question."
    elif not isinstance(question, str):
        question = _json(question)
    if (folder / "hidden").is_symlink():
        raise SystemExit("refusing a link for hidden")
    if inputs:
        from .review_reference import ReviewError, reference
        try:
            expected = reference(folder, run, task, row, list(inputs))
        except ReviewError as problem:
            raise SystemExit(str(problem)) from None
    else:
        expected = _reference(folder, task, row)
    ended = {key: row.get(key, played.get(key)) for key in END_KEYS}
    final = _text(answer if isinstance(answer, str) else _json(answer), "final-text") if answer else "No final text recorded."
    numbers = [str(_number(calls, n)) for n in range(len(calls))]
    failed = sum(bool(call.get("error")) for call in calls)

    def badge(call):
        if call.get("error"):
            return '<span class="list-error">Error</span>'
        if _object(_parsed(call.get("response"))).get("refused"):
            return '<span class="list-error">Refused</span>'
        return ""

    listed = "".join(
        f'<li><button type="button" class="list-step"><span class="list-number">{escape(number)}</span>'
        f'<span class="list-tool">{escape(str(call.get("tool")))}</span>{badge(call)}</button></li>'
        for number, call in zip(numbers, calls))
    steps = "".join(_step(call, numbers[n], n) for n, call in enumerate(calls)) or '<p class="muted">The episode has no tool call.</p>'
    script = SCRIPT if calls else ""
    fingerprint = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{fingerprint}'; img-src data:; base-uri 'none'; form-action 'none'">
<title>{escape(case)}</title>
<style>{STYLE}</style>
</head>
<body>
<header>
<p class="private">Private review · Includes evaluation data · Keep this file on this machine</p>
<h1 class="case">{escape(case)} <span class="muted">{escape(folder.name)}</span></h1>
<p class="count">{len(calls)} step{"" if len(calls) == 1 else "s"}, {failed} with an error</p>
<p class="question">{escape(question)}</p>
</header>
<main>
<nav aria-label="Steps"><ol>{listed}</ol></nav>
<div class="steps">{steps}</div>
{_review(folder, row, played, calls, expected, verified=bool(inputs))}
</main>
<footer>
<div class="answer"><h2>Final model text</h2>{final}<h2>Accepted submission</h2>{_answer(calls)}</div>
<div class="ending"><h2>Why the episode ended</h2>{_ending(calls, ended)}</div>
</footer>
<script>{script}</script>
</body>
</html>
"""
