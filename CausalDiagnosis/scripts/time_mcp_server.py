"""Time the CausalDiagnosis MCP server of one commit on recorded episodes, without a model.

    python CausalDiagnosis/scripts/time_mcp_server.py NAME COMMIT [--against NAME]

run_baseline.sh and run_optimized.sh start this program. It checks the commit out as a git worktree and lets two reference
policies, greedy and random, play episodes on development starts, unless an earlier run of the program has played them. It then
replays each episode and, at three points of it, calls the tools of the server. Only these calls are timed. The replay runs the
code of the checkout, so two commits answer the same calls on the same evidence.

Everything is written under .mcp_timing/ at the root of the clone, which git ignores. mcp_timing.csv holds one row per episode and
NAME: the number of calls, how many of them the server answered with an error, their wall seconds, the CPU seconds of the process
and the part of the wall seconds that the server slept. With --against, the program compares the answers and the stored predictions with those of the other NAME byte by byte."""
import argparse
import csv
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LAYERS = ("deterioration", "base")  # the preset with every layer of the environment, and the first layer alone as the control
POLICIES = ("greedy", "random")
STARTS = 5  # development starts per layer and policy
POINTS = 3  # points of an episode at which the server is called, evenly spaced, the last one at its end
FIELDS = ("name", "commit", "layer", "policy", "episode", "calls", "errors", "wall_s", "cpu_s", "slept_s")

CLONE = Path(__file__).resolve().parents[2]
WORK = CLONE / ".mcp_timing"
TIMES = WORK / "mcp_timing.csv"
MODELS = WORK / "models.json"  # the fits of the server, computed once, so that every commit reads the same file
MODELS_OF_CHECKOUT = "CausalDiagnosis/mcp_servers/Causal_Diagnosis_MCP/offline/models.json"

parser = argparse.ArgumentParser(description="time the CausalDiagnosis MCP server of one commit on recorded episodes")
parser.add_argument("name", help="the name of this commit in the output, such as baseline")
parser.add_argument("commit")
parser.add_argument("--against", metavar="NAME", help="compare with the earlier run of this name")
args = parser.parse_args()
CHECKOUT = WORK / "checkouts" / args.name
ANSWERS = WORK / "answers"


def read_times():
    if not TIMES.exists():
        return []
    with open(TIMES, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def check_out():
    """The commit as a git worktree, with the data files of the clone and the models file of an earlier run."""
    WORK.mkdir(exist_ok=True)
    (WORK / ".gitignore").write_text("*\n", encoding="utf-8")
    if not CHECKOUT.exists():
        subprocess.run(["git", "worktree", "add", "--detach", str(CHECKOUT), args.commit], cwd=CLONE, check=True)
    for source in CLONE.glob("CausalDiagnosis/datasets/*/data/*"):
        target = CHECKOUT / source.relative_to(CLONE)
        if source.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    if MODELS.exists():
        shutil.copyfile(MODELS, CHECKOUT / MODELS_OF_CHECKOUT)


def recorded_run(layer, policy):
    """The run folder of the policy's episodes on the layer, played here unless an earlier run has played them. A run folder holds
    run.json once its run is finished."""
    out = WORK / "episodes" / f"{layer}_{policy}"
    if not list(out.glob("*/run.json")):
        subprocess.run([sys.executable, "-m", "CausalDiagnosis", "experiments", "run-episodes", "--config", layer, "--agent", policy,
                        "--starts", "development", "--start-cap", str(STARTS), "--no-grade", "--out", str(out)], cwd=CHECKOUT, check=True,
                       env={**os.environ, "PYTHONPATH": os.pathsep.join((str(CHECKOUT), str(CHECKOUT / "src")))})
    return next(out.glob("*/run.json")).parent


if args.against and args.against not in {row["name"] for row in read_times()}:
    raise SystemExit(f"no times of {args.against} in {TIMES.relative_to(CLONE)}, so run its script first")
check_out()
runs = {(layer, policy): recorded_run(layer, policy) for layer in LAYERS for policy in POLICIES}
if not MODELS.exists():
    shutil.copyfile(CHECKOUT / MODELS_OF_CHECKOUT, MODELS)

sys.path[:0] = [str(CHECKOUT), str(CHECKOUT / "src")]
import CausalDiagnosis  # noqa: E402  first, since it sets the numeric configuration before numpy loads
from CausalDiagnosis.utils import numeric_configuration  # noqa: E402
from CausalDiagnosis.experiments.episode_runners import run_episodes  # noqa: E402
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_world  # noqa: E402
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import CAUSAL_SERVER  # noqa: E402
from CausalDiagnosis.experiments.run_verification.replay_check import episode_replay, run_record_checks  # noqa: E402
from CausalDiagnosis.experiments.table_definitions.training_variants import asset_of  # noqa: E402

assert Path(CausalDiagnosis.__file__).resolve().is_relative_to(CHECKOUT), "the package of another checkout was imported"
assert numeric_configuration.in_effect(), "numpy was loaded before the numeric configuration was set"

plain_feed, plain_sleep = episode_replay.feed, time.sleep
slept_s = 0.0


def counted_sleep(seconds):
    global slept_s
    plain_sleep(seconds)
    slept_s += seconds


def no_verdict(*_, **__):
    raise RuntimeError("the timing needs no score")


time.sleep = counted_sleep
run_episodes.verify_episode = no_verdict  # the replay goes on without a score, whose grade table takes minutes to compute


def call(tool, **arguments):
    """The transcript line of one call of the server."""
    return {"kind": "call", "server": CAUSAL_SERVER, "tool": tool, "arguments": {**arguments, "response_format": "raw"}}


def lines_of(folder):
    return [json.loads(line) for line in (folder / "transcript.jsonl").read_text(encoding="utf-8").splitlines()]


def is_server_call(line):
    return line["kind"] == "call" and line.get("server") == CAUSAL_SERVER


def is_action(line):
    return line["kind"] == "call" and line.get("server") != CAUSAL_SERVER


def time_episode(episode, meta, scratch):
    """(times of the calls, replayed folder) of one recorded episode. At every point one server of the episode ranks the causes,
    estimates one repair, verifies every prediction stored so far and ranks the causes again."""
    folder = scratch / episode.name
    actions = sum(is_action(line) for line in lines_of(episode))
    points = {max(1, round(actions * k / POINTS)) for k in range(1, POINTS + 1)}
    left_out = re.search(r"left_out=\(([0-9, ]+)\)", (episode / "causal_diagnosis_server.py").read_text(encoding="utf-8"))
    left_out = tuple(int(level) for level in left_out.group(1).split(","))
    rank = call("rank_root_causes", branch_detail="compact")
    estimate = call("estimate_intervention_effect", action=f"replace:{meta['config']['components'][0]}")
    times, predictions, played, server = [], [], 0, None

    async def timed(line):
        slept, wall, cpu = slept_s, time.perf_counter(), time.process_time()
        await plain_feed(server, line)
        times.append((time.perf_counter() - wall, time.process_time() - cpu, slept_s - slept))

    async def feed(app, line):
        nonlocal played, server
        await plain_feed(app, line)
        played += is_action(line)
        if not is_action(line) or played not in points:
            return
        server = server or episode_replay.server_object(CAUSAL_SERVER, folder, meta, left_out, None)
        await timed(rank)
        await timed(estimate)
        predictions.append(json.loads(lines_of(folder)[-1]["answer"]).get("prediction_id"))
        for prediction in filter(None, predictions):
            await timed(call("verify_outcome", prediction_id=prediction))
        await timed(rank)

    store, _ = run_record_checks.store_of(meta)
    episode_replay.feed = feed
    try:
        episode_replay.replay_episode(episode, meta, scratch, store, load_world(None, asset_of(meta)))
    finally:
        episode_replay.feed = plain_feed
    assert played == actions, f"{played} of {actions} actions were replayed"
    return times, folder


def save_answers(folder, name):
    """(answers, error answers) of one replayed episode, whose answers and predictions are kept for the comparison."""
    out = ANSWERS / args.name
    out.mkdir(parents=True, exist_ok=True)
    answered = [line for line in lines_of(folder) if is_server_call(line)]
    (out / f"{name}.jsonl").write_text("".join(json.dumps({key: line[key] for key in ("tool", "arguments", "is_error", "answer")}) + "\n"
                                               for line in answered), encoding="utf-8")
    if (folder / "predictions.json").exists():
        shutil.copyfile(folder / "predictions.json", out / f"{name}.predictions.json")
    return len(answered), sum(bool(line["is_error"]) for line in answered)


def time_runs():
    rows = []
    for (layer, policy), run in runs.items():
        meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
        episodes = sorted(path for path in run.glob("seed*") if path.is_dir())
        for number, episode in enumerate(episodes, 1):
            with tempfile.TemporaryDirectory() as scratch:
                times, folder = time_episode(episode, meta, Path(scratch))
                answers, errors = save_answers(folder, f"{layer}_{policy}_{number}")
            assert times and answers == len(times), f"{answers} answers to {len(times)} calls"
            wall, cpu, slept = (f"{sum(column):.3f}" for column in zip(*times))
            rows.append(dict(zip(FIELDS, (args.name, args.commit, layer, policy, number, len(times), errors, wall, cpu, slept))))
            print(f"{args.name}: {layer} {policy} episode {number} of {len(episodes)}, {len(times)} calls, {errors} errors, {wall} s", flush=True)
    return rows


def mean(rows, name, run, value):
    values = [value(row) for row in rows if row["name"] == name and (row["layer"], row["policy"]) == run]
    return sum(values) / len(values)


def print_means(rows, names):
    """The seconds of the server per episode of each run, and the speedup of the last name over the first with the sleep left out."""
    measures = {"wall": lambda row: float(row["wall_s"]), "cpu": lambda row: float(row["cpu_s"]), "slept": lambda row: float(row["slept_s"]),
                "awake": lambda row: float(row["wall_s"]) - float(row["slept_s"])}
    for run in runs:
        means = {name: {key: mean(rows, name, run, value) for key, value in measures.items()} for name in names}
        for name, of in means.items():
            print(f"{' '.join(run)}, {name}: {of['wall']:.1f} s per episode, of which {of['slept']:.1f} s slept, CPU {of['cpu']:.1f} s")
        if len(names) == 2:
            print(f"{' '.join(run)}: {means[names[0]]['awake'] / means[names[1]]['awake']:.2f}x faster with the sleep left out")


def print_comparison():
    """One line on whether the answers of the two names are byte-identical. Returns whether they are."""
    ours, theirs = ({path.name: path for path in (ANSWERS / name).iterdir()} for name in (args.name, args.against))
    differing = sorted(name for name in ours.keys() | theirs.keys()
                       if name not in ours or name not in theirs or not filecmp.cmp(ours[name], theirs[name], shallow=False))
    files = sum(name.endswith(".predictions.json") for name in ours)
    answers, errors = (sum(int(row[key]) for row in new) for key in ("calls", "errors"))
    print(f"Answers byte-identical: {'no, see ' + ', '.join(differing) if differing else 'yes'} "
          f"({answers} answers, {errors} of them errors, {files} prediction files)")
    return not differing


new = time_runs()
rows = [row for row in read_times() if row["name"] != args.name] + new
with open(TIMES, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
print_means(rows, [args.against, args.name] if args.against else [args.name])
print(f"Times: {TIMES.relative_to(CLONE)}")
if args.against and not print_comparison():
    raise SystemExit(1)
