"""The record and the comparison of the work order progress plays (work_order_progress_plays) on synthetic episode folders in
pytest's tmp_path, and the presets that the plays take. Equal records compare equal, also when each case sits in a folder of its
own driver or when the wall times of the calls differ, and a changed field of a request on the base preset, request bytes that
differ with equal values, a changed verdict, a changed hidden log, a case that a folder lacks, a case that the plays do not hold, a
case held twice, other episodes in a case and an empty expectation each give a line that names where, while a changed request on
another preset gives none. No episode is played."""
import json

import pytest

from CausalDiagnosis.experiments.episode_runners.run_folder_layout import HIDDEN
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests import work_order_progress_plays as plays

CLOCKED = "preset_a"  # a synthetic preset beside the base one, named for these tests alone
EXPECTED = {("causal", True, plays.BASE_PRESET), ("causal", False, plays.BASE_PRESET), ("causal", True, CLOCKED)}


def test_the_plays_have_presets_with_a_clock_and_the_base_preset():
    """Some preset serves the plays, each of them has a clock that charges thinking a script fixes, and the base preset, a preset of
    the folder the drivers read, has no clock."""
    names = plays.play_presets()
    assert names and set(names) <= set(plays.presets()) and plays.BASE_PRESET in plays.presets(), names
    rows = {name: plays.ROWS[plays.layer_contract.row_of(plays.preset(name))] for name in plays.all_presets()}
    assert not rows[plays.BASE_PRESET].clock and all(rows[name].clock and plays.charges_thinking(plays.preset(name)) for name in names), rows


def test_one_cycle_of_thinking_takes_tokens_only_where_the_clock_charges_them():
    """On every preset of the folder the drivers read, the thinking tokens of one cycle are the fewest whose seconds reach one cycle
    where the clock charges thinking that a script fixes, and none on every other preset, the base preset among them."""
    for name in plays.presets():
        config = plays.preset(name)
        tokens = plays.think_tokens(config)
        if plays.charges_thinking(config):
            per_token = config.seconds_per_token
            assert (tokens - 1) * per_token < config.think_seconds_per_cycle <= tokens * per_token, (name, tokens, per_token)
        else:
            assert tokens == 0, (name, tokens)
    assert plays.think_tokens(plays.preset(plays.BASE_PRESET)) == 0 and all(plays.think_tokens(plays.preset(n)) > 0 for n in plays.play_presets())


def _calls(prompts, wall=0.0):
    """Model calls as the driver records them: the fields of the request, then the wall times and the reply side."""
    return [{**{field: f"{field} {n}" for field in plays.REQUEST_FIELDS}, "prompt": p, "started_at": wall + n, "ended_at": wall + n + 1,
             "seconds": 1.0, "reply": "r", "output_tokens": 3} for n, p in enumerate(prompts)]


def _episode(folder, prompts, wall=0.0):
    folder.mkdir(parents=True)
    (folder / HIDDEN).mkdir()
    (folder / "llm_calls.json").write_text(json.dumps(_calls(prompts, wall)), encoding="utf-8")
    (folder / HIDDEN / "verdict.json").write_text(json.dumps({"pass": False, "cost": 3}), encoding="utf-8")
    (folder / HIDDEN / "log.json").write_text(json.dumps([{"event": "reset", "hidden": [1, 2]}, {"event": "finish", "t_end": 4}]), encoding="utf-8")
    return folder


def _recorded(tmp_path, monkeypatch, side, cases=EXPECTED, episodes=("seed000000", "seed000001"), wall=0.0):
    monkeypatch.setenv(plays.RECORDS_VARIABLE, str(tmp_path / side))
    for design, mcp, name in sorted(cases):
        plays.record(design, mcp, name, [_episode(tmp_path / "played" / side / design / str(mcp) / name / e, ["first", "second"], wall)
                                         for e in episodes])
    return tmp_path / side


def _change(root, relative, change):
    path = root / relative
    value = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(change(value)), encoding="utf-8")


def test_records_of_equal_plays_compare_equal_and_name_every_episode(tmp_path, monkeypatch):
    # the wall times of the calls of the two sides differ, and the record leaves them out
    before, after = _recorded(tmp_path, monkeypatch, "before"), _recorded(tmp_path, monkeypatch, "after", wall=1000.0)
    assert plays.compare(before, after, EXPECTED) == ([], 2 * len(EXPECTED))
    # the drivers of one run each write a folder of their own, which the comparison reads whole at any depth
    split = tmp_path / "split"
    for n, case in enumerate(sorted(EXPECTED)):
        _recorded(tmp_path, monkeypatch, f"split/{n}/driver_out", cases={case})
    assert plays.compare(before, split, EXPECTED) == ([], 2 * len(EXPECTED))
    requests = json.loads((before / "causal" / "with_mcp" / CLOCKED / "seed000001" / "requests.json").read_text(encoding="utf-8"))
    assert requests == [{field: call[field] for field in plays.REQUEST_FIELDS} for call in _calls(["first", "second"])]


def test_without_the_variable_nothing_is_recorded(tmp_path, monkeypatch):
    monkeypatch.delenv(plays.RECORDS_VARIABLE, raising=False)
    assert plays.record("causal", True, CLOCKED, [_episode(tmp_path / "seed000000", ["first"])]) is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["seed000000"]


BASE_EPISODE = f"causal/with_mcp/{plays.BASE_PRESET}/seed000001"
EPISODE = f"causal/with_mcp/{CLOCKED}/seed000001"
CHANGES = {
    "a request on the base preset": (f"{BASE_EPISODE}/requests.json", lambda v: [v[0], {**v[1], "prompt": v[1]["prompt"][:3] + "X" + v[1]["prompt"][4:]}],
                                     f"{BASE_EPISODE}/requests.json: $[1].prompt at character 3"),
    "the bytes of the requests on the base preset": (f"{BASE_EPISODE}/requests.json", lambda v: v,
                                                     f"{BASE_EPISODE}/requests.json: the bytes differ and the JSON values are equal"),
    "a verdict": (f"{EPISODE}/verdict.json", lambda v: {**v, "cost": 4}, f"{EPISODE}/verdict.json: $.cost"),
    "a hidden log": (f"{EPISODE}/log.json", lambda v: v[:1], f"{EPISODE}/log.json: $: 2 items before, 1 after"),
    "the episodes of a case": (f"causal/with_mcp/{CLOCKED}/case.json", lambda v: {**v, "episodes": v["episodes"][:1]}, f"causal/with_mcp/{CLOCKED}: episodes"),
}


@pytest.mark.parametrize("what", CHANGES)
def test_a_changed_record_is_named_where_it_first_differs(tmp_path, monkeypatch, what):
    relative, change, named = CHANGES[what]
    before, after = _recorded(tmp_path, monkeypatch, "before"), _recorded(tmp_path, monkeypatch, "after")
    _change(after, relative, change)
    differences, _compared = plays.compare(before, after, EXPECTED)
    assert len(differences) == 1 and differences[0].startswith(named), differences


@pytest.mark.parametrize("field", plays.REQUEST_FIELDS)
def test_each_field_of_a_request_on_the_base_preset_is_compared(tmp_path, monkeypatch, field):
    before, after = _recorded(tmp_path, monkeypatch, "before"), _recorded(tmp_path, monkeypatch, "after")
    _change(after, f"{BASE_EPISODE}/requests.json", lambda v: [v[0], {**v[1], field: f"{v[1][field]} changed"}])
    differences, _compared = plays.compare(before, after, EXPECTED)
    assert len(differences) == 1 and differences[0].startswith(f"{BASE_EPISODE}/requests.json: $[1].{field}"), differences


def test_a_changed_request_on_a_preset_with_a_clock_is_no_difference(tmp_path, monkeypatch):
    before, after = _recorded(tmp_path, monkeypatch, "before"), _recorded(tmp_path, monkeypatch, "after")
    _change(after, f"{EPISODE}/requests.json", lambda v: [v[0], {**v[1], "prompt": v[1]["prompt"] + " and the open work orders"}])
    assert plays.compare(before, after, EXPECTED) == ([], 2 * len(EXPECTED))


def test_a_missing_case_an_unexpected_case_and_an_empty_expectation_fail(tmp_path, monkeypatch):
    before = _recorded(tmp_path, monkeypatch, "before")
    after = _recorded(tmp_path, monkeypatch, "after", cases=EXPECTED - {("causal", False, plays.BASE_PRESET)})
    assert plays.compare(before, after, EXPECTED)[0] == [f"causal/without_mcp/{plays.BASE_PRESET}: missing after"]
    assert plays.compare(before, before, EXPECTED - {("causal", True, CLOCKED)})[0] == [f"causal/with_mcp/{CLOCKED}: not a case of the plays"]
    _recorded(tmp_path, monkeypatch, "after/another_driver", cases={("causal", True, CLOCKED)})
    assert plays.compare(before, after, EXPECTED)[0] == [f"causal/without_mcp/{plays.BASE_PRESET}: missing after", f"causal/with_mcp/{CLOCKED}: found 2 times after"]
    assert plays.compare(before, before, set())[0][0] == "no case is expected"
    assert plays.compare(tmp_path / "none", tmp_path / "none", EXPECTED)[0][-1] == "no episode was compared"


def test_the_program_exits_0_on_equal_records_and_1_on_a_difference(tmp_path, monkeypatch, capsys):
    before, after = _recorded(tmp_path, monkeypatch, "before"), _recorded(tmp_path, monkeypatch, "after")
    monkeypatch.setattr(plays, "expected_cases", lambda: EXPECTED)
    assert plays.main([str(before), str(after)]) == 0
    assert capsys.readouterr().out.splitlines() == [f"COMPARED {2 * len(EXPECTED)} episodes of {len(EXPECTED)} cases, 0 differences"]
    _change(after, f"{EPISODE}/verdict.json", lambda v: {**v, "pass": True})
    assert plays.main([str(before), str(after)]) == 1
    assert capsys.readouterr().out.splitlines()[0].startswith(f"DIFFERENT {EPISODE}/verdict.json: $.pass")
