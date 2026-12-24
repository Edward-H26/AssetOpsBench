"""The texts of the wait and of the notifications: over both tool contracts, the listed descriptions of the two time tools
and both briefings at every guidance level of every preset of the grid files, with and without the CausalDiagnosis MCP, no
sentence that names the timeout of a wait describes an empty one, and every sentence on the notifications dates them from
the previous step, since the answer of a step without a tool call lists the notices of its own cycles; the sentences on the
thinking time keep dating it from the previous call."""
import dataclasses
import json
import re

import pytest

from CausalDiagnosis.environment.Causal_Diagnosis_Environment import briefing as rig, tool_contract as contract
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.clock import time_tools
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.env import HydraulicRigEnv
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_briefing, aob_tool_contract
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.harness import preset_config
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.test_tool_levels import PRESETS

EMPTY = "empty"  # the word of a timeout that may be left out
SINCE, OWN_STEP = "since the previous", "since the previous step"  # the notices an answer lists are those of its own step


def _sentences(text):
    return [s for s in re.split(r"(?<=[.;])\s+|\n+", text) if s.strip()]


def _problems(label, text):
    """The sentences of a text that describe an empty timeout or date the notifications from anything but the previous step."""
    found = []
    for sentence in map(str.lower, _sentences(text)):
        if "timeout" in sentence and EMPTY in sentence:
            found.append((label, "empty timeout", sentence))
        if "notification" in sentence and SINCE in sentence and OWN_STEP not in sentence:
            found.append((label, "notices of another step", sentence))
    return found


def _strings(value, path=""):
    """(path, text) of every string of a JSON value."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{path}/{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _strings(item, f"{path}/{i}")


@pytest.mark.parametrize("module", [contract, aob_tool_contract], ids=["rig", "aob"])
def test_no_text_of_a_tool_contract_describes_an_empty_timeout_or_the_notices_of_the_previous_call(module):
    data = json.loads(module.CONTRACT_PATH.read_text(encoding="utf-8"))
    texts = list(_strings(data))
    assert any("timeout" in text for _path, text in texts) and any("notification" in text for _path, text in texts)
    assert [p for path, text in texts for p in _problems(path, text)] == []


@pytest.mark.parametrize("preset", PRESETS)
def test_no_listed_description_and_no_briefing_describes_an_empty_timeout_or_the_notices_of_the_previous_call(world, preset):
    """Both briefings at guidance 1 to 3, with and without the CausalDiagnosis MCP, and the descriptions that the servers list
    for the two time tools on the configuration and for the short noun of its asset."""
    cycles, blocks = world
    found, waits = [], 0
    for CausalDiagnosis_mcp in (False, True):
        for level in (1, 2, 3):
            config = dataclasses.replace(preset_config(preset, diagnostics_server=CausalDiagnosis_mcp), guidance_level=level)
            env = HydraulicRigEnv(cycles, blocks, config)
            profile = env.reset(0)["result"]
            aob = RecordedRigEnv(cycles, blocks, config)
            aob.reset(7)
            texts = {"rig briefing": rig.briefing(profile, config, env.readings_loop()),
                     "aob briefing": aob_briefing.briefing(aob.public_profile(), config, aob.readings_loop()),
                     "get_current_time": time_tools.get_current_time_description(config),
                     "wait_for_notification": time_tools.wait_for_notification_description(rig.asset_text(profile)["short_noun"])}
            waits += sum(text.count("wait_for_notification(timeout)") for text in texts.values())
            found += [p for label, text in texts.items() for p in _problems(f"{label} {CausalDiagnosis_mcp} {level}", text)]
    assert found == []
    assert waits, preset  # the texts under test hold the wait entry, which the rig's briefing lists from guidance 2 on every row
