"""The page of one episode of a declared run (explorer/declared_page.py), which the export command of the explorer writes when run.json
has the format declared_episode_run. Every case is invented. The answers come from the scripted server of the repository, and one
episode is played whole by the declared runner. The other settings of the ladder are not played on scripted cases by this tree, so
their records are written here in the shape that the runner of each design writes. The tests read the exported file as a browser
does and compare it with the record of the run."""
import asyncio
import base64
import json
import re
import sys
from html.parser import HTMLParser

import pytest

from CausalDiagnosis.datasets.declared_episodes import discover
from CausalDiagnosis.datasets.tests.test_declared_episodes import PNG, qa_inputs, release_inputs, reply
from CausalDiagnosis.episode_viewer.explorer import cli
from CausalDiagnosis.experiments.episode_runners.run_declared_episodes import run_dataset
from CausalDiagnosis.frameworks.FaultArena.data import FaultArenaRelease
from CausalDiagnosis.frameworks.FaultArena.episode_port import make_episode
from CausalDiagnosis.utils.paths import ROOT

ANSWER = {"root_cause": "A hypothesis", "solution": "A proposed repair"}
CALLS = [("get_task", {}), ("inspect", {}), ("inspect", {"depth": {"unit": "mm", "value": 3}}), ("submit_diagnosis", ANSWER)]
SETTINGS = [(design, advice) for design in ("plan_execute", "agent_as_tool", "causal") for advice in (False, True)]
VOID = {"meta", "img", "br", "link", "input", "hr"}


class Page(HTMLParser):
    """The elements of a page as [tag, attributes, text], the text holding that of every element inside."""

    def __init__(self, path):
        super().__init__()
        self.text = path.read_text(encoding="utf-8")
        self.elements, self.open = [], []
        self.feed(self.text)
        assert not self.open

    def handle_starttag(self, tag, attrs):
        self.elements.append([tag, dict(attrs), ""])
        if tag not in VOID:
            self.open.append(self.elements[-1])

    def handle_endtag(self, tag):
        assert self.open.pop()[0] == tag

    def handle_data(self, data):
        for element in self.open:
            element[2] += data

    def of(self, name):
        """The texts of the elements of a class, in the order of the page."""
        return [text for _, attrs, text in self.elements if name in (attrs.get("class") or "").split()]

    def one(self, name):
        found = self.of(name)
        assert len(found) == 1, (name, found)
        return found[0]


def export(episode, out, *options):
    cli.main(["export", str(episode), "--out", str(out), *options])
    return Page(out)


def write_run(root, trajectory, *, row=None, episode="episode_00000", question="Inspect an invented package."):
    """The folder of one episode in a declared run whose runner wrote trajectory.json."""
    folder = root / "run" / episode
    folder.mkdir(parents=True)
    row = {"case_id": "example_a", "folder": episode, "end": "finish", "error": None, "scores": {"submitted": True},
           "model_calls": 2, "tool_calls": len(trajectory), **(row or {})}
    (folder / "task.json").write_text(json.dumps({"case_id": row["case_id"], "question": question}))
    (folder / "trajectory.json").write_text(json.dumps(trajectory))
    (folder / "result.json").write_text(json.dumps(row))
    (folder.parent / "run.json").write_text(json.dumps({"format": "declared_episode_run", "dataset": "faultarena", "episodes": [row]}))
    return folder


def call(step, tool="inspect", args=None, response='{"result": {"text": "An invented observation."}}', error=None, **more):
    return {"step": step, "server": "scripted_case", "tool": tool, "tool_args": args or {}, "response": response, "error": error, **more}


def submission(step, args=ANSWER, accepted=True):
    answer = {"result": {"accepted": True}} if accepted else {"refused": "read an observation before submitting"}
    status = {"over": accepted, "end_reason": "submitted" if accepted else None}
    return call(step, "submit_diagnosis", args, json.dumps({**answer, "status": status}))


def records_of(root, design, advice):
    """The calls of an invented episode, answered by the scripted server, in the records of one design."""
    game = make_episode(FaultArenaRelease(release_inputs(root)["release"]), "example_a", {})
    records = [call(0, tool, args, json.dumps(game.call(tool, args))) for tool, args in CALLS]
    if advice:
        records.insert(2, {**call(0, "rank_root_causes", {"response_format": "concise"}, '{"ranking": []}'), "server": "causal_diagnosis"})
    extra = {"plan_execute": {"turn": 1, "agent": "step_agent", "task": "An invented request.", "duration_ms": 1.5},
             "agent_as_tool": {"turn": 2, "agent": "sub_agent", "task": "An invented request.", "duration_ms": 1.5},
             "causal": {"duration_ms": 1.5}}[design]
    return [{**record, "step": n, **extra} for n, record in enumerate(records, 1)]


def play(root, dataset, replies, **options):
    """One invented episode played by the declared runner with a stand-in for the model."""
    inputs, subset = (release_inputs(root, images=options.pop("images", False)), "train") if dataset == "faultarena" else (qa_inputs(root), "dev")
    replies = iter(replies)

    async def ask(messages, **kwargs):
        return next(replies)

    ask.supports_images = options.pop("supports_images", False)
    asyncio.run(run_dataset(discover()[dataset], inputs, subset, root / "run", ask=ask, settings={}, **options))
    return root / "run/episode_00000"


PLAYED = reply({"tool": "get_task"}, {"tool": "inspect"}, {"tool": "submit_diagnosis", "args": ANSWER})


@pytest.mark.parametrize("design, advice", SETTINGS)
def test_every_setting_shows_its_calls_in_order(tmp_path, design, advice):
    records = records_of(tmp_path, design, advice)
    folder = write_run(tmp_path, records)
    before = {p: p.read_bytes() for p in folder.parent.rglob("*") if p.is_file()}
    page = export(folder, tmp_path / "page.html")
    saved = json.loads((folder / "trajectory.json").read_text())
    assert page.of("list-tool") == page.of("step-tool") == [record["tool"] for record in saved]
    assert page.of("list-number") == [str(record["step"]) for record in saved]
    assert [json.loads(text) for text in page.of("raw")] == saved
    assert page.one("question") == "Inspect an invented package." and "example_a" in page.one("case")
    assert page.one("count") == f"{len(saved)} steps, 0 with an error"
    assert "A hypothesis" in page.one("answer") and "A proposed repair" in page.one("answer")
    assert "submitted" in page.one("ending")
    assert {p: p.read_bytes() for p in folder.parent.rglob("*") if p.is_file()} == before


def test_an_episode_of_the_declared_runner_is_shown_from_its_own_record(tmp_path):
    folder = play(tmp_path, "faultarena", [PLAYED], max_turns=1)
    assert not (folder / "trajectory.json").exists()
    page = export(folder, tmp_path / "page.html")
    saved = json.loads((folder / "episode.json").read_text())["trajectory"]
    assert len(saved) == 3 and page.of("list-tool") == [record["tool"] for record in saved]
    assert "A hypothesis" in page.one("answer") and "submitted" in page.one("ending")
    assert "private invented answer" not in page.text and "No reference answer saved" in page.one("review")
    full = export(folder, tmp_path / "private.html", "--input", f"release={tmp_path / 'release'}")
    assert "private invented answer" in full.one("reference") and "A hypothesis" in full.one("answer")
    assert "Use the released measurements" in full.one("review")
    assert "Verified against the original inputs" in full.one("review")


def test_a_question_shows_the_fields_of_its_own_answer(tmp_path):
    port = discover()["industryasseteqa_pdm"].load(qa_inputs(tmp_path))
    fact = port.dataset.public_fact(port.case_ids("dev")[0])
    answer = {"direct_answer": "12.5", "reasoning_answer": "The released mean is 12.5.", "confidence": 0.8,
              "provenance": {"fact_id": fact["fact_id"], "features": ["reading_mean"]}}
    folder = play(tmp_path, "industryasseteqa_pdm", [reply({"tool": "get_task"}, {"tool": "read_fact"}, {"tool": "submit_answer", "args": {"answer": answer}})])
    shown = export(folder, tmp_path / "page.html").one("answer")
    assert all(text in shown for text in ("answer.direct_answer", "12.5", "answer.provenance.fact_id", fact["fact_id"]))


def test_private_review_shows_evaluation_and_keeps_other_runs_and_unrelated_files_out(tmp_path):
    folder = write_run(tmp_path, [call(1, note="MARK-record"), submission(2)],
                       row={"scores": {"quality": "MARK-score", "semantic_quality": None}})
    run = json.loads((folder.parent / "run.json").read_text())
    run["episodes"].append({"folder": "other", "scores": {"quality": "MARK-other"}})
    (folder.parent / "run.json").write_text(json.dumps({**run, "gold_answers": "MARK-run"}))
    (folder / "hidden").mkdir()
    (folder / "hidden/replay.json").write_text(json.dumps({"trace": [{"action": "MARK-replay"}]}))
    (folder / "hidden/reference.txt").write_text("MARK-reference")
    for name in ("launcher.py", "hidden/.env", "hidden/task_server.py", "hidden/private.lock"):
        (folder / name).write_text("MARK-unrelated")
    out = tmp_path / "review.html"
    page = export(folder, out)
    if sys.platform != "win32":
        assert out.stat().st_mode & 0o077 == 0
    assert set(re.findall(r"MARK-\w+", page.text)) == {"MARK-record", "MARK-score", "MARK-replay", "MARK-reference"}
    assert "Not scored" in page.one("review")
    assert "MARK-reference" in page.one("reference")
    assert export(folder, tmp_path / "also.html", "--hidden").text == page.text


def test_submitted_text_and_accepted_arguments_are_different_from_a_rejected_retry(tmp_path):
    stale = json.dumps({"refused": "episode over", "status": {"over": True, "end_reason": "submitted"}})
    folder = write_run(tmp_path, [submission(1), call(2, "submit_diagnosis", {"root_cause": "retry"}, stale),
                                  call(3, "inspect", {"wrong": "not a submission"}, '{"result":{"accepted":true}}')])
    (folder / "answer.txt").write_text("My final report </pre><script>oops()</script>")
    page = export(folder, tmp_path / "review.html")
    assert "My final report" in page.one("final-text") and "A hypothesis" in page.one("answer")
    assert "retry" not in page.one("answer") and "not a submission" not in page.one("answer")
    assert "environment: submitted" in page.one("ending") and "runner: finish" in page.one("ending")
    assert "<script>oops()" not in page.text and "Refused" in page.of("list-error")


@pytest.mark.parametrize("invalid", ["[", "null", "false", "{}", "[[]]", "[1]", "[]"])
def test_a_broken_new_trajectory_never_uses_an_older_record(tmp_path, invalid):
    folder = write_run(tmp_path, [submission(1)])
    (folder / "episode.json").write_text(json.dumps({"trajectory": [submission(1)]}))
    (folder / "trajectory.json").write_text(invalid)
    with pytest.raises(SystemExit):
        export(folder, tmp_path / "review.html")
    assert not (tmp_path / "review.html").exists()


def test_an_episode_cannot_inherit_a_different_episodes_scores(tmp_path):
    folder = write_run(tmp_path, [submission(1)])
    (folder / "result.json").write_text(json.dumps({"folder": "other", "scores": {"quality": "private"}}))
    with pytest.raises(SystemExit, match="folder"):
        export(folder, tmp_path / "page.html")


@pytest.mark.parametrize("file", ["trajectory.json", "answer.txt", "llm_calls.json", "hidden", "hidden/replay.json"])
def test_linked_private_input_is_refused(tmp_path, file):
    folder = write_run(tmp_path, [call(1)])
    target = folder / file
    target.parent.mkdir(exist_ok=True)
    external = tmp_path / "external"
    external.write_text("[]")
    if target.exists():
        target.rename(folder / "original.json")
    target.symlink_to(external)
    with pytest.raises(SystemExit, match="link"):
        export(folder, tmp_path / "review.html")


def test_duplicate_tool_calls_are_not_mapped_to_plans_by_position(tmp_path):
    folder = write_run(tmp_path, [call(1), call(2), submission(3)])
    plan = {"index": 1, "steps": [{"tool": "inspect", "args": {}, "status": "done"},
                                  {"tool": "submit_diagnosis", "args": ANSWER, "status": "done"}],
            "surprise": "Measurement disagreed with expectation"}
    (folder / "episode.json").write_text(json.dumps({"plans": [plan]}))
    (folder / "llm_calls.json").write_text(json.dumps([{"response": {"text": "check supply"}, "prompt": "private prompt"}]))
    page = export(folder, tmp_path / "review.html")
    links = [attrs["data-index"] for tag, attrs, _ in page.elements if tag == "a" and "data-index" in attrs]
    assert links == ["2"] and "Measurement disagreed" in page.one("review")
    assert "check supply" in page.one("review") and "private prompt" not in page.text


def test_only_raster_images_in_tool_responses_get_a_preview(tmp_path):
    picture = {"type": "image", "mime_type": "image/png", "data": PNG}
    response = [picture, {**picture, "data": "https://example.invalid/image"},
                {**picture, "mime_type": "image/svg+xml"}, {**picture, "data": base64.b64encode(b"plain text").decode()}]
    page = export(write_run(tmp_path, [call(1, args=picture, response=json.dumps(response))]), tmp_path / "review.html")
    assert [attrs["src"] for tag, attrs, _ in page.elements if tag == "img"] == ["data:image/png;base64," + PNG]
    assert PNG in page.one("arguments")


def test_what_a_tool_answered_is_never_dropped(tmp_path):
    response = json.dumps({"result": {"scores": {"quality": "SEEN-score"}, "final_answer": "SEEN-answer"}})
    page = export(write_run(tmp_path, [call(1, response=response)]), tmp_path / "page.html")
    assert all(mark in page.one("response") for mark in ("SEEN-score", "SEEN-answer"))


def test_text_of_the_episode_is_never_markup(tmp_path):
    attack = "</script><script>window.attacked=1</script><img src=x onerror=attacked()>\"'&amp;<!--"
    records = [call(1, attack, {attack: attack}, attack, attack), call(2, response=json.dumps({attack: [attack]})), submission(3, {attack: attack})]
    folder = write_run(tmp_path, records, row={"case_id": attack, "error": attack, "end": attack}, question=attack)
    clean = export(write_run(tmp_path / "clean", [call(1, error="x"), call(2), submission(3)], row={"error": "x"}), tmp_path / "clean.html")
    page = export(folder, tmp_path / "page.html", "--hidden")
    assert "<img" not in page.text and "window.attacked=1</script>" not in page.text
    tags = [tag for tag, _, _ in page.elements]
    assert tags.count("script") == [tag for tag, _, _ in clean.elements].count("script")
    assert page.one("question") == attack and page.of("list-tool")[0] == attack
    assert json.loads(page.of("raw")[0]) == records[0]


def test_each_form_of_a_record_is_shown(tmp_path):
    records = [call(1, response=None, error="TimeoutError: an invented timeout"),
               call(2, response="plain  text\n  as it came"),
               call(3, args={"depth": {"unit": "mm", "value": 3}, "names": ["a", "b"], "none": {}},
                    response=json.dumps({"rows": [{"id": 1}, {"id": 2}], "ok": True, "left": None})),
               call(4, response="")]
    page = export(write_run(tmp_path, records, row={"end": "request_budget"}), tmp_path / "page.html")
    assert page.one("count") == "4 steps, 1 with an error"
    assert len(page.of("list-error")) == 1 and "an invented timeout" in page.one("error")
    assert "None" in page.of("arguments")[0]
    responses = page.of("response")
    assert "Nothing returned" in responses[0] and "Nothing returned" in responses[3]
    assert "plain  text\n  as it came" in responses[1]
    assert [text for text in page.of("key")] == ["depth.unit", "depth.value", "names", "none", "rows.0.id", "rows.1.id", "ok", "left"]
    assert [text for text in page.of("value")] == ["mm", "3", '["a", "b"]', "{}", "1", "2", "true", "null"]


@pytest.mark.parametrize("records, row, told", [
    ([call(1)], {"end": "request_budget"}, "No answer was submitted"),
    ([call(1), submission(2, accepted=False)], {"end": "episode_over"}, "step 2"),
    ([], {"end": "unsupported", "reason": "an invented reason"}, "No answer was submitted"),
    ([call(1, error="OSError: an invented fault")], {"end": "error", "error": "OSError: an invented fault"}, "No answer was submitted"),
])
def test_an_episode_without_an_accepted_answer_says_so(tmp_path, records, row, told):
    page = export(write_run(tmp_path, records, row=row), tmp_path / "page.html")
    assert "No answer was" in page.one("answer") and told in page.one("answer")
    assert row["end"] in page.one("ending")
    assert all(row[key] in page.one("ending") for key in ("reason", "error") if key in row)


def test_an_unsupported_case_of_the_runner_opens_without_a_step(tmp_path):
    folder = play(tmp_path, "faultarena", [], images=True)
    page = export(folder, tmp_path / "page.html")
    assert page.one("count") == "0 steps, 0 with an error" and "unsupported" in page.one("ending")


def test_the_page_is_one_file_that_asks_for_nothing(tmp_path):
    folder = play(tmp_path, "faultarena", [PLAYED], max_turns=1, images=True, supports_images=True)
    page = export(folder, tmp_path / "page.html")
    images = [attrs["src"] for tag, attrs, _ in page.elements if tag == "img"]
    assert images == ["data:image/png;base64," + PNG] and base64.b64decode(PNG)
    assert not [tag for tag, attrs, _ in page.elements if tag in ("link", "iframe", "object") or tag == "script" and "src" in attrs]
    assert not re.search(r"https?://|@import|url\(|fetch\(|XMLHttpRequest", page.text)
    policy = [attrs["content"] for tag, attrs, _ in page.elements if attrs.get("http-equiv") == "Content-Security-Policy"]
    assert len(policy) == 1 and "default-src 'none'" in policy[0]


def test_the_paths_of_the_machine_are_shortened_in_errors_alone(tmp_path):
    seen = "The invented log lies at /var/log/invented.log"
    fault = "FileNotFoundError: /home/invented/release/case.json"
    folder = write_run(tmp_path, [call(1, response=seen, error=fault)], row={"end": "error", "error": fault})
    page = export(folder, tmp_path / "page.html")
    assert seen in page.one("response") and "/home/invented" not in page.text and "case.json" in page.one("error")


def test_the_page_stays_out_of_the_run_and_the_repository(tmp_path):
    folder = write_run(tmp_path, [submission(1)])
    for refused in (folder / "page.html", folder.parent / "page.html", ROOT / "declared_page.html"):
        with pytest.raises(SystemExit):
            export(folder, refused)
        assert not refused.exists()


@pytest.mark.parametrize("width", [1280, 390])
def test_a_browser_changes_the_step_by_click_and_by_key(tmp_path, width):
    sync_api = pytest.importorskip("playwright.sync_api")
    folder = write_run(tmp_path, [call(n, f"tool_{n}", response="x" * 3000) for n in range(1, 40)] + [submission(40)])
    export(folder, tmp_path / "page.html")
    asked, faults = [], []
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except sync_api.Error:  # the browser this playwright bundles is not installed: the Chrome of the machine
            browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": width, "height": 800})
        page.on("request", lambda request: asked.append(request.url))
        page.on("pageerror", lambda fault: faults.append(str(fault)))
        page.context.set_offline(True)
        page.goto((tmp_path / "page.html").as_uri())
        assert page.get_by_role("heading", name="Reference answer").count() == 1
        assert page.get_by_role("heading", name="Decision history").count() == 1

        def shown():
            return page.locator(".step:visible .step-tool").all_inner_texts()

        assert shown() == ["tool_1"]
        page.keyboard.press("ArrowDown")
        assert shown() == ["tool_2"]
        page.keyboard.press("ArrowUp")
        page.keyboard.press("ArrowUp")
        assert shown() == ["tool_1"]
        page.locator(".list-step").nth(4).click()
        assert shown() == ["tool_5"] and page.locator(".list-step[aria-current=true] .list-tool").inner_text() == "tool_5"
        page.keyboard.press("ArrowDown")
        assert shown() == ["tool_6"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        strip = page.locator("footer").bounding_box()
        assert strip["y"] >= 0 and strip["y"] + strip["height"] <= 800 + 1
        browser.close()
    assert asked == [(tmp_path / "page.html").as_uri()] and not faults


def test_a_run_of_another_format_keeps_its_own_page(tmp_path, monkeypatch):
    folder = write_run(tmp_path, [submission(1)])
    from CausalDiagnosis.episode_viewer.explorer import data

    class Reached(Exception):
        pass

    def build(*args, **kwargs):
        raise Reached

    monkeypatch.setattr(data, "build", build)
    export(folder, tmp_path / "page.html")
    for record in ('{"format": "another"}', "{}", None):
        (folder.parent / "run.json").unlink(missing_ok=True)
        if record is not None:
            (folder.parent / "run.json").write_text(record)
        with pytest.raises(Reached):
            export(folder, tmp_path / "page.html")
