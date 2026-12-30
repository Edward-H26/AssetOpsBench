"""A private review must leave the source files and the run log alone."""
import os

import pytest

from CausalDiagnosis.episode_viewer import step_through_page
from CausalDiagnosis.episode_viewer.explorer import cli, declared_page


@pytest.fixture
def episode(tmp_path, monkeypatch):
    run = tmp_path / "run"
    folder = run / "episode_00000"
    folder.mkdir(parents=True)
    (run / "run.json").write_text('{"format":"declared_episode_run"}')
    monkeypatch.setattr(declared_page, "page", lambda *args: "private page")
    return folder


@pytest.mark.parametrize("name", ["facts", "qa", "split", "release"])
def test_do_not_write_a_page_over_a_local_input(tmp_path, episode, name):
    release = tmp_path / "input"
    release.mkdir()
    source = release / "original"
    source.write_bytes(b"original")
    inputs = [f"{name}={release if name == 'release' else source}"]
    targets = [source]
    if name == "release":
        targets.append(release / "nested" / "new.html")
    for target in targets:
        with pytest.raises(SystemExit, match="input"):
            cli.export(episode, target, inputs=inputs)
    assert source.read_bytes() == b"original"
    assert not (release / "nested").exists()


@pytest.mark.parametrize("alias", ["file", "parent", "hard", "loop", "dangling"])
def test_private_export_does_not_follow_or_replace_links(tmp_path, episode, alias):
    source = tmp_path / "original"
    source.write_bytes(b"original")
    link = tmp_path / "link"
    target = link
    if alias == "hard":
        os.link(source, link)
    elif alias == "parent":
        link.symlink_to(tmp_path, target_is_directory=True)
        target = link / "original"
    else:
        link.symlink_to({"file": source, "loop": link, "dangling": tmp_path / "missing"}[alias])
    with pytest.raises(SystemExit, match="link"):
        cli.export(episode, target)
    assert source.read_bytes() == b"original"
    assert link.samefile(source) if alias == "hard" else link.is_symlink()
    assert not (tmp_path / "missing").exists()


def test_step_through_does_not_print_private_material(episode, tmp_path, capsys):
    with pytest.raises(SystemExit, match="--out"):
        step_through_page.main([str(episode)])
    assert capsys.readouterr().out == ""
    out = tmp_path / "local.html"
    step_through_page.main([str(episode), "--out", str(out)])
    assert capsys.readouterr().out.strip() == str(out)
    assert out.read_text(encoding="utf-8") == "private page"
    if os.name != "nt":
        assert out.stat().st_mode & 0o077 == 0


def test_ordinary_step_through_keeps_stdout(episode, monkeypatch, capsys):
    (episode.parent / "run.json").write_text("{}")

    def export(folder, out, hidden):
        assert hidden
        out.write_text("ordinary page")
        return out

    monkeypatch.setattr(step_through_page, "export", export)
    step_through_page.main([str(episode)])
    assert capsys.readouterr().out == "ordinary page"
