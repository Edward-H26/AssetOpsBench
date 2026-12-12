"""The run lines of grid_agents.txt keep their indexes. A run records the index of its line in the grid file and a unit of
run_grid.sbatch names its line by that index, so a line added to the grid plays in a part appended at the end of the file and every
line that the file held before it keeps its place. The pinned lines are the run lines that the file held before the parts appended
after them, in their order."""
from pathlib import Path

from CausalDiagnosis.experiments.cluster_runs import pending_grid_lines as pending_lines
from CausalDiagnosis.utils.paths import GRIDS

PINNED = Path(__file__).resolve().parent / "data" / "grid_agents_pinned_lines.txt"


def test_every_pinned_run_line_keeps_its_index_in_grid_agents():
    pinned, lines = pending_lines.grid_lines(PINNED), pending_lines.grid_lines(GRIDS / "grid_agents.txt")
    assert pinned
    moved = next((index for index, line in enumerate(pinned) if lines[index:index + 1] != [line]), None)
    assert moved is None, f"the run line at index {moved} of grid_agents.txt is {lines[moved:moved + 1]}, where the pinned line {pinned[moved]!r} stands"
