"""Serve only ordinary episodes from a mixed runs folder, using invented files and a loopback server."""
import http.client
import json
import threading
from pathlib import Path

import pytest

from CausalDiagnosis.episode_viewer.explorer import data, server


@pytest.fixture
def serve():
    """Keep these checks independent of the recorded episodes in test_explorer."""
    servers = []

    def start(runs, hidden, cache):
        instance = server.make_server(runs, 0, hidden, cache=cache)
        thread = threading.Thread(target=instance.serve_forever, daemon=True)
        thread.start()
        servers.append((instance, thread))
        return instance.server_address

    yield start
    for instance, thread in servers:
        instance.shutdown()
        thread.join()
        instance.server_close()


def get(address, path, method="GET"):
    connection = http.client.HTTPConnection(*address, timeout=30)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


@pytest.mark.parametrize("hidden", [False, True])
def test_declared_runs_are_offline_only_even_with_a_cache_or_an_alias(tmp_path, hidden, serve):
    """A private run sorted before a regular one must never win the redirect or answer a direct request."""
    runs, cache = tmp_path / "runs", tmp_path / "cache"
    run, episode = "a_private", "episode_00000"
    folder = runs / run / episode
    folder.mkdir(parents=True)
    (folder / "trajectory.json").write_text("[]")
    (folder / "answer.txt").write_text("private answer")
    (folder.parent / "run.json").write_text(json.dumps({"format": "declared_episode_run", "scores": ["private score"]}))
    out = cache / run / episode
    out.mkdir(parents=True)
    (out / "data.json").write_text('{"old": "private cache"}')
    explorer = server.Explorer(runs, hidden, cache)
    assert explorer.episodes() == []
    assert explorer.resolve("/")[0] == 200

    ordinary = runs / "regular" / "seed000000"
    ordinary.mkdir(parents=True)
    (ordinary / "trajectory.json").write_text("[]")
    (ordinary.parent / "run.json").write_text('{"label": "ordinary"}')
    (runs / "alias").symlink_to(folder.parent, target_is_directory=True)
    (ordinary.parent / "alias").symlink_to(folder, target_is_directory=True)
    (ordinary.parent / "linked").mkdir()
    (ordinary.parent / "linked" / "trajectory.json").symlink_to(folder / "trajectory.json")
    assert explorer.episodes() == [("regular", "seed000000")]
    assert explorer.resolve("/") == (302, "/e/regular/seed000000/", None)
    address = serve(runs, hidden=hidden, cache=cache)
    for route in (f"{run}/{episode}", f"alias/{episode}", "regular/alias", "regular/linked"):
        for suffix in ("", "app.js", "hidden-status.json", "data/data.json", "download.json", "download/ep/answer.txt", "download/run/run.json"):
            path = f"/e/{route}/{suffix}"
            assert explorer.resolve(path)[:3] == (404, None, None), path
            assert get(address, path)[0] == 404, path
    assert get(address, f"/e/{run}/{episode}/download/run/run.json", "HEAD")[0] == 404
    assert get(address, "/e/regular/seed000000/download/run/run.json") == (200, b'{"label": "ordinary"}')
    assert get(address, "/e/regular/seed000000/download.json")[0] == 200
    (ordinary.parent / "run.json").write_text('{"format": "declared_episode_run"}')
    assert get(address, "/e/regular/seed000000/download/run/run.json")[0] == 404
    assert explorer.episodes() == []


def test_declared_siblings_stay_out_of_regular_pages_and_older_indexes(tmp_path):
    """The adjacent run list of a regular page used to include a declared run's summary."""
    runs, cache = tmp_path / "runs", tmp_path / "cache"
    folder = runs / "regular" / "seed000000"
    folder.mkdir(parents=True)
    (folder / "trajectory.json").write_text("[]")
    (folder.parent / "run.json").write_text('{"label": "ordinary"}')
    private = runs / "private"
    private.mkdir()
    (private / "run.json").write_text('{"format": "declared_episode_run"}')
    (private / "summary.md").write_text("private score")
    other = runs / "other"
    other.mkdir()
    (other / "run.json").write_text('{"label": "second"}')
    (runs / "alias").symlink_to(private, target_is_directory=True)
    out = cache / folder.parent.name / folder.name
    out.mkdir(parents=True)
    index = out / "data.json"
    rows = [{"folder": name} for name in ("regular", "other")]
    stale = json.dumps({"runs": [*rows, {"folder": "private", "summary": "private score"}, {"folder": "alias"}]})
    index.write_text(stale)
    (out / "alias.json").hardlink_to(index)
    names = ["data.json", "alias.json"]
    if (out / "DATA.JSON").exists():
        names.append("DATA.JSON")
    for hidden in (False, True):
        explorer = server.Explorer(runs, hidden=hidden, cache=cache)
        for name in names:
            reply = explorer.resolve("/e/regular/seed000000/data/" + name)
            assert reply[0] == 200
            text = reply[1].read_text() if isinstance(reply[1], Path) else reply[1]
            assert json.loads(text)["runs"] == rows
            assert index.read_text() == stale
    assert [row["folder"] for row in data.other_runs(folder.parent)] == ["other"]


def test_hidden_cache_entries_remain_private_through_aliases(tmp_path):
    runs, cache = tmp_path / "runs", tmp_path / "cache"
    episode = Path("regular/seed000000")
    (runs / episode).mkdir(parents=True)
    (runs / episode / "trajectory.json").write_text("[]")
    out = cache / episode
    (out / "hidden_files").mkdir(parents=True)
    (out / "data.json").write_text("{}")
    (out / "hidden.json").write_text('{"private":true}')
    (out / "hidden_files" / "record.txt").write_text("private record")
    (out / "answer.json").hardlink_to(out / "hidden.json")
    (out / "notes").symlink_to(out / "hidden_files", target_is_directory=True)
    public = server.Explorer(runs, hidden=False, cache=cache)
    private = server.Explorer(runs, hidden=True, cache=cache)
    for name in ("answer.json", "notes/record.txt", "HIDDEN.JSON", "HIDDEN_FILES/record.txt"):
        path = "/e/regular/seed000000/data/" + name
        assert public.resolve(path)[:3] == (404, None, None)
        assert private.resolve(path)[0] == (200 if (out / name).exists() else 404)


@pytest.mark.parametrize(("source", "alias"), [
    ("hidden_files/ep/hidden/log.json", "files/ep/answer.txt"),
    ("hidden_levels/1.json", "levels/1.json"),
    ("hidden_files/run/ledger.json", "data.json"),
])
def test_a_public_cache_refuses_hard_links_to_hidden_children(tmp_path, source, alias):
    runs, cache = tmp_path / "runs", tmp_path / "cache"
    episode = Path("regular/seed000000")
    (runs / episode).mkdir(parents=True)
    (runs / episode / "trajectory.json").write_text("[]")
    out = cache / episode
    original = out / source
    original.parent.mkdir(parents=True)
    original.write_text('{"private": true}')
    link = out / alias
    link.parent.mkdir(parents=True, exist_ok=True)
    link.hardlink_to(original)
    if alias != "data.json":
        (out / "data.json").write_text("{}")
    (out / "alias.json").hardlink_to(link)
    (out / "via-link").symlink_to(link)
    public = server.Explorer(runs, hidden=False, cache=cache)
    private = server.Explorer(runs, hidden=True, cache=cache)
    for name in (source, alias, "alias.json", "via-link"):
        path = "/e/regular/seed000000/data/" + name
        assert public.resolve(path)[:3] == (404, None, None), name
        assert private.resolve(path)[0] == 200
    assert original.read_text() == '{"private": true}'


@pytest.mark.parametrize("hidden", [False, True])
def test_cache_links_never_cross_to_another_episode(tmp_path, hidden):
    runs, cache = tmp_path / "runs", tmp_path / "cache"
    episode = Path("regular/seed000000")
    (runs / episode).mkdir(parents=True)
    (runs / episode / "trajectory.json").write_text("[]")
    out = cache / episode
    out.mkdir(parents=True)
    (out / "data.json").write_text("{}")
    private = cache / "private" / "other"
    private.mkdir(parents=True)
    original = private / "data.json"
    original.write_text('{"private": true}')
    (out / "outside.json").hardlink_to(original)
    (out / "via-link").symlink_to(original)
    explorer = server.Explorer(runs, hidden=hidden, cache=cache)
    prefix = "/e/regular/seed000000/data/"
    for name in ("outside.json", "via-link"):
        assert explorer.resolve(prefix + name)[:3] == (404, None, None)
    assert explorer.resolve(prefix + "data.json")[0] == 200
    redirected = cache / "other-run" / "seed000000"
    redirected.parent.mkdir()
    redirected.symlink_to(private, target_is_directory=True)
    (runs / "other-run" / "seed000000").mkdir(parents=True)
    (runs / "other-run" / "seed000000" / "trajectory.json").write_text("[]")
    assert explorer.resolve("/e/other-run/seed000000/data/data.json")[:3] == (404, None, None)
    assert original.read_text() == '{"private": true}'


@pytest.mark.parametrize("part", ["run", "episode", "data.json", "files", "levels", "hidden_files", "hidden_levels",
                                  "hidden.json", "hardlink"])
def test_an_incomplete_cache_cannot_redirect_a_build(tmp_path, monkeypatch, part):
    runs, cache = tmp_path / "runs", tmp_path / "cache"
    episode = Path("regular/seed000000")
    (runs / episode).mkdir(parents=True)
    (runs / episode / "trajectory.json").write_text("[]")
    out = cache / episode
    link = {"run": out.parent, "episode": out, "hardlink": out / "hidden.json"}.get(part, out / part)
    link.parent.mkdir(parents=True)
    destination = tmp_path / "destination"
    if part == "hardlink":
        destination.write_text("preserved")
        link.hardlink_to(destination)
    else:
        link.symlink_to(destination, target_is_directory=not part.endswith(".json"))
    monkeypatch.setattr(data, "build", lambda *args, **kwargs: pytest.fail("redirected cache write"))
    explorer = server.Explorer(runs, hidden=True, cache=cache)
    assert explorer.resolve("/e/regular/seed000000/data/data.json")[:3] == (404, None, None)
    if part == "hardlink":
        assert link.samefile(destination) and destination.read_text() == "preserved"
    else:
        assert link.is_symlink()
        assert not destination.exists()
