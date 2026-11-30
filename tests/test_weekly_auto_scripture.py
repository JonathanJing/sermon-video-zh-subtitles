"""weekly_auto: scripture readings are marked on the English table, cut at the verses once confirmed, and receipted.

The reading lines are written for this test (Revelation 21:9-11 in a wording of no published translation).
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_weekly_auto import REVIEWER, Run, driver, kickoff_payload, start, submit  # noqa: E402,F401  (driver is a fixture)
import weekly_auto  # noqa: E402
from weekly_auto_helpers import write_transcript  # noqa: E402

NAME = "20261121-sermon"
READING = [
    "Good morning, church.",
    "This morning we are in Revelation chapter 21, starting in verse 9.",
    "Then one of the seven angels who held the seven bowls full of the seven last plagues came and spoke to me.",
    "Come, I will show you the bride, the wife of the Lamb.",
    "He then carried me away in the Spirit to a great and high mountain and showed me the holy city Jerusalem, coming down out of heaven from God.",
    "It shone with the glory of God, and her radiance was like a precious jewel, like jasper, clear as crystal.",
    "Isn't that a picture of hope?",
    "So hold on to that this week.",
]


class ReadingRun(Run):
    """The transcription pass returns the reading above instead of the default sentences."""

    def __init__(self):
        super().__init__()
        self.duration = 90.0

    def __call__(self, command, **kwargs):
        if any("run_with_openai_environment.py" in part for part in command):
            self.calls.append("transcribe")
            write_transcript(Path(command[command.index("--out") + 1]), READING)
            return __import__("subprocess").CompletedProcess(command, 0, stdout="", stderr="")
        return super().__call__(command, **kwargs)


def english(driver):
    return driver.store.descriptor(NAME, "l1.english-review", REVIEWER)


def layer1(tmp_path):
    return tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-source" / "layer1"


def test_a_confirmed_reading_is_cut_at_the_verses_asked_again_and_then_receipted(driver, tmp_path):
    driver.run_command = ReadingRun()
    start(driver)
    gate = english(driver)
    assert "scriptureJsonSha256" in gate["bindings"]
    view = gate["data"]["scripture"]
    span = view["spans"][0]
    assert (span["canonicalRef"], span["displayRef"], span["kind"], span["status"]) == ("REV 21:9-11", "启示录 21:9-11", "direct_quote", "pending")
    assert span["recutNeeded"] and span["reasons"] == ["一节跨了几句"] and span["carried"] is None
    flagged = [row["id"] for row in gate["data"]["rows"] if "scripture" in row["flags"]]
    assert flagged == ["u0003", "u0004", "u0005", "u0006"] and all(row.get("scripture") == "s01" for row in gate["data"]["rows"] if row["id"] in flagged)

    submit(driver, NAME, "l0.decisions", kickoff_payload(driver, NAME), key="a" * 20)
    first = submit(driver, NAME, "l1.english-review", {"edits": {}, "scripture": {"spans": {"s01": "confirmed"}}}, key="b" * 20)
    record = driver.advance(NAME)
    assert record["stages"]["wait.review"]["state"] == "waiting", "the cut table is shown again before anything is approved"
    last = driver.store.outcome(NAME, "l1.english-review", first["decisionId"])
    assert last["outcome"] == "applied" and last["nextStage"] == "按节重切后再请你批准英文表"
    again = english(driver)
    assert again["revision"] == 2 and len(again["data"]["rows"]) == len(READING) - 1
    assert again["data"]["rows"][2]["english"] == READING[2] + " " + READING[3], "the words are only regrouped"
    span = again["data"]["scripture"]["spans"][0]
    assert span["status"] == "proposed" and not span["recutNeeded"] and span["carried"] == "confirmed"
    assert not (layer1(tmp_path) / "scripture-review.json").exists()

    submit(driver, NAME, "l1.english-review", {"edits": {}, "scripture": {"spans": {"s01": "confirmed"}}}, key="c" * 20)
    record = driver.advance(NAME)
    assert record["state"] == "layer1_ready"
    receipt = json.loads((layer1(tmp_path) / "scripture-review.json").read_text())
    scripture = json.loads((layer1(tmp_path) / "scripture.json").read_text())
    assert receipt["scriptureJsonSha256"] == weekly_auto.json_sha(scripture) and receipt["humanApproval"] is True
    assert receipt["spans"] == [{"spanId": "s01", "decision": "confirmed"}] and receipt["reviewedBy"] == "Me"
    package = json.loads((layer1(tmp_path) / "english-source.json").read_text())
    assert [unit["sourceUnitId"] for unit in package["units"]][2:5] == scripture["spans"][0]["sourceUnitIds"]


def test_a_pending_reading_without_an_answer_is_not_approved(driver, tmp_path):
    driver.run_command = ReadingRun()
    start(driver)
    submit(driver, NAME, "l0.decisions", kickoff_payload(driver, NAME), key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}}, key="b" * 20)
    driver.advance(NAME)
    last = driver.store.last_decision(NAME, "l1.english-review")
    assert last["outcome"] == "failed" and "s01" in last["message"]
    assert not (layer1(tmp_path) / "english-source.json").exists()


def test_keeping_the_speakers_words_needs_no_cut_and_is_receipted_as_spoken(driver, tmp_path):
    driver.run_command = ReadingRun()
    start(driver)
    submit(driver, NAME, "l0.decisions", kickoff_payload(driver, NAME), key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}, "scripture": {"spans": {"s01": "as_spoken"}}}, key="b" * 20)
    record = driver.advance(NAME)
    assert record["state"] == "layer1_ready"
    receipt = json.loads((layer1(tmp_path) / "scripture-review.json").read_text())
    assert receipt["spans"] == [{"spanId": "s01", "decision": "as_spoken"}]


def test_a_week_without_scripture_readings_changes_nothing(driver, tmp_path):
    start(driver)
    gate = english(driver)
    assert gate["data"]["scripture"]["spans"] == [] and not any("scripture" in row["flags"] for row in gate["data"]["rows"])


def test_confirmed_verses_reach_the_chinese_speech_rows_as_cuv_and_other_languages_keep_their_translation(tmp_path, monkeypatch):
    import test_weekly_auto_tracks as tracks
    from scripts import cuv_scripture

    class ReadingTrackRun(tracks.TrackRun):
        def __call__(self, command, **kwargs):
            if any("run_with_openai_environment.py" in part for part in command):
                self.calls.append("transcribe")
                write_transcript(Path(command[command.index("--out") + 1]), READING)
                return __import__("subprocess").CompletedProcess(command, 0, stdout="", stderr="")
            return super().__call__(command, **kwargs)

    home = tmp_path / "home"
    (home / "tts-runtime" / "checkpoint-75d28").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SFA_CLAUDE_BIN", str(ROOT / "tests" / "fake_claude.py"))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.ndjson"))
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    config = json.loads((ROOT / "config" / "weekly-sermon-auto.json").read_text(encoding="utf-8"))
    config["source"]["minBytes"] = 1000
    config["automation"]["through"] = "tracks"
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    (tmp_path / "ckpt" / "checkpoint-75d28").mkdir(parents=True, exist_ok=True)
    driver = weekly_auto.Driver(tmp_path, config_path=path, local={"reviewBaseUrl": tracks.BASE, "ttsPython": "tts-python",
                                                                   "ttsRuntime": str(tmp_path / "ckpt"), "whisperxPython": sys.executable},
                                run=ReadingTrackRun(), opener=tracks.Opener(), notifier=tracks.Notifier(), python=sys.executable,
                                sleep=lambda seconds: None)
    driver.code_root = tmp_path
    driver.run_command.duration = 90.0
    start(driver)
    submit(driver, NAME, "l0.decisions", kickoff_payload(driver, NAME), key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}, "scripture": {"spans": {"s01": "confirmed"}}}, key="b" * 20)
    record = driver.advance(NAME)
    assert english(driver)["revision"] == 2, record["stages"]
    submit(driver, NAME, "l1.english-review", {"edits": {}, "scripture": {"spans": {"s01": "confirmed"}}}, key="c" * 20)
    record = driver.advance(NAME)
    assert record["stages"]["l2.scripture"]["state"] == "done", record["stages"]
    runs = tmp_path / "artifacts" / "sentence-first-agent"
    library = cuv_scripture.CuvLibrary.from_path()
    zh = json.loads((runs / f"{NAME}-zh" / "scripture-zh-Hans.json").read_text())
    assert zh["status"] == "applied" and [u["canonicalRef"] for u in zh["spans"][0]["units"]] == ["REV 21:9", "REV 21:10", "REV 21:11"]
    targets = {row["id"]: row["target"] for row in map(json.loads, (runs / f"{NAME}-zh" / "translations.jsonl").read_text().splitlines())}
    for unit in zh["spans"][0]["units"]:
        assert targets[unit["sentenceId"]] == library.lookup(unit["canonicalRef"])["fullText"]
    review = json.loads((runs / f"{NAME}-zh" / "review.json").read_text())
    assert review["revisions"][zh["spans"][0]["units"][1]["sentenceId"]]["note"].startswith("scripture: cmn-cu89s REV 21:10")
    for suffix, locale in (("ko", "ko"), ("es", "es")):
        other = json.loads((runs / f"{NAME}-{suffix}" / f"scripture-{locale}.json").read_text())
        assert other["status"] == "skipped_edition_unavailable", "authorized, but this checkout has no edition file"
        assert not any("scripture:" in (r.get("note") or "") for r in json.loads((runs / f"{NAME}-{suffix}" / "review.json").read_text())["revisions"].values())
