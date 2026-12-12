"""CausalDiagnosis/experiments/run_verification/publish_check.py on made-up run folders: each check fails on a folder that breaks it and passes on a
clean one, and the private files of a run never reach the copy."""
import getpass
import gzip
import json
import os
import random
import shutil
import subprocess

import pytest

from CausalDiagnosis.episode_viewer.explorer import raw_download
from CausalDiagnosis.experiments.run_verification import run_ledger as ledger
from CausalDiagnosis.experiments.run_verification import public_record
from CausalDiagnosis.experiments.run_verification import publish_check
from CausalDiagnosis.experiments.run_verification.tests import compressed_streams
from CausalDiagnosis.experiments.run_verification.tests.test_run_ledger import _meta


def _clean_run(root):
    run_dir = root / "static_scripted_20261113-120000"
    (run_dir / "seed000000").mkdir(parents=True)
    facts = root / "facts.jsonl"
    facts.write_text("{}\n", encoding="utf-8")
    ledger.start(run_dir, _meta(facts), ["--seeds", "1", "--out", str(root)])
    (run_dir / "seed000000" / "episode.json").write_text(json.dumps({"seed": 0, "facts_path": "facts.jsonl"}), encoding="utf-8")
    ledger.ledger_file.add_episode(run_dir, "seed000000", {"seed": 0, "block": "[100,100,0,90]"})
    (run_dir / "run.json").write_text(json.dumps({"ended": "2026-11-13T12:05:00", "model": "m"}), encoding="utf-8")
    ledger.finish(run_dir)
    return run_dir


def _check(tmp_path, run_dir, **kwargs):
    into = tmp_path / "branch"
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir()
    return publish_check.check([run_dir], into, **kwargs)


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_a_clean_run_passes_and_its_private_file_stays_behind(tmp_path):
    run_dir = _clean_run(tmp_path / "runs")
    assert (run_dir / public_record.PRIVATE_FILE).is_file()
    problems, warnings = _check(tmp_path, run_dir)
    assert problems == [] and warnings == []
    assert not (tmp_path / "branch" / run_dir.name / public_record.PRIVATE_FILE).exists()


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
@pytest.mark.parametrize("text, words", [("/home/someone/runs/x.json", "absolute path"), ("http://10.1.2.3:31000/v1", "URL"),
                                         ("on 10.1.2.3 today", "IPv4"), (getpass.getuser(), "the name"),
                                         ("token ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "gitleaks")])
def test_a_file_that_names_a_path_a_host_a_user_or_a_secret_fails_the_check(tmp_path, text, words):
    run_dir = _clean_run(tmp_path / "runs")
    (run_dir / "seed000000" / "report.md").write_text(f"a line of the report: {text}\n", encoding="utf-8")
    ledger.append_event(run_dir, "test", "report written after the run", {"seed000000/report.md": (None, ledger.sha256_of(run_dir / "seed000000" / "report.md"))})
    problems, _ = _check(tmp_path, run_dir)
    assert any(words in problem for problem in problems), problems


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_a_file_changed_after_the_ledger_and_a_file_too_large_for_github_fail_the_check(tmp_path, monkeypatch):
    run_dir = _clean_run(tmp_path / "runs")
    (run_dir / "seed000000" / "episode.json").write_text('{"changed": true}\n', encoding="utf-8")
    problems, _ = _check(tmp_path, run_dir)
    assert any("ledger check of the published copy" in problem for problem in problems), problems
    run_dir = _clean_run(tmp_path / "again")
    monkeypatch.setattr(publish_check, "MAX_FILE_BYTES", 10)
    monkeypatch.setattr(publish_check, "WARN_FILE_BYTES", 5)
    problems, warnings = _check(tmp_path, run_dir)
    assert any("above GitHub's limit" in problem for problem in problems) and problems


def test_without_gitleaks_the_check_fails_closed(tmp_path, monkeypatch):
    run_dir = tmp_path / "results"
    run_dir.mkdir()
    (run_dir / "INDEX.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(publish_check.shutil, "which", lambda name: None)
    problems, _ = _check(tmp_path, run_dir)
    assert problems == ["gitleaks is not installed, so no secret scan ran"]


WORDS = ["pump", "valve", "flow", "reads", "the", "bar", "rises", "falls"]


def _gzip_whose_bytes_read_as_a_path():
    """The gzip bytes of a few JSON lines that hold no machine path, chosen so that the bytes, read as text, hold one by chance."""
    for seed in range(20000):
        rnd = random.Random(seed)
        text = "".join(json.dumps({"call": rnd.randrange(10**6), "raw": " ".join(rnd.choice(WORDS) for _ in range(40))}) + "\n"
                       for _ in range(8))
        packed = gzip.compress(text.encode("utf-8"), mtime=0)
        if publish_check.ABSOLUTE_PATH.search(packed.decode("utf-8", errors="replace")):
            assert not publish_check.ABSOLUTE_PATH.search(text)
            return packed
    pytest.fail("no gzip of 20000 contents reads as a path by chance, so the test proves nothing")


def _run_with_bytes(root, rel, data):
    run_dir = _clean_run(root)
    (run_dir / rel).parent.mkdir(parents=True, exist_ok=True)
    (run_dir / rel).write_bytes(data)
    ledger.append_event(run_dir, "test", "a file written after the run", {rel: (None, ledger.sha256_of(run_dir / rel))})
    return run_dir


def _run_with_raw_answers(root, packed):
    return _run_with_bytes(root, "seed000000/raw_answers.jsonl.gz", packed)


def test_check_1_reads_a_gzip_file_as_the_text_it_holds(tmp_path):
    """Compressed bytes that read as a path by chance are no finding, and a path in the text that the gzip file holds is one, as the
    download opens the file (raw_download.value_of)."""
    problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / "chance", _gzip_whose_bytes_read_as_a_path()))
    assert not [problem for problem in problems if "raw_answers.jsonl.gz" in problem], problems
    inside = gzip.compress(b'{"cwd": "/home/someone/runs/x.json"}\n', mtime=0)
    assert not publish_check.ABSOLUTE_PATH.search(inside.decode("utf-8", errors="replace"))  # no byte run of the file reads as the path
    problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / "inside", inside))
    assert any("raw_answers.jsonl.gz: absolute path '/home/someone/runs/x.json'" in problem for problem in problems), problems


def test_check_1_finds_in_a_gzip_file_what_it_finds_in_the_text_the_file_holds(tmp_path):
    """On random texts with and without a path, a host, an address or a name, check 1 of the gzip file equals check 1 of the text that
    the download opens it to (raw_download.value_of), and a file named .gz that is no gzip file, a cut one or a damaged one is checked
    on its bytes without an error."""
    pieces = [*WORDS, "/home/someone/runs/x.json", "http://10.1.2.3:31000/v1", "on 10.1.2.3 today", "someuser"]
    plain, packed, misnamed = tmp_path / "answers.jsonl", tmp_path / "answers.jsonl.gz", tmp_path / "plain.jsonl.gz"

    def found(path):
        return sorted(line[len(f"{path}: "):] for line in publish_check.text_problems(path, ["someuser"]))

    def as_bytes(name, data):
        (tmp_path / f"{name}.gz").write_bytes(data)
        (tmp_path / f"{name}.bin").write_bytes(data)
        return found(tmp_path / f"{name}.gz") == found(tmp_path / f"{name}.bin")

    for seed in range(40):
        rnd = random.Random(seed)
        text = " ".join(rnd.choice(pieces) for _ in range(rnd.randrange(1, 60))) + "\n"
        plain.write_text(text, encoding="utf-8")
        packed.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
        misnamed.write_text(text, encoding="utf-8")
        assert raw_download.value_of(packed) == text
        assert found(packed) == found(plain) == found(misnamed), (seed, text)
        assert as_bytes("cut", packed.read_bytes()[: len(packed.read_bytes()) // 2]), seed
    whole = gzip.compress("".join(f"{piece} {k}\n" for k, piece in enumerate(pieces * 20)).encode("utf-8"), mtime=0)
    damaged = compressed_streams.damaged_stream(whole)
    assert damaged is not None, "no flipped byte gives a damaged stream, so the case proves nothing"
    assert as_bytes("damaged", damaged)


def _github_token(seed):
    """A GitHub token of the shape that gitleaks's default rules find, built at run time so that no secret scanner reads one in this
    file."""
    return "ghp_" + format(random.Random(seed).getrandbits(144), "036x")


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_check_2_finds_a_secret_in_the_text_that_a_gzip_file_holds(tmp_path):
    """gitleaks reads no .gz file, so check 2 also scans the text that check 1 reads in one: the token that check 2 finds in a plain
    file (the positive control) is found in a gzip file and in a plain file named .gz, each finding naming the file, and a gzip file
    without a token gives no finding."""
    line = f'{{"raw": "token {_github_token(0)}"}}\n'.encode("utf-8")
    run_dir = _clean_run(tmp_path / "plain")
    (run_dir / "seed000000" / "report.md").write_bytes(line)
    ledger.append_event(run_dir, "test", "report written after the run", {"seed000000/report.md": (None, ledger.sha256_of(run_dir / "seed000000" / "report.md"))})
    problems, _ = _check(tmp_path, run_dir)
    assert any("gitleaks" in problem for problem in problems), problems
    for name, data in (("gzip", gzip.compress(line, mtime=0)), ("named", line)):
        problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / name, data))
        assert any(problem.split(": ")[0].endswith("raw_answers.jsonl.gz") and "gitleaks" in problem for problem in problems), (name, problems)
    problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / "clean", gzip.compress(b'{"raw": "pump valve"}\n', mtime=0)))
    assert not [problem for problem in problems if "gitleaks" in problem], problems


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_check_2_fails_on_a_gzip_file_whose_text_it_cannot_read(tmp_path):
    """A gzip stream that is cut, damaged or opens to a gzip stream again hides its text from gitleaks and from check 1, though a reader
    opens a cut one to its first part, so check 2 reports it; a whole gzip file and a file named .gz that is no gzip stream (read as its
    bytes) are not reported."""
    whole = gzip.compress("".join(f'{{"raw": "token {_github_token(k)}"}}\n' for k in range(50)).encode("utf-8"), mtime=0)
    damaged = compressed_streams.damaged_stream(whole)
    assert damaged is not None, "no flipped byte gives a damaged stream, so the case proves nothing"
    for name, data in (("cut", whole[: len(whole) // 2]), ("damaged", damaged), ("twice", gzip.compress(whole, mtime=0))):
        problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / name, data))
        assert any(problem.endswith("raw_answers.jsonl.gz: cannot be opened, its text was not scanned") for problem in problems), (name, problems)
    for name, data in (("whole", whole), ("text", b'{"raw": "pump valve"}\n')):
        problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / name, data))
        assert not [problem for problem in problems if "cannot be opened" in problem], (name, problems)


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_check_2_fails_on_a_gzip_file_whose_opened_content_gitleaks_passes_over(tmp_path):
    """A gzip file that opens to a tar or zip archive or to a stream of another compressor holds a token that gitleaks never reads,
    since it passes over such content whatever the file's name; check 2 learns that from gitleaks itself, not from a list of formats,
    and reports the file, while a gzip file of the same text is scanned and its token found."""
    text = f'{{"raw": "token {_github_token(1)}"}}\n'.encode("utf-8")
    for kind in compressed_streams.KINDS:
        problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / kind, gzip.compress(compressed_streams.archive_of(kind, text), mtime=0)))
        assert any(problem.endswith("raw_answers.jsonl.gz: cannot be opened, its text was not scanned") for problem in problems), (kind, problems)
    problems, _ = _check(tmp_path, _run_with_raw_answers(tmp_path / "text", gzip.compress(text, mtime=0)))
    assert not [problem for problem in problems if "cannot be opened" in problem], problems
    assert any(problem.split(": ")[0].endswith("raw_answers.jsonl.gz") and "gitleaks" in problem for problem in problems), problems


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_both_checks_open_a_gzip_file_by_its_first_bytes_whatever_its_name(tmp_path):
    """A gzip stream named .tgz, .GZ or with no suffix is opened as one named .gz is: check 1 finds the machine path and check 2 the
    token of the text it holds, each naming the file."""
    text = f'{{"cwd": "/home/someone/runs/x.json", "raw": "token {_github_token(2)}"}}\n'.encode("utf-8")
    packed = gzip.compress(text, mtime=0)
    assert not publish_check.ABSOLUTE_PATH.search(packed.decode("utf-8", errors="replace"))  # no byte run of the file reads as the path
    for name in ("raw_answers.tgz", "raw_answers.jsonl.GZ", "raw_answers"):
        problems, _ = _check(tmp_path, _run_with_bytes(tmp_path / name.replace(".", "_"), f"seed000000/{name}", packed))
        named = [problem for problem in problems if problem.split(": ")[0].endswith("/" + name)]
        assert any(": absolute path '/home/someone/runs/x.json'" in problem for problem in named), (name, problems)
        assert any(": gitleaks with " in problem for problem in named), (name, problems)


def _finding(problem):
    """(file, rule set, line) of a finding of check 2 in the opened text of a gzip file, or the problem itself."""
    file, found, rest = problem.partition(": gitleaks with ")
    words = rest.split()
    return (file, words[0], words[5]) if found and rest.endswith(" of the text the file holds") else problem


def _line_of(body, piece):
    return body[:body.index(piece)].count(b"\n") + 1


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_check_2_names_the_file_and_the_line_of_each_token_in_several_gzip_files(tmp_path):
    """Several gzip files in one folder, the first without a token: each token is reported for its own file at its line of the opened
    text under both rule sets, whether the text ends in a newline or not, has CRLF line ends, holds a NUL byte or a line above 100 KB
    in a copy of several hundred KB; no other line is reported and no file is reported as not scanned."""
    token = _github_token(3).encode("utf-8")
    bodies = {"a_clean.jsonl.gz": b'{"raw": "pump valve"}\n',
              "b_no_final_newline.jsonl.gz": b'{"raw": "pump"}\n{"raw": "token ' + token + b'"}',
              "c_crlf.jsonl.gz": b'{"raw": "pump"}\r\n{"raw": "token ' + token + b'"}\r\n',
              "d_nul.jsonl.gz": b'{"raw": "pump\x00"}\n{"raw": "token ' + token + b'"}\n',
              "e_long.jsonl.gz": b"y" * 120_000 + b"\n" + b'{"raw": "pump valve flow"}\n' * 10_000 + b'{"raw": "token ' + token + b'"}'}
    folder = tmp_path / "staged"
    folder.mkdir()
    for name, body in bodies.items():
        (folder / name).write_bytes(gzip.compress(body, mtime=0))
    problems = publish_check.gitleaks_problems(folder, ledger.run_data.ROOT / ".gitleaks.toml")
    assert set(map(_finding, problems)) == {(str(folder / name), rules, str(_line_of(body, token)))
                                            for name, body in bodies.items() if token in body
                                            for rules in (".gitleaks.toml", "default.toml")}, problems


def test_check_2_fails_closed_when_gitleaks_fails_on_the_opened_copies(tmp_path, monkeypatch):
    """A gitleaks that scans the folder but fails on the opened copies and writes no report: check 2 reports that failure and the gzip
    file as not scanned, so it never passes a file whose text no scan read."""
    fake = tmp_path / "bin" / "gitleaks"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\ncase "$2" in */opened) exit 1;; esac\nexit 0\n', encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setattr(publish_check.shutil, "which", lambda name: str(fake) if name == "gitleaks" else None)
    folder = tmp_path / "staged"
    folder.mkdir()
    (folder / "raw_answers.jsonl.gz").write_bytes(gzip.compress(b'{"raw": "pump valve"}\n', mtime=0))
    problems = publish_check.gitleaks_problems(folder, ledger.run_data.ROOT / ".gitleaks.toml")
    assert any("failed on the text of the .gz files" in problem for problem in problems), problems
    assert f"{folder / 'raw_answers.jsonl.gz'}: cannot be opened, its text was not scanned" in problems, problems


PROMPT_PATH = "/path/to/sensor_data.json"  # an example path of a prompt that the public source holds, which a model reads and may write back


def _git(root, *args):
    identity = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org",
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True, env={**os.environ, **identity}).stdout.strip()


def _public_source(root, files, pushed=True):
    """A fork whose files (path: text) stand on its commit and, when pushed, on the default branch of origin as last fetched; returns
    the commit."""
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "one")
    if pushed:
        _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
        _git(root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    return _git(root, "rev-parse", "HEAD")


def _run_with_files(root, files):
    run_dir = _clean_run(root)
    for rel, text in files.items():
        (run_dir / rel).write_text(text, encoding="utf-8")
    ledger.append_event(run_dir, "test", "files written after the run", {rel: (None, ledger.sha256_of(run_dir / rel)) for rel in files})
    return run_dir


def _absolute_paths(problems, name):
    """The paths, as check 1 writes them, that it reports in the files of that name."""
    return sorted(problem.split(": absolute path ", 1)[1] for problem in problems
                  if ": absolute path " in problem and problem.split(": absolute path ", 1)[0].endswith("/" + name))


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_check_1_lets_through_a_path_that_the_public_source_holds_and_no_other(tmp_path, monkeypatch):
    """Box R (3216): check 1 lets through a machine path that a tracked file outside tests folders holds on the default branch of origin
    (code_identity.BRANCH_OF_RECORD), such as an example path of a prompt that a model read and wrote back, in plain text, inside a JSON
    string and before a newline written once or twice, and nothing else: a path one segment longer or shorter, a path behind a written
    newline in the same match, and a path that only a tests folder, a commit that origin lacks or an uncommitted edit holds stay
    problems; so does every path when the fork names no default branch of origin, is no repository or lies inside another one."""
    monkeypatch.setattr(publish_check, "gitleaks_problems", lambda folder, config: [])
    source = tmp_path / "fork"
    _public_source(source, {"agents/prompts.py": f'EXAMPLE = "save the readings to {PROMPT_PATH} and stop"\n',
                            "agents/tests/test_prompts.py": 'PLANTED = "/opt/made_up/work/model.bin"\n'})
    (source / "agents" / "later.py").write_text('LATER = "/srv/later/only.json"\n', encoding="utf-8")
    _git(source, "add", "-A")
    _git(source, "commit", "-q", "-m", "two, which origin lacks")
    (source / "agents" / "prompts.py").write_text(f'EXAMPLE = "save the readings to {PROMPT_PATH} and stop"\nEDIT = "/srv/edit/only.json"\n',
                                                  encoding="utf-8")
    prompt = f'Save the readings to {PROMPT_PATH}\nThen read "{PROMPT_PATH}" again.'
    refused = ["/home/someone/runs/x.json", f"{PROMPT_PATH}/more", "/path/to", "/opt/made_up/work/model.bin", "/srv/later/only.json",
               "/srv/edit/only.json"]
    run_dir = _run_with_files(tmp_path / "runs", {
        "seed000000/llm_calls.json": json.dumps([{"prompt": prompt, "step": json.dumps({"thought": f"{PROMPT_PATH}\nThought"})}]),
        "seed000000/react_log.txt": f"Action: save to {PROMPT_PATH} now\n",
        "seed000000/report.md": "".join(f"a line with {path} in it\n" for path in refused),
        "seed000000/mixed.json": json.dumps({"text": f"{PROMPT_PATH}\n/home/someone/runs/y.json"})})
    monkeypatch.setattr(ledger.run_data, "ROOT", source)
    problems, _ = _check(tmp_path, run_dir)
    assert _absolute_paths(problems, "llm_calls.json") == [] and _absolute_paths(problems, "react_log.txt") == [], problems
    assert _absolute_paths(problems, "report.md") == sorted(repr(path) for path in refused), problems
    assert len(_absolute_paths(problems, "mixed.json")) == 1 and "/home/someone/runs/y.json" in _absolute_paths(problems, "mixed.json")[0]
    local = tmp_path / "local"
    _public_source(local, {"agents/prompts.py": f'EXAMPLE = "save the readings to {PROMPT_PATH} and stop"\n'}, pushed=False)
    (tmp_path / "plain").mkdir()
    for root in (local, tmp_path / "plain", source / "agents"):
        monkeypatch.setattr(ledger.run_data, "ROOT", root)
        problems, _ = _check(tmp_path, run_dir)
        assert len(_absolute_paths(problems, "llm_calls.json")) == 3 and _absolute_paths(problems, "react_log.txt"), (root, problems)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_check_1_lets_through_exactly_the_paths_of_the_public_source_on_random_texts(tmp_path, monkeypatch):
    """On random texts of made-up machine paths, some held by the public source and some not (among them held paths one segment longer
    and shorter), in a plain file and in a JSON file, check 1 reports exactly the paths that the source does not hold."""
    monkeypatch.setattr(publish_check, "gitleaks_problems", lambda folder, config: [])
    fork_root = ledger.run_data.ROOT
    for seed in range(8):
        rnd = random.Random(seed)
        made = sorted({"/" + "/".join(f"{rnd.choice(WORDS)}{rnd.randrange(100)}" for _ in range(rnd.randrange(2, 5))) for _ in range(12)})
        held = set(rnd.sample(made, 6))
        others = sorted({*made, *(path + "/x" for path in held), *(path.rsplit("/", 1)[0] for path in held if path.count("/") > 2)} - held)
        tokens = [rnd.choice([*sorted(held), *others]) for _ in range(30)]
        assert held & set(tokens) and set(others) & set(tokens), "the text holds no held or no other path, so the case proves nothing"
        source = tmp_path / f"fork{seed}"
        _public_source(source, {"prompts/examples.py": "".join(f'EXAMPLE_{k} = "{path}"\n' for k, path in enumerate(sorted(held)))})
        text = " ".join(tokens) + " end"
        monkeypatch.setattr(ledger.run_data, "ROOT", fork_root)
        run_dir = _run_with_files(tmp_path / f"runs{seed}", {"seed000000/notes.txt": text + "\n", "seed000000/calls.json": json.dumps({"text": text})})
        monkeypatch.setattr(ledger.run_data, "ROOT", source)
        problems, _ = _check(tmp_path, run_dir)
        expected = sorted(repr(token) for token in tokens if token not in held)
        assert _absolute_paths(problems, "notes.txt") == expected and _absolute_paths(problems, "calls.json") == expected, (seed, problems)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_check_names_the_branch_and_the_commit_whose_paths_it_lets_through(tmp_path, monkeypatch, capsys):
    """The local copy of the default branch of origin can be older than origin, so the command names the branch and the commit that it
    read the public source from, or says that it read none and lets no path through."""
    monkeypatch.setattr(publish_check, "gitleaks_problems", lambda folder, config: [])
    run_dir = _run_with_files(tmp_path / "runs", {"seed000000/react_log.txt": f"Action: save to {PROMPT_PATH} now\n"})
    commit = _public_source(tmp_path / "fork", {"agents/prompts.py": f'EXAMPLE = "save the readings to {PROMPT_PATH} and stop"\n'})
    _public_source(tmp_path / "local", {"agents/prompts.py": f'EXAMPLE = "save the readings to {PROMPT_PATH} and stop"\n'}, pushed=False)
    for name, line in (("fork", f"SOURCE_PATHS refs/remotes/origin/HEAD {commit} "), ("local", "SOURCE_PATHS none: ")):
        monkeypatch.setattr(ledger.run_data, "ROOT", tmp_path / name)
        publish_check.main([str(run_dir), "--into", str(tmp_path / f"branch_{name}")])
        out = capsys.readouterr().out
        assert any(printed.startswith(line) for printed in out.splitlines()), (name, out)


def test_the_check_refuses_a_staged_private_file_even_when_the_published_set_lets_one_in(tmp_path, monkeypatch):
    """The raw error output of a server start lies in a private file beside its log, which the published set leaves out
    (ledger.ignored): on a clean run the check names no private file, and when ledger.ignored ever left out nothing, so that
    the published set holds the private file, the check reports that staged file by its name alone."""
    monkeypatch.setattr(publish_check, "gitleaks_problems", lambda folder, config: [])
    run_dir = _clean_run(tmp_path / "runs")
    planted = "seed000000/hidden/rig.0.stderr.private"
    (run_dir / planted).parent.mkdir(parents=True, exist_ok=True)
    (run_dir / planted).write_text("raw error output\n", encoding="utf-8")

    def refused(problems):
        return sorted(p.split(": ", 1)[0].split(run_dir.name + "/", 1)[1] for p in problems if ": a private file (" in p)

    assert refused(_check(tmp_path, run_dir, source=frozenset())[0]) == []
    monkeypatch.setattr(ledger.hashing, "ignored", lambda relative: False)
    assert planted in public_record.published_files(run_dir)
    assert refused(_check(tmp_path, run_dir, source=frozenset())[0]) == [planted]
