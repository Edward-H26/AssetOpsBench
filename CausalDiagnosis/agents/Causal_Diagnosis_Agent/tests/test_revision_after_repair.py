"""The revision after repair in the CausalDiagnosis agent (situation_board/board.py, plan/plan_check.py, plan/standing.py, controller.py
and prompts.py): where the profile states the key revisable_after on the row of the diagnosis, the board's diagnosis may be revised
once after one of the agent's work orders has closed. The plan check then accepts one diagnosis with other levels and holds a later
commit step of the plan against it, the controller makes that call, one status line names the components the revision can still
change, and the system prompt closes with one sentence. Each fact has its control: without the key, before the close and after a
revision the second commitment is refused as before, and the line and the sentence are absent. Every board is built by hand, so no
server runs."""
from CausalDiagnosis.agents.Causal_Diagnosis_Agent import controller, episode_result
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan import (
    Plan,
    Step,
    check_plan,
    submitted_levels,
)
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.prompts import (
    REVISION_SENTENCE,
    planning_turn,
    system_prompt,
)
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board.board import (
    REVISION_KEY,
    REVISION_OPEN,
    commitment_text,
    revision_offered,
)
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.conftest import rig_surface
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_causal_diagnosis_agent import (
    ScriptedPlanner,
    _open_order_board,
    act_now,
)
from CausalDiagnosis.agents.utils import core_texts
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import (
    CAUSAL_SERVER,
    RIG_SERVER,
)

ORDERED = "pump"  # the component of the one work order of _open_order_board, which closes at cycle 6


def _board(key=True, closed=True):
    """The board after the diagnosis of rank 1 and the order on the pump; key puts revisable_after on the row of the diagnosis in
    the profile, as the engine states it while its switch holds, and closed closes the order at cycle 6."""
    board = _open_order_board()
    if key:
        board.profile["tools"] = [{"name": "submit_diagnosis", REVISION_KEY: "repair"}]
    if closed:
        board.add_changes({"alarms": [], "work_orders_closed": [{"id": "wo-1", "component": ORDERED, "source": "agent", "closed_t": 6}]})
        board.status.update(time=6, open_work_orders=[])
    return board


def _plan(*steps):
    return Plan(follow=1, why="", steps=list(steps))


def _refused(name, stands):
    return f"{name}: {core_texts.SECOND_COMMITMENT.format(commitment=commitment_text(*stands))}"


def _levels(board, rank):
    return submitted_levels(board, board.candidates()[rank - 1])


def test_after_a_close_the_plan_check_accepts_one_diagnosis_with_other_levels_where_the_profile_offers_the_revision():
    revision = _plan(Step("submit_diagnosis", {}, candidate=2))
    board = _board()
    assert board.revisable() and revision_offered(board.profile)
    assert _levels(board, 2) != board.diagnosis["diagnosis"]
    assert check_plan(revision, board) == []
    stands = ("diagnose", board.diagnosis["diagnosis"])
    for control in (_board(key=False), _board(closed=False)):
        assert not control.revisable()
        assert check_plan(revision, control) == [_refused("step 1 (submit_diagnosis)", stands)]
    revised = _board()
    revised.diagnosis = {**revised.diagnosis, "kept": [ORDERED]}  # the answer of a revision names the components it kept
    assert not revised.revisable()
    assert check_plan(revision, revised) == [_refused("step 1 (submit_diagnosis)", ("diagnose", revised.diagnosis["diagnosis"]))]
    declared = _board()
    declared.declaration = {"separating_test": {"sensor_group": "tier1", "cycles": 1}, "evidence_ids": []}
    assert not declared.revisable()


def test_a_later_commit_step_of_the_plan_is_held_against_the_revision_of_the_plan():
    board = _board()
    board.status["steps_left"] = 5
    planned = ("diagnose", _levels(board, 2))
    assert check_plan(_plan(Step("submit_diagnosis", {}, candidate=2), Step("submit_diagnosis", {}, candidate=2)), board) == []  # it stands
    assert check_plan(_plan(Step("submit_diagnosis", {}, candidate=2), Step("submit_diagnosis", {}, candidate=1)), board) == [
        _refused("step 2 (submit_diagnosis)", planned)]
    assert check_plan(_plan(Step("submit_diagnosis", {}, candidate=2),
                            Step("declare_insufficient_evidence", {"sensor_group": "tier1", "cycles": 1})), board) == [
        _refused("step 2 (declare_insufficient_evidence)", planned)]


def test_the_controller_makes_the_call_of_the_revision_and_refuses_a_second_commitment_without_it():
    for board, made in ((_board(), True), (_board(key=False), False), (_board(closed=False), False)):
        loop_runner = controller.CausalLoopRunner(llm=ScriptedPlanner(act_now), server_paths={RIG_SERVER: "unused", CAUSAL_SERVER: "unused"},
                                                  surface=rig_surface())
        loop_runner.board, loop_runner.trajectory = board, []
        record = episode_result.PlanRecord(index=1, source="model", plan={}, candidates=loop_runner._snapshot())
        held = loop_runner._held_commitment(Step("submit_diagnosis", {}, candidate=2), record)
        if made:
            assert held is None
        else:
            assert held.status == "surprise" and held.note == core_texts.SECOND_COMMITMENT.format(
                commitment=commitment_text("diagnose", board.diagnosis["diagnosis"]))


def test_one_status_line_names_the_components_the_revision_can_still_change_only_while_it_is_open():
    line = REVISION_OPEN.format(components=", ".join(c for c in _board().profile["components"] if c != ORDERED))
    board = _board()
    assert board.revisable_components() == [c for c in board.profile["components"] if c != ORDERED]
    assert board.render().count(line) == 1
    revised = _board()
    revised.diagnosis = {**revised.diagnosis, "kept": [ORDERED]}
    for control in (_board(key=False), _board(closed=False), revised):
        assert "Revision:" not in control.render()


def test_the_system_prompt_closes_with_the_sentence_of_the_revision_only_where_the_profile_offers_it():
    assert system_prompt(6, revision=True) == f"{system_prompt(6)}\n\n{REVISION_SENTENCE}"
    assert REVISION_SENTENCE not in system_prompt(6)
    assert planning_turn(_board(), 6).count(REVISION_SENTENCE) == 1
    assert planning_turn(_board(closed=False), 6).count(REVISION_SENTENCE) == 1  # the rule of the row, before any close
    assert REVISION_SENTENCE not in planning_turn(_board(key=False), 6)
