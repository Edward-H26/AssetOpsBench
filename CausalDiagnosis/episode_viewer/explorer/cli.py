"""The two commands of the episode explorer:

    python -m CausalDiagnosis episode_viewer explorer serve --runs <folder> [--port N] [--hidden]
    python -m CausalDiagnosis episode_viewer explorer export <episode folder> --out <file.html> [--hidden] [--input NAME=PATH ...]

serve starts the explorer for ordinary run folders under --runs on http://127.0.0.1:N/. export writes the page of one episode as
one HTML file with its style, script and data inline and no network reference, never into the run folder and never inside
the fork. Declared runs are local reviews with scores and available reference material included by default.
The ordinary explorer page also holds the one JSON file that its Download raw JSON button saves (raw_download.py). Every text of the page
has its machine paths and the machine name shortened, as the Files tab shortens its copy of a file. --hidden, off by default,
adds the hidden side (the true combination, the verdict, the hidden log and losses, and in that JSON file every file of the folder
that the page does not show) for a person who reads the page on their own machine; the page opens with that side switched off
all the same. An episode of a declared run, whose run.json has the format declared_episode_run, gets the page of declared_page.py
in place of the explorer's.
"""
import argparse
import json
import tempfile
from pathlib import Path

from CausalDiagnosis.experiments.episode_runners.run_folder_layout import refuse_page_output
from CausalDiagnosis.utils.paths import ROOT

STATIC = Path(__file__).resolve().parent / "static"


def _files(out, hidden):
    """The texts of an exported page by the URL the page asks for them."""
    found = {"data/data.json": (out / "data.json").read_text(),
             "hidden-status.json": json.dumps({"served": bool(hidden)})}
    for part in ("files", "levels", "hidden_files", "hidden_levels") if hidden else ("files", "levels"):
        for p in sorted((out / part).rglob("*")):
            if p.is_file():
                found["data/" + p.relative_to(out).as_posix()] = p.read_text(errors="replace")
    if hidden:
        found["data/hidden.json"] = (out / "hidden.json").read_text()
    return found


def _within(target, source):
    # On a case-insensitive volume, differently spelled paths can reach the same directory.
    return target.is_relative_to(source) or any(part.exists() and part.samefile(source)
                                               for part in (target, *target.parents))


def _review_destination(out_file, inputs):
    """Do not follow output aliases or replace a source dataset with its review."""
    out = Path(out_file).absolute()
    if any(part.is_symlink() for part in (out, *out.parents)):
        raise SystemExit("the private output path must not contain a symbolic link")
    target = out.resolve()
    if target.exists() and (not target.is_file() or target.stat().st_nlink != 1):
        raise SystemExit("the private output must be a regular file without links")
    for item in inputs:
        _, separator, value = item.partition("=")
        if not separator or not value.strip():
            raise SystemExit("expected --input NAME=PATH")
        try:
            source = Path(value).resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            raise SystemExit("cannot resolve a review input") from None
        if _within(target, source):
            raise SystemExit("the private output must be outside every input")
    return target


def export(episode, out_file, hidden=False, *, inputs=()):
    from . import declared_page

    folder = Path(episode).resolve()
    private = declared_page.is_declared(folder)
    inputs = tuple(inputs)
    target = _review_destination(out_file, inputs) if private else Path(out_file).resolve()
    refuse_page_output(target)
    if target.is_relative_to(folder.parent):
        raise SystemExit(f"{target} lies inside the run folder, whose files the run ledger hashes")
    if private:
        if _within(target, folder.parent) or _within(target, ROOT):
            raise SystemExit("the private output must be outside the fork and the run folder")
        page = declared_page.page(folder, inputs)
        target.parent.mkdir(parents=True, exist_ok=True)
        # A private review must not inherit a shared output file's permissions or overwrite a hard link.
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            fresh = Path(tmp) / "review.html"
            with fresh.open("x", encoding="utf-8", errors="replace") as output:
                fresh.chmod(0o600)
                output.write(page)
            fresh.replace(target)
        return target
    if inputs:
        raise SystemExit("--input is only available for a declared episode")
    from . import data, raw_download  # here and not at module level, so the module also loads by its path alone, as a script does
    with tempfile.TemporaryDirectory(prefix="explorer_export_") as tmp:
        data.build(folder, Path(tmp), hidden=hidden)
        files = _files(Path(tmp), hidden)
    # a page that may be passed on carries no machine path or machine name in any text it embeds, the hidden side with the option included
    files = {url: data.shorten_paths(text, folder.parent) for url, text in files.items()}
    files["download.json"] = raw_download.bundle_text(folder.parent, folder, hidden, shorten=True)  # shortened file by file, before it is parsed
    # the JSON element may hold any text but its own closing tag
    payload = json.dumps(files).replace("</", "<\\/")
    html = (STATIC / "index.html").read_text()
    html = html.replace('<link rel="stylesheet" href="app.css">', "<style>\n" + (STATIC / "app.css").read_text() + "\n</style>")
    html = html.replace('<script src="app.js" defer></script>\n', "")
    script = (STATIC / "app.js").read_text().replace("</script", "<\\/script")
    html = html.replace("</body>", f'<script type="application/json" id="explorer-data">{payload}</script>\n<script>\n{script}\n</script>\n</body>')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return target


def parser():
    ap = argparse.ArgumentParser(prog="python -m CausalDiagnosis episode_viewer explorer", description="The episode explorer: served on this machine, or one episode as one file.")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve", help="serve ordinary runs on 127.0.0.1, excluding declared runs")
    s.add_argument("--runs", required=True, help="the folder that holds the run folders")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--hidden", action="store_true", default=False, help="also send the ground truth, for a person on this computer")
    e = sub.add_parser("export", help="write the page of one episode as one HTML file")
    e.add_argument("episode", help="an episode folder of a run, such as <run folder>/seed000015")
    e.add_argument("--out", required=True, help="the HTML file to write, outside the fork and the run folder")
    e.add_argument("--hidden", action="store_true", default=False, help="include ground truth for ordinary runs (declared reviews always include evaluation data)")
    e.add_argument("--input", dest="inputs", action="append", default=[], metavar="NAME=PATH",
                   help="include the reference answer from the original declared data, one local input per option")
    return ap


def main(argv):
    args = parser().parse_args(argv)
    if args.command == "serve":
        from . import server  # here and not at module level, as data in export
        server.serve(args.runs, args.port, args.hidden)
    else:
        print(export(args.episode, args.out, args.hidden, inputs=args.inputs))
