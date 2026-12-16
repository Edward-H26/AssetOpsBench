"""The board's side of the rows without the CausalDiagnosis MCP: the reference of the levels that get_worked_examples serves, shown
with the latest means beside it, a star per channel on the level whose typical mean is nearest, and the channels that separate the
levels most, but no level named for a component as a whole. Every test builds its board by hand, so no server runs."""
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board import Board
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board.board import _level_spread

HEALTHY = {"cooler": 100, "valve": 100}
LEVELS = {"cooler": [3, 20, 100], "valve": [73, 80, 90, 100]}
REFERENCE = {"typical_reading_by_level": {
    "cooler": {"3": {"CE": 20.5, "TS1": 45.0}, "20": {"CE": 30.1, "TS1": 44.0}, "100": {"CE": 55.0, "TS1": 43.0}},
    "valve": {"73": {"FS1": 6.1}, "80": {"FS1": 6.5}, "90": {"FS1": 6.9}, "100": {"FS1": 7.3}}}}


def _board():
    board = Board(server=False)
    board.set_profile({"components": ["cooler", "valve"], "sensor_groups": {"g": ["CE", "TS1", "FS1"]}, "healthy": dict(HEALTHY),
                       "levels": dict(LEVELS)})
    board.status = {"time": 0}
    return board


def _read(board, n, values):
    for field, value in values.items():
        board.evidence.append({"evidence_id": f"obs/{n}/{field}", "n": n, "t": n, "sensor_group": "g", "field": field, "value": value,
                               "band_low": None, "band_high": None, "inside_band": None})
    board.observations = max(board.observations, n)


def test_the_reference_shows_every_level_with_the_latest_means_and_names_no_level_of_a_component():
    board = _board()
    board.set_reference(REFERENCE)
    _read(board, 1, {"CE": 21.0, "FS1": 7.2})
    _read(board, 2, {"CE": 23.0, "FS1": 7.4})
    text = board._render_reference()
    assert "## Reference readings by level" in text and "the order of the levels says nothing" in text
    assert "100 (healthy)" in text and "your latest mean" in text
    assert "| 22 |" in text and "7.300*" in text  # FS1 7.3 is nearest the latest 7.3 of the valve
    assert "20.5*" in text  # CE: the latest 22 lies nearest 20.5
    assert "not read" in text  # TS1 was not read, so it stars no level
    assert "most likely" not in text and "diagnosis" not in text
    assert board._render_reference() in board.render()


def test_the_separating_channels_lead_with_the_widest_spread():
    board = _board()
    board.set_reference(REFERENCE)
    text = board._render_reference()
    assert "cooler (the channels that separate its levels most: CE, TS1)" in text
    assert _level_spread([20.5, 30.1, 55.0]) > _level_spread([45.0, 44.0, 43.0]) and _level_spread([1.0]) == 0.0


def test_no_reference_without_the_read():
    assert _board()._render_reference() == ""


def test_the_classifier_hint_shows_on_the_board_only_once_served():
    board = _board()
    assert board._render_situation() == ""
    board.set_situation({"parts": {"cooler": {"most_likely_level": 20}, "valve": {"levels": [73, 80, 90, 100]}}})
    text = board._render_situation()
    assert text.startswith("## Classifier hint") and "cooler 20" in text and "valve" not in text.split("\n")[1]
    assert text in board.render()
