"""request_times.py: the command that writes the engine's times of every request into each run folder, on made-up run folders and a
made-up export: one row per call that a line was tied to, of every attempt of every episode, the attempt set aside among them, with
the figures of the stamps and the token counts alone; nothing written outside the given run folders; the write recorded as an
event of the ledger, so that the ledger check of a finished run finds no problem after it; no second event when the command runs
again (P9); a run that a job left partly played refused with nothing written; and the join and the file on a second made-up export
whose lines a reader of the test maps (P8)."""
import csv
import json
from pathlib import Path

from CausalDiagnosis.evaluation.result_tables.tables_from_runs.episode_files import (
    REQUESTS_FILE,
)
from CausalDiagnosis.experiments.episode_runners.run_episodes import harness_rule
from CausalDiagnosis.experiments.run_verification import run_ledger as ledger
from CausalDiagnosis.experiments.run_verification import verify_results_folder
from CausalDiagnosis.performance import engine_export, request_times
from CausalDiagnosis.performance.tests import made_up

QUEUES = (0.125, 0.375, 0.625)  # the queue seconds of the line of each call of the standing attempt, each other than the others
ASIDE_QUEUE = 0.875  # the queue seconds of the line of the call of the attempt set aside


def files_of(folder):
    """{path relative to the folder: bytes} of every file under it."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(Path(folder).rglob("*")) if path.is_file()}


def finished_ledger(run_dir):
    """Writes the ledger of a finished run over the made-up start record: the status finished and the SHA-256 of every file of the
    run folder that a ledger covers, as finish() records them, with no event."""
    record = json.loads((run_dir / ledger.LEDGER).read_text(encoding="utf-8"))
    episodes, run_files = {}, {}
    for path, sha256 in verify_results_folder.current_files(run_dir).items():
        if "/" in path:
            name, rest = path.split("/", 1)
            episodes.setdefault(name, {"files": {}})["files"][rest] = {"sha256": sha256}
        else:
            run_files[path] = {"sha256": sha256}
    record.update(status="finished", episodes=episodes, run_files=run_files, events=[])
    (run_dir / ledger.LEDGER).write_text(json.dumps(record), encoding="utf-8")


def made_up_job(tmp_path, unfinished=False):
    """(run folder, export folder) of one made-up episode of a model agent whose three calls hold the ids of their replies, with an
    attempt set aside before them that holds one call, and the export of the job: one line per call under its id with a queue
    time of its own, the engine's warm-up before the episode, and a line of the made-up id that no call claims."""
    parts = made_up.known_episode()
    for k, call in enumerate(parts["llm_calls"]):
        call["response_id"] = f"reply-{k}"
    aside_call = {"started_at": made_up.wall(-30.0), "ended_at": made_up.wall(-20.0), "seconds": 10.0, "input_tokens": 50,
                  "output_tokens": 5, "response_id": "aside-0"}
    run = made_up.write_run(tmp_path / "runs" / "run", [(7, parts)], unfinished=unfinished)
    episode = next(path for path in run.iterdir() if path.is_dir())
    (episode / harness_rule.ATTEMPT_FOLDER).mkdir()
    (episode / harness_rule.ATTEMPT_FOLDER / "llm_calls.json").write_text(json.dumps([aside_call]), encoding="utf-8")
    if not unfinished:
        finished_ledger(run)
    lines = [made_up.export_line(made_up.wall(-100.0), 6, 8), made_up.export_line(made_up.wall(-25.0), 50, 5, queue=ASIDE_QUEUE, id="aside-0")]
    lines += [made_up.export_line(made_up.wall(float(call_start) + 0.0625), call["input_tokens"], call["output_tokens"], queue=queue, id=call["response_id"])
              for call, call_start, queue in zip(parts["llm_calls"], (4.0, 9.5, 14.0), QUEUES)]
    lines.append(made_up.export_line(made_up.wall(13.0), 5, 1))
    return run, made_up.write_export(tmp_path / "export", [("10", lines)])


def read_requests(run):
    with (run / REQUESTS_FILE).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames, list(reader)


def test_the_command_writes_one_row_per_tied_call_of_every_attempt_with_the_figures_alone(tmp_path, capsys):
    """Every call of both attempts is tied by its id, the attempt set aside first, each row with the queue seconds of its line; the
    file holds the columns of the command alone and no prompt. The control is the line of the made-up id, which no row holds."""
    run, export = made_up_job(tmp_path)
    assert request_times.main([str(run), "--engine-export", str(export)]) == 0
    columns, rows = read_requests(run)
    assert tuple(columns) == request_times.COLUMNS and set(request_times.COLUMNS) - {"run", "episode", "attempt", "call"} <= set(engine_export.CALL_COLUMNS)
    assert [(row["attempt"], row["call"]) for row in rows] == [("0", "0"), ("1", "0"), ("1", "1"), ("1", "2")]
    assert [float(row["queue_s"]) for row in rows] == [ASIDE_QUEUE, *QUEUES]
    assert len(rows) == 4 and made_up.PROMPT not in (run / REQUESTS_FILE).read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert made_up.PROMPT not in printed and f"4 rows in {REQUESTS_FILE}, an event in {ledger.LEDGER}" in printed


def test_the_write_is_an_event_of_the_ledger_and_a_second_run_changes_nothing(tmp_path):
    """The command changes no file of the run folder but the request file and the ledger, writes nothing outside the given run
    folders, and the ledger check finds no problem after it; run again on the same folders and export it leaves every file, the
    ledger among them, as its first run left them (P9). The control is the check before the command, which finds the file absent."""
    run, export = made_up_job(tmp_path)
    before, export_before = files_of(run), files_of(export)
    assert verify_results_folder.check_ledger(run) == ("checked", [])
    request_times.main([str(run), "--engine-export", str(export)])
    after = files_of(run)
    assert {path for path in set(before) | set(after) if before.get(path) != after.get(path)} == {REQUESTS_FILE, ledger.LEDGER}
    assert files_of(export) == export_before and sorted(path.name for path in (tmp_path / "runs").iterdir()) == ["run"]
    assert verify_results_folder.check_ledger(run) == ("checked", [])
    events = json.loads((run / ledger.LEDGER).read_text(encoding="utf-8"))["events"]
    assert [event["tool"] for event in events] == [request_times.TOOL] and set(events[0]["code"]) == set(request_times.CODE)
    request_times.main([str(run), "--engine-export", str(export)])
    assert files_of(run) == after


def test_a_run_that_a_job_left_partly_played_is_refused_and_nothing_is_written(tmp_path, capsys):
    """A run folder with a running ledger and no run.json is refused with status 2, and its folder is left as it was; the control is
    the finished run of the same episode, which the command writes."""
    run, export = made_up_job(tmp_path, unfinished=True)
    record = json.loads((run / ledger.LEDGER).read_text(encoding="utf-8"))
    (run / ledger.LEDGER).write_text(json.dumps({**record, "status": "running", "events": []}), encoding="utf-8")
    before = files_of(run)
    assert request_times.main([str(run), "--engine-export", str(export)]) == 2
    assert files_of(run) == before and "partly played" in capsys.readouterr().err
    done, done_export = made_up_job(tmp_path / "done")
    assert request_times.main([str(done), "--engine-export", str(done_export)]) == 0 and (done / REQUESTS_FILE).is_file()


def test_the_join_and_the_file_run_on_a_second_export_through_a_reader_of_its_own(tmp_path):
    """P8: the lines of a second made-up export, with other keys and ids of another form, mapped by a reader that the test defines,
    give the same figures of every call as the export of the engine; the join needs no name of the engine."""
    run, export = made_up_job(tmp_path)
    _files, lines, _unread = engine_export.read_export([export])
    other = tmp_path / "other.jsonl"
    other.write_text("".join(json.dumps({"request": {"key": f"#{line['id']}#"}, "times": {key: line[key] for key in engine_export.KEPT}}) + "\n"
                             for line in lines), encoding="utf-8")

    def reader(paths):
        read = [json.loads(text) for path in paths for text in Path(path).read_text(encoding="utf-8").splitlines()]
        return list(paths), [{**record["times"], "id": record["request"]["key"].strip("#")} for record in read], 0

    calls = request_times.attempt_calls({"dir": run})
    engine = engine_export.job_join(calls, [export])
    second = engine_export.job_join(calls, [other], reader=reader)
    assert second[0] == engine[0] and {k: v for k, v in second[2].items() if k != "export_files"} == {k: v for k, v in engine[2].items() if k != "export_files"}
    assert request_times.request_rows(second[0], run.name) == request_times.request_rows(engine[0], run.name)
    assert len(request_times.request_rows(second[0], run.name)) == 4
