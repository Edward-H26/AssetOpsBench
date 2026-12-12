"""The check of run folders and results folders before they go to the branch of the runs (CausalDiagnosis/cluster_jobs/README.md, section 4, After a run): it reads
exactly the published set of each folder (public_record.published_files), copied into a staging folder, and passes only when
1. no file holds an absolute path (a machine path of CausalDiagnosis/utils/machine_paths.py, which the exported
   pages of the explorer shorten), the user name of this machine or a name of the names file, a URL of a host outside
   public_record.PUBLIC_HOSTS or an IPv4 address, a gzip file read as the text it holds; a machine path that the public source holds
   is let through (source_paths: the tracked files outside tests folders on the default branch of origin, whose commit the command
   prints first),
2. gitleaks finds no secret, once with the repository's .gitleaks.toml and once with its default rules alone, since that file
   leaves out every Markdown file and every path through tests, docs or examples, a gzip file read as the text check 1 reads and a
   gzip file whose opened content gitleaks passes over (an archive, a stream of another compressor) failing the check,
3. no file is larger than GitHub takes (MAX_FILE_BYTES, a warning above WARN_FILE_BYTES) and the set stays under MAX_PUSH_BYTES,
4. the ledger check of every run folder on the staged copy reads ("checked", []),
5. the default branch of origin holds a commit with the identity content of every run folder of record
   (verify_results_folder.check_record), so no run reads as of record on the branch of the runs whose identity content stands on no commit of the default branch of origin,
6. no staged file is a private file (its name ends in mcp_sessions.PRIVATE_SUFFIX, as the raw error output of a server start
   does), read from the name alone, so a published set that ledger.ignored or public_record.published_files ever let one into
   still never reaches the branch of the runs.

usage, from the fork root:
  python -m CausalDiagnosis.experiments.run_verification.publish_check FOLDER ... [--names FILE] [--into TREE]
With --into the published set of every folder is copied into TREE/<folder name> and checked there, as the user then commits it.
"""
import argparse
import getpass
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

from CausalDiagnosis.agents.utils.mcp_sessions import PRIVATE_SUFFIX
from CausalDiagnosis.utils import machine_paths

HERE = Path(__file__).resolve().parent

from CausalDiagnosis.experiments.run_verification import run_ledger as ledger  # noqa: E402
from CausalDiagnosis.experiments.run_verification import public_record  # noqa: E402
from CausalDiagnosis.experiments.run_verification import upload_manifest  # noqa: E402
from CausalDiagnosis.experiments.run_verification import verify_results_folder as verify_results  # noqa: E402

# GitHub's limits: https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github
# ("GitHub blocks files larger than 100 MiB", a warning above 50 MiB) and
# https://docs.github.com/en/get-started/using-git/troubleshooting-the-2-gb-push-limit ("a maximum 2 GiB limit for a single push")
MAX_FILE_BYTES = 100 * 2**20  # GitHub refuses a file above 100 MiB
WARN_FILE_BYTES = 50 * 2**20  # and warns above 50 MiB
MAX_PUSH_BYTES = 2 * 2**30  # and refuses a push above 2 GiB
ABSOLUTE_PATH = machine_paths.MACHINE_PATH  # under whatever folder, as the exported pages of the explorer shorten it
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>)\]]+", re.IGNORECASE)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
DEFAULT_RULES = "[extend]\nuseDefault = true\n"
GZIP_MAGIC = b"\x1f\x8b"  # the first two bytes of every gzip member (RFC 1952, section 2.3.1, ID1 and ID2)
# the last line of every opened copy that check 2 scans: a token of the shape of gitleaks's default rule github-pat, in hex so that no
# allowlist regex of .gitleaks.toml (example, dummy, xxxx and the like) matches it, and built here so that no scanner reads it in this
# file; a copy whose canary gitleaks does not report was not scanned as text (gitleaks passes over an archive whatever its name)
CANARY = "ghp_" + hashlib.sha256(b"publish_check canary").hexdigest()[:36]
TESTS_FOLDERS = frozenset({"tests", "test"})  # whose made-up paths a check must go on refusing, so they open no path of check 1
WRITTEN_BREAK = re.compile(r"\\[ntr]")  # a newline, a tab or a carriage return as a JSON or Python string writes it


def staged(folder, target):
    """Copies the published set of a folder into target byte for byte; returns the copied paths."""
    copied = []
    for rel in public_record.published_files(folder):
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(folder) / rel, target / rel)
        copied.append(target / rel)
    return copied


def published_text(path):
    """The text that check 1 reads in a file: its opened bytes (opened_bytes) decoded, a byte that is no UTF-8 replaced."""
    return opened_bytes(path).decode("utf-8", errors="replace")


def opened_bytes(path):
    """The bytes that the checks read in a file: a gzip stream (GZIP_MAGIC, whatever the file's name) opened, as the download opens a
    .gz file (raw_download.value_of), since the bytes of a compressed stream match a path by chance and hide the paths of the text the
    file holds. A file that does not open (no gzip stream, a cut one or a damaged one) is read as its bytes, so a broken file neither
    escapes check 1 nor stops it."""
    raw = path.read_bytes()
    if raw.startswith(GZIP_MAGIC):
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError, zlib.error):
            pass
    return raw


def path_pieces(match):
    """The machine paths that a match of ABSOLUTE_PATH stands for when check 1 compares it with the public source: a match runs on over
    a written newline, tab or carriage return (after which machine_paths starts a path but does not end one) and over the backslash
    of a written quote, so it is cut at each written break and loses its last backslashes, and the parts after a cut are searched again."""
    head, *rest = WRITTEN_BREAK.split(match)
    return [head.rstrip("\\"), *(m.group(0).rstrip("\\") for part in rest for m in ABSOLUTE_PATH.finditer(part))]


def source_paths(root):
    """(commit, paths): the machine paths, as path_pieces gives them, that the tracked files outside tests folders hold on the default
    branch of origin (code_identity.BRANCH_OF_RECORD) at the commit that the local ref names. Check 1 lets them through (box R): a
    model reads the example paths of a prompt and may write them back, and they are public already, while a change that was never
    pushed opens nothing. (None, an empty set) when root is no repository of its own or names no such branch, so every path stays a
    problem."""
    top = ledger.git_lines(root, "rev-parse", "--show-toplevel")
    commit = ledger.git_lines(root, "rev-parse", "--verify", "--quiet", f"{ledger.code_identity.BRANCH_OF_RECORD}^{{commit}}")
    if not top or not commit or Path(top[0]).resolve() != Path(root).resolve():
        return None, frozenset()
    blobs = [blob for path, blob in upload_manifest.commit_files(root, commit[0]).items() if not TESTS_FOLDERS & set(path.split("/")[:-1])]
    paths = set()
    for content in blob_contents(root, blobs):
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:  # no text, such as an image, whose bytes match a path only by chance
            continue
        paths.update(piece for m in ABSOLUTE_PATH.finditer(text) for piece in path_pieces(m.group(0)))
    return commit[0], frozenset(paths)


def blob_contents(root, blobs):
    """The content of each blob, read through one git cat-file --batch call as upload_manifest.blob_hashes reads them (that module lies
    in a list of run identity, this one in the list checks, so it is not changed for this reader)."""
    out, at = upload_manifest.git(root, "cat-file", "--batch", stdin="".join(f"{blob}\n" for blob in blobs).encode()), 0
    while at < len(out):
        header_end = out.index(b"\n", at)
        size = int(out[at:header_end].split()[2])
        yield out[header_end + 1:header_end + 1 + size]
        at = header_end + 1 + size + 1


def text_problems(path, names, source=frozenset()):
    """Check 1 on one file, as "<file>: <what>" lines; a machine path whose pieces (path_pieces) the public source holds (source_paths)
    is let through."""
    text = published_text(path)
    problems = [f"{path}: absolute path {m.group(0).strip()!r}" for m in ABSOLUTE_PATH.finditer(text)
                if not set(path_pieces(m.group(0))) <= source]
    problems += [f"{path}: URL {m.group(0)!r} of a host that no public file names" for m in URL.finditer(text)
                 if public_record.public_url(m.group(0)) is None]
    problems += [f"{path}: IPv4 address {m.group(0)!r}" for m in IPV4.finditer(text)]
    problems += [f"{path}: the name {name!r}" for name in names if name and name in text]
    return problems


def gitleaks_problems(folder, config):
    """Check 2 on a staged folder: gitleaks with the repository's rules and with its default rules alone, on the folder and on the
    opened bytes of each compressed file of it (compressed_files, opened_copies); a compressed file whose text cannot be read
    (unopened) or whose opened copy a scan did not read as text (opened_problems) is a problem."""
    tool = shutil.which("gitleaks")
    if tool is None:
        return ["gitleaks is not installed, so no secret scan ran"]
    reasons = {path: unopened(path) for path in compressed_files(folder)}
    problems = [reason for reason in reasons.values() if reason]
    unscanned = set()
    with tempfile.TemporaryDirectory() as scratch:
        plain = Path(scratch) / "default.toml"
        plain.write_text(DEFAULT_RULES, encoding="utf-8")
        opened = Path(scratch) / "opened"
        copies = opened_copies([path for path, reason in reasons.items() if not reason], opened)
        for rules in (config, plain):
            done = subprocess.run([tool, "dir", str(folder), "--config", str(rules), "--no-banner", "--redact", "--exit-code", "1"],
                                  capture_output=True, text=True)
            if done.returncode != 0:
                problems.append(f"gitleaks with {Path(rules).name} found a secret or failed: {(done.stdout + done.stderr).strip()[-400:]}")
            if copies:
                found, missed = opened_problems(tool, rules, opened, copies)
                problems += found
                unscanned |= missed
    return problems + [not_scanned(path) for path in sorted(unscanned)]


def compressed_files(folder):
    """The files below a folder that check 2 opens: every gzip stream, found by its first bytes (GZIP_MAGIC) whatever its name, and
    every file named .gz, which gitleaks passes over by its name, in path order."""
    def is_gzip(path):
        with open(path, "rb") as file:
            return file.read(len(GZIP_MAGIC)) == GZIP_MAGIC
    return sorted(p for p in Path(folder).rglob("*") if p.is_file() and (p.name.lower().endswith(".gz") or is_gzip(p)))


def not_scanned(path):
    return f"{path}: cannot be opened, its text was not scanned"


def unopened(path):
    """The problem of a compressed file whose text check 2 cannot scan, or None: a gzip stream that does not open (cut or damaged),
    though a reader opens a cut one to its first part, or that opens to a gzip stream again. A file that is no gzip stream is read
    as its bytes (opened_bytes)."""
    raw = path.read_bytes()
    if not raw.startswith(GZIP_MAGIC):
        return None
    try:
        if not gzip.decompress(raw).startswith(GZIP_MAGIC):
            return None
    except (OSError, EOFError, zlib.error):
        pass
    return not_scanned(path)


def opened_copies(files, opened):
    """The opened bytes of each of the compressed files (opened_bytes) with CANARY as their last line, written into opened as
    <k>.txt; returns {copy name: (file, the line of its canary)}. gitleaks (8.30.1) reads no .gz file and passes over every name
    that holds ".gz.", so the copies take neutral names; they keep the bytes, so gitleaks sees an archive or another compressed
    stream inside as it is and passes over it, which its canary then shows."""
    opened.mkdir()
    copies = {}
    for k, path in enumerate(files):
        body = opened_bytes(path)
        body += b"" if not body or body.endswith(b"\n") else b"\n"
        (opened / f"{k}.txt").write_bytes(body + CANARY.encode("ascii") + b"\n")
        copies[f"{k}.txt"] = (path, body.count(b"\n") + 1)
    return copies


def opened_problems(tool, rules, opened, copies):
    """(problems, files not scanned) of gitleaks on the copies of opened_copies: each finding other than a canary as a "<file>: ..."
    line that names the compressed file, and every file whose copy's canary gitleaks did not report. A run that leaves no readable
    report is one problem with every file not scanned, so the check fails closed."""
    report = opened.parent / "report.json"
    report.unlink(missing_ok=True)
    done = subprocess.run([tool, "dir", str(opened), "--config", str(rules), "--no-banner", "--redact", "--exit-code", "1",
                           "--report-format", "json", "--report-path", str(report)], capture_output=True, text=True)
    try:
        found = [f for f in json.loads(report.read_text(encoding="utf-8")) if Path(f["File"]).name in copies]
    except (OSError, ValueError):
        failed = f"gitleaks with {Path(rules).name} failed on the text of the .gz files: {(done.stdout + done.stderr).strip()[-400:]}"
        return [failed], {path for path, _line in copies.values()}
    canaries = {Path(f["File"]).name for f in found if f["StartLine"] == copies[Path(f["File"]).name][1]}
    problems = [f"{copies[Path(f['File']).name][0]}: gitleaks with {Path(rules).name} found {f['RuleID']} on line {f['StartLine']} of "
                "the text the file holds" for f in found if f["StartLine"] != copies[Path(f["File"]).name][1]]
    return problems, {path for name, (path, _line) in copies.items() if name not in canaries}


def size_problems(files):
    """Check 3: (problems, warnings)."""
    problems = [f"{p}: {p.stat().st_size} bytes, above GitHub's limit of {MAX_FILE_BYTES}" for p in files if p.stat().st_size > MAX_FILE_BYTES]
    warnings = [f"{p}: {p.stat().st_size} bytes, above GitHub's warning at {WARN_FILE_BYTES}" for p in files
                if WARN_FILE_BYTES < p.stat().st_size <= MAX_FILE_BYTES]
    total = sum(p.stat().st_size for p in files)
    if total > MAX_PUSH_BYTES:
        problems.append(f"the set holds {total} bytes, above the {MAX_PUSH_BYTES} of one push")
    return problems, warnings


def check(folders, into, names=(), config=None, source=None):
    """(problems, warnings) of the published set of the folders, staged under into; source is the second value of source_paths, read
    from run_data.ROOT when not given."""
    config = config or ledger.run_data.ROOT / ".gitleaks.toml"
    source = source_paths(ledger.run_data.ROOT)[1] if source is None else source
    names = [getpass.getuser(), *names]
    problems, files = [], []
    for folder in (Path(f) for f in folders):
        target = Path(into) / folder.name
        if target.exists():
            problems.append(f"{target} exists already")
            continue
        files += staged(folder, target)
        if (target / ledger.LEDGER).is_file():
            state, found = verify_results.check_ledger(target)
            if state != "checked" or found:
                problems.append(f"{folder.name}: the ledger check of the published copy reads {state}: {'; '.join(found[:5])}")
        if (target / "run.json").is_file():
            problems += verify_results.check_record(target)[1]
    problems += [f"{path}: a private file (*{PRIVATE_SUFFIX}), which no branch of the runs may hold"
                 for path in files if path.name.endswith(PRIVATE_SUFFIX)]
    for path in files:
        problems += text_problems(path, names, source)
    problems += gitleaks_problems(into, config)
    found, warnings = size_problems(files)
    return problems + found, warnings


def main(argv=None):
    ap = argparse.ArgumentParser(description="the check of run folders and results folders before a push to the branch of the runs")
    ap.add_argument("folders", nargs="+", help="run folders or results folders")
    ap.add_argument("--names", type=Path, help="a file of names that no public file may hold, one per line: account names, the scratch root")
    ap.add_argument("--into", type=Path, help="the folder of the branch of the runs, into which the published set is copied")
    a = ap.parse_args(argv)
    names = [line.strip() for line in a.names.read_text(encoding="utf-8").splitlines() if line.strip()] if a.names else []
    commit, source = source_paths(ledger.run_data.ROOT)
    branch = ledger.code_identity.BRANCH_OF_RECORD
    print(f"SOURCE_PATHS {branch} {commit} {len(source)} paths let through" if commit else
          f"SOURCE_PATHS none: {ledger.run_data.ROOT} holds no {branch}, so no path is let through")
    if a.into:
        problems, warnings = check(a.folders, a.into, names, source=source)
    else:
        with tempfile.TemporaryDirectory() as scratch:
            problems, warnings = check(a.folders, Path(scratch), names, source=source)
    for line in warnings:
        print(f"WARNING {line}")
    for line in problems:
        print(line)
    print(f"PUBLISH_CHECK_{'FAILED' if problems else 'OK'} {len(problems)} problems in {len(a.folders)} folders")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
