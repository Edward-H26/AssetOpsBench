"""The page of one episode of a declared run (docs/declared-episodes.md) as one HTML file: the question, every tool call with its
arguments, its answer and its error, the submitted answer and why the episode ended.

page(episode folder, hidden=False) returns the text of the page, which the export command of the explorer writes (cli.py). The calls
come from trajectory.json, or from the trajectory of episode.json where the runner wrote no such file. The public side is an allow
list: the question and the case identifier of the task, the end of the episode (END_KEYS) and the keys of a call that a runner
writes (CALL_KEYS). A key of a call that is on no list is named and its value left out. No score, no other key of a run record and
no file under hidden/ enters the file without the hidden option, which adds the result row and every file under hidden/. What a
tool answered is shown as the agent received it, whatever it holds. The errors have their machine paths shortened, as every page of
the explorer has; arguments and answers keep theirs, since a path there can be evidence of the case.

Every step stands in the HTML itself, and the script only picks the step in view, so no data is embedded in a script. The page asks
for no other file, and its content policy forbids it to.
"""
import json
from html import escape
from pathlib import Path

from CausalDiagnosis.utils import machine_paths

FORMAT = "declared_episode_run"
# the keys of a call that the runners of the designs write (ToolRecord of the agents, call_tool of the paper's two designs)
CALL_KEYS = ("step", "turn", "agent", "task", "server", "tool", "tool_args", "response", "error", "duration_ms", "guard")
END_KEYS = ("end", "end_reason", "error", "reason")
IMAGES = ("image/png", "image/jpeg", "image/gif", "image/webp")
# why an episode ended, in words, by the reason of the environment or by the end of the runner; another value is shown as it is
ENDS = {
    "submitted": "The agent submitted its answer.",
    "finish": "The agent submitted its answer.",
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
.hidden-side { flex: none; max-height: 40vh; overflow: auto; padding: 0 20px 12px; border-top: 1px solid #d5dcdf; }
@media (max-width: 699px) {
  body { height: auto; min-height: 100%; }
  header { max-height: none; }
  main { flex-direction: column; }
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
  document.addEventListener("keydown", function (event) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    show(at + (event.key === "ArrowDown" ? 1 : -1));
    if (rows.indexOf(document.activeElement) >= 0) rows[at].focus();
  });
  show(0);
})();
"""


def _read(path):
    """The JSON of a regular file, None for a missing or broken file or a symbolic link, which may point outside the run folder."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _object(value):
    return value if isinstance(value, dict) else {}


def run_record(folder):
    """The run.json of the run that holds an episode folder, {} without one."""
    return _object(_read(Path(folder).parent / "run.json"))


def is_declared(folder):
    return run_record(folder).get("format") == FORMAT


def calls_of(folder):
    """The tool calls of an episode in their order. A case that the runner did not play has no record and no call."""
    calls = _read(folder / "trajectory.json")
    if calls is None:
        calls = _object(_read(folder / "episode.json")).get("trajectory")
    if calls is None and any((folder / name).exists() for name in ("trajectory.json", "episode.json")):
        raise SystemExit(f"the tool calls of {folder.name} cannot be read")
    return calls or []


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


def _rows(value, name=""):
    """(dotted key, HTML of the value) of every leaf of nested objects and lists; a list of plain values is one leaf."""
    if isinstance(value, dict) and value.get("type") == "image" and value.get("mime_type") in IMAGES and isinstance(value.get("data"), str):
        yield name, f'<img alt="Image that the tool returned" src="data:{value["mime_type"]};base64,{escape(value["data"])}">'
    elif isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _rows(item, f"{name}.{key}" if name else str(key))
    elif isinstance(value, list) and any(isinstance(item, (dict, list)) for item in value):
        for n, item in enumerate(value):
            yield from _rows(item, f"{name}.{n}" if name else str(n))
    else:
        yield name, escape(value if isinstance(value, str) else _json(value))


def _table(value):
    return "<dl>" + "".join(f'<dt class="key">{escape(key)}</dt><dd class="value">{shown}</dd>' for key, shown in _rows(value)) + "</dl>"


def _text(text, name="text"):
    """A text as it is. A browser drops a newline that follows the opening tag, so the tag brings its own."""
    return f'<pre class="{name}">\n{escape(text)}</pre>'


def _arguments(value):
    return _table(value) if isinstance(value, (dict, list)) and value else '<p class="muted">None</p>' if not value else _text(str(value))


def _response(value):
    if value is None or value == "":
        return '<p class="muted">Nothing returned</p>'
    parsed = _parsed(value)
    return _table(parsed) if parsed else _text(value if isinstance(value, str) else _json(value))


def _error_text(value):
    return machine_paths.shorten(value if isinstance(value, str) else _json(value))


def _accepted(call):
    """Whether the answer of a call accepts a submission, which the environment says in one of two ways."""
    answer = _object(_parsed(call.get("response")))
    return _object(answer.get("result")).get("accepted") is True or _object(answer.get("status")).get("end_reason") == "submitted"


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


def _step(call, number, hidden):
    left = [] if hidden else [key for key in call if key not in CALL_KEYS]
    record = {key: value for key, value in call.items() if key not in left}
    error = record.get("error")
    if error:
        record["error"] = _error_text(error)
    parts = [f'<section class="step"><h2>{escape(number)}. <span class="step-tool">{escape(str(call.get("tool")))}</span></h2>',
             f'<p class="muted">Server <code>{escape(str(call.get("server")))}</code></p>',
             f'<h3>Arguments</h3><div class="arguments">{_arguments(call.get("tool_args"))}</div>']
    if error:
        parts.append(f'<h3>Error</h3>{_text(record["error"], "error")}')
    parts.append(f'<h3>Response</h3><div class="response">{_response(call.get("response"))}</div>')
    parts.append(f'<details><summary>Raw record</summary>{_text(_json(record, 2), "raw")}')
    if left:
        parts.append(f'<p class="muted left-out">Left out without --hidden: {escape(", ".join(left))}</p>')
    return "".join(parts) + "</details></section>"


def _hidden_side(folder, row):
    """The result row of the episode and every file under hidden/, each as its text."""
    texts = [("Result and scores", _json(row, 2))]
    root = folder / "hidden"
    if root.is_dir() and not root.is_symlink():
        texts += [(path.relative_to(folder).as_posix(), path.read_text(encoding="utf-8", errors="replace")) for path in sorted(root.rglob("*"))
                  if path.is_file() and path.suffix != ".lock" and path.resolve().is_relative_to(root.resolve())]
    return '<section class="hidden-side"><h3>Hidden side: scores and private records, which the agent never saw</h3>' + "".join(
        f"<details><summary>{escape(name)}</summary>{_text(machine_paths.shorten(text), "record")}</details>" for name, text in texts) + "</section>"


def _question(task, calls):
    """The question of the task file, or of the answer of get_task where a run keeps no such file."""
    answers = [_object(_object(_parsed(call.get("response"))).get("result")) for call in calls if call.get("tool") == "get_task"]
    found = next((source["question"] for source in (task, *answers) if source.get("question")), None)
    return "The run recorded no question." if found is None else found if isinstance(found, str) else _json(found)


def page(folder, hidden=False):
    folder = Path(folder)
    calls, task = calls_of(folder), _object(_read(folder / "task.json"))
    recorded = next((row for row in run_record(folder).get("episodes") or [] if row.get("folder") == folder.name), {})
    row = {**recorded, **_object(_read(folder / "result.json"))}
    ended = {key: row[key] for key in END_KEYS if key in row}
    played = _object(_read(folder / "episode.json"))
    ended = {**{key: played[key] for key in END_KEYS if key in played}, **ended}
    case = str(task.get("case_id") or row.get("case_id") or folder.name)
    numbers = [str(_number(calls, n)) for n in range(len(calls))]
    failed = sum(bool(call.get("error")) for call in calls)
    listed = "".join(
        f'<li><button type="button" class="list-step"><span class="list-number">{escape(number)}</span>'
        f'<span class="list-tool">{escape(str(call.get("tool")))}</span>{"<span class=list-error>Error</span>" if call.get("error") else ""}</button></li>'
        for number, call in zip(numbers, calls))
    steps = "".join(_step(call, number, hidden) for number, call in zip(numbers, calls)) or '<p class="muted">The episode has no tool call.</p>'
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>{escape(case)}</title>
<style>{STYLE}</style>
</head>
<body>
<header>
<h1 class="case">{escape(case)} <span class="muted">{escape(folder.name)}</span></h1>
<p class="count">{len(calls)} step{"" if len(calls) == 1 else "s"}, {failed} with an error</p>
<p class="question">{escape(_question(task, calls))}</p>
</header>
<main>
<nav aria-label="Steps"><ol>{listed}</ol></nav>
<div class="steps">{steps}</div>
</main>
{_hidden_side(folder, row) if hidden else ""}<footer>
<div class="answer"><h2>Submitted answer</h2>{_answer(calls)}</div>
<div class="ending"><h2>Why the episode ended</h2>{_ending(calls, ended)}</div>
</footer>
<script>{SCRIPT if calls else ""}</script>
</body>
</html>
"""
