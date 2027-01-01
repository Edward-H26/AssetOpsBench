"""Post-close evidence is possible even when an interrupted plan cannot be verified."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from CausalDiagnosis.agents.Causal_Diagnosis_Agent.controller import CausalLoopRunner
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan import Plan, check_plan
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.plan.plan_schema import Step
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_order_progress_lines import _board, _order, _guard, CE, PS1


def _rank(board, key, *parts):
    board.set_ranking({"branches": [{"rank": 1, "repair_plan": {
        "plan_prediction_id": key, "steps": [{"component": c} for c in parts]}}]})


def _read(board, t, group="tier3"):
    board.record_read({"sensor_group": group, "t_last": t})


def _check_calls(board):
    runner = CausalLoopRunner.__new__(CausalLoopRunner)
    runner.board, runner.server = board, True
    runner.options = SimpleNamespace(backtracking=False)
    runner._server_verdict = AsyncMock()
    asyncio.run(runner._verify_ready())
    return [call.args[0] for call in runner._server_verdict.await_args_list]


def test_interrupted_plan_requires_a_sample_but_cannot_be_verified_by_more_reads():
    board = _board(time=18)
    key = "pred/b23"
    _rank(board, key, "valve", "cooler", "pump")
    assert board.pending_verifications() == [] and not board.partial_repairs()
    _order(board, "wo-1", "valve", 15, key, closed_t=15)
    _rank(board, "pred/b24", "cooler", "pump")
    _read(board, 12)
    finish = Plan(None, "", [Step("finish")])
    assert "post-close" in _guard(board)
    assert any("post-close" in reason for reason in check_plan(finish, board))
    assert "that reading verifies it" not in board._render_status()
    assert _check_calls(board) == []
    for cycle in range(15, 35):
        _read(board, cycle)
        assert _check_calls(board) == []
        assert board.pending_verifications() == [] and not board.repaired()
    assert _guard(board) is None and check_plan(finish, board) == []
    assert not board.all_verified() and key not in board.verifications
    status = board._render_status()
    assert "No order: cooler, pump" in status and "sample for valve received (cycle 15)" in status
    assert "read tier3 now" not in status
    assert "Readings alone" not in status


def test_first_matching_close_can_cite_a_later_prediction():
    board = _board(time=32)
    _order(board, "old", "pump", 12, "old", closed_t=12)
    board.add_verification({"prediction_id": "old", "status": "verified"})
    _rank(board, "pred/b61", "cooler", "pump")
    _order(board, "a", "cooler", 22, "pred/b61", closed_t=22)
    _read(board, 22)
    assert _check_calls(board) == [] and not board.pending_verifications()
    _order(board, "b", "pump", 31, "pred/b75")
    assert "Open: pump" in board._render_status() and _guard(board)
    assert _check_calls(board) == []
    board.add_notifications([{"event": "work_order_closed", "id": "b", "component": "pump", "t_end": 31}])
    assert sorted(board.pending_verifications()) == [("pred/b61", 31), ("pred/b75", 31)]
    assert board.repaired() == ["cooler", "pump"]
    board.manual_channels = {"cooler": {CE}, "pump": {PS1}}
    _read(board, 31, "tier2")
    assert _check_calls(board) == ["pred/b75"]
    board.profile["sensor_groups"] = dict(board.profile["sensor_groups"], tier3=[CE, PS1])
    _read(board, 32)
    assert _check_calls(board) == ["pred/b61", "pred/b75"]
    board.add_verification({"prediction_id": "pred/b61", "status": "not comparable"})
    assert _check_calls(board) == ["pred/b75"] and not board.all_verified()


def test_same_cycle_release_order_late_sample_channel_and_duplicate_close():
    board = _board(time=16)
    board.manual_channels = {"valve": {PS1}}
    _rank(board, "p", "valve", "pump")
    _order(board, "a", "valve", 14, "p")
    _read(board, 15, "tier2")
    close = {"event": "work_order_closed", "id": "a", "component": "valve", "t_end": 15}
    board.add_notifications([close])
    _read(board, 14, "tier2")
    _read(board, 16, "tier1")
    assert board.pending_verifications() == [("p", 15)]
    _read(board, 15, "tier2")
    board.add_notifications([close])
    assert board.pending_verifications() == []
    _order(board, "b", "valve", 21, "new", closed_t=21)
    assert board.pending_verifications() == [("new", 21)]


def test_static_and_no_diagnostics_rows_do_not_use_plan_progress():
    for board in (_board(clock_runs=False), _board(server=False)):
        _rank(board, "p", "valve", "pump")
        _order(board, "a", "valve", 10, "p", closed_t=10)
        assert not board.partial_repairs()
        assert "Forecast" not in board._render_status()
        assert board.pending_verifications() == [("p", 10)]
        assert bool(_guard(board)) == board.clock_runs


def test_all_targets_ordered_keep_the_schedule_and_wait_for_a_real_close():
    board = _board(time=11)
    _rank(board, "p", "valve", "pump")
    _order(board, "a", "valve", 14, "p")
    assert "Open: valve. No order: pump" in board._render_status()
    _order(board, "b", "pump", 16, "p")
    assert "Forecast" not in board._render_status()
    assert "on schedule" in board._render_status()
    board.status["time"] = 18
    _read(board, 17)
    assert not board.pending_verifications() and _check_calls(board) == []
    board.update_status({"time": 19, "open_work_orders": []})
    assert board.orders["b"]["closed_t"] is None
    _read(board, 18)
    assert _check_calls(board) == []
    board.add_notifications([{"event": "work_order_closed", "id": "a", "component": "valve", "t_end": 16},
                             {"event": "work_order_closed", "id": "b", "component": "pump", "t_end": 18}])
    assert _check_calls(board) == ["p"]
