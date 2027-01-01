"""Regression tests for separating prior repairs from orders in the current episode."""
import json

import pytest

from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board import Board
from CausalDiagnosis.frameworks.AssetOpsBench.agents.causal_diagnosis_agent_surface import AobSurface


@pytest.mark.parametrize("server", [False, True])
def test_late_history_query_keeps_only_prior_repairs(server):
    surface = AobSurface()
    surface.children = {"pump": "hyd_1_pump"}
    board = Board(clock_runs=False, server=server)
    board.set_profile({"components": ["pump"]})
    board.add_order({"work_order": {"id": "wo-1", "component": "pump", "created_t": 0,
                                    "status": "closed", "closed_t": 0}}, "plan")
    # The same component can have a legitimate prior repair. IDs have no required prefix.
    rows = [{"wonum": key, "assetnum": "hyd_1_pump", "status": status}
            for key, status in [("wo-1", "COMP"), ("wo-109", "COMP"), ("wo-3", "APPR")]]
    answer = surface.parse("fix_history", "list_workorders", json.dumps({"work_orders": rows}), board)
    board.set_fix_history(answer["result"])
    assert [o["id"] for o in board.fix_history] == ["wo-109"]
    assert "wo-1 | pump" in board._render_orders()
    assert "wo-1," not in board._render_fix_history()


@pytest.mark.parametrize("server", [False, True])
def test_receipt_tracks_rescheduling_and_repair_without_claiming_recovery(server):
    surface = AobSurface()
    board = Board(clock_runs=True, server=server)
    order = {"id": "wo-2", "component": "pump", "created_t": 9, "expected_close_t": 15, "status": "open"}
    board.update_status({"open_work_orders": [order]})
    board.add_order({"work_order": order}, "plan")
    for cycle, status in [(9, "open"), (15, "in_repair"), (17, "closed")]:
        rows = [] if status == "closed" else [dict(order, status=status, expected_close_t=16)]
        receipt = {"cycle": cycle, "steps_left": 40, "budget_left": 35, "price": 0, "open_work_orders": rows}
        board.update_status(surface.parse("no_call", "no_call", "{}\n" + json.dumps(receipt), board))
        assert f"wo-2 | pump | 9 | 16 | {status} | plan | not verified" in board._render_orders()
        assert board.orders["wo-2"]["status"] == ("closed" if status == "closed" else "open")
        assert bool(board.open_orders()) == (status != "closed")
        assert not board.verifications


def test_start_notice_is_sufficient_and_cannot_reopen_closed_orders():
    board = Board(clock_runs=True, server=False)
    order = {"id": "wo-2", "component": "pump", "created_t": 9, "expected_close_t": 15, "status": "open"}
    board.update_status({"open_work_orders": [order]})
    board.add_order({"work_order": order}, "plan")
    notice = {"event": "work_order_executed", "id": "wo-2", "t": 13}
    board.add_notifications([notice])
    board.update_status({"time": 14})
    assert "15 | in_repair | plan" in board._render_orders()
    assert board.orders["wo-2"]["status"] == "open"
    board.update_status({"time": 15, "open_work_orders": []})
    board.add_notifications([notice])
    assert board.orders["wo-2"]["status"] == "closed"
    assert "15 | closed | plan" in board._render_orders()
    assert not board.verifications


def test_scheduled_targets_are_distinct_from_random_one_level_drops():
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment.briefing import deterioration_sentences
    from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import EpisodeConfig

    config = EpisodeConfig(schedule={"mode": "seeded", "components": 1, "first_drop": [1, 1], "interval": 10})
    text = " ".join(deterioration_sentences(config))
    assert "target levels fixed" in text and "several levels" in text
    assert "target levels fixed" not in " ".join(deterioration_sentences(EpisodeConfig()))


@pytest.mark.parametrize("server", [False, True])
def test_two_excursions_have_distinct_evidence_even_if_notifications_repeat(server):
    board = Board(clock_runs=True, server=server)
    first = {"event": "alarm", "channel": "x", "t": 2}
    second = dict(first, t=21)
    board.add_notifications([first, second, second])
    board.add_changes({"alarms": [{"first_t": 22, "channel": "x"}]})
    assert board.alarms == [{"channel": "x", "first_t": t} for t in (2, 21)]


@pytest.mark.parametrize("server", [False, True])
def test_alert_timing_on_board(server):
    surface = AobSurface()
    board = Board(clock_runs=True, server=server)
    timing = dict(latest_sample=20, last_close=23, last_deterioration=21)
    receipt = dict(cycle=23, steps_left=25, budget_left=100, budget_total=500, price=10, open_work_orders=[], observation_timing=timing)
    receipt["recent_events"] = ["t=21 deterioration alert", "t=23 wo-3 pump closed"]
    board.update_status(surface.parse("no_call", "no_call", "{}\n" + json.dumps(receipt), board))
    assert board.status["budget_total"] == 500
    assert "Budget left 100 of 500" in board._render_status()
    assert "\n".join(receipt["recent_events"]) in board._render_status()
    assert "No sample received yet" in board._render_status()
    board.update_status({"observation_timing": dict(timing, latest_sample=23)})
    assert "No sample received yet" not in board._render_status()
    if server:
        board.verifications["p"] = dict(status="verified", consistent=True, recovery_posterior=0.0)
        assert "recovery posterior=0.0" in board._verdict({"prediction_id": "p"})
