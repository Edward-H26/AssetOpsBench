"""The digest keys that the work order progress may move (work_order_progress_approved.approved_keys) belong to the
presets whose row has a clock and to no other preset, and name only files of an episode that the family scripted.rows writes
and no hidden file."""
from CausalDiagnosis.experiments.run_verification.invariant_digests import preset, presets
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.digest_families import ROWS_FILES
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_layer import ROWS
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.work_order_progress_approved import EPISODE_FILES, approved_keys, clocked_presets

HIDDEN_FILES = ("hidden/log.json",)  # what the verifier reads, which must not move


def _preset_of(key, names):
    return [name for name in names if key.startswith((f"scripted.rows.{name}.", f"texts.rows.briefing.{name}."))]


def test_every_approved_key_belongs_to_a_preset_whose_row_has_a_clock_and_names_no_hidden_file():
    keys, clocked = approved_keys(), clocked_presets()
    assert keys and len(keys) == len(set(keys))
    assert not [key for key in keys if key.endswith(HIDDEN_FILES)]
    assert set(EPISODE_FILES) <= set(ROWS_FILES) and not set(EPISODE_FILES) & set(HIDDEN_FILES)
    assert all(len(_preset_of(key, clocked)) >= 1 for key in keys)
    # the control: a preset whose row has no clock exists among the digest presets, and no key names it
    unclocked = [name for name in presets() if not ROWS[layer_contract.row_of(preset(name))].clock]
    assert unclocked and not [key for key in keys if _preset_of(key, unclocked)]
