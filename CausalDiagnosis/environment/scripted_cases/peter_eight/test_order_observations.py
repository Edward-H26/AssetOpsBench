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
