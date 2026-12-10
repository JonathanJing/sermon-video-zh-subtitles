"""experiments/sentence-first-agent/opus_tasks.py with a stand-in for the Claude CLI (no model call)."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "experiments" / "sentence-first-agent"
sys.path.insert(0, str(EXP))
import opus_tasks  # noqa: E402
from weekly_auto_helpers import SENTENCES  # noqa: E402

EPISODE = {"speaker": "Eric Geiger", "englishTitle": "A sample title",
           "titles": {"zh-Hans": "示例讲题", "ko": "예시 제목", "es": "Título de ejemplo"}, "series": {"zh-Hans": "示例系列"}}


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("SFA_CLAUDE_BIN", str(ROOT / "tests" / "fake_claude.py"))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.ndjson"))
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    folder = tmp_path / "run"
    folder.mkdir()
    rows = [{"id": f"s{i + 1:04d}", "english": text, "start": i * 4.0, "end": i * 4.0 + 3.0, "sourceUnitId": f"u{i + 1:04d}"}
            for i, text in enumerate(SENTENCES)]
    (folder / "sentences.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "episode.json").write_text(json.dumps(EPISODE, ensure_ascii=False))
    subprocess.run([sys.executable, str(EXP / "translate_parts.py"), "split", "--run", str(folder), "--parts", "2"], check=True, capture_output=True)
    return folder


def calls(tmp_path):
    path = tmp_path / "calls.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def go(*argv):
    return opus_tasks.main([str(a) for a in argv])


def translate(run, tmp_path, locale="zh-Hans"):
    return go("translate", "--run", run, "--locale", locale, "--episode", tmp_path / "episode.json", "--brief", tmp_path / "brief.json", "--workers", 2)


def test_the_cli_is_called_the_way_the_model_stack_fixes_it(run, tmp_path):
    assert go("brief", "--run", run, "--episode", tmp_path / "episode.json", "--out", tmp_path / "brief.json") == 0
    argv = calls(tmp_path)[0]["argv"]
    assert argv == ["-p", "--model", "opus", "--permission-mode", "acceptEdits"]
    brief = json.loads((tmp_path / "brief.json").read_text())
    assert brief["schemaVersion"] == "sentence-first-episode-brief-v1" and len(brief["terminologySha256"]) == 64
    assert len(brief["establishedTermsSha256"]) == 64 and brief["correctedToEstablished"] == []
    established = {row["english"]: row for row in json.loads(opus_tasks.ESTABLISHED.read_text(encoding="utf-8"))["terms"]}
    assert established["Mariners Church"]["zh-Hans"] == "水手教会" and established["Eric"] == {"english": "Eric", "zh-Hans": "埃里克", "ko": "에릭", "es": "Eric"}
    assert "{established}" in opus_tasks.BRIEF_PROMPT and "必须照用" in opus_tasks.BRIEF_PROMPT
    assert opus_tasks.terms_text(brief, "ko") == "- 书卷与出处：chapter 21 = 21장\n- 术语：the city = 그 성\n- 人名与机构：Eric = 에릭"


def test_a_brief_that_departs_from_a_published_rendering_is_put_back_and_says_so(run, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "brief_differs")
    assert go("brief", "--run", run, "--episode", tmp_path / "episode.json", "--out", tmp_path / "brief.json") == 0
    brief = json.loads((tmp_path / "brief.json").read_text())
    assert brief["correctedToEstablished"] == [{"english": "Eric", "locale": "zh-Hans", "was": "艾瑞克", "now": "埃里克"}]
    assert brief["names"][0]["zh-Hans"] == "埃里克" and "Eric = 埃里克" in opus_tasks.terms_text(brief, "zh-Hans")


def test_translation_parts_are_checked_and_only_the_bad_part_is_sent_again(run, tmp_path, monkeypatch, capsys):
    go("brief", "--run", run, "--episode", tmp_path / "episode.json", "--out", tmp_path / "brief.json")
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "drop_row_once")
    assert translate(run, tmp_path) == 0
    kinds = [c["out"].rsplit("/", 1)[1] for c in calls(tmp_path) if c["kind"] == "translate"]
    assert sorted(kinds) == ["output-1.jsonl", "output-1.jsonl", "output-2.jsonl", "output-2.jsonl"], "both parts were short once, then passed"
    record = json.loads((run / "translate-dispatch.json").read_text())
    assert [r["attempt"] for r in record] == [1, 1, 2, 2] and record[0]["problems"] and not record[-1]["problems"]
    subprocess.run([sys.executable, str(EXP / "translate_parts.py"), "merge", "--run", str(run), "--locale", "zh-Hans"], check=True, capture_output=True)
    targets = [json.loads(line)["target"] for line in (run / "translations.jsonl").read_text().splitlines()]
    assert targets == [f"[zh-Hans] {text}" for text in SENTENCES]
    before = len(calls(tmp_path))
    assert translate(run, tmp_path) == 0 and len(calls(tmp_path)) == before, "parts that pass the check are not sent again"


def test_a_part_that_stays_bad_is_reported_after_one_more_try(run, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "drop_row")
    assert translate(run, tmp_path) == 1
    assert len([c for c in calls(tmp_path) if c["kind"] == "translate"]) == 4
    assert '"bad": [1, 2]' in capsys.readouterr().out
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "fail")
    assert translate(run, tmp_path, "ko") == 1


def prepare_review(run, tmp_path):
    translate(run, tmp_path)
    subprocess.run([sys.executable, str(EXP / "translate_parts.py"), "merge", "--run", str(run), "--locale", "zh-Hans"], check=True, capture_output=True)
    (run / "review.json").write_text(json.dumps({"locale": "zh-Hans", "speaker": "eric_pilot", "revisions": {}, "notes": {}, "spokenForms": {}}))


def test_audit_findings_become_revisions_or_notes_and_the_translation_it_read_is_frozen(run, tmp_path):
    prepare_review(run, tmp_path)
    assert go("audit", "--run", run, "--locale", "zh-Hans", "--episode", tmp_path / "episode.json", "--apply") == 0
    review = json.loads((run / "review.json").read_text())
    assert review["revisions"] == {"s0002": {"target": "AUDITED " + SENTENCES[1], "note": "audit high: 数字：漏了章节"}}
    assert review["notes"] == {"s0003": "audit low: 偏移：不确定"}
    assert (run / "audit" / "translations.audit.jsonl").read_bytes() == (run / "translations.jsonl").read_bytes()
    applied = json.loads((run / "audit" / "audit-zh-Hans.applied.json").read_text())
    assert applied == {"adoptedAsRevisions": ["s0002"], "notedOnly": ["s0003"]}
    before = len(calls(tmp_path))
    assert go("audit", "--run", run, "--locale", "zh-Hans", "--episode", tmp_path / "episode.json", "--apply") == 0
    assert len(calls(tmp_path)) == before, "a finished audit is not paid for twice"


def test_an_audit_with_no_output_passes_only_when_it_says_there_is_nothing(run, tmp_path, monkeypatch):
    prepare_review(run, tmp_path)
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "no_output")
    assert go("audit", "--run", run, "--locale", "zh-Hans", "--episode", tmp_path / "episode.json", "--apply") == 0
    assert json.loads((run / "review.json").read_text())["revisions"] == {}
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "fail")
    assert go("audit", "--run", run, "--locale", "zh-Hans", "--episode", tmp_path / "episode.json", "--apply", "--force") == 1


def write_speech(run, over):
    rows = [json.loads(line) for line in (run / "translations.jsonl").read_text().splitlines()]
    (run / "speech.jsonl").write_text("".join(json.dumps({"id": r["id"], "spokenText": r["target"], "budgetSeconds": 3.0,
                                                          "estimatedSeconds": 4.5 if r["id"] in over else 2.5}) + "\n" for r in rows))


def test_colloquial_rewrite_takes_only_sentences_that_do_not_fit_and_keeps_numbers(run, tmp_path, monkeypatch):
    prepare_review(run, tmp_path)
    write_speech(run, over={"s0001", "s0002"})
    assert go("rewrite", "--run", run, "--locale", "zh-Hans", "--mode", "colloquial", "--select", "estimate") == 0
    report = json.loads((run / "sync" / "colloquial-estimate-report.json").read_text())
    assert (report["selected"], report["accepted"], report["rejected"]) == (2, ["s0001"], [])
    review = json.loads((run / "review.json").read_text())
    assert review["revisions"]["s0001"] == {"target": "[zh-Hans] Good evening, welcome.", "note": "sync colloquial: colloquial"}
    sent = [json.loads(line) for line in (run / "sync" / "colloquial-estimate-input-1.jsonl").read_text().splitlines()]
    assert [row["id"] for row in sent] == ["s0001", "s0002"] and sent[0]["before"] is None and sent[0]["after"].startswith("[zh-Hans] We are")
    assert sent[0]["sourceSeconds"] == 3.0 and sent[0]["dubSeconds"] == 4.5


def test_condensing_uses_the_measured_schedule_and_refuses_changed_numbers(run, tmp_path, monkeypatch):
    prepare_review(run, tmp_path)
    schedule = {"sentences": [{"id": f"s{i + 1:04d}", "sourceSeconds": 3.0, "dubSeconds": 3.0 + (1.2 if i in (1, 2) else 0.0),
                               "lagSeconds": 9.5 if i == 5 else 0.0} for i in range(len(SENTENCES))]}
    (run / "schedule.json").write_text(json.dumps(schedule))
    assert go("rewrite", "--run", run, "--locale", "zh-Hans", "--mode", "condense", "--select", "measured") == 0
    report = json.loads((run / "sync" / "condense-measured-report.json").read_text())
    # the stand-in cuts the last third of each sentence: s0002 loses "21" and s0003 loses "12", so both are refused
    assert report["selected"] == 3 and report["rejected"] == [{"id": "s0002", "why": "numbers changed"}, {"id": "s0003", "why": "numbers changed"}]
    assert report["accepted"] == ["s0006"], "the sentence that only lags (its own length fits) is selected too"
    revisions = json.loads((run / "review.json").read_text())["revisions"]
    assert revisions["s0006"]["note"].startswith("sync condense") and len(revisions["s0006"]["target"]) < len("[zh-Hans] " + SENTENCES[5])
    assert "s0002" not in revisions and "s0003" not in revisions


def test_nothing_to_rewrite_calls_nothing(run, tmp_path):
    prepare_review(run, tmp_path)
    write_speech(run, over=set())
    before = len(calls(tmp_path))
    assert go("rewrite", "--run", run, "--locale", "zh-Hans", "--mode", "colloquial", "--select", "estimate") == 0
    assert len(calls(tmp_path)) == before and json.loads((run / "sync" / "colloquial-estimate-report.json").read_text())["selected"] == 0


def guarded_cli(tmp_path, monkeypatch, exit_code):
    binary = tmp_path / "guarded-opus-fixture"
    binary.write_text(f"""#!{sys.executable}
import json
import os
from pathlib import Path
import time

marker = Path(os.environ["WEEKLY_OPUS_UNKNOWN_PATH"])
active = marker.with_name(marker.name + ".inflight")
assert any(json.loads(path.read_text())["ownerPid"] == os.getppid() for path in active.glob("*.json"))
with Path(os.environ["GUARDED_FIXTURE_CALLS"]).open("a", encoding="utf-8") as log:
    log.write("started\\n")
if {exit_code} is None:
    time.sleep(30)
else:
    raise SystemExit({exit_code})
""")
    binary.chmod(0o700)
    marker, log = tmp_path / "unknown.json", tmp_path / "guarded-calls.log"
    monkeypatch.setenv("SFA_CLAUDE_BIN", str(binary))
    monkeypatch.setenv("GUARDED_FIXTURE_CALLS", str(log))
    monkeypatch.setenv("WEEKLY_OPUS_GUARDED", "1")
    monkeypatch.setenv("WEEKLY_OPUS_UNKNOWN_PATH", str(marker))
    return marker, log


def test_weekly_timeout_stops_queued_rewrites_and_preserves_all_inflight_unknowns(run, tmp_path, monkeypatch):
    prepare_review(run, tmp_path)
    write_speech(run, over={f"s{i:04d}" for i in range(1, 6)})
    review = (run / "review.json").read_bytes()
    marker, log = guarded_cli(tmp_path, monkeypatch, None)
    candidate = run / "candidate.json"
    argv = ["rewrite", "--run", run, "--locale", "zh-Hans", "--mode", "colloquial", "--select", "estimate",
            "--timeout", 1, "--chunk", 1, "--workers", 2, "--stage-review", candidate]
    assert go(*argv) == opus_tasks.WEEKLY_OPUS_UNRESOLVED
    receipt = json.loads(marker.read_text())
    assert receipt["schemaVersion"] == "weekly-opus-unknown-v1" and receipt["state"] == "unknown"
    assert len(receipt["requests"]) == len(log.read_text().splitlines()) == 2
    assert len({request["requestSha256"] for request in receipt["requests"]}) == 2
    assert all(set(request) == {"requestSha256", "startedAt", "at", "reason"} for request in receipt["requests"])
    assert (run / "review.json").read_bytes() == review and not candidate.exists()
    assert go(*argv) == opus_tasks.WEEKLY_OPUS_UNRESOLVED
    assert len(log.read_text().splitlines()) == 2


@pytest.mark.parametrize("exit_code, result, calls_expected", [(1, 1, 4), (124, 75, 1)])
def test_weekly_translation_distinguishes_content_failure_from_unknown(run, tmp_path, monkeypatch, exit_code, result, calls_expected):
    marker, log = guarded_cli(tmp_path, monkeypatch, exit_code)
    assert go("translate", "--run", run, "--locale", "zh-Hans", "--episode", tmp_path / "episode.json",
              "--workers", 1) == result
    assert len(log.read_text().splitlines()) == calls_expected
    assert marker.exists() is (exit_code == 124)
    assert not list(marker.with_name(marker.name + ".inflight").glob("*.json"))


def test_abandoned_weekly_intent_is_promoted_before_a_new_request(run, tmp_path, monkeypatch):
    marker, log = guarded_cli(tmp_path, monkeypatch, 1)
    active = marker.with_name(marker.name + ".inflight")
    active.mkdir()
    intent = active / "abandoned.json"
    with intent.open("w", encoding="utf-8") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX)
        json.dump({"ownerPid": 1, "requestSha256": "f" * 64, "startedAt": "2026-12-09T02:00:00Z"}, owner)
        owner.flush()
        assert opus_tasks.sync_weekly_unknown(marker) is False
    assert go("translate", "--run", run, "--locale", "zh-Hans", "--episode", tmp_path / "episode.json") == 75
    receipt = json.loads(marker.read_text())
    assert [(item["requestSha256"], item["reason"]) for item in receipt["requests"]] == [("f" * 64, "orphaned_intent")]
    assert not intent.exists() and not log.exists()


def test_restarted_coordinator_cannot_reenter_a_live_weekly_opus_run(run, tmp_path, monkeypatch):
    marker, _ = guarded_cli(tmp_path, monkeypatch, 1)
    entered, release = tmp_path / "opus-entered", tmp_path / "opus-release"
    binary = tmp_path / "hold-first-opus-child"
    binary.write_text(f"""#!{sys.executable}
import os
from pathlib import Path
import sys
import time

if os.environ.get("GUARDED_FIXTURE_HOLD") == "1":
    Path({str(entered)!r}).touch()
    while not Path({str(release)!r}).exists():
        time.sleep(0.01)
os.execv(sys.executable, [sys.executable, {str(ROOT / "tests" / "fake_claude.py")!r}, *sys.argv[1:]])
""")
    binary.chmod(0o700)
    monkeypatch.setenv("SFA_CLAUDE_BIN", str(binary))
    argv = ["translate", "--run", str(run), "--locale", "zh-Hans", "--episode", str(tmp_path / "episode.json"), "--workers", "1"]
    first = subprocess.Popen([sys.executable, str(EXP / "opus_tasks.py"), *argv],
                             env={**os.environ, "GUARDED_FIXTURE_HOLD": "1"},
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 10
        while not entered.exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert entered.exists() and first.poll() is None

        output = run / "translate" / "output-1.jsonl"
        sentinel = b"work by the live command\n"
        output.write_bytes(sentinel)
        alias = tmp_path / "same-run"
        alias.symlink_to(run, target_is_directory=True)
        duplicate = [str(alias) if part == str(run) else part for part in argv]
        busy = subprocess.run([sys.executable, str(EXP / "opus_tasks.py"), *duplicate, "--force"],
                              capture_output=True, text=True, timeout=5)
        assert busy.returncode == opus_tasks.WEEKLY_OPUS_BUSY
        assert json.loads(busy.stderr)["state"] == "busy"
        assert output.read_bytes() == sentinel and not calls(tmp_path)
        assert not (run / "translate-dispatch.json").exists() and not marker.exists()

        other = tmp_path / "other-locale"
        (other / "translate").mkdir(parents=True)
        for source in (run / "translate").glob("input-*.jsonl"):
            shutil.copy2(source, other / "translate" / source.name)
        assert go("translate", "--run", other, "--locale", "ko", "--episode", tmp_path / "episode.json", "--workers", 1) == 0
        assert first.poll() is None and (other / "translate-dispatch.json").is_file()
    finally:
        release.touch()
        _, errors = first.communicate(timeout=10)
    assert first.returncode == 0, errors
    assert output.read_bytes() != sentinel
    before = len(calls(tmp_path))
    assert go(*argv) == 0
    assert len(calls(tmp_path)) == before and not marker.exists()


@pytest.mark.parametrize("mode, before, after, why", [
    ("condense", "one two three four five six", "one two three four five six seven", "longer than before"),
    ("condense", "one two three four five six seven eight nine ten", "one", "cut by more than half"),
    ("colloquial", "chapter 21 has 12 gates", "chapter 21 has gates", "numbers changed"),
    ("colloquial", "some words", "  ", "empty"),
    ("colloquial", "some words here", "some words", None),
])
def test_rewrite_checks(mode, before, after, why):
    assert opus_tasks.check_rewrite(mode, {"target": before}, {"target": after}) == why


def ask_repair(run, tmp_path, rows, name="issues-r1.json", apply=True):
    if not (run / "review.json").exists():
        prepare_review(run, tmp_path)
    write_speech(run, over=set())
    (run / "repair").mkdir(exist_ok=True)
    (run / "repair" / name).write_text(json.dumps({"decisionId": "d1", "rows": rows}, ensure_ascii=False))
    return go("repair", "--run", run, "--locale", "zh-Hans", "--issues", run / "repair" / name, "--episode", tmp_path / "episode.json",
              "--brief", tmp_path / "brief.json", *(["--apply"] if apply else []))


def test_a_reviewers_marked_sentences_get_the_wording_they_asked_for_or_a_new_render(run, tmp_path, capsys):
    rows = {"s0003": {"tags": ["translation"], "note": "太书面，改成 那城有 12 个门"}, "s0005": {"tags": ["audio"], "note": "有杂音"},
            "s0002": {"tags": ["other"], "note": "？？"}}
    assert ask_repair(run, tmp_path, rows) == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary == {"locale": "zh-Hans", "issues": 3, "retranslate": ["s0003"], "rerender": ["s0005"], "unclear": ["s0002"], "failed": []}
    sent = [json.loads(line) for line in (run / "repair" / "repair-r1-input-1.jsonl").read_text().splitlines()]
    assert [row["id"] for row in sent] == ["s0002", "s0003", "s0005"], "in sentence order"
    assert sent[1]["tags"] == ["译文"] and sent[1]["note"].startswith("太书面") and sent[1]["english"] == SENTENCES[2]
    assert sent[1]["before"].startswith("[zh-Hans]") and sent[1]["after"].startswith("[zh-Hans]") and sent[1]["spoken"]
    revisions = json.loads((run / "review.json").read_text())["revisions"]
    assert revisions["s0003"] == {"target": "那城有 12 个门", "note": "review fix r1: 太书面，改成 那城有 12 个门"}
    assert "s0005" not in revisions and "s0002" not in revisions, "only a new wording becomes a revision"
    report = json.loads((run / "repair" / "repair-r1-report.json").read_text())
    assert report["applied"] is True and report["decisionId"] == "d1" and report["rows"][1]["before"].startswith("[zh-Hans]")
    assert [(row["id"], row["action"]) for row in report["rows"]] == [("s0002", "unclear"), ("s0003", "retranslate"), ("s0005", "rerender")]
    assert len([c for c in calls(tmp_path) if c["kind"] == "repair"]) == 1


def test_a_repair_keeps_the_note_of_an_earlier_revision_and_without_apply_changes_nothing(run, tmp_path):
    prepare_review(run, tmp_path)
    review = json.loads((run / "review.json").read_text())
    review.setdefault("revisions", {})["s0004"] = {"target": "earlier wording", "note": "audit high: 漏译"}
    (run / "review.json").write_text(json.dumps(review, ensure_ascii=False))
    before = (run / "review.json").read_text()
    assert ask_repair(run, tmp_path, {"s0004": {"tags": ["translation"], "note": ""}}, apply=False) == 0
    assert (run / "review.json").read_text() == before and "applied" not in json.loads((run / "repair" / "repair-r1-report.json").read_text())
    assert ask_repair(run, tmp_path, {"s0004": {"tags": ["translation"], "note": ""}}, name="issues-r2.json") == 0
    revision = json.loads((run / "review.json").read_text())["revisions"]["s0004"]
    assert revision == {"target": "FIXED earlier wording", "note": "audit high: 漏译; review fix r2: 译文"}, "the tag stands in for an empty note"


def test_a_sentence_left_out_is_asked_for_once_more_and_a_bad_answer_applies_nothing(run, tmp_path, monkeypatch, capsys):
    rows = {"s0003": {"tags": ["translation"], "note": "改成 新的一句"}, "s0004": {"tags": ["audio"], "note": ""}}
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "repair_drop_once")
    assert ask_repair(run, tmp_path, rows) == 0
    report = json.loads((run / "repair" / "repair-r1-report.json").read_text())
    assert [a["missing"] for a in report["attempts"]] == [["s0004"], []] and len([c for c in calls(tmp_path) if c["kind"] == "repair"]) == 2
    second = [json.loads(line)["id"] for line in (run / "repair" / "repair-r1-input-2.jsonl").read_text().splitlines()]
    assert second == ["s0004"], "only the sentence without a usable answer goes out again"
    # a "render again" that quietly changed the words is refused twice: the round fails and nothing is written
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "repair_silent_change")
    before = (run / "review.json").read_text()
    capsys.readouterr()
    assert ask_repair(run, tmp_path, {"s0004": rows["s0004"], "s0006": {"tags": ["translation"], "note": "改成 另一句"}}, name="issues-r2.json") == 1
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["repair"] == "failed" and summary["failed"] == ["s0004"] and summary["retranslate"] == ["s0006"] and (run / "review.json").read_text() == before
    report = json.loads((run / "repair" / "repair-r2-report.json").read_text())
    assert report["attempts"][0]["refused"] == {"s0004": "wording changed without saying so"} and "applied" not in report


def test_a_repair_for_a_sentence_that_is_not_in_the_run_asks_nothing(run, tmp_path, capsys):
    assert ask_repair(run, tmp_path, {"s0999": {"tags": [], "note": "x"}}) == 1
    assert "unknown ids" in capsys.readouterr().out and not [c for c in calls(tmp_path) if c["kind"] == "repair"]


@pytest.mark.parametrize("action, before, after, why", [
    ("retranslate", "some words", "other words", None),
    ("rerender", "some words", "some words", None),
    ("unclear", "some words", "some words", None),
    ("rerender", "some words", "other words", "wording changed without saying so"),
    ("retranslate", "some words", "some words", "says retranslate but the wording is the same"),
    ("retranslate", "some words", " ", "empty"),
    ("rewrite", "some words", "other words", "unknown action"),
    ("retranslate", "short", "x" * 40, "much longer than before"),
])
def test_repair_checks(action, before, after, why):
    assert opus_tasks.check_repair({"target": before}, {"action": action, "target": after}) == why
