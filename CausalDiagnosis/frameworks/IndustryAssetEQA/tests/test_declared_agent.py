"""Complete shared-controller episodes over real isolated QA MCP sessions."""

import json
import tempfile
import unittest
from pathlib import Path

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.datasets.tests.test_declared_episodes import qa_inputs
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset
from CausalDiagnosis.frameworks.IndustryAssetEQA.tests.test_qa import records


def plan(*steps):
    return {"text": json.dumps({"why": "Use the released evidence.", "steps": steps})}


def step(name, **args):
    return {"tool": name, "args": args}


class GeneralTests(unittest.IsolatedAsyncioTestCase):
    async def run_case(self, replies, limit):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = qa_inputs(root)
            descriptor = discover()["industryasseteqa_pdm"]
            port = descriptor.load(inputs)
            subset = next(name for name in ("dev", "test") if "question_a" in port.case_ids(name))
            prompts, schemas = [], []
            iterator = iter(replies)

            async def ask(messages, *, response_format=None):
                prompts.append(messages)
                schemas.append(response_format)
                reply = next(iterator)
                if isinstance(reply, Exception):
                    raise reply
                return reply

            out = root / "out"
            meta = await run_dataset(descriptor, inputs, subset, out, ask=ask, max_turns=limit,
                                     settings={"backend": "artificial_model"}, case_ids=["question_a"])
            folder = out / "episode_00000"
            result = json.loads((folder / "result.json").read_text())
            result["episode"] = json.loads((folder / "episode.json").read_text())
            result["requests"] = json.loads((folder / "llm_calls.json").read_text())
            self.assertTrue((folder / "hidden").is_dir())
            self.assertTrue(all(schema["type"] == "json_schema" for schema in schemas))
            self.assertTrue(all(schema["json_schema"]["strict"] is True for schema in schemas))
            self.assertNotIn("private_reference", json.dumps(prompts))
            self.assertNotIn("private_label", json.dumps(prompts))
            self.assertNotIn("private_component", json.dumps(prompts))
            return meta, result, prompts

    async def test_complete_episode_records_common_plans_and_dataset_prediction(self):
        answer = records()[2]
        meta, result, _ = await self.run_case([
            plan(step("get_task"), step("read_fact")),
            plan(step("submit_answer", answer=answer))], 2)
        self.assertEqual(meta["status"], "completed", result)
        self.assertEqual(result["end"], "finish", result)
        self.assertEqual(result["episode"]["board"]["commitment"]["args"]["answer"], answer)
        self.assertEqual([call["tool"] for call in result["episode"]["trajectory"]], ["get_task", "read_fact", "submit_answer"])
        self.assertFalse(result["episode"]["server"])
        self.assertEqual(result["episode"]["board"]["observations"][0]["id"], "fact/fact_a")
        self.assertTrue(result["scores"]["provenance_ok"])
        self.assertEqual(result["episode"]["board"]["reply_schema"]["bound"], 2)
        self.assertTrue(result["episode"]["board"]["reply_schema"]["carried"])

    async def test_refused_submission_does_not_commit_and_can_be_corrected(self):
        answer = records()[2]
        meta, result, prompts = await self.run_case([
            plan(step("get_task"), step("read_fact")),
            plan(step("submit_answer", answer={})),
            plan(step("submit_answer", answer=answer))], 3)
        self.assertEqual(meta["status"], "completed", result)
        self.assertEqual(result["episode"]["plans"][1]["steps"][0]["status"], "surprise")
        self.assertIn("submission failed", json.dumps(prompts[2]))
        self.assertEqual(result["episode"]["board"]["commitment"]["args"]["answer"], answer)

    async def test_submission_without_observation_and_bad_reply_make_no_write(self):
        meta, result, _ = await self.run_case([
            {"text": "invalid JSON"}, plan(step("get_task")),
            plan(step("submit_answer", answer=records()[2]))], 3)
        self.assertEqual(meta["status"], "incomplete")
        self.assertEqual(result["end"], "request_budget")
        self.assertEqual([call["tool"] for call in result["episode"]["trajectory"]], ["get_task"])
        self.assertIsNone(result["episode"]["board"]["commitment"])

    async def test_model_failure_saves_answered_reads_and_failed_request(self):
        _meta, result, _ = await self.run_case([
            plan(step("get_task"), step("read_fact")), RuntimeError("fixture endpoint failure")], 2)
        self.assertEqual(result["end"], "error")
        self.assertIn("fixture endpoint failure", result["error"])
        self.assertEqual(len(result["episode"]["trajectory"]), 2)
        self.assertIn("fixture endpoint failure", result["requests"][-1]["error"])
