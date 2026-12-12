"""The approved differences of the work order progress on the AssetOpsBench rows with a clock
(CausalDiagnosis/docs/designs/waits-and-notices.md, section 4.14), numbered as the page numbers them, and
the digest keys that the change may move, in full: computed from the digest presets, the row of each, the scripted seeds
and the name of each episode, so that no key is typed and the change does not write its own list.

    python -m CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.work_order_progress_approved

prints the keys, one on a line."""
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_name
from CausalDiagnosis.experiments.run_verification.invariant_digests import SCRIPTED_SEEDS, preset, presets
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_layer import ROWS

APPROVED_DIFFERENCES = {
    "S11-1": "The receipt line of every answer on a row with a clock holds open_work_orders.",
    "S11-2": "The body of an accepted generate_work_order answer on a row with a clock: the stored status in place of WAPPR, the "
             "nested work_order as the stored document, operation_status, expected_close_t and the message.",
    "S11-3": "The briefing of the AssetOpsBench rows at levels 2 and 3 on the rows with a clock, and BRIEFING_VERSION of this "
             "briefing, which the run record of every run on these rows holds.",
    "S11-4": "schedfinish of an order that a later order of its visit moved.",
    "S11-5": "The prompts of the two reference designs on rows with a clock, as far as they follow from S11-1 to S11-4.",
    "S11-6": "The board that the driver of the CausalDiagnosis agent records beside each plan holds open_work_orders in its "
             "status on the rows with a clock.",
    "S11-7": "The docstrings and documents of the change.",
}
# the files of a scripted episode of the rows whose digests may move: the answers and the state file (S11-1, S11-2), the
# exported documents, which move only where an order was rescheduled (S11-4), and released.json, whose task_text stores the
# opening briefing that S11-3 changes (a key names the whole file, the approval covers that field alone)
EPISODE_FILES = ("replies", "episode.json", "aob_documents.json", "released.json")
BRIEFING_LEVELS = (2, 3)  # the levels whose briefing holds the tool entries (S11-3)


def clocked_presets():
    """The digest presets whose row has a clock."""
    return [name for name in presets() if ROWS[layer_contract.row_of(preset(name))].clock]


def approved_keys():
    """Every digest key that the change may move, in full."""
    keys = []
    for name in clocked_presets():
        keys += [f"scripted.rows.{name}.{episode_name(seed)}.{rel}" for seed in range(SCRIPTED_SEEDS) for rel in EPISODE_FILES]
        keys += [f"texts.rows.briefing.{name}.{level}" for level in BRIEFING_LEVELS]
    return keys


if __name__ == "__main__":
    print("\n".join(approved_keys()))
