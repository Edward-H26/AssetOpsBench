"""The checks of the cluster run order on run folders written here by hand: the latency of the model calls, the pilot of the
thinking rate and its projection of a registered run, the values of the development gate and the runs of a suspended or requeued
job. No check reads a number of the development steps from the registered file, since the file holds none."""
import csv
import json
import math
import random
import re
from datetime import datetime, timedelta

import pytest

from CausalDiagnosis.experiments.table_definitions import experiment_tables as design
from CausalDiagnosis.experiments.cluster_runs import run_lines
from CausalDiagnosis.experiments.run_verification import run_ledger as ledger
from CausalDiagnosis.experiments.table_definitions import registered_analysis as registered
from CausalDiagnosis.experiments.cluster_runs import cluster_run_checks as run_checks, development_checks, run_health_checks
from CausalDiagnosis.experiments.table_definitions import training_variants as training
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import ROOT
from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import DEFAULT_ASSET

CAP = 8
PILOT = dict(config_name=design.TRAINING_PRESET, starts="development", start_cap=CAP, diagnostics_server=True)
GATE = dict(config_name=design.AGENTS_PRESET, starts="development", start_cap=CAP, diagnostics_server=False)
# two numbers of the gate that the block development of the registered file held before it went, which a planted copy restores
# at values the gate would miss on, to show that the gate reads neither
NUMBERS = {"valid_share": 1.0, "exact_match_alpha": 0.001}
DIAGNOSIS = {"event": "submit_diagnosis", "step": 1, "t_start": 1, "diagnosis": {"c1": 1}}
ORDER = {"event": "work_order_created", "step": 2, "t_start": 2, "component": "c1"}
CLOSE = {"event": "work_order_closed", "step": None, "t_start": 6, "component": "c1"}  # the close of the repair of ORDER
FAILURE = {"event": "failure", "step": None, "t_start": 1, "component": "c1"}


def _registered(tmp_path_factory, monkeypatch, unscored=0.25, **planted):
    """A copy of the registered file with the one number the checks read, counting.max_unscored_share, set to unscored, and with
    the keys of planted added at its top level."""
    data = registered.load()
    data["counting"]["max_unscored_share"] = unscored
    data.update(planted)
    path = tmp_path_factory.mktemp("registered") / registered.PATH.name
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(registered, "PATH", path)


@pytest.fixture(autouse=True)
def numbers(tmp_path_factory, monkeypatch):
    """A copy of the registered file with the limit of the counting rule set, so the tests read the rule and not an open value."""
    _registered(tmp_path_factory, monkeypatch)


def _run(root, name, agent="causal", passes=(True, False), top1=None, calls=((1.0,), (2.0,)), ends=None, job=None, gaps=None, cells=None,
         logs=None, **meta):
    """A finished run folder: one episode per entry of passes, with its verdict in scores.csv, the seconds of its model calls
    in llm_calls.json with 100 generated tokens for every second and, when gaps names them, the wall and the monotonic seconds before its tool calls in episode.json,
    with the seconds charged before each call, its monotonic seconds or its wall seconds where it has none, and the first rate of
    RATES under the clock mode of the run. cells
    names further columns of scores.csv with one value per episode, and logs the events of the hidden log of each episode, beside
    an oracle that holds one order due."""
    folder = root / name
    top1 = passes if top1 is None else top1
    rows = []
    for i, passed in enumerate(passes):
        episode = folder / f"seed{i:06d}"
        episode.mkdir(parents=True)
        seconds = calls[i] if i < len(calls) else ()
        (episode / "llm_calls.json").write_text(json.dumps([{"seconds": s, "output_tokens": round(100 * s)} for s in seconds]
                                                           + [{"error": "no reply"}]), encoding="utf-8")
        state = {"think_seconds": [], "think_cycles": []}
        if gaps is not None:
            wall, monotonic = gaps[i] if i < len(gaps) else ((), ())
            state.update({run_health_checks.WALL_GAPS: list(wall), **({} if monotonic is None else {run_health_checks.MONOTONIC_GAPS: list(monotonic)})})
            state.update({run_health_checks.CHARGED: [w if m is None else m for w, m in zip(wall, monotonic or wall)],
                          run_health_checks.CONFIG: {"clock_mode": meta.get("clock_mode"), "think_seconds_per_cycle": RATES[0]}})
        (episode / "episode.json").write_text(json.dumps(state), encoding="utf-8")
        if logs is not None:
            (episode / "hidden").mkdir()
            log = [{"event": "reset", "step": None, "t_start": 0}, *(logs[i] if i < len(logs) else [])]
            (episode / "hidden" / "log.json").write_text(json.dumps(log), encoding="utf-8")
            (episode / "hidden" / "oracle.json").write_text(json.dumps({"work_orders": [{"component": "c1", "window_end": 9}]}), encoding="utf-8")
        rows.append({"seed": i, "pass": passed, "diagnosis_all_correct": top1[i], "end_reason": (ends or {}).get(i, "finish"),
                     **{column: values[i] for column, values in (cells or {}).items()}})
    with open(folder / "scores.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    record = {"agent": agent, "training_variant": training.AS_RELEASED, "seeds": list(range(len(passes))), "episodes_planned": len(passes),
              "started": "2026-01-01T00:00:00", "ended": "2026-01-01T01:00:00", **meta}
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    (folder / "ledger.json").write_text(json.dumps({}), encoding="utf-8")
    # the job and its host stand in the private file of the run (public_record), which the published ledger never holds
    (folder / "job.json").write_text(json.dumps({"starts": [{"job": {"slurm_job_id": None, "slurm_restart_count": None, "host": "node", **(job or {})}}]}),
                                     encoding="utf-8")
    return folder


def test_the_latency_of_the_model_calls_is_printed_per_run_and_pooled(tmp_path, capsys):
    """The latency of every model call is recorded and every grid job prints it per run folder, the count,
    the total, the median, the p90 by the nearest rank and the longest call, a call without seconds left out, and one pooled
    line over the runs, the line a pilot reads."""
    _run(tmp_path, "runA", passes=(True,), calls=((10.5, 70.25, 60.0, 3.0),))
    _run(tmp_path, "runB", passes=(True, True), calls=((5.0,), (5.0,)))
    _run(tmp_path, "reference", agent="oracle", passes=(True,), calls=((),))
    (tmp_path / "aggregate").mkdir()
    assert run_checks.main(["latency", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "CALL_LATENCY runA: 4 model calls, total 143.75 s, median 35.25 s, p90 70.25 s, longest 70.25 s",
        "CALL_LATENCY runB: 2 model calls, total 10.00 s, median 5.00 s, p90 5.00 s, longest 5.00 s",
        "CALL_LATENCY pooled over 2 runs: 6 model calls, total 153.75 s, median 7.75 s, p90 70.25 s, longest 70.25 s"]


def test_the_node_of_every_run_is_printed_with_a_count_per_node(tmp_path, capsys):
    """Every clocked run plays on one node type, and the node of every run
    is read afterwards from its ledger, so a reader sees whether the two H100 nodes split a table."""
    _run(tmp_path, "runA", job={"slurm_job_id": "11", "host": "node001"})
    _run(tmp_path, "runB", job={"slurm_job_id": "11", "host": "node001"})
    other = tmp_path / "other"
    other.mkdir()
    _run(other, "runC", job={"slurm_job_id": "12", "host": "node002"})
    assert run_checks.main(["nodes", str(tmp_path), str(other)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "NODE runA: node001, job 11", "NODE runB: node001, job 11", "NODE runC: node002, job 12",
        "NODES 3 runs on 2 nodes: node001 2, node002 1"]


CALLS = (((1.0, 2.0), (30.0,)), ((3.0, 4.0), (5.0,)), ((6.0,), (7.0,)))  # medians 2, 4 and 6.5 per agent, 4.5 pooled over the calls


def _pilot(root, patience=10, logs=None, horizon=None, **change):
    config = {"failure": {"patience": patience}, **({"horizon": horizon} if horizon is not None else {})}
    for i, (agent, _mcp, _name) in enumerate(design.TRAINING_ROWS):
        _run(root, f"pilot_{agent}_{patience}", agent=agent, calls=CALLS[i], logs=(logs or {}).get(agent, [[ORDER, CLOSE], [ORDER, CLOSE]]),
             **{**PILOT, "config": config, **change.get(agent, {})})


def test_the_rate_is_the_median_of_the_three_medians(tmp_path, capsys):
    """The rate of the pilot: per agent the median of the seconds of its model calls, and think_seconds_per_cycle is the median of the three
    medians, 4.00 here where the pooled median of the calls is 4.50, read from development runs alone."""
    _pilot(tmp_path)
    _run(tmp_path, "test_set", agent="causal", calls=((500.0,), (500.0,)), **{**PILOT, "starts": "sampled"})
    assert run_checks.main(["pilot", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "PILOT think_seconds_per_cycle 4.00: the median of the medians" in out and "500" not in out
    assert out.count("PILOT first order, ") == 3 and out.splitlines()[-1] == "PILOT_OK"


def test_the_pilot_writes_seconds_per_token_as_think_seconds_per_cycle_over_the_median_of_the_three_median_generated_tokens(tmp_path, capsys):
    """The rate of the clock of generated tokens: per agent the median of the generated tokens of its model calls (200, 400 and 650
    here), and seconds_per_token is the think_seconds_per_cycle the pilot measures, 4.00, over the median of the three medians, 400."""
    _pilot(tmp_path)
    assert run_checks.main(["pilot", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "PILOT seconds_per_token 0.01: think_seconds_per_cycle 4.00 over the median 400 of the medians of the generated tokens" in out
    assert 'PILOT measured "seconds_per_token": 0.01; every run of record keeps the value the clock of the asset file declares' in out
    assert "PILOT write" not in out  # the pilot tells no one to change a declared value


def test_the_pilot_refuses_a_missing_or_a_second_run_of_an_agent(tmp_path):
    _pilot(tmp_path)
    _run(tmp_path, "again", agent=design.CausalDiagnosis_MCP_ROW[0], **{**PILOT, "config": {"failure": {"patience": 10}}})
    with pytest.raises(SystemExit, match=f"2 finished development runs of {re.escape(design.CausalDiagnosis_MCP_ROW[2])}"):
        run_checks.main(["pilot", str(tmp_path)])
    other = tmp_path / "other"
    _run(other, "one", agent=design.CausalDiagnosis_MCP_ROW[0], **{**PILOT, "config": {"failure": {"patience": 10}}})
    with pytest.raises(SystemExit, match=f"0 finished development runs of {re.escape(design.TRAINING_ROWS[0][2])}"):
        run_checks.main(["pilot", str(other)])


def test_the_pilot_prints_the_first_orders_and_the_cap_of_every_agent_and_passes_without_a_patience_rule(tmp_path, capsys):
    """The pilot prints, per agent and with the start cap of its run, the episodes with an order due that close the repair of their
    first order no later than the first failure, and the episodes that a failure ended before any order, and passes: an agent short
    of every share and a next patience that would reach the horizon of the preset ask for no step, since the patience rule went
    with the block development of the registered file."""
    late = {design.CausalDiagnosis_MCP_ROW[0]: [[ORDER, CLOSE], [FAILURE, {**ORDER, "t_start": 3}]]}
    _pilot(tmp_path, patience=10, logs=late, horizon=20)
    assert run_checks.main(["pilot", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert f"PILOT first order, {design.CausalDiagnosis_MCP_ROW[2]}, start cap {CAP}: 1 of 2 episodes with an order due" in out
    assert out.splitlines()[-1] == "PILOT_OK" and not any(word in out for word in ("PILOT_PATIENCE", "PILOT_STOP", "registered share"))
    again = tmp_path / "again"
    _pilot(again, patience=20, logs={design.CausalDiagnosis_MCP_ROW[0]: [[ORDER, CLOSE], [FAILURE]]},
           **{design.CausalDiagnosis_MCP_ROW[0]: {"ends": {1: development_checks.FAILURE_END}}})
    assert run_checks.main(["pilot", str(again)]) == 0
    out = capsys.readouterr().out
    assert "1 of 2 ended by a failure before any order" in out and out.splitlines()[-1] == "PILOT_OK"


def test_an_order_placed_before_the_failure_whose_repair_closes_after_it_is_not_in_time(tmp_path, capsys):
    """One deadline: the failure card fires while an order is open, so the pilot counts an episode in time only when the repair
    of its first order closes no later than the first failure. An order placed before the failure whose repair closes after it
    is not counted, and the pilot prints the count and passes."""
    open_at_failure = [{**ORDER, "t_start": 2}, {**FAILURE, "t_start": 4}, {**CLOSE, "t_start": 7}]
    _pilot(tmp_path, patience=10, logs={design.CausalDiagnosis_MCP_ROW[0]: [open_at_failure, [ORDER, CLOSE]]})
    assert run_checks.main(["pilot", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    line = next(row for row in out.splitlines() if row.startswith(f"PILOT first order, {design.CausalDiagnosis_MCP_ROW[2]}, start cap {CAP}: "))
    assert line.split(": ", 1)[1].startswith("1 of 2 ") and "close one no later than the first failure" in line
    assert out.splitlines()[-1] == "PILOT_OK"


@pytest.mark.parametrize("cap, printed", [(CAP, f"start cap {CAP}"), (3, "start cap 3"), (None, "every development start")])
def test_a_check_reads_the_development_run_whatever_its_start_cap_and_prints_the_cap(tmp_path, capsys, cap, printed):
    """A round reads the one finished development run of each row whatever start cap it played, every development start of the
    asset without the option, and prints that cap on the line of the row; the cap command, which printed the registered share of
    the development starts, is gone and stops with the usage of the checks."""
    for row in design.AGENT_ROWS:
        _run(tmp_path, f"round_{row[0]}_{int(row[1])}", agent=row[0], **{**GATE, "diagnostics_server": row[1], "start_cap": cap})
    assert run_checks.main(["round", str(tmp_path)]) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("ROUND ")]
    assert len(lines) == len(design.AGENT_ROWS) and all(line.split(": ", 1)[1].startswith(f"2 episodes, {printed}, unscored ") for line in lines)
    with pytest.raises(SystemExit) as stopped:
        run_checks.main(["cap"])
    assert stopped.value.code == run_checks.__doc__ and "cluster_run_checks cap" not in run_checks.__doc__


def _block(faulty=()):
    profile = get_profile(DEFAULT_ASSET)
    return json.dumps([next(level for level in profile.levels[c] if level != profile.healthy[c]) if c in faulty else profile.healthy[c]
                       for c in profile.components])


def _faulty_sets(n):
    """n blocks of the default asset, each on a faulty set of its own: every component alone, then the pairs."""
    components = get_profile(DEFAULT_ASSET).components
    sets = [{c} for c in components] + [{a, b} for i, a in enumerate(components) for b in components[i + 1:]]
    return [_block(faulty) for faulty in sets[:n]]


def _gate(root, n=5, CausalDiagnosis_rates=None, plan_execute_rates=None, valid=None, exact=None, seeds=None):
    """The three rows without the MCP on the main table's preset, n episodes each on n faulty sets, so the constant answer is
    right once, with the graded rates of the CausalDiagnosis agent and of Plan-and-Execute, the episodes with a diagnosis accepted per
    row (valid, all of them by default) and the exact match of the CausalDiagnosis agent (all right by default)."""
    blocks = _faulty_sets(n)
    graded = {design.CausalDiagnosis_ROW: CausalDiagnosis_rates or {"graded_top1": ("0.5",) * 5, "graded_pass": ("1.0", "0.0", "1.0", "0.0", "1.0")},
              design.PE: plan_execute_rates or {"graded_top1": ("0.5", "0.25", "0.5", "0.25", "0.5"), "graded_pass": ("0.0", "1.0", "0.0", "1.0", "1.0")}}
    for row in (design.PE, design.AAT, design.CausalDiagnosis_ROW):
        k = (valid or {}).get(row, n)
        logs = [[DIAGNOSIS] if i < k else [] for i in range(n)]
        right = (exact or ("True",) * n) if row == design.CausalDiagnosis_ROW else ("False",) * n
        cells = {"block": blocks, "graded_top1": ("0",) * n, "graded_pass": ("0",) * n, "faulty_set_right": right, **graded.get(row, {})}
        _run(root, f"gate_{row[0]}", agent=row[0], passes=(True,) * n, calls=((1.0,),) * n, cells=cells, logs=logs,
             **{**GATE, **({"seeds": seeds} if seeds and row == design.CausalDiagnosis_ROW else {})})


def _valid(row, k, n):
    return f"GATE valid diagnoses, {row[2]}: {k} of {n}, start cap {CAP}; funnel diagnosis_accepted {k}, "


def test_the_gate_prints_the_graded_rates_the_valid_diagnoses_and_the_exact_match_and_ends_with_status_0(tmp_path, capsys):
    """The values of the development gate: the graded Top-1 and the graded pass of the CausalDiagnosis agent without the MCP beside
    those of Plan-and-Execute without it, the episodes with a diagnosis accepted of every row without the MCP with the start cap of
    its run and its funnel, and the exact matches of the CausalDiagnosis agent's row beside the constant answer on the same episodes,
    right once here. No line reads a verdict and the gate ends with status 0."""
    _gate(tmp_path)
    _run(tmp_path, "with_mcp", agent=design.CausalDiagnosis_MCP_ROW[0], passes=(False, False), **{**GATE, "diagnostics_server": True})
    assert run_checks.main(["gate", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == [f"GATE graded Top-1: {design.CausalDiagnosis_ROW[2]} 0.500 over 5, {design.PE[2]} 0.400 over 5",
                         f"GATE graded pass: {design.CausalDiagnosis_ROW[2]} 0.600 over 5, {design.PE[2]} 0.600 over 5"]
    valid = [line for line in lines if line.startswith("GATE valid diagnoses")]
    assert [line[:len(_valid(row, 5, 5))] for line, row in zip(valid, (design.PE, design.AAT, design.CausalDiagnosis_ROW))] == [
        _valid(row, 5, 5) for row in (design.PE, design.AAT, design.CausalDiagnosis_ROW)] and len(valid) == 3
    assert lines[-1] == f"GATE exact match, {design.CausalDiagnosis_ROW[2]}: 5 of 5, the constant answer right in 1 of 5" and len(lines) == 6


@pytest.mark.parametrize("right", [4, 3, 0])
def test_the_gate_prints_any_count_of_exact_matches_and_ends_with_status_0(tmp_path, capsys, right):
    """A count of exact matches below the bar of the old rule (4 of 5 here) or at zero is printed as it is, with no verdict."""
    _gate(tmp_path, exact=("True",) * right + ("False",) * (5 - right))
    assert run_checks.main(["gate", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == f"GATE exact match, {design.CausalDiagnosis_ROW[2]}: {right} of 5, the constant answer right in 1 of 5"
    assert not any(word in out for word in ("GATE_PASS", "GATE_MISS", "GATE_REFUSED", "bar"))


@pytest.mark.parametrize("CausalDiagnosis_rates, printed", [({"graded_top1": ("0.25",) * 5}, "GATE graded Top-1: {} 0.250 over 5"),
                                                             ({"graded_pass": ("0.0",) * 5}, "GATE graded pass: {} 0.000 over 5")])
def test_the_gate_prints_a_graded_rate_below_that_of_plan_and_execute_with_status_0(tmp_path, capsys, CausalDiagnosis_rates, printed):
    _gate(tmp_path, CausalDiagnosis_rates={"graded_top1": ("0.5",) * 5, "graded_pass": ("1.0", "0.0", "1.0", "0.0", "1.0"), **CausalDiagnosis_rates})
    assert run_checks.main(["gate", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert printed.format(design.CausalDiagnosis_ROW[2]) in out and "GATE_MISS" not in out


def test_the_gate_prints_the_valid_diagnoses_and_the_funnel_of_every_row_without_the_mcp_with_no_verdict(tmp_path, capsys):
    """A reference design with no diagnosis accepted prints its count and its funnel on its line like every other row, with no
    port reading, and the gate ends with status 0."""
    _gate(tmp_path, n=5, valid={design.AAT: 0, design.CausalDiagnosis_ROW: 2})
    assert run_checks.main(["gate", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert _valid(design.AAT, 0, 5) in out and _valid(design.CausalDiagnosis_ROW, 2, 5) in out and _valid(design.PE, 5, 5) in out
    assert "GATE_PORT_SUSPECT" not in out and "registered share" not in out


def test_the_gate_prints_a_constant_answer_right_in_every_episode_and_reads_no_number_of_the_registered_file(tmp_path, tmp_path_factory, monkeypatch, capsys):
    """On starts that share one faulty set the constant answer is right in every episode, which the old rule refused; the gate prints
    it. A copy of the registered file that plants the block development and a floor of pass changes no line the gate prints."""
    _gate(tmp_path)
    scores = tmp_path / f"gate_{design.CausalDiagnosis_ROW[0]}" / "scores.csv"
    with open(scores, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["block"] = _block()
    with open(scores, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    assert run_checks.main(["gate", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == f"GATE exact match, {design.CausalDiagnosis_ROW[2]}: 5 of 5, the constant answer right in 5 of 5"
    _registered(tmp_path_factory, monkeypatch, development=NUMBERS, descriptive={**registered.load()["descriptive"], "floor_of_pass": 0.9})
    assert run_checks.main(["gate", str(tmp_path)]) == 0 and capsys.readouterr().out.splitlines() == lines


def test_the_gate_refuses_runs_of_other_seeds_and_runs_of_the_test_set(tmp_path):
    _gate(tmp_path, seeds=[7, 8])
    with pytest.raises(SystemExit, match="play other seeds"):
        run_checks.main(["gate", str(tmp_path)])
    other = tmp_path / "other"
    _run(other, "cd", agent=design.CausalDiagnosis_ROW[0], **{**GATE, "starts": "sampled"})
    _run(other, "pe", agent=design.PE[0], **GATE)
    with pytest.raises(SystemExit, match=f"0 finished development runs of {re.escape(design.AAT[2])}"):
        run_checks.main(["gate", str(other)])


def test_a_check_stops_on_an_empty_registered_number_and_names_it(tmp_path, tmp_path_factory, monkeypatch):
    """The round reads one registered number, the limit of the counting rule, and stops on it while it is open; the registered
    file holds no block development and the gate and the pilot read no registered number at all."""
    assert "development" not in registered.load()
    _gate(tmp_path)
    for row in design.AGENT_ROWS:
        if row[1]:
            _run(tmp_path, f"round_{row[0]}_mcp", agent=row[0], **{**GATE, "diagnostics_server": True})
    _registered(tmp_path_factory, monkeypatch, unscored=None)
    with pytest.raises(registered.OpenValue, match="counting.max_unscored_share"):
        run_checks.main(["round", str(tmp_path)])
    assert run_checks.main(["gate", str(tmp_path)]) == 0


def test_the_round_check_prints_the_longest_episode_and_the_harness_count_and_misses_on_the_unscored_share_alone(tmp_path, capsys):
    """Every row of the main table on its preset gets one line with its unscored and harness counts, its longest episode, its
    endpoint or context errors and its input tokens per model call. A longest episode past half the wall limit and every episode
    lost to the harness are printed and miss nothing; a row whose unscored share passes counting.max_unscored_share reads
    ROUND_MISS and the round ends with status 1."""
    half = design.EPISODE_WALL_LIMIT_S / 2
    for row in design.AGENT_ROWS:
        slow = row == design.CausalDiagnosis_ROW
        cells = {"wall_s": (str(half + 1 if slow else half), "10"), "llm_calls": ("2", "2"), "input_tokens": ("100", "300"), "failed_calls": ("1", "1"),
                 "error": ("APIConnectionError: refused", "") if slow else ("", "BadRequestError: maximum context length is 32768 tokens")}
        _run(tmp_path, f"round_{row[0]}_{int(row[1])}", agent=row[0], cells=cells, **{**GATE, "diagnostics_server": row[1]})
    assert run_checks.main(["round", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert sum(1 for line in lines if line.startswith("ROUND ")) == len(design.AGENT_ROWS) and lines[-1] == "ROUND_OK"
    CausalDiagnosis_line = next(line for line in lines if line.startswith(f"ROUND {design.CausalDiagnosis_ROW[2]}:"))
    assert f"lost to the harness 2, longest episode {half + 1:.0f} s, endpoint or context errors 1" in CausalDiagnosis_line
    assert "per model call 100" in CausalDiagnosis_line and " against " not in CausalDiagnosis_line.split("unscored 0 against the share 0.25", 1)[1]
    unscored = tmp_path / "unscored"
    for row in design.AGENT_ROWS:
        passes = ("", "") if row == design.CausalDiagnosis_ROW else (True, False)
        _run(unscored, f"round_{row[0]}_{int(row[1])}", agent=row[0], passes=passes, **{**GATE, "diagnostics_server": row[1]})
    assert run_checks.main(["round", str(unscored)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert f"ROUND_MISS {design.CausalDiagnosis_ROW[2]}: unscored" in lines and lines[-1] == f"ROUND_MISS 1 of {len(design.AGENT_ROWS)} rows"


def test_a_run_of_a_requeued_or_suspended_job_and_a_run_that_slept_are_named(tmp_path, capsys):
    """Any suspension of the process is charged as thinking time, so the check names a run whose job
    was requeued (its ledger), whose job was suspended (the job record that the grid job writes beside its runs) or whose wall
    seconds before its tool calls beyond the monotonic seconds, the trace of a sleep of the machine, change the charge of a call,
    with the episode and the call and with its longest wall gap.
    The monotonic seconds are read on the generation time clock alone, where the driver records them (0.0 in the other
    modes), and a call whose entry is null is left out and counted in the note."""
    quiet = ((1.0, 2.0), (1.0, 2.0))
    clocked = {"clock_mode": run_health_checks.WALL_CLOCK}
    _run(tmp_path, "clean", job={"slurm_job_id": "11"}, gaps=(quiet, quiet), **clocked)
    _run(tmp_path, "requeued", job={"slurm_job_id": "12", "slurm_restart_count": "1"}, gaps=(quiet, quiet), **clocked)
    _run(tmp_path, "suspended", job={"slurm_job_id": "13"}, gaps=(quiet, ((1.0, 400.0), (1.0, 400.0))), **clocked)
    _run(tmp_path, "slept", job={"slurm_job_id": "11"}, gaps=(quiet, ((1.0, 930.5), (1.0, 3.5))), **clocked)
    _run(tmp_path, "unclocked", job={"slurm_job_id": "11"}, gaps=(quiet, ((1.0, 930.5), (0.0, 0.0))), clock_mode="declared")
    _run(tmp_path, "partial", job={"slurm_job_id": "11"}, gaps=(quiet, ((1.0, 500.0), (1.0, None))), **clocked)
    (tmp_path / run_health_checks.JOB_RECORD).write_text("11|RUNNING|2026-01-01T00:00:00|Unknown|01:00:00|00:00:00|node001\n"
                                                  "13|RUNNING|2026-01-01T00:00:00|Unknown|01:00:00|1-00:06:40|node002\n", encoding="utf-8")
    assert run_checks.main(["suspect", str(tmp_path)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "SUSPECT requeued: job 12 restarted 1 time; longest wall gap before a tool call 2.0 s (seed000000)",
        "SUSPECT slept: 927.0 s of wall time beyond the monotonic clock before its tool calls, which change the charge of seed000001 at call 2; longest wall gap before a tool call 930.5 s (seed000001)",
        "SUSPECT suspended: job 13 suspended for 86800 s by its job record; longest wall gap before a tool call 400.0 s (seed000001)",
        "SUSPECT_NOTE 1 of 6 runs record no monotonic seconds for all or some of their tool calls, so a sleep of the machine cannot be read from those calls",
        "SUSPECT_RUNS 3 of 6 runs"]


def test_runs_without_the_monotonic_seconds_are_counted_and_a_clean_folder_passes(tmp_path, capsys):
    _run(tmp_path, "old", gaps=(((1.0,), None), ((2.0,), None)), clock_mode=run_health_checks.WALL_CLOCK)
    _run(tmp_path, "new", gaps=(((1.0,), (1.0,)), ((2.0,), (2.0,))), clock_mode=run_health_checks.WALL_CLOCK)
    assert run_checks.main(["suspect", str(tmp_path)]) == 0
    # the folder holds no job record, which the check names before the lines of the runs (test_a_grid_folder_without_a_job_record_is_named)
    assert capsys.readouterr().out.splitlines() == [
        f"SUSPECT_NOTE no job record beside the runs of {tmp_path}, so the suspended time of the job is unknown",
        "SUSPECT_NOTE 1 of 2 runs record no monotonic seconds for all or some of their tool calls, so a sleep of the machine cannot be read from those calls",
        "SUSPECT_RUNS 0 of 2 runs"]


RATES = (10.0, 2.5)  # two declared rates of think_seconds_per_cycle, a whole and a fractional number of seconds
NAMED = re.compile(r"^SUSPECT (\S+): .* which change the charge of (seed\d{6}) at call (\d+)(?: and of (\d+) more episodes?)?;")


def _record(folder, charged, wall, monotonic, rate, episode=0):
    """Replace the state file of one episode of a run folder that _run wrote with a record of the generation time clock: the
    seconds charged before each tool call, the wall and the monotonic seconds before it, and the declared rate."""
    state = {run_health_checks.CHARGED: list(charged), run_health_checks.WALL_GAPS: list(wall),
             run_health_checks.MONOTONIC_GAPS: list(monotonic),
             run_health_checks.CONFIG: {"clock_mode": run_health_checks.WALL_CLOCK, "think_seconds_per_cycle": rate}}
    (folder / f"seed{episode:06d}" / "episode.json").write_text(json.dumps(state), encoding="utf-8")


def _records(rng, n):
    """n random records of one to six tool calls in quarters and eighths of a second, so that every sum is exact: the seconds
    charged are the monotonic seconds, the wall part adds no excess, a small one of either sign or a large one, and now and then
    a call has no monotonic seconds."""
    for _ in range(n):
        charged = [rng.randrange(0, 64) / 4 for _ in range(rng.randint(1, 6))]
        monotonic = [None if rng.random() < 0.1 else c for c in charged]
        wall = [max(0.0, c + rng.choice((0.0, rng.randrange(-8, 9) / 8, rng.randrange(0, 160) / 4))) for c in charged]
        yield charged, wall, monotonic


def _naive_call(rate, charged, wall, monotonic):
    """The naming recomputed from the start of the record at every call: the first call, counted from 1, at which the whole
    cycles of the seconds charged up to it differ from those of the same seconds plus the wall seconds beyond the monotonic
    seconds up to it, summed with their sign and cut at zero; None when no call differs."""
    for k in range(1, len(wall) + 1):
        seconds = sum(charged[:k])
        beyond = max(0.0, sum(w - m for w, m in zip(wall[:k], monotonic[:k]) if m is not None))
        if math.floor((seconds + beyond) / rate) != math.floor(seconds / rate):
            return k
    return None


def _named(tmp_path, capsys):
    assert run_checks.main(["suspect", str(tmp_path)]) in (0, 1)
    named = {}
    for line in capsys.readouterr().out.splitlines():
        if (match := NAMED.match(line)) is not None:
            named[match[1]] = (match[2], int(match[3]), int(match[4] or 0))
    return named


def test_suspect_naming_equals_a_naive_recomputation_of_the_charge(tmp_path, capsys):
    """The suspect check names an episode when the wall seconds beyond the monotonic seconds before its tool calls would have
    changed the cycles charged up to one of its calls at the rate the episode declares, and it names the first such call. On
    random records at two rates the naming equals a naive recomputation of the charge, an excess of a whole cycle always names
    the episode and no excess never does, and scaling every second and the rate by one factor changes no naming. A pair whose
    wall part is below its monotonic part names nothing, and no floor of seconds is left either way: an excess far below a
    second that carries a call across a cycle boundary names the episode, and one of several seconds that carries none does
    not."""
    rng = random.Random(1124)
    factors = (1.0, 2.0, 0.5)
    cases = {}
    for r, rate in enumerate(RATES):
        for i, (charged, wall, monotonic) in enumerate(_records(rng, 40)):
            for f, factor in enumerate(factors):
                name = f"rate{r}record{i:02d}factor{f}"
                folder = _run(tmp_path, name, passes=(True,), clock_mode=run_health_checks.WALL_CLOCK)
                _record(folder, [c * factor for c in charged], [w * factor for w in wall],
                        [None if m is None else m * factor for m in monotonic], rate * factor)
                cases[name] = (r, i, rate, charged, wall, monotonic)
    rate = RATES[0]
    explicit = {"crossing": ((rate - 0.5,), (rate + 0.25,), (rate - 0.5,)),  # 0.75 s beyond, across the first boundary
                "short": ((1.0,), (6.0,), (1.0,)),  # 5 s beyond, across no boundary
                "level": ((rate - 0.25, 2 * rate), (rate - 0.25, 2 * rate), (rate - 0.25, 2 * rate)),  # charges that cross, no excess
                "below": ((rate - 0.25,), (rate - 1.0,), (rate - 0.25,)),  # a wall part below the monotonic part
                "cancelled": ((rate / 2 - 0.5, rate / 2), (rate / 2 - 1.0, rate / 2 + 0.75), (rate / 2 - 0.5, rate / 2))}
    for name, (charged, wall, monotonic) in explicit.items():
        _record(_run(tmp_path, name, passes=(True,), clock_mode=run_health_checks.WALL_CLOCK), charged, wall, monotonic, rate)
    two = _run(tmp_path, "two", passes=(True, True), clock_mode=run_health_checks.WALL_CLOCK)
    for episode in (0, 1):
        _record(two, (1.0, rate), (1.0, 2 * rate), (1.0, rate), rate, episode)
    named = _named(tmp_path, capsys)

    whole = 0
    for name, (r, i, rate_of, charged, wall, monotonic) in cases.items():
        call = _naive_call(rate_of, charged, wall, monotonic)
        assert named.get(name) == (None if call is None else ("seed000000", call, 0)), name
        assert all(named.get(f"rate{r}record{i:02d}factor{f}") == named.get(name) for f in range(len(factors))), name
        sums = [sum(w - m for w, m in zip(wall[:k], monotonic[:k]) if m is not None) for k in range(1, len(wall) + 1)]
        first = next((k for k, s in enumerate(sums, start=1) if s >= rate_of), None)
        if first is not None:
            whole += 1
            assert name in named and named[name][1] <= first, name
        if all(m is None or w == m for w, m in zip(wall, monotonic)):
            assert name not in named, name
    assert whole and any(name in named for name in cases) and any(name not in named for name in cases)
    assert named.get("crossing") == ("seed000000", 1, 0) and "short" not in named
    assert not {"level", "below", "cancelled"} & set(named)
    assert named.get("two") == ("seed000000", 2, 1)


def test_a_grid_folder_without_a_job_record_is_named(tmp_path, capsys):
    """A grid folder without the job record that the grid job writes beside its runs leaves the suspended time of the job unknown, so
    the check names the folder before the lines of the runs, and the exit status reads the runs alone."""
    runs = ["done"]
    for name in runs:
        _run(tmp_path, name, job={"slurm_job_id": "21"})
    assert run_checks.main(["suspect", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"SUSPECT_NOTE no job record beside the runs of {tmp_path}, so the suspended time of the job is unknown", f"SUSPECT_RUNS 0 of {len(runs)} runs"]


def test_a_job_record_that_the_limit_ended_is_read_and_named(tmp_path, capsys):
    """A job that the time limit ended leaves its lines in the state TIMEOUT, one per start of a requeued job: their suspended
    seconds are read as on any other line and name the run, and the state is named once for the folder."""
    runs = ["limited"]
    for name in runs:
        _run(tmp_path, name, job={"slurm_job_id": "21"}, gaps=(((1.0,), (1.0,)), ((2.0,), (2.0,))))
    (tmp_path / run_health_checks.JOB_RECORD).write_text("21|TIMEOUT|2026-01-01T00:00:00|2026-01-01T12:00:00|12:00:00|00:05:00|nodeA\n"
                                                  "21|TIMEOUT|2026-01-01T12:01:00|2026-01-02T00:01:00|12:00:00|00:05:00|nodeB\n", encoding="utf-8")
    assert run_checks.main(["suspect", str(tmp_path)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"SUSPECT_NOTE the job record of {tmp_path} ends in the state TIMEOUT",
        "SUSPECT limited: job 21 suspended for 600 s by its job record; longest wall gap before a tool call 2.0 s (seed000001)",
        f"SUSPECT_RUNS {len(runs)} of {len(runs)} runs"]


def _timed(per_episode, episodes=2, runs_in_flight=4):
    """The run.json fields of a pilot run of episodes planned episodes whose elapsed seconds give per_episode seconds each."""
    start = datetime(2026, 1, 1)
    return {"started": start.isoformat(timespec="seconds"), "ended": (start + timedelta(seconds=per_episode * episodes)).isoformat(timespec="seconds"),
            "runs_in_flight": runs_in_flight}


def test_the_pilot_projects_a_registered_run_and_warns_with_the_jobs_it_needs_past_its_share_of_the_job_limit(tmp_path, capsys):
    """A registered run plays its episodes one after the other, so the pilot projects the run of each agent: the elapsed seconds per
    planned episode of its pilot run, at the runs in flight of the pilot, times the episodes of one registered run, against
    design.PROJECTION_SHARE of design.JOB_LIMIT_S, with the jobs the run needs at that share each. A projection past the share is a
    warning, PILOT_SLOW with the jobs of the slowest run, and the pilot passes, since the run continues in the next job; a
    projection under it prints no warning."""
    edge = float(design.PROJECTION_SHARE * design.JOB_LIMIT_S) / run_lines.STARTS
    slow, fits = math.ceil(edge) + 10, math.floor(edge) - 10
    agent, name = design.CausalDiagnosis_MCP_ROW[0], design.CausalDiagnosis_MCP_ROW[2]
    _pilot(tmp_path, **{row[0]: _timed(slow if row[0] == agent else fits) for row in design.TRAINING_ROWS})
    assert run_checks.main(["pilot", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    line = next(row for row in lines if row.startswith(f"PILOT projected run, {name}: "))
    assert line.split(": ", 1)[1].startswith(f"{slow} s per planned episode at runs in flight 4, times {run_lines.STARTS} episodes of a registered run")
    assert line.endswith(", 2 jobs") and sum(row.startswith("PILOT projected run, ") and row.endswith(", 1 job") for row in lines) == 2
    assert lines[-2].startswith(f"PILOT_SLOW {name}: the projected registered run passes 3/4 of the job limit at the runs in flight of the "
                                "pilot and needs 2 jobs") and lines[-1] == "PILOT_OK"
    fitting = tmp_path / "fits"
    _pilot(fitting, **{row[0]: _timed(fits) for row in design.TRAINING_ROWS})
    assert run_checks.main(["pilot", str(fitting)]) == 0
    out = capsys.readouterr().out
    assert "PILOT_SLOW" not in out and out.splitlines()[-1] == "PILOT_OK"


def test_a_pilot_run_taken_up_by_a_later_job_is_projected_from_the_wall_seconds_of_its_episodes(tmp_path, capsys):
    """The elapsed seconds of a pilot run that a later job took up again hold the wait between the jobs, so its projection reads the
    mean wall seconds of its episodes."""
    edge = float(design.PROJECTION_SHARE * design.JOB_LIMIT_S) / run_lines.STARTS
    agent, name = design.CausalDiagnosis_MCP_ROW[0], design.CausalDiagnosis_MCP_ROW[2]
    timing = {row[0]: _timed(math.floor(edge) - 10) for row in design.TRAINING_ROWS}
    _pilot(tmp_path, **{**timing, agent: {**_timed(10 * edge), "cells": {"wall_s": (60.0, 80.0)}}})
    folder = next(path for path in tmp_path.iterdir() if path.name.startswith(f"pilot_{agent}_"))
    (folder / ledger.LEDGER).write_text(json.dumps({"events": [{"tool": ledger.RESUME_TOOL}]}), encoding="utf-8")
    assert run_checks.main(["pilot", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert f"PILOT projected run, {name}: 70 s per planned episode" in out and "PILOT_SLOW" not in out


def test_the_pilot_refuses_only_an_episode_that_cannot_finish_inside_one_job(tmp_path, capsys, monkeypatch):
    """Every attempt of an episode ends at its wall limit, and the infrastructure may cost design.INFRASTRUCTURE_REPLAYS attempts
    more, so the pilot refuses, with PILOT_EPISODE_TOO_LONG, a wall limit whose attempts pass the job limit, and nothing else."""
    _pilot(tmp_path)
    monkeypatch.setattr(design, "EPISODE_WALL_LIMIT_S", design.JOB_LIMIT_S)
    assert run_checks.main(["pilot", str(tmp_path)]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"PILOT_EPISODE_TOO_LONG {1 + design.INFRASTRUCTURE_REPLAYS} attempts of {design.JOB_LIMIT_S} s each pass the job limit of "
        f"{design.JOB_LIMIT_S} s, so an episode may never finish inside one job")


def test_the_job_limit_of_the_projection_is_the_time_limit_of_the_serving_job_and_of_the_grid_job():
    """design.JOB_LIMIT_S is the -t of CausalDiagnosis/cluster_jobs/2_serve_model/serve_model.sbatch, the job a registered run plays in, and of CausalDiagnosis/cluster_jobs/3_run/run_grid.sbatch."""
    for name in ("2_serve_model/serve_model.sbatch", "3_run/run_grid.sbatch"):
        limit = re.search(r"^#SBATCH -t (\d+):(\d\d):(\d\d)$", (ROOT / "CausalDiagnosis" / "cluster_jobs" / name).read_text(encoding="utf-8"), re.M)
        hours, minutes, seconds = (int(part) for part in limit.groups())
        assert hours * 3600 + minutes * 60 + seconds == design.JOB_LIMIT_S, name
