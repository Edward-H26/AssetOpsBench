"""The path that ships: a run folder written by the tree's own driver with the scripted agent, no model, read by the registered
command of the command table without an error, every check reported for its episode and no file of the run folder changed. The
test asserts relations between the quantities of the profile, never a recorded value."""
import csv
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path
from CausalDiagnosis.utils.paths import ROOT, SRC

if not Path(default_facts_path()).exists():
    pytest.skip("hydraulic rig facts file not present; set HYD_FACTS_PATH", allow_module_level=True)
if importlib.util.find_spec("mcp") is None:
    pytest.skip("needs the mcp package", allow_module_level=True)

from CausalDiagnosis.experiments.episode_runners import run_episodes
from CausalDiagnosis.performance import profile_table, stage_profile


def test_a_scripted_run_of_the_driver_is_profiled_through_the_registered_command(tmp_path):
    run_episodes.main(["--config", "static", "--agent", "scripted", "--seeds", "1", "--out", str(tmp_path / "runs")])
    (run,) = [path for path in (tmp_path / "runs").iterdir() if path.is_dir()]
    before = {path: path.read_bytes() for path in run.rglob("*") if path.is_file()}
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT), str(SRC))), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-m", "CausalDiagnosis", "performance", "profile-table", str(run), "--out", str(tmp_path / "out")],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    with (tmp_path / "out" / profile_table.EPISODES_FILE).open(newline="", encoding="utf-8") as f:
        (row,) = list(csv.DictReader(f))
    assert row["left_out"] == "" and float(row["total_s"]) > 0
    assert all(row[name].isdigit() for name in stage_profile.CHECKS)  # every check is reported, whatever it finds
    # the parts that the rest leaves add up to the total, and a counted call's service lies inside the client time of the calls
    parts = ("creation_s", "end_s", "model_s", "env_tools_client_s", "diagnostics_client_s", "server_starts_s", "rest_s")
    assert sum(float(row[name]) for name in parts) == pytest.approx(float(row["total_s"]))
    assert int(row["counted_calls"]) > 0 and float(row["tool_service_s"]) <= float(row["env_tools_client_s"])
    # the scripted wiring check starts a server process for every call, so its starts lie outside the opening of the episode
    assert int(row["late_server_starts"]) > 0
    summary = json.loads((tmp_path / "out" / profile_table.CELLS_FILE).read_text(encoding="utf-8"))
    assert set(summary["cells"][0]["checks"]) == set(stage_profile.CHECKS) and summary["jobs"] == []
    asset = json.loads((run / "run.json").read_text(encoding="utf-8"))["asset_id"]  # the asset that the driver recorded for the run
    assert row["asset"] == asset and f"cell 1: asset {asset}, agent scripted" in done.stdout
    assert done.stdout == profile_table.render(summary["cells"], summary["jobs"], summary["engine"]) + "\n"  # every printed line
    assert {path: path.read_bytes() for path in run.rglob("*") if path.is_file()} == before


# ----- 7.1: the engine's times of every request, from two designs of one group played by the driver, to SERVICE_CUTS -----

import random  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import DEFAULT_ASSET  # noqa: E402
from CausalDiagnosis.evaluation.result_tables import tables_from_runs as aggregate  # noqa: E402
from CausalDiagnosis.evaluation.result_tables.tables_from_runs import agent_descriptive_tables, cell_statistics, family_correction  # noqa: E402
from CausalDiagnosis.evaluation.result_tables.tables_from_runs.episode_files import FAILED_ATTEMPTS_FILE, REQUESTS_FILE  # noqa: E402
from CausalDiagnosis.experiments.episode_runners.run_episodes import harness_rule  # noqa: E402
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import read_rows  # noqa: E402
from CausalDiagnosis.experiments.episode_runners.tests.fake_model_service import FakeService  # noqa: E402
from CausalDiagnosis.experiments.episode_runners.tests.test_port_rows import MODEL, agent_as_tool_script, causal_reply  # noqa: E402
from CausalDiagnosis.experiments.run_verification import run_ledger  # noqa: E402
from CausalDiagnosis.experiments.run_verification.verify_results_folder import check_ledger  # noqa: E402
from CausalDiagnosis.experiments.table_definitions import experiment_tables as design  # noqa: E402
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.tests.scripted_endpoint import ScriptedEndpoint  # noqa: E402
from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests.test_mcp_follower import _start_cap  # noqa: E402
from CausalDiagnosis.performance import engine_export  # noqa: E402
from CausalDiagnosis.performance.tests import made_up  # noqa: E402
from CausalDiagnosis.utils import model_request_retry as retry  # noqa: E402
from CausalDiagnosis.utils.json_files import read_json, write_json  # noqa: E402

FAILED_FIRST = 2  # the requests of the completion route that the service fails before it answers one


def _files(run_dir):
    return {path.relative_to(run_dir).as_posix(): path.read_bytes() for path in run_dir.rglob("*") if path.is_file()}


def _failed_lines(ep_dir):
    """The failed attempts of the requests of every attempt of an episode, each line of its ledger model_failures.jsonl."""
    return sum(len((folder / FAILED_ATTEMPTS_FILE).read_text(encoding="utf-8").splitlines())
               for _attempt, folder in harness_rule.attempt_folders(ep_dir) if (folder / FAILED_ATTEMPTS_FILE).is_file())


def test_the_engine_times_of_two_designs_of_one_group_reach_service_cuts_through_the_registered_command(tmp_path, monkeypatch):
    """7.1. The driver plays the development starts of the base preset with the causal agent on the chat route and Agents-as-Tools
    on the completion route, both without the MCP under one model name on the servers of AssetOpsBench, against stand-ins that
    answer every request with an id of its own and write one made-up export line per answer under that id, with a queue time the
    test draws; the completion route fails its first requests. The registered command request-times then writes the engine's times
    into each run folder, the folders are read with the store of their grid lines, and SERVICE_CUTS is built from the runs root,
    where the random policy plays the same starts, the partners that the floor of each comparison pairs. Every expected value
    comes from what the service did."""
    monkeypatch.setattr(retry, "_wait", lambda deadline, delay_s: 0.0)
    monkeypatch.setenv("API_KEY", "stand-in-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    export = tmp_path / "export"
    export.mkdir()
    export_file = export / f"{engine_export.FILE_PREFIX}20260105_00.log"
    rng, queues, lock = random.Random(11), {}, threading.Lock()

    def answered(ident):
        with lock:
            queues[ident] = round(rng.uniform(0.01, 2.0), 6)
            with export_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(made_up.export_line(time.time(), 11, 7, queue=queues[ident], id=ident)) + "\n")

    runs_root = tmp_path / "runs"
    common = ["--config", design.AGENTS_PRESET, "--starts", "development", "--seeds", "1", *_start_cap(), "--store", "memory",
              "--no-diagnostics", "--no-grade", "--model", MODEL, "--out", str(runs_root)]
    with FakeService(reply=causal_reply(DEFAULT_ASSET), context=1_000_000, ids=True, answered=answered) as chat:
        causal = run_episodes.main([*common, "--agent", design.CausalDiagnosis_AGENT, "--base-url", chat.base_url + "/"])
    planned = read_json(causal / "run.json")["episodes_planned"]
    with ScriptedEndpoint(agent_as_tool_script(DEFAULT_ASSET, False) * planned, model=MODEL, ids=True, fail_requests=FAILED_FIRST,
                          answered=answered) as completion:
        paper = run_episodes.main([*common, "--agent", design.AGENT_AS_TOOL, "--base-url", completion.base_url])
    services = {causal: (chat.answers, chat.failed), paper: (completion.answers, completion.stats["failed"])}
    assert chat.failed == 0 and completion.stats["failed"] == FAILED_FIRST

    before = {run: _files(run) for run in services}
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT), str(SRC))), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-m", "CausalDiagnosis", "performance", "request-times", *map(str, services), "--engine-export", str(export)],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=600, check=False)
    assert done.returncode == 0, done.stderr[-3000:]
    for run, (answers, _failed) in services.items():
        after = _files(run)
        changed = {name for name in set(before[run]) | set(after) if before[run].get(name) != after.get(name)}
        assert REQUESTS_FILE in changed and changed <= {REQUESTS_FILE, run_ledger.LEDGER}, changed
        state, problems = check_ledger(run)
        assert (state, problems) == ("checked", []), problems
        text = (run / REQUESTS_FILE).read_text(encoding="utf-8")
        assert made_up.PROMPT not in text
        with (run / REQUESTS_FILE).open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        # every queue time is the one the service drew for the id of its call, and every answer of the service has its row
        for row in rows:
            folders = dict(harness_rule.attempt_folders(run / row["episode"]))
            calls = engine_export.generation_calls(read_json(folders[int(row["attempt"])] / "llm_calls.json"))
            assert float(row["queue_s"]) == pytest.approx(queues[engine_export.claimed_id(calls[int(row["call"])])])
        assert sum(1 for row in rows if row["queue_s"] != "") == len(answers) > 0
    assert made_up.PROMPT not in done.stdout

    run_episodes.main([*common, "--agent", family_correction.RANDOM_POLICY])  # the partners of floor_cells, on the action server alone
    for run in services:  # the store of the grid lines in place of the memory store of this test, which every table refuses
        meta = read_json(run / "run.json")
        write_json(run / "run.json", {**meta, "backend": {**meta["backend"], "kind": "couchdb"}})
    out = tmp_path / "results" / "tables"
    tables = {t.id: rows for t, rows in aggregate.aggregate(runs_root, out, resamples=20, readme_path=out.parent / "README.md",
                                                            published_root=tmp_path / "published", fraction="1")}
    index = json.loads((out.parent / "INDEX.json").read_text(encoding="utf-8"))["tables"]["SERVICE_CUTS.csv"]
    agents = {run: {row["agent"] for row in read_rows(run)} for run in services}
    assert all(len(labels) == 1 for labels in agents.values())
    by_run = {run: [i for i, row in enumerate(tables["SERVICE_CUTS"]) if row["agent"] in agents[run]] for run in services}
    assert len(tables["SERVICE_CUTS"]) == 2 and sorted(i for found in by_run.values() for i in found) == [0, 1]
    marks = {}
    for run, (answers, failed) in services.items():
        (i,) = by_run[run]
        row = tables["SERVICE_CUTS"][i]
        episodes = sorted(path.name for path in run.iterdir() if path.is_dir() and (path / "llm_calls.json").is_file())
        assert index[i]["episodes"] == sorted(f"{run.name}/{name}" for name in episodes)
        assert (row["failed_model_call"], row["held_at_cut"]) == (0, 0)  # the mark of an episode comes from the failures alone
        assert row["failed_attempt"] == failed
        cut = {name for name in episodes if _failed_lines(run / name)}
        assert row["service_cut_k"] == len(cut) and (len(cut) > 0) == (failed > 0)
        assert row["requests_with_queue"] == len(answers) and row["requests_without_line"] == row["requests_without_file"] == 0
        blocks = {int(r["seed"]): r["block"] for r in read_rows(run)}
        marks[run] = {blocks[int(name.removeprefix("seed"))]: int(name in cut) for name in episodes}
    for run, other in ((causal, paper), (paper, causal)):
        row = tables["SERVICE_CUTS"][by_run[run][0]]
        assert row["compared_rows"] == 1
        if cell_statistics.too_few_clusters(row["clusters"], {"resamples": 20, "seed": 0}):
            assert row["service_cut_flag"].startswith(agent_descriptive_tables.NOT_JUDGED)
        else:
            assert (row["service_cut_flag"] == agent_descriptive_tables.FLAGGED) == (float(row["service_cut_diff_low"]) > 0)
        shared = sorted(set(marks[run]) & set(marks[other]))
        assert row["pairs"] == len(shared)
        if shared:
            assert row["service_cut_diff"] == pytest.approx(sum(marks[run][s] - marks[other][s] for s in shared) / len(shared))
    assert made_up.PROMPT not in (out / "SERVICE_CUTS.csv").read_text(encoding="utf-8")
