"""The board's side of the rows without the CausalDiagnosis MCP: the reference of the levels that get_worked_examples serves, shown
with the latest means beside it and no level picked, and a list of candidates copied past a reading, which keeps the age of the list
it copies so that a diagnosis by rank on it is refused (LISTED_BEFORE_READING). Every test builds its board by hand, so no server runs."""
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.plan_schema import internal_candidates
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board import Board

HEALTHY = {"cooler": 100, "valve": 100}
LEVELS = {"cooler": [3, 20, 100], "valve": [73, 80, 90, 100]}
REFERENCE = {"typical_reading_by_level": {"cooler": {"3": {"CE": 20.5}, "20": {"CE": 30.1}, "100": {"CE": 55.0}},
                                          "valve": {"73": {"FS1": 6.1}, "80": {"FS1": 6.5}, "90": {"FS1": 6.9}, "100": {"FS1": 7.3}}}}


def _board():
    board = Board(server=False)
    board.set_profile({"components": ["cooler", "valve"], "sensor_groups": {"g": ["CE", "FS1"]}, "healthy": dict(HEALTHY),
                       "levels": dict(LEVELS)})
    board.status = {"time": 0}
    return board


def _read(board, n, values):
    for field, value in values.items():
        board.evidence.append({"evidence_id": f"obs/{n}/{field}", "n": n, "t": n, "sensor_group": "g", "field": field, "value": value,
                               "band_low": None, "band_high": None, "inside_band": None})
    board.observations = max(board.observations, n)


def test_the_reference_shows_every_level_with_the_latest_means_and_picks_none():
    board = _board()
    board.set_reference(REFERENCE)
    _read(board, 1, {"CE": 21.0, "FS1": 7.2})
    _read(board, 2, {"CE": 23.0, "FS1": 7.4})
    text = board._render_reference()
    assert "## Reference readings by level" in text and "the order of the levels says nothing" in text
    assert "100 (healthy)" in text and "your latest mean" in text
    assert "22" in text and "7.3" in text  # the means of the two cycles read, beside the typical values
    assert "closest" in text and "most likely" not in text  # the comparison is the model's: the board names no level
    assert board._render_reference() in board.render()


def test_no_reference_without_the_read():
    assert _board()._render_reference() == ""


def test_a_list_copied_past_a_reading_keeps_its_age_unless_it_cites_a_reading():
    board = _board()
    listed = internal_candidates([{"cooler": 3, "valve": 73, "cites": []}, {"cooler": 20, "valve": 80, "cites": []}], HEALTHY)
    board.set_candidates(listed)
    _read(board, 1, {"CE": 55.0, "FS1": 7.3})
    assert board.reading_newer_than_candidates()
    assert board.repeats_list(listed)
    board.set_candidates(listed)  # the copy changes nothing
    assert board.reading_newer_than_candidates()
    cited = internal_candidates([{"cooler": 3, "valve": 73, "cites": ["obs/1/CE"]}, {"cooler": 20, "valve": 80, "cites": []}], HEALTHY)
    assert not board.repeats_list(cited)
    board.set_candidates(cited)
    assert not board.reading_newer_than_candidates()


def test_a_new_list_after_a_reading_is_taken():
    board = _board()
    board.set_candidates(internal_candidates([{"cooler": 3, "valve": 73, "cites": []}], HEALTHY))
    _read(board, 1, {"CE": 55.0, "FS1": 7.3})
    other = internal_candidates([{"cooler": 100, "valve": 100, "cites": []}], HEALTHY)
    assert not board.repeats_list(other)
    board.set_candidates(other)
    assert not board.reading_newer_than_candidates()


def test_with_the_server_no_list_counts_as_copied():
    board = _board()
    board.server = True
    listed = internal_candidates([{"cooler": 3, "valve": 73, "cites": []}], HEALTHY)
    board.set_candidates(listed)
    _read(board, 1, {"CE": 55.0, "FS1": 7.3})
    assert not board.repeats_list(listed)
