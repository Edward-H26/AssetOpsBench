"""The server of the episode explorer: the page of every episode of the run folders under one folder, on this machine only.

It binds 127.0.0.1 and nothing else, answers GET and HEAD alone, and serves:
  /                                   a redirect to the first played episode, or a sentence when there is none
  /e/<run>/<episode>/                 the page (static/index.html), with app.js and app.css beside it
  /e/<run>/<episode>/hidden-status.json   whether this server sends the hidden side
  /e/<run>/<episode>/data/...         what data.build writes for that episode, built on the first request into a cache
                                      folder outside the runs folder
  /e/<run>/<episode>/download.json    every file of the episode folder in full as one JSON file, saved as <run>__<episode>.json
  /e/<run>/<episode>/download/ep/<path> and download/run/<name>
                                      one file of the episode or run folder as it lies on disk
The hidden side (data/hidden.json and data/hidden_files/) is sent only when the server was started with hidden=True; without
it those routes answer 404, and the builder does not even write them. The downloads are built from the folders themselves,
not from the page data (raw_download.py), and carry the hidden side under the same condition. A run or episode name must be a
folder directly under the runs folder, an episode must hold trajectory.json, and every path is resolved and refused when it
leaves its root. Declared episodes are for offline export alone, including when the server sends the hidden side.
"""
import http.server
import json
import os
import re
import tempfile
import threading
import urllib.parse
from pathlib import Path
from typing import NamedTuple

STATIC = Path(__file__).resolve().parent / "static"
STATIC_FILES = {"app.js": "text/javascript; charset=utf-8", "app.css": "text/css; charset=utf-8",
                "index.html": "text/html; charset=utf-8"}
TEXT_TYPES = {".json": "application/json", ".jsonl": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
              ".csv": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8"}
HIDDEN_PARTS = ("hidden.json", "hidden_files", "hidden_levels")
HOST = "127.0.0.1"


def _name(part):
    """A run or episode name: one path component that is no dot name."""
    return bool(part) and part not in (".", "..") and not part.startswith(".") and "/" not in part and "\\" not in part


class Reply(NamedTuple):
    """What a request path resolves to: the status, the file, the text or the redirect target, its content type, and the name that
    a download is saved under."""
    status: int
    body: object
    kind: str | None
    attachment: str | None = None


def _attachment(name):
    """The Content-Disposition of a download: a plain ASCII name for old clients and the percent-encoded name of RFC 6266, since a
    run folder may be named with any character but a slash."""
    plain = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"


class Explorer:
    def __init__(self, runs, hidden=False, cache=None):
        self.runs = Path(runs).resolve()
        if not self.runs.is_dir():
            raise SystemExit(f"{runs} is no folder")
        self.hidden = bool(hidden)
        self.cache = Path(cache or tempfile.mkdtemp(prefix="explorer_")).resolve()
        if self.cache.is_relative_to(self.runs):
            raise SystemExit(f"{self.cache} lies inside the runs folder, whose files the run ledgers hash")
        self._lock = threading.Lock()

    def episodes(self):
        from . import served_episode, served_run
        return [(r.name, e.name) for r in sorted(self.runs.iterdir()) if _name(r.name) and served_run(r)
                for e in sorted(r.iterdir()) if _name(e.name) and served_episode(e)]

    def episode_dir(self, run, episode):
        from . import served_episode, served_run
        if not (_name(run) and _name(episode)):
            return None
        folder = self.runs / run / episode
        if not served_run(folder.parent) or not served_episode(folder) or folder.resolve() != folder:
            return None
        return folder

    def page_index(self, target):
        """A cache built by an earlier server can include the summary of a private sibling. Keep the cache itself intact."""
        from . import served_run
        try:
            text = target.read_text(encoding="utf-8")
            index = json.loads(text)
        except (OSError, ValueError, RecursionError):
            return 404, None, None
        if not isinstance(index, dict) or not isinstance(index.get("runs", []), list):
            return 404, None, None
        if "runs" in index:
            visible = {r.name for r in self.runs.iterdir() if _name(r.name) and served_run(r)}
            index["runs"] = [row for row in index["runs"] if isinstance(row, dict) and isinstance(row.get("folder"), str)
                             and row["folder"] in visible]
            text = json.dumps(index)
        return 200, text, TEXT_TYPES[".json"]

    def visible_cache_file(self, out, target):
        """A hard link has no preferred name. Account for every name inside this episode's visible cache."""
        def visible(path):
            first = out / path.relative_to(out).parts[0]
            return self.hidden or not any((out / name).exists() and first.samefile(out / name) for name in HIDDEN_PARTS)

        if not target.is_relative_to(out) or not target.is_file() or not visible(target):
            return False
        identity = target.stat()
        if identity.st_nlink == 1:
            return True
        # Only reused caches can contain aliases. Count directory entries, never symbolic links.
        names = (p for p in out.rglob("*") if os.path.samestat(identity, p.lstat()))
        return sum(visible(p) for p in names) == identity.st_nlink

    def built(self, run, episode):
        from . import data  # here and not at module level, so the module also loads by its path alone, as a script does
        out = self.cache / run / episode
        with self._lock:
            index = out / "data.json"
            if out.parent.is_symlink() or out.is_symlink() or index.is_symlink():
                return None
            if not index.exists():
                # A partial cache can predate this server. Never rebuild through links to other files.
                if any((out / part).is_symlink() for part in ("files", "levels", *HIDDEN_PARTS)):
                    return None
                private = out / "hidden.json"
                if self.hidden and private.exists() and (not private.is_file() or private.stat().st_nlink != 1):
                    return None
                data.build(self.runs / run / episode, out, hidden=self.hidden)
        return out

    def resolve(self, path):
        """(status, file path or redirect target or text, content type, and for a download the name it is saved under) for a request
        path."""
        parts = [urllib.parse.unquote(p) for p in path.split("?")[0].split("#")[0].split("/") if p]
        if not parts:
            found = self.episodes()
            if not found:
                return 200, "No played episode lies under the runs folder.", "text/plain; charset=utf-8"
            return 302, "/e/{}/{}/".format(*map(urllib.parse.quote, found[0])), None
        if parts[0] != "e" or len(parts) < 3:
            return 404, None, None
        run, episode, rest = parts[1], parts[2], parts[3:]
        folder = self.episode_dir(run, episode)
        if folder is None:
            return 404, None, None
        if not rest:
            return 200, STATIC / "index.html", STATIC_FILES["index.html"]
        if len(rest) == 1 and rest[0] in STATIC_FILES:
            return 200, STATIC / rest[0], STATIC_FILES[rest[0]]
        if rest == ["hidden-status.json"]:
            return 200, '{"served": %s}' % ("true" if self.hidden else "false"), "application/json"
        if rest[0] in ("download", "download.json"):
            return self.download(folder, rest)
        if rest[0] != "data" or len(rest) < 2 or any(not _name(p) for p in rest[1:]):
            return 404, None, None
        if rest[1] in HIDDEN_PARTS and not self.hidden:
            return 404, None, None
        out = self.built(run, episode)
        if out is None:
            return 404, None, None
        try:
            target = out.joinpath(*rest[1:]).resolve()
            if not self.visible_cache_file(out, target):
                return 404, None, None
            if target.samefile(out / "data.json"):
                return self.page_index(target)
        except (OSError, RuntimeError):  # unreadable entries or a symbolic link loop
            return 404, None, None
        return 200, target, TEXT_TYPES.get(target.suffix, "application/octet-stream")

    def download(self, folder, rest):
        """The raw download of an episode: download.json holds every file of the episode folder in one JSON text, and
        download/ep/<path> or download/run/<name> sends one file as it lies on disk."""
        from . import raw_download  # here and not at module level, as data is in built()
        run_dir = folder.parent
        if rest == ["download.json"]:
            return Reply(200, raw_download.bundle_text(run_dir, folder, self.hidden), "application/json", f"{run_dir.name}__{folder.name}.json")
        if rest[0] != "download" or len(rest) < 3 or any(not _name(p) for p in rest[1:]):
            return Reply(404, None, None)
        target = raw_download.file_of(run_dir, folder, rest[1], "/".join(rest[2:]), self.hidden)
        if target is None:
            return Reply(404, None, None)
        return Reply(200, target, TEXT_TYPES.get(target.suffix, "application/octet-stream"), target.name)


def handler_for(explorer):
    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, head_only):
            status, body, kind, attachment = Reply(*explorer.resolve(self.path))
            if status == 302:
                self.send_response(302)
                self.send_header("Location", body)
                self.send_header("Content-Length", "0")
                self._common()
                return
            if status != 200:
                self.send_error(status)
                return
            payload = body.read_bytes() if isinstance(body, Path) else body.encode()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(payload)))
            if attachment:
                self.send_header("Content-Disposition", _attachment(attachment))
            self._common()
            if not head_only:
                self.wfile.write(payload)

        def _common(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:")
            self.end_headers()

        def do_GET(self):
            self._send(False)

        def do_HEAD(self):
            self._send(True)

        def _refuse(self):
            self.send_error(405, "the explorer is read-only")

        do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _refuse

        def log_message(self, *args):
            pass

    return Handler


def make_server(runs, port=8765, hidden=False, cache=None):
    """The server object, bound to 127.0.0.1 and port (0 picks a free one), not yet serving."""
    http.server.ThreadingHTTPServer.request_queue_size = 64  # the page fetches every allowed file at once
    return http.server.ThreadingHTTPServer((HOST, port), handler_for(Explorer(runs, hidden, cache)))


def serve(runs, port=8765, hidden=False):
    server = make_server(runs, port, hidden)
    print(f"episode explorer at http://{HOST}:{server.server_address[1]}/ for {Path(runs).resolve().name}, "
          f"ground truth {'sent' if hidden else 'not sent'}. Stop it with Ctrl-C.", flush=True)  # a file or a pipe would hold it back
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
