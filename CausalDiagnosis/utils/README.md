# utils

Small helpers that every folder may use. No module here imports another folder of CausalDiagnosis when it is imported. `model_request_retry.py` imports the token clock of the environment at call time, in the two functions that read the folder of the episode from it.

## What lives here

| File | What it does |
| --- | --- |
| `paths.py` | the one place that knows where things are: the folders of the repository, every generated location, and the lookup of a preset by name |
| `machine_paths.py` | the one definition of a machine path of any machine: what the pages of the explorer and the error log of each server start write shortened, and what check 1 of the publish check refuses |
| `json_digest.py` | the canonical digest of a JSON value |
| `atomic_writes_and_locks.py` | writes that never leave a half-written file, and file locks |
| `download_retry.py` | the one retry policy of every fetch from outside the machine: a timeout that a slow link passes, retries counted only while nothing arrives, and a download that goes on from the bytes it kept |
| `llm_backends.py` | the model client of every agent and of the judge, built on AssetOpsBench's client |
| `frameworks.py` | the registry of the frameworks under `frameworks/`: it reads each declaration as data and loads a framework only when a run names it |
| `numeric_configuration.py` | the numeric configuration of the processes that import the package before numpy loads and of the servers that the launcher files of `episode_launchers.py` and `server_launchers.py` start, the settings of OpenBLAS and of the dispatch of numpy on x86-64 and none on other machines, which the import root of the package assigns and those launcher files write into the environment of their servers |
| `code_mode/` | the interpreter of program plans: the check of a program written in a safe subset of Python before anything runs, and its walk over plain data in a locked worker process that asks its host for every call |
| `csv_rows.py` | the write of rows to a CSV file and the reading back of a cell as a flag or a number |
| `json_files.py` | an atomic JSON write and a JSON read with a default for a missing file |
| `episode_trace.py` | the trace of an episode: every model call and every plan of the CausalDiagnosis controller appended to `trace.jsonl` while the episode plays, so that a run killed in the middle of an episode keeps them |
| `model_request_retry.py` | the one retry policy of the model clients: a request that the service fails is attempted again after the registered wait, and inside an episode within the time left before the wall limit of the row |
| `model_failures.py` | the ledger of the failed attempts of model requests in one episode, whose spans the thinking clock does not charge |
| `model_reply_room.py` | the room a reply has on the served model |
| `outside_calls.py` | the ledger of the waits of one episode inside calls to tools outside the environment, which the thinking clock does not charge where no model request is open, and of the writes of the episode's trace, which it does not charge at all |
| `public_rules/` | rules of the environment that its readers share, written over the public values of the profile alone, so that the agent and the diagnostics server import one copy |

## How to use it

```bash
python -m CausalDiagnosis utils paths GRIDS
```

prints a location by its name, so that a shell script and the Python code read one place.

## How to add to it

A helper belongs here only when two or more folders use it. A new generated location gets a name in `paths.py`, an ignore rule in `CausalDiagnosis/.gitignore`, and is then checked by `experiments/run_verification/tests/test_generated_locations.py`.
