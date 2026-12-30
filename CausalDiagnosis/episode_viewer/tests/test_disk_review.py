"""Check disk aliases, ambiguous run formats and reference provenance with invented records."""
import json

import pytest

from CausalDiagnosis.episode_viewer.explorer import cli, declared_page, served_run


def _episode(tmp_path):
    folder = tmp_path / "Run" / "episode_00000"
    folder.mkdir(parents=True)
    (folder.parent / "run.json").write_text('{"format":"declared_episode_run"}')
    (folder / "result.json").write_text('{"tool_calls":0,"end":"unsupported"}')
    return folder


@pytest.mark.parametrize("old,new", [("declared_episode_run", "other"), ("other", "declared_episode_run")])
def test_a_repeat_of_the_format_cannot_make_scores_public(tmp_path, old, new):
    folder = _episode(tmp_path)
    (folder.parent / "run.json").write_text('{"format":"%s","format":"%s"}' % (old, new))
    assert not served_run(folder.parent)
    with pytest.raises(SystemExit, match="run.json"):
        cli.export(folder, tmp_path / "output.html")
    assert not (tmp_path / "output.html").exists()


@pytest.mark.parametrize("record", ['{"tool_calls": 0, "scores": {"cost": 1, "cost": 2}}',
                                    '{"tool_calls": 0, "scores": {"cost": 1e500}}'])
def test_ambiguous_scores_stop_export(tmp_path, record):
    folder = _episode(tmp_path)
    (folder / "result.json").write_text(record)
    with pytest.raises(SystemExit, match="result.json"):
        cli.export(folder, tmp_path / "output.html")
    assert not (tmp_path / "output.html").exists()


@pytest.mark.parametrize("kind", ["run", "release", "fork"])
def test_protected_parents_are_identified_on_disk(tmp_path, monkeypatch, kind):
    folder = _episode(tmp_path)
    release = tmp_path / "Release"
    release.mkdir()
    fork = tmp_path / "Fork"
    fork.mkdir()
    # Test the guard on a disposable fork, never on the real checkout.
    monkeypatch.setattr(cli, "ROOT", fork, raising=False)
    monkeypatch.setattr(declared_page, "page", lambda *args: "private page")
    protected = {"run": folder.parent, "release": release, "fork": fork}[kind]
    member = protected / "original"
    member.write_bytes(b"original")
    alias = tmp_path / protected.name.lower()
    if not alias.exists():
        # Simulate an alternate spelling of an existing directory on a case-sensitive volume.
        alias.mkdir()
        path_type = type(alias)
        samefile = path_type.samefile
        monkeypatch.setattr(path_type, "samefile", lambda self, other:
                            {self, other} == {alias, protected} or samefile(self, other))
    assert alias.samefile(protected)
    for target in (alias / "original", alias / "new" / "review.html"):
        with pytest.raises(SystemExit, match="input|run|fork"):
            cli.export(folder, target, inputs=[f"release={release}"])
    assert member.read_bytes() == b"original"
    assert not (alias / "new").exists()


def test_a_local_reference_is_identified_and_conflicts_are_rejected(tmp_path):
    folder = _episode(tmp_path)
    (folder / "task.json").write_text(json.dumps({"reference_answer": "local text"}))
    assert "Saved in this episode" in declared_page.page(folder)
    (folder / "hidden").mkdir()
    (folder / "hidden/reference.txt").write_text("a different answer")
    with pytest.raises(SystemExit, match="reference"):
        declared_page.page(folder)
