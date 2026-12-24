"""The reader of tool answers (agents/utils/tool_answers.py, read): an envelope, a text with its receipt line or a refusal becomes one
normalized answer, and a malformed answer becomes a refusal that names its fault."""

import itertools
import json

import pytest

from CausalDiagnosis.agents.utils import tool_answers
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import metering_receipts

LONE_SURROGATE = chr(0xD800)


def test_text_receipts_override_status_without_losing_the_answer_or_events():
    body = json.dumps({"result": "ok", "status": {"time": 1}, "notifications": [{"event": "first"}]})
    receipt = {"steps_left": 4, "cycle": 7, "budget_left": 5, "notifications": [{"event": "last"}]}
    answer = tool_answers.read(body + "\n" + json.dumps(receipt), False)
    assert answer["result"] == "ok" and answer["status"] == {"time": 7, "steps_left": 4, "budget_left": 5}
    assert answer["notifications"] == [{"event": "first"}, {"event": "last"}]
    assert tool_answers.read("ok\n" + json.dumps(receipt), False)["result"] == "ok"


def test_a_refusal_phrase_in_an_accepted_json_result_is_not_a_refusal():
    text = json.dumps({"result": {"text": "The manual explains not carried out."}})
    assert "result" in tool_answers.read(text, False, ("not carried out",))
    assert "refused" in tool_answers.read("The call was not carried out.", False, ("not carried out",))


def test_plain_text_that_looks_like_a_json_scalar_remains_text():
    for text in ("0", "true", "null", '"ok"'):
        assert tool_answers.read(text, False)["result"] == text


@pytest.mark.parametrize("text", [
    None, False, [], {},
    '{"result":1,"refused":"no"}', '{"refused":false}', '{"refused":""}',
    '{"result":1,"status":[]}', '{"result":1,"notifications":[1]}',
    '{"result":1,"observations":{}}', '{"result":1,"result":2}',
    '{"result":NaN}', '{"result":1e999}',
    'ok\n{"steps_left":2,"steps_left":3}', 'ok\n{"steps_left":2,"cycle":NaN}',
])
def test_malformed_answers_have_named_refusals_without_raising(text):
    answer = tool_answers.read(text, False)
    assert isinstance(answer["refused"], str) and answer["refused"].strip() and "result" not in answer
    assert set(answer) == {"refused", "status", "notifications", "observations"}


def test_the_metering_layer_imports_the_one_receipt_reader_and_keeps_legacy_behavior():
    assert metering_receipts.split_receipt is tool_answers.split_receipt
    result = tool_answers.read('high pressure\n{"steps_left": 2, "cycle": 4}', False)
    assert result["result"] == "high pressure" and result["status"] == {"steps_left": 2, "time": 4}


def test_generated_answer_shapes_return_without_reaching_a_guard():
    odd = [None, True, False, [], {}, "", "text", -1, 1e300, "NaN", "--1", 10 ** 1000]
    base = {"result": {}, "status": {}, "notifications": [], "observations": []}
    for keys in (*itertools.combinations(base, 1), *itertools.combinations(base, 2)):
        for value in odd:
            result = tool_answers.read(json.dumps({**base, **dict.fromkeys(keys, value)}), False)
            assert set(result) >= {"status", "notifications", "observations"}
            assert ("result" in result) != ("refused" in result)
            assert not result.get("guard")
    for value in odd:
        result = tool_answers.read(value, False)
        assert isinstance(value, str) or "refused" in result
        assert not result.get("guard")


def test_only_an_unexpected_answer_reader_failure_reaches_the_guard(monkeypatch):
    def broken(text):
        raise RuntimeError("reader failure")
    monkeypatch.setattr(tool_answers, "split_receipt", broken)
    result = tool_answers.read("body", False)
    assert result["refused"] == "the answer could not be read" and result["guard"] == "RuntimeError"


def test_complete_unicode_pairs_are_kept_and_legacy_object_decoding_is_unchanged():
    pair = chr(0x1F600)
    normalized = tool_answers.read(json.dumps({"result": {"text": pair}}), False)
    assert normalized["result"]["text"] == pair
    json.dumps(normalized, ensure_ascii=False).encode("utf-8")
    assert tool_answers.json_object(json.dumps({"result": LONE_SURROGATE}))["result"] == LONE_SURROGATE
