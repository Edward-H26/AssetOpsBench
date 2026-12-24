"""The engine's times of every request of run folders, written into each run folder as its record
(CausalDiagnosis/performance/README.md).

    python -m CausalDiagnosis performance request-times RUN_FOLDER [RUN_FOLDER ...] --engine-export PATH [PATH ...]

It joins the generation calls of every attempt of every episode of the given run folders, the attempt set aside among them, to
the lines of the engine's export of their one job, as the profile does (engine_export.job_join), and writes engine_requests.csv
into each given run folder of a model agent: one row per call that a line was tied to, with the episode, the attempt, the place of
the call among the generation calls of the attempt and the engine's figures that engine_calls.csv of the profile holds, read from
the keys of KEPT alone, so that no prompt of a line reaches the file. The rows stand in the order of the episode, the attempt and
the place of the call. The write is an event of the run's ledger, made between ledger.snapshot and ledger.record_changes, so the
ledger check finds the file recorded. A run that a job left partly played is refused, and nothing is written then. The export
holds the prompts and stays on the cluster, so the command runs there, on the run folders of the job."""
import argparse
import sys
from pathlib import Path

from CausalDiagnosis.evaluation.result_tables.tables_from_runs.episode_files import (
    REQUESTS_FILE,
)
from CausalDiagnosis.experiments.episode_runners.run_episodes import harness_rule
from CausalDiagnosis.experiments.run_verification import run_ledger as ledger
from CausalDiagnosis.utils.csv_rows import write_rows
from CausalDiagnosis.utils.json_files import read_json

from . import engine_export, profile_table, run_files

TOOL = "request_times.py"
CODE = ("CausalDiagnosis/performance/request_times.py", "CausalDiagnosis/performance/engine_export.py")
COLUMNS = ("run", "episode", "attempt", "call", *engine_export.CALL_COLUMNS[engine_export.CALL_COLUMNS.index("call") + 1:])


def attempt_calls(run):
    """{(run, episode, attempt): calls} of one run folder as profile_table.read_runs reads it: the records of llm_calls.json of every
    attempt of every episode folder that holds the file, the attempt set aside first (harness_rule.attempt_folders)."""
    calls = {}
    for name, _row, folder in run_files.episode_entries(run["dir"]):
        if folder is None:
            continue
        for attempt, path in harness_rule.attempt_folders(folder):
            if (records := read_json(Path(path) / "llm_calls.json", None)) is not None:
                calls[(run["dir"].name, name, attempt)] = records
    return calls


def request_rows(entries, run_name):
    """The rows of the request file of one run folder from the entries of the join, in the order of the episode, the attempt and
    the place of the call, each with the figures of its tied lines alone."""
    rows = []
    for (run, episode, attempt), joined in sorted(entries.items(), key=lambda item: (item[0][1], item[0][2])):
        if run != run_name:
            continue
        for index, (call, figure) in enumerate(joined):
            if figure is not None:
                rows.append({"run": run, "episode": episode, "attempt": attempt, "call": index, "started_at": call.get("started_at"),
                             **{key: figure[key] for key in COLUMNS[COLUMNS.index("started_at") + 1:]}})
    return rows


def where_event_went(run_dir, recorded):
    """Where the event of the write went: the run's ledger, the local events of a synced copy, no ledger, or no event since no file
    changed."""
    if not (Path(run_dir) / ledger.LEDGER).exists():
        return "no ledger, so no event"
    if not recorded:
        return "no file changed, so no event"
    return f"an event in {ledger.LOCAL_EVENTS}" if (Path(run_dir) / ledger.LOCAL_EVENTS).exists() else f"an event in {ledger.LEDGER}"


def parser():
    ap = argparse.ArgumentParser(description="The engine's times of every request of run folders, written into each run folder; "
                                             "the module docstring and CausalDiagnosis/performance/README.md hold what it reads and writes.")
    ap.add_argument("runs", nargs="+", help="run folders of the one job of the export, each holding its run.json")
    ap.add_argument("--engine-export", nargs="+", required=True, metavar="PATH",
                    help="the export folder of the engine of the one job of the run folders, or its files")
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    running = [path for path in a.runs if ledger.in_progress(path)]
    if running:
        print(f"{', '.join(running)} holds a run that a job left partly played, so nothing is written", file=sys.stderr)
        return 2
    missing = [path for path in a.runs if not (Path(path) / run_files.RUN_FILE).is_file()]
    if missing:
        print(f"no {run_files.RUN_FILE} in {', '.join(missing)}: the command reads finished run folders", file=sys.stderr)
        return 2
    places = {run_files.grid_of(path)[0] for path in a.runs}
    if len(places) > 1:
        print(f"the run folders lie in {len(places)} places, and an engine export is of the one job that served them", file=sys.stderr)
        return 2
    given, runs = profile_table.read_runs(a.runs)
    model = [runs[path] for path in given if runs[path]["model_agent"]]
    flights = sorted({str(run["meta"].get("runs_in_flight")) for run in model})
    episode_calls = {key: calls for run in model for key, calls in attempt_calls(run).items()}
    entries, _rows, summary = engine_export.job_join(episode_calls, a.engine_export, by_time=flights == ["1"])
    print(profile_table.render_engine(summary)[0])
    if flights != ["1"]:
        print(f"joined by id alone, since the model runs given play {', '.join(flights) or 'no'} runs in flight")
    for path in given:
        run = runs[path]
        if not run["model_agent"]:
            print(f"{path.name}: {profile_table.NO_MODEL}, so no file is written")
            continue
        rows = request_rows(entries, path.name)
        before = ledger.snapshot(path)
        write_rows(path / REQUESTS_FILE, rows, COLUMNS)
        recorded = ledger.record_changes(path, before, TOOL, f"the engine's times of {len(rows)} requests joined to the export", CODE)
        print(f"{path.name}: {len(rows)} rows in {REQUESTS_FILE}, {where_event_went(path, recorded)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
