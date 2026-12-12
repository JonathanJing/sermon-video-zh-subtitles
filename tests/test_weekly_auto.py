"""tools/ops/weekly_auto.py: from a Drive trigger to an approved English table, offline.

ffmpeg, ffprobe, the Drive download and the paid transcription are replaced; the Layer 1 scripts
and the gate store run for real, so the test covers what the files on disk end up saying.
"""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import review_gates  # noqa: E402
import weekly_auto  # noqa: E402
from weekly_auto_helpers import (SENTENCES, fake_align, install_voice, missing_english, write_cohere, write_text_pass,  # noqa: E402
                                 write_transcript, write_wav)

FOLDER = "1PsAKaZhYCXsNfzYFkFBTng66N1tPw1sF"
MEDIA = b"\x00\x00\x00 ftypmp42" + b"v" * 5000
REVIEWER = {"login": "me@example.com", "name": "Me", "source": "tailscale"}
BASE = "https://mac.tailnet-name.ts.net:8444"


def trigger(size=len(MEDIA), mime="video/mp4", file_id="1cXDkbTESTfileid0000000000000000a", folder=FOLDER):
    return {"schemaVersion": "sermon-drive-upload-trigger-v1", "folderId": folder, "folderUrl": f"https://drive.google.com/drive/folders/{folder}",
            "file": {"id": file_id, "name": "Saturday_400pm_Live__1080.mp4", "mime": mime, "sizeBytes": size,
                     "earliestTimePT": "2026-11-21T19:20:00-08:00", "latestTimePT": "2026-11-21T19:22:27-08:00",
                     "url": f"https://drive.google.com/file/d/{file_id}/view"},
            "window": "2026-11-21", "sunday": "2026-11-22", "firstSeenPT": "2026-11-21T19:22:40-08:00"}


class Notifier:
    def __init__(self):
        self.messages = []

    def send(self, message):
        self.messages.append(message)
        return {"bark-iphone": True, "email": message.level != "passive"}

    def titles(self):
        return [message.title for message in self.messages]


class Response:
    def __init__(self, body, status=200, content_type="video/mp4"):
        self.body, self.status, self.headers, self.offset = body, status, {"Content-Type": content_type}, 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        block = self.body[self.offset:self.offset + size] if size > 0 else self.body[self.offset:]
        self.offset += len(block)
        return block


class Opener:
    def __init__(self, responder=None):
        self.requests, self.responder = [], responder or (lambda request: Response(MEDIA))

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return self.responder(request)


class Run:
    """ffmpeg/ffprobe/transcription are faked; every other step runs for real."""

    def __init__(self, transcribe_exit=0):
        self.calls, self.transcribe_exit, self.duration = [], transcribe_exit, 26.0
        self.shift = {}                  # word -> seconds a re-aligned unit holding it starts later

    def __call__(self, command, **kwargs):
        name = Path(command[0]).name
        done = lambda code=0, out="", err="": subprocess.CompletedProcess(command, code, stdout=out, stderr=err)
        if name == "ffprobe":
            self.calls.append("ffprobe")
            return done(out=f"{self.duration}\n")
        if name == "ffmpeg":
            self.calls.append("ffmpeg")
            target = Path(command[-1])
            write_wav(target, self.duration) if target.suffix == ".wav" else target.write_bytes(b"mp3")
            return done()
        if any("run_with_openai_environment.py" in part for part in command):
            self.calls.append("transcribe")
            self.launcher = command
            if self.transcribe_exit:
                return done(self.transcribe_exit, err="APIConnectionError: timed out")
            layer1 = Path(command[command.index("--out") + 1])
            if "--pass" in command and command[command.index("--pass") + 1] == "text":
                assert (layer1 / "raw-cohere.json").is_file(), "the text pass is cut at the local recognizer's segments"
                write_text_pass(layer1, " ".join(SENTENCES), 26.0)
            else:
                write_transcript(layer1)
            return done()
        if any("l1_cohere.py" in part for part in command):
            self.calls.append("cohere")
            write_cohere(Path(command[command.index("--out") + 1]), Path(command[command.index("--words-out") + 1]))
            return done()
        if any("l1_whisperx.py" in part for part in command):
            self.calls.append("align:" + command[command.index("--aligner") + 1])
            raw = json.loads(Path(command[command.index("--raw-whisper") + 1]).read_text())
            aligned = fake_align(raw, self.shift)
            Path(command[command.index("--out") + 1]).write_text(json.dumps(aligned), encoding="utf-8")
            Path(command[command.index("--words-out") + 1]).write_text(json.dumps(
                [{"text": w["word"], "start": w["start"], "end": w["end"]} for w in aligned["words"]]), encoding="utf-8")
            return done()
        self.calls.append(Path(command[1]).name + ":" + command[2] if command[2] in ("build", "revise") else Path(command[1]).name)
        kwargs.pop("env", None)
        return subprocess.run(command, **kwargs)


@pytest.fixture
def driver(tmp_path, monkeypatch):
    config = json.loads((ROOT / "config" / "weekly-sermon-auto.json").read_text(encoding="utf-8"))
    config["source"]["minBytes"] = 1000
    config["automation"]["through"] = "layer1"            # these tests cover the stretch up to the English table
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    install_voice(monkeypatch, tmp_path / "artifacts" / "model-routing" / "macbook-tts")
    return weekly_auto.Driver(tmp_path, config_path=path,
                              local={"reviewBaseUrl": BASE, "ttsRuntime": str(tmp_path / "ckpt"), "whisperxPython": sys.executable,
                                     "coherePython": sys.executable},
                              run=Run(), opener=Opener(),
                              notifier=Notifier(), python=sys.executable, sleep=lambda seconds: None,
                              today=lambda: dt.date(2026, 11, 25))


def start(driver, **kwargs):
    record = driver.start(trigger(**{k: v for k, v in kwargs.items() if k in ("size", "mime", "folder")}),
                          rehearsal=kwargs.get("rehearsal", False))
    return driver.advance(record["production"])


def submit(driver, production, gate_id, payload, *, verdict="approved", key="k" * 20, checks=None, note=""):
    gate = driver.store.descriptor(production, gate_id, REVIEWER)
    names = {"decisions": ("speaker", "workload", "frozen"),
             "english": ("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries", "window")}[gate["kind"]]
    decision = {"schemaVersion": "sermon-review-decision-v1", "gateId": gate_id, "kind": gate["kind"], "production": production,
                "locale": None, "revision": gate["revision"], "bindings": gate["bindings"], "verdict": verdict,
                "checks": checks or {name: verdict == "approved" for name in names}, "payload": payload, "note": note,
                "idempotencyKey": key, "client": {"submittedAt": "2026-11-22T04:00:00Z", "userAgent": "test"}}
    return driver.store.record_decision(decision, REVIEWER)


def kickoff_payload(driver, production, **changes):
    data = driver.store.descriptor(production, "l0.decisions", REVIEWER)["data"]
    payload = {"decisions": {choice["key"]: choice["value"] for choice in data["choices"]},
               "title": {"basis": data["title"]["basis"], "english": data["title"]["english"], "format": "title_only", "titles": data["title"]["titles"]},
               "window": {"start": data["window"]["start"], "end": data["window"]["end"]},
               "deliverables": [{"n": d["n"], "deliver": True, "reason": None} for d in data["deliverables"]], "changedFromDefaults": []}
    payload.update(changes)
    return payload


def test_a_new_file_runs_by_itself_up_to_the_two_review_steps(driver, tmp_path):
    record = start(driver)
    assert record["production"] == "20261121-sermon" and record["state"] == "running"
    assert {name: s["state"] for name, s in record["stages"].items()} == {
        **{name: "done" for name in weekly_auto.STAGES[:weekly_auto.STAGES.index("wait.review")]}, "wait.review": "waiting"}
    run = tmp_path / "artifacts" / "sentence-first-agent" / "20261121-sermon-source"
    identity = json.loads((run / "source" / "source.json").read_text())
    assert identity["sizeBytes"] == len(MEDIA) and identity["sha256"] == weekly_auto.sha256_file(run / "source" / "episode.mp4")
    assert identity["authorization"]["statement"] == "自动下载的来源授权，默认是周日的正式播放版，自动开始生产"
    request = driver.opener.requests[0]
    assert "id=1cXDkbTESTfileid0000000000000000a" in request.full_url and request.get_header("Range") is None
    gates = {gate["gateId"]: gate for gate in driver.store.gates("20261121-sermon")}
    assert list(gates) == ["l0.decisions", "l1.english-review"] and all(gate["state"] == "open" for gate in gates.values())
    kickoff = driver.store.descriptor("20261121-sermon", "l0.decisions", REVIEWER)
    assert kickoff["data"]["title"]["english"] == "Jesus will return" and kickoff["data"]["title"]["basis"] == "title_table"
    speaker = next(c for c in kickoff["data"]["choices"] if c["key"] == "speakerId")
    assert speaker["value"] == "eric_geiger" and next(o for o in speaker["options"] if o["value"] == "eric_geiger")["checkpointReady"]
    assert (run / "review" / "decisions" / "window" / "head.mp3").is_file()
    english = driver.store.descriptor("20261121-sermon", "l1.english-review", REVIEWER)
    assert [row["english"] for row in english["data"]["rows"]] == SENTENCES
    # the original video is named by the same relative path on both pages, and is served from the
    # source run (one file) rather than copied into each page's media directory
    assert kickoff["data"]["source"]["video"] == "source/episode.mp4"
    assert english["data"]["video"] == "source/episode.mp4"
    assert driver.store.asset("20261121-sermon", "l0.decisions", "source/episode.mp4") == \
        driver.store.asset("20261121-sermon", "l1.english-review", "source/episode.mp4")
    assert english["bindings"]["sourceMediaSha256"] == identity["sha256"] and (run / "review" / "english" / "slices" / "u0007.wav").is_file()
    titles = driver.notifier().titles()
    assert titles == ["[同行] 已自动开工 · 2026-11-22", "[同行] 待确认 · 开工决定", "[同行] 待批准 · 英文表"]
    opened = driver.notifier().messages[2]
    assert opened.url == f"{BASE}/english.html?production=20261121-sermon&gate=l1.english-review" and opened.level == "active"
    assert "7 句" in opened.body and "/Users" not in opened.body
    assert json.loads((tmp_path / "artifacts/weekly-auto/20261121-sermon/production.json").read_text())["worker"]["state"] == "等待"
    # every reviewer reads these pages, some of them in English: what the driver words, it words in both
    index = driver.store.index("20261121-sermon")
    assert index["worker"] | {"lastSeenAt": None} == {"lastSeenAt": None, "state": "等待", "stateEn": "Waiting", "stage": "等待审核", "stageEn": "Waiting for review",
                                                       "detail": "开工确认、英文表批准", "detailEn": "Kickoff decisions, English transcript approval"}
    assert [(gate["title"], gate["titleEn"]) for gate in index["gates"]] == [("开工确认", "Kickoff decisions"), ("英文表批准", "English transcript approval")]
    assert index["gates"][1]["summary"].startswith("7 句 · ") and index["gates"][1]["summaryEn"].startswith("7 sentences · ")
    assert missing_english(index) == [] and missing_english(kickoff) == [] and missing_english(english) == []
    jsonschema = pytest.importorskip("jsonschema")
    schemas = Path(__file__).resolve().parents[1] / "schemas"
    jsonschema.validate(index, json.loads((schemas / "sermon-review-index-v1.schema.json").read_text(encoding="utf-8")))
    jsonschema.validate(kickoff, json.loads((schemas / "sermon-review-gate-v1.schema.json").read_text(encoding="utf-8")))
    assert driver.advance("20261121-sermon")["stages"]["wait.review"]["state"] == "waiting" and driver.notifier().titles() == titles


def test_transcription_is_reserved_settled_and_goes_through_the_launcher(driver, tmp_path):
    start(driver)
    ledgers = sorted(path.name for path in (tmp_path / "artifacts/weekly-auto/budget").glob("openai-*.json"))
    assert ledgers == ["openai-2026-W48.json"], "the week the money is spent in (2026-11-25), not the sermon's week (W47)"
    ledger = json.loads((tmp_path / "artifacts/weekly-auto/budget/openai-2026-W48.json").read_text())
    entry = ledger["entries"][0]
    assert (entry["state"], entry["stage"], ledger["capUsd"]) == ("settled", "l1.transcribe", 50)
    # cohere backend: no paid whisper-1 pass, so the reservation is the gpt-transcribe text pass only
    assert entry["reservedUsd"] == round(26.0 / 60 * 0.0045 * 3, 4) and 0 < entry["actualUsd"] < entry["reservedUsd"]
    launcher = driver.run_command.launcher
    assert launcher[launcher.index("--environment") + 1] == "prod" and launcher[launcher.index("--env-file") + 1] == str(tmp_path / ".env.openai")
    assert "--prompt-file" in launcher and not any(part.startswith("sk-") for part in launcher)
    assert 'Episode: "Jesus will return".' in (tmp_path / "artifacts/sentence-first-agent/20261121-sermon-source/layer1/prompt.txt").read_text()
    assert driver.run_command.calls.count("transcribe") == 1


def test_page_decisions_produce_the_kickoff_record_and_an_approved_english_package(driver, tmp_path, monkeypatch):
    start(driver)
    name = "20261121-sermon"
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    submit(driver, name, "l1.english-review", {"edits": {"replace": {"u0003": "The writer says the city had twelve gates."}, "drop": ["u0007"]},
                                               "heardUnitIds": ["u0003", "u0004"]}, key="b" * 20)
    record = driver.advance(name)
    assert record["state"] == "layer1_ready" and record["stages"]["handoff"]["state"] == "done"
    assert [g["state"] for g in driver.store.gates(name)] == ["applied", "applied"]
    folder = tmp_path / "artifacts/weekly-auto" / name
    kickoff = json.loads((folder / "kickoff.json").read_text())
    assert kickoff["humanApproval"] is True and kickoff["decidedBy"] == REVIEWER and kickoff["decisions"]["locales"] == ["zh-Hans", "ko", "es"]
    assert kickoff["authority"]["statement"] == "页面上的提交算正式结论"
    layer1 = tmp_path / "artifacts/sentence-first-agent" / f"{name}-source" / "layer1"
    package = json.loads((layer1 / "english-source.json").read_text())
    assert (package["status"], package["translationEligible"], package["review"]["humanApproval"]) == ("ready_for_translation", True, True)
    assert package["transcript"]["model"] == "cohere"
    assert [u["english"] for u in package["units"]] == [*SENTENCES[:2], "The writer says the city had twelve gates.", *SENTENCES[3:6]]
    assert package["review"]["reviewer"] == "Me (tailscale, review page)"
    candidate = json.loads((layer1 / "candidate" / "anchor-manifest.json").read_text())
    assert candidate["policy"]["timingBasis"] == "Cohere Transcribe 2 forced alignment of the gpt-transcribe text (local, context windows)"
    assert candidate["input"]["textBase"]["textModels"] == ["gpt-transcribe"] and candidate["input"]["textBase"]["reference"] == "raw-cohere.json"
    assert "gpt-transcribe 文本为底稿" in package["transcript"]["note"] and package["transcript"]["textModel"] == "gpt-transcribe"
    assert package["transcript"]["rawText"].endswith("raw-gpt-transcribe.txt")
    # the edited sentence was aligned again before the approval went ahead; no edge moved, so it was not asked again
    realigned = json.loads((layer1 / "english-realign.json").read_text())
    assert realigned["movedUnits"] == [] and realigned["anchorManifestJsonSha256"] == weekly_auto.json_sha(json.loads((layer1 / "anchor-manifest.json").read_text()))
    assert package["review"]["decision"]["candidateAnchorManifestJsonSha256"] == weekly_auto.json_sha(candidate)
    assert package["anchors"]["artifact"]["jsonSha256"] != weekly_auto.json_sha(candidate), "the receipt binds the revised table"
    last = driver.store.last_decision(name, "l1.english-review")
    assert last["outcome"] == "applied" and last["receiptSha256"] == weekly_auto.sha256_file(layer1 / "english-approval-receipt.json")
    assert "还没有自动化" in last["nextStage"]
    sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
    import preflight
    report = preflight.Report()
    preflight.check_english_package(layer1 / "english-source.json", {"sentences": [{"sourceUnitId": u["sourceUnitId"]} for u in package["units"]]}, report, tmp_path)
    assert report.result()["status"] == "pass", report.result()["errors"]
    following = json.loads((folder / "next-step.json").read_text())
    assert following["sfaStart"] == {"locales": ["zh-Hans", "ko", "es"], "units": "0:5", "windowStart": 0.0, "sync": True, "publish": True}
    assert driver.notifier().titles()[3:] == ["[同行] 已生效 · 开工决定", "[同行] 已生效 · 英文表"]
    assert all(m.level == "passive" for m in driver.notifier().messages[3:])
    events = [json.loads(line)["event"] for line in (folder / "events.ndjson").read_text().splitlines()]
    assert events.count("decision.handled") == 2
    journal = [(row["stage"], row["event"]) for row in map(json.loads, (folder / "journal.ndjson").read_text().splitlines())]
    assert journal[:2] == [("source.accept", "started"), ("source.accept", "finished")]
    assert [event for stage, event in journal if stage == "wait.review"] == ["started", "waiting", "finished"], "waiting for a person is journalled once"
    assert journal[-1] == ("handoff", "finished") and len(journal) == 2 * len(weekly_auto.STAGES) + 1
    outcome = json.loads((folder / "outcome.json").read_text())
    assert (outcome["status"], outcome["exitCode"], outcome["humanApproval"], outcome["rehearsal"]) == ("layer1_ready", 0, True, False)


def test_an_approval_whose_edit_moves_a_sentence_edge_comes_back_with_only_that_sentence_flagged(driver, tmp_path):
    start(driver)
    name = "20261121-sermon"
    layer1 = tmp_path / "artifacts/sentence-first-agent" / f"{name}-source" / "layer1"
    original = json.loads((layer1 / "candidate" / "anchor-manifest.json").read_text())
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    driver.run_command.shift = {"twelve": 0.5}                 # the aligner puts the edited sentence half a second later
    first = submit(driver, name, "l1.english-review", {"edits": {"replace": {"u0003": "The writer says the city had twelve gates."}},
                                                       "heardUnitIds": ["u0003"]}, key="b" * 20)
    record = driver.advance(name)
    assert not (layer1 / "english-source.json").exists(), "nothing is approved on a table whose edge moved"
    assert driver.store.outcome(name, "l1.english-review", first["decisionId"])["outcome"] == "applied"
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    assert gate["state"] == "open" and gate["revision"] == 2 and record["stages"]["wait.review"]["state"] == "waiting"
    rows = {row["id"]: row for row in gate["data"]["rows"]}
    assert [row_id for row_id, row in rows.items() if "moved" in row["flags"]] == ["u0003"]
    assert rows["u0003"]["english"] == "The writer says the city had twelve gates." and rows["u0003"]["moved"]["startShiftSeconds"] == 0.5
    assert missing_english(gate) == []
    assert driver.notifier().titles()[-1].startswith("[同行]")
    # the second look approves the aligned table as it is
    submit(driver, name, "l1.english-review", {"edits": {}, "heardUnitIds": ["u0003"]}, key="c" * 20)
    record = driver.advance(name)
    assert record["state"] == "layer1_ready"
    package = json.loads((layer1 / "english-source.json").read_text())
    assert package["units"][2]["english"] == "The writer says the city had twelve gates."
    assert package["units"][2]["start"] == round(original["sourceUnits"][2]["start"] + 0.5, 3)
    words = json.loads((layer1 / "words.json").read_text())
    first_word = sum(len(sentence.split()) for sentence in SENTENCES[:2])
    assert [w["text"] for w in words][first_word:first_word + 8] == "The writer says the city had twelve gates.".split()


def test_a_rehearsal_goes_all_the_way_and_approves_nothing(driver, tmp_path):
    record = start(driver, rehearsal=True)
    name = record["production"]
    assert name.startswith("rehearsal-") and all(title.startswith("[同行·演练] ") for title in driver.notifier().titles())
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    submit(driver, name, "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="b" * 20)
    record = driver.advance(name)
    assert record["state"] == "rehearsal_complete"
    package = json.loads((tmp_path / "artifacts/sentence-first-agent" / f"{name}-source" / "layer1" / "english-source.json").read_text())
    assert (package["status"], package["translationEligible"], package["review"]["humanApproval"]) == ("rehearsal_not_for_translation", False, False)
    assert json.loads((tmp_path / "artifacts/weekly-auto" / name / "kickoff.json").read_text())["humanApproval"] is False
    assert "不能用于翻译或发布" in json.loads((tmp_path / "artifacts/weekly-auto" / name / "next-step.json").read_text())["note"]
    outcome = json.loads((tmp_path / "artifacts/weekly-auto" / name / "outcome.json").read_text())
    assert (outcome["status"], outcome["humanApproval"], outcome["deliveryType"]) == ("rehearsal_complete", False, "test (rehearsal)")


def test_a_decision_about_a_table_that_changed_approves_nothing_and_the_changed_table_is_shown_again(driver, tmp_path):
    start(driver)
    name = "20261121-sermon"
    first = submit(driver, name, "l1.english-review", {"edits": {}}, key="b" * 20)
    candidate = tmp_path / "artifacts/sentence-first-agent" / f"{name}-source" / "layer1" / "candidate" / "anchor-manifest.json"
    manifest = json.loads(candidate.read_text())
    manifest["sourceUnits"][0]["english"] = "Changed after the reviewer saw it."
    candidate.write_text(json.dumps(manifest))
    record = driver.advance(name)
    last = driver.store.outcome(name, "l1.english-review", first["decisionId"])
    assert last["outcome"] == "rejected_stale" and last["receiptSha256"] is None
    assert not (candidate.parent.parent / "english-source.json").exists()
    # the notice tells the reviewer to open the new version: it is there, built from the table as it is now
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    assert gate["state"] == "open" and gate["revision"] == 2 and record["stages"]["wait.review"]["state"] == "waiting"
    assert gate["data"]["rows"][0]["english"] == "Changed after the reviewer saw it." and gate["bindings"] != first["decision"]["bindings"]
    messages = driver.notifier().messages
    assert [m.title for m in messages[-2:]] == ["[同行] 决定没有生效 · 英文表", "[同行] 待批准 · 英文表"] and messages[-2].level == "timeSensitive"


def test_a_kickoff_decision_survives_a_change_elsewhere_in_the_configuration(driver, tmp_path):
    """2026-11-25: a deployment changed `automation` while a reviewer's kickoff approval was on its way; it was thrown out."""
    start(driver)
    name = "20261121-sermon"
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    config = json.loads(driver.config_path.read_text())
    config["automation"] = {"through": "tracks", "note": "changed by a deployment"}
    config["budget"]["weeklyCapUsd"] = 40
    driver.config_path.write_text(json.dumps(config))
    driver.config = config
    driver.advance(name)
    assert driver.store.gate(name, "l0.decisions")["state"] == "applied"
    assert (tmp_path / "artifacts/weekly-auto" / name / "kickoff.json").exists()


def test_a_kickoff_decision_about_choices_that_changed_is_thrown_out_and_asked_again(driver, tmp_path):
    start(driver)
    name = "20261121-sermon"
    first = submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    driver.config["defaults"] = {**driver.config["defaults"], "locales": ["zh-Hans"]}       # the page offered three languages
    record = driver.advance(name)
    assert driver.store.outcome(name, "l0.decisions", first["decisionId"])["outcome"] == "rejected_stale"
    assert not (tmp_path / "artifacts/weekly-auto" / name / "kickoff.json").exists()
    gate = driver.store.descriptor(name, "l0.decisions", REVIEWER)
    assert gate["state"] == "open" and gate["revision"] == 2 and gate["bindings"] != first["decision"]["bindings"]
    assert record["stages"]["gate.decisions"]["state"] == "done" and record["stages"]["wait.review"]["state"] == "waiting"
    assert [m.title for m in driver.notifier().messages[-2:]] == ["[同行] 决定没有生效 · 开工决定", "[同行] 待确认 · 开工决定"]
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="c" * 20)
    driver.advance(name)
    assert driver.store.gate(name, "l0.decisions")["state"] == "applied"


def test_kickoff_choices_the_driver_cannot_carry_out_are_reported_not_approved(driver, tmp_path):
    start(driver)
    name = "20261121-sermon"
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name, window={"start": 30.0, "end": 26.0}), key="a" * 20)
    driver.advance(name)
    outcome = driver.store.last_decision(name, "l0.decisions")
    assert outcome["outcome"] == "failed" and "整段媒体" in outcome["message"]
    assert not (tmp_path / "artifacts/weekly-auto" / name / "kickoff.json").exists()
    assert driver.notifier().messages[-1].title == "[同行] 决定没能应用 · 开工决定"


def test_a_request_for_changes_without_edits_waits_and_a_rebuild_opens_a_new_revision(driver, tmp_path):
    start(driver)
    name = "20261121-sermon"
    submit(driver, name, "l1.english-review", {"edits": {}}, verdict="changes_requested", note="第 5 句是掌声，整句删掉", key="b" * 20)
    driver.advance(name)
    assert driver.store.gate(name, "l1.english-review")["state"] == "changes_requested", "a note alone needs someone to act on it"
    assert driver.store.last_decision(name, "l1.english-review")["nextStage"] is None
    assert driver.notifier().messages[-1].title == "[同行] 已收到修改要求 · 英文表"
    fixes = tmp_path / "fixes.json"
    fixes.write_text(json.dumps({"drop": ["u0005"]}))
    assert weekly_auto.main(["--work-root", str(tmp_path), "--config", str(driver.config_path), "--no-push", "status"]) == 0
    layer1 = tmp_path / "artifacts/sentence-first-agent" / f"{name}-source" / "layer1"
    (layer1 / "english-fixes.json").write_text(fixes.read_text())
    record = driver.store.production(name)
    import shutil
    shutil.rmtree(layer1 / "candidate")
    for stage in ("l1.anchor", "l1.rows", "gate.english", "wait.review"):
        record["stages"].pop(stage)
    driver.save(record)
    driver.advance(name)
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    assert (gate["revision"], gate["state"], len(gate["data"]["rows"])) == (2, "open", 6)
    assert driver.notifier().titles().count("[同行] 待批准 · 英文表") == 2, "a new revision is announced again"


def test_a_request_for_changes_with_edits_applies_them_and_asks_again(driver, tmp_path):
    start(driver)
    name = "20261121-sermon"
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    submit(driver, name, "l1.english-review", {"edits": {"replace": {"u0003": "The writer says the city had twelve gates."}, "drop": ["u0007"]},
                                               "heardUnitIds": ["u0003"]}, verdict="changes_requested", key="b" * 20)
    record = driver.advance(name)
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    assert (gate["revision"], gate["state"], len(gate["data"]["rows"])) == (2, "open", 6) and record["stages"]["wait.review"]["state"] == "waiting"
    row = next(r for r in gate["data"]["rows"] if r["id"] == "u0003")
    assert row["english"] == "The writer says the city had twelve gates." and row["flags"][0] == "reviewer" and row["before"] == SENTENCES[2]
    titles = driver.notifier().titles()
    assert titles[-2:] == ["[同行] 已收到修改要求 · 英文表", "[同行] 待批准 · 英文表"], "the next version is announced"
    layer1 = tmp_path / "artifacts/sentence-first-agent" / f"{name}-source" / "layer1"
    assert json.loads((layer1 / "candidates" / "r1" / "anchor-manifest.json").read_text())["counts"]["sourceUnits"] == 7
    history = [json.loads(line) for line in (layer1 / "reviewer-edits-history.ndjson").read_text().splitlines()]
    assert len(history) == 1 and history[0]["dropped"] == ["u0007"] and not (layer1 / "english-source.json").exists()
    submit(driver, name, "l1.english-review", {"edits": {}, "heardUnitIds": [],
                                               "approval": {"mode": "default_approve_unreviewed", "units": 6, "lookedAtUnits": 0}}, key="c" * 20)
    record = driver.advance(name)
    package = json.loads((layer1 / "english-source.json").read_text())
    assert record["state"] == "layer1_ready" and len(package["units"]) == 6
    assert package["units"][2]["english"] == "The writer says the city had twelve gates."
    assert package["review"]["reviewScope"]["approvedByDefaultUnits"] == 6


@pytest.mark.parametrize("kwargs, reason", [({"mime": "application/pdf"}, "不是视频文件"), ({"size": 10}, "不像一场证道"),
                                            ({"folder": "anotherFolderId000000000000000000"}, "不在授权的来源文件夹里")])
def test_a_file_that_is_not_this_weeks_sermon_is_not_downloaded(driver, kwargs, reason):
    record = start(driver, **kwargs)
    assert record["state"] == "blocked" and record["stages"]["source.accept"]["state"] == "failed"
    assert driver.opener.requests == [] and driver.run_command.calls == []
    message = driver.notifier().messages[-1]
    assert message.title == "[同行] 新文件没有开工" and reason in message.body and message.level == "timeSensitive"
    assert driver.advance(record["production"])["stages"]["source.accept"]["state"] == "failed" and len(driver.notifier().messages) == 1


def test_over_the_weekly_cap_nothing_is_sent(driver, tmp_path):
    driver.config["budget"]["weeklyCapUsd"] = 0.001
    record = start(driver)
    assert record["stages"]["l1.transcribe"]["state"] == "failed" and "transcribe" not in driver.run_command.calls
    message = driver.notifier().messages[-1]
    assert message.title == "[同行] 转写没有开始 · 预算上限" and "0.001" in message.body and "没有发出付费请求" in message.body
    assert list((tmp_path / "artifacts/weekly-auto").glob("budget/*.json")) == [], "nothing was reserved"


def test_an_unclear_paid_result_stops_paid_work_until_it_is_reconciled(driver, tmp_path):
    driver.run_command.transcribe_exit = 1
    record = start(driver)
    name = record["production"]
    assert record["stages"]["l1.transcribe"]["errorClass"] == "unknown_outcome"
    message = driver.notifier().messages[-1]
    assert (message.title, message.level, message.volume) == ("[同行] 付费请求结果未知 · 英文转写", "critical", "0")
    driver.run_command.transcribe_exit = 0
    again = driver.advance(name, retry=True)
    assert again["stages"]["l1.transcribe"]["state"] == "failed" and driver.run_command.calls.count("transcribe") == 1, "still unknown: nothing new is sent"
    outcome = json.loads((tmp_path / "artifacts/weekly-auto" / name / "outcome.json").read_text())
    assert (outcome["status"], outcome["exitCode"], outcome["failedStages"]) == ("blocked", 1, {"l1.transcribe": "unknown_outcome"})
    assert weekly_auto.main(["--work-root", str(tmp_path), "--config", str(driver.config_path), "--no-push",
                             "reconcile", "--production", name, "--outcome", "not_charged"]) == 0
    done = driver.advance(name, retry=True)
    assert done["stages"]["l1.transcribe"]["state"] == "done" and driver.run_command.calls.count("transcribe") == 2
    states = [e["state"] for e in json.loads(next((tmp_path / "artifacts/weekly-auto/budget").glob("*.json")).read_text())["entries"]]
    assert states == ["released", "settled"]


def test_previous_week_unknown_blocks_dispatch_and_reconciles_in_its_original_ledger(driver):
    sunday = dt.date(2026, 11, 29)
    driver.today = lambda: sunday
    driver.run_command.transcribe_exit = 1
    record = start(driver)
    name = record["production"]
    previous = driver.budget(record)
    assert previous.unknown()[0]["production"] == name
    driver.today = lambda: sunday + dt.timedelta(days=1)
    driver.run_command.transcribe_exit = 0

    assert driver.advance(name, retry=True)["stages"]["l1.transcribe"]["errorClass"] == "unknown_outcome"
    assert driver.run_command.calls.count("transcribe") == 1
    current = driver.budget(record)
    assert not current.path.exists()
    assert current.reconcile(name, charged=False) == 1
    assert json.loads(previous.path.read_text())["entries"][0]["state"] == "released"

    assert driver.advance(name, retry=True)["stages"]["l1.transcribe"]["state"] == "done"
    assert driver.run_command.calls.count("transcribe") == 2
    assert json.loads(current.path.read_text())["entries"][0]["state"] == "settled"


def test_weekly_budget_reserves_and_settles_atomically_between_productions(tmp_path):
    day = dt.date(2026, 11, 25)
    budget = weekly_auto.Budget(tmp_path, 50, day)
    ready = Barrier(2)

    def reserve(production):
        ledger = weekly_auto.Budget(tmp_path, 50, day)
        ready.wait(timeout=5)
        try:
            return ledger.reserve(production, "l1.transcribe", 40)
        except weekly_auto.StageError as error:
            assert error.error_class == "unknown_outcome"
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(reserve, ("first", "second")))
    accepted = [entry for entry in outcomes if entry is not None]
    assert len(accepted) == 1 and budget.committed() == 40 and len(budget.unknown()) == 1
    budget.close(accepted[0], "settled", 40)
    with pytest.raises(weekly_auto.StageError) as error:
        budget.reserve("next", "l1.transcribe", 40)
    assert error.value.error_class == "budget" and budget.committed() == 40


def test_download_resumes_and_refuses_a_page_or_a_short_file(driver, tmp_path):
    record = driver.start(trigger())
    target = tmp_path / "episode.mp4"
    target.with_name("episode.mp4.part").write_bytes(MEDIA[:2000])
    driver.opener = Opener(lambda request: Response(MEDIA[2000:], status=206))
    driver.download(record, target)
    assert target.read_bytes() == MEDIA and driver.opener.requests[0].get_header("Range") == "bytes=2000-"
    for responder, text in ((lambda request: Response(b"<html>quota</html>", content_type="text/html; charset=utf-8"), "网页"),
                            (lambda request: Response(MEDIA[:100]), "大小")):
        target.unlink(missing_ok=True)
        target.with_name("episode.mp4.part").unlink(missing_ok=True)
        driver.opener = Opener(responder)
        with pytest.raises(weekly_auto.StageError) as failure:
            driver.download(record, target)
        assert failure.value.event == "source.download_failed" and text in failure.value.fields["reason"] and not target.exists()


def test_one_reminder_after_the_waiting_time(driver, monkeypatch):
    start(driver)
    name = "20261121-sermon"
    gate = driver.store.gate(name, "l1.english-review")
    opened = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=45)
    driver.store.set_state(name, "l1.english-review", "open", openedAt=opened.isoformat(timespec="seconds"))
    monkeypatch.setattr(weekly_auto.notices, "reminder_due", lambda kind, at, now, sent, **_: kind == "english" and sent == 0)
    driver.advance(name)
    driver.advance(name)
    reminders = [m for m in driver.notifier().messages if m.title == "[同行] 还在等你 · 英文表"]
    assert len(reminders) == 1 and "45 分钟" in reminders[0].body and reminders[0].url.endswith("gate=l1.english-review")
    assert gate["revision"] == 1


def test_a_night_of_quiet_hours_is_followed_by_one_reminder_not_a_burst(driver, monkeypatch):
    """The English table opened at 20:05 and waited all night: at 07:30 one reminder goes out, and the
    next one half an hour after it, not one per five-minute driver pass until the count catches up."""
    start(driver)
    name = "20261121-sermon"
    now = dt.datetime.now(dt.timezone.utc)
    opened = now - dt.timedelta(hours=11, minutes=20)
    driver.store.set_state(name, "l1.english-review", "open", openedAt=opened.isoformat(timespec="seconds"))
    monkeypatch.setattr(weekly_auto.notices, "QUIET_START", dt.time(23, 59, 59))   # no quiet hours during the test
    monkeypatch.setattr(weekly_auto.notices, "QUIET_END", dt.time(0, 0))
    record = driver.store.production(name)
    record["reminders"] = {"l1.english-review": {"count": 4, "lastAt": (now - dt.timedelta(hours=9)).isoformat(timespec="seconds")}}
    driver.store.write_production(record)
    for _ in range(4):                                       # four driver passes, five minutes apart in production
        driver.advance(name)
    reminders = [m for m in driver.notifier().messages if m.title == "[同行] 还在等你 · 英文表"]
    assert len(reminders) == 1 and "11 小时" in reminders[0].body
    entry = driver.store.production(name)["reminders"]["l1.english-review"]
    assert entry["count"] == 5 and dt.datetime.fromisoformat(entry["lastAt"]) >= now.replace(microsecond=0)


def test_an_older_reminder_count_still_waits_half_an_hour(driver, monkeypatch):
    start(driver)
    name = "20261121-sermon"
    now = dt.datetime.now(dt.timezone.utc)
    driver.store.set_state(name, "l1.english-review", "open",
                           openedAt=(now - dt.timedelta(minutes=50)).isoformat(timespec="seconds"))
    monkeypatch.setattr(weekly_auto.notices, "QUIET_START", dt.time(23, 59, 59))
    monkeypatch.setattr(weekly_auto.notices, "QUIET_END", dt.time(0, 0))
    record = driver.store.production(name)
    record["reminders"] = {"l1.english-review": 1}             # a record written before the sent time was kept
    driver.store.write_production(record)
    driver.advance(name)
    assert not [m for m in driver.notifier().messages if m.title == "[同行] 还在等你 · 英文表"], "due at 60 minutes, not at 50"


def test_every_email_of_a_production_is_one_thread(driver):
    record = start(driver)                                   # the kickoff gate opens and emails
    name = record["production"]
    thread_subject = f"[同行] {record['sunday']} 主日 · 本期审核"

    def emails():
        return [message for message in driver.notifier().messages if message.subject]
    first = emails()[0]
    assert first.subject == thread_subject and first.message_id
    assert not first.in_reply_to and not first.references, "the first email starts the thread"
    assert first.email_body.startswith("待确认 · 开工决定\n\n"), "the step leads the body, without the [同行] prefix"
    assert "审核页：https://" in first.email_body and first.email_body.endswith("这是自动通知，发给本期审核人。")
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    driver.advance(name)                                     # the English gate opens and replies
    second = emails()[-1]
    assert second.title == "[同行] 待批准 · 英文表"
    assert second.subject == f"Re: {thread_subject}"
    assert (second.in_reply_to, second.references) == (first.message_id, first.message_id)
    assert driver.store.production(name)["mailThread"]["ids"] == [first.message_id, second.message_id]


def test_a_half_hour_reminder_is_another_reply_in_the_thread(driver, monkeypatch):
    start(driver)
    name = "20261121-sermon"
    opened = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=75)
    driver.store.set_state(name, "l1.english-review", "open", openedAt=opened.isoformat(timespec="seconds"))
    monkeypatch.setattr(weekly_auto.notices, "reminder_due",
                        lambda kind, at, now, sent, **_: kind == "english" and sent < 2)
    driver.advance(name)
    driver.advance(name)
    reminders = [message for message in driver.notifier().messages if message.title == "[同行] 还在等你 · 英文表"]
    assert len(reminders) == 2, "a reminder every half hour while the step waits"
    assert reminders[0].subject.startswith("Re: ") and reminders[1].subject.startswith("Re: ")
    assert reminders[1].in_reply_to == reminders[0].message_id
    assert driver.store.production(name)["mailThread"]["ids"][-2:] == [reminders[0].message_id, reminders[1].message_id]


def test_archive_marks_a_stopped_production_failed_and_moves_it_out(driver, tmp_path):
    folder = tmp_path / "artifacts" / "weekly-auto" / "rehearsal-old"
    folder.mkdir(parents=True)
    (folder / "production.json").write_text(json.dumps({
        "schemaVersion": "weekly-auto-production-v1", "production": "rehearsal-old", "rehearsal": True,
        "through": "layer1", "sunday": "2026-11-22", "state": "blocked", "trigger": {"file": {"id": "x"}},
        "notices": {}, "outbox": {},
        "stages": {"l2.audit": {"state": "failed", "at": "2026-11-26T00:00:00+00:00",
                                 "errorClass": "process", "message": "session limit"}}}))
    result = driver.archive("rehearsal-old", reason="stale rehearsal")
    moved = tmp_path / "artifacts" / "weekly-auto" / "archive" / "rehearsal-old"
    assert result["state"] == "failed" and moved.is_dir()
    assert not folder.exists() and "rehearsal-old" not in driver.store.productions()
    outcome = json.loads((moved / "outcome.json").read_text())
    assert (outcome["status"], outcome["exitCode"], outcome["humanApproval"]) == ("failed", 1, False)
    assert outcome["failedStages"] == {"l2.audit": "process"}
    record = json.loads((moved / "production.json").read_text())
    assert record["state"] == "failed" and record["archived"]["reason"] == "stale rehearsal"
    with pytest.raises(SystemExit):
        driver.archive("rehearsal-old")


def test_a_notice_no_channel_took_is_sent_again_on_the_next_run(driver):
    class Flaky(Notifier):
        fail = 2

        def send(self, message):
            self.messages.append(message)
            if Flaky.fail:
                Flaky.fail -= 1
                return {"bark-iphone": False, "email": False}
            return {"bark-iphone": True}

    driver._notifier = Flaky()
    record = start(driver)                       # started + kickoff notice both fail, the English one is delivered
    assert sorted(record["outbox"]) == ["gate.opened:20261121-sermon:l0.decisions:1", "production.started:20261121-sermon:-:-"]
    assert record["notices"]["gate.opened:20261121-sermon:l1.english-review:1"]["delivered"] is True
    again = driver.advance("20261121-sermon")
    assert again["outbox"] == {} and len(driver.notifier().messages) == 5
    kickoff = again["notices"]["gate.opened:20261121-sermon:l0.decisions:1"]
    assert (kickoff["delivered"], kickoff["attempts"]) == (True, 2)
    assert len(driver.advance("20261121-sermon")["notices"]) == 3 and len(driver.notifier().messages) == 5


def test_pending_starts_each_trigger_once(driver, tmp_path, capsys):
    folder = tmp_path / "triggers"
    folder.mkdir()
    (folder / "1cXDkbTESTfileid0000000000000000a.json").write_text(json.dumps(trigger()))
    (folder / "notes.json").write_text(json.dumps({"schemaVersion": "something-else"}))
    args = weekly_auto.build_parser().parse_args(["pending", "--triggers", str(folder)])
    assert weekly_auto.cmd_pending(driver, args) == 0 and weekly_auto.cmd_pending(driver, args) == 0
    assert driver.store.productions() == ["20261121-sermon"] and driver.opener.requests and len(driver.opener.requests) == 1
    assert driver.run_command.calls.count("transcribe") == 1


def test_pending_rejects_invalid_source_without_claiming_week_and_records_source_selection(driver, tmp_path):
    folder = tmp_path / "triggers"
    folder.mkdir()
    (folder / "000-malformed.json").write_text("{")
    for marker, mime, seen in [("a", "application/pdf", "19:20"), ("b", "video/mp4", "19:25"), ("z", "video/mp4", "19:22")]:
        file_id = marker * 30
        value = trigger(mime=mime, file_id=file_id)
        value["firstSeenPT"] = f"2026-11-21T{seen}:00-08:00"
        (folder / f"{file_id}.json").write_text(json.dumps(value))
    args = weekly_auto.build_parser().parse_args(["pending", "--triggers", str(folder)])
    assert weekly_auto.cmd_pending(driver, args) == 0 and weekly_auto.cmd_pending(driver, args) == 0

    name = "20261121-sermon"
    assert driver.store.productions() == [name]
    assert driver.store.production(name)["source"]["fileId"] == "z" * 30
    assert driver.run_command.calls.count("transcribe") == 1
    receipts = {row["fileId"]: row for row in (json.loads(path.read_text()) for path in
                (driver.store.root / "drive-intake").glob("*.json"))}
    assert receipts["a" * 30]["status"] == "rejected"
    assert receipts["z" * 30]["status"] == "accepted"
    assert receipts["b" * 30]["status"] == "week_claimed" and receipts["b" * 30]["boundFileId"] == "z" * 30
    assert driver.notifier().titles().count("[同行] 新文件没有开工") == 1


def test_pending_can_recover_week_with_preexisting_rejected_production(driver, tmp_path):
    blocked = start(driver, mime="application/pdf")
    folder = tmp_path / "triggers"
    folder.mkdir()
    file_id = "v" * 30
    (folder / "video.json").write_text(json.dumps(trigger(file_id=file_id)))
    args = weekly_auto.build_parser().parse_args(["pending", "--triggers", str(folder)])
    assert weekly_auto.cmd_pending(driver, args) == 0 and weekly_auto.cmd_pending(driver, args) == 0
    assert driver.store.production(blocked["production"])["source"]["mime"] == "application/pdf"
    rec = driver.store.production(blocked["production"] + "-source-recovery")
    assert rec["source"]["fileId"] == file_id and rec["stages"]["l1.transcribe"]["state"] == "done"
    assert driver.run_command.calls.count("transcribe") == 1


def test_pending_leaves_a_podcast_record_alone(driver, tmp_path, capsys):
    """A podcast production shares the store but has no Drive trigger: pending neither keys it nor advances it."""
    folder = tmp_path / "triggers"
    folder.mkdir()
    (folder / "1cXDkbTESTfileid0000000000000000a.json").write_text(json.dumps(trigger()))
    podcast = driver.store.root / "20261203-a-podcast"
    podcast.mkdir(parents=True)
    record = {"production": "20261203-a-podcast", "kind": "podcast", "schemaVersion": "sentence-first-review-production-v1",
              "state": "running", "stages": {"l1.speakers": {"state": "waiting"}}}
    (podcast / "production.json").write_text(json.dumps(record))
    args = weekly_auto.build_parser().parse_args(["pending", "--triggers", str(folder)])
    assert weekly_auto.cmd_pending(driver, args) == 0
    assert set(driver.store.productions()) == {"20261121-sermon", "20261203-a-podcast"}
    assert json.loads((podcast / "production.json").read_text()) == record
    assert driver.run_command.calls.count("transcribe") == 1


def test_launch_agents_run_the_service_and_the_driver_from_this_checkout(driver, tmp_path):
    plists = weekly_auto.agent_plists(tmp_path, 8444, "/venv/bin/python", "mac.tailnet-name.ts.net")
    review, drive = plists[weekly_auto.LABEL_REVIEW], plists[weekly_auto.LABEL_DRIVER]
    assert review["KeepAlive"] is True and review["ProgramArguments"][1].endswith("tools/ops/review_gate_server.py")
    assert review["ProgramArguments"][2:] == ["serve", "--work-root", str(tmp_path), "--port", "8444", "--allow-host", "mac.tailnet-name.ts.net"]
    assert "--allow-host" not in weekly_auto.agent_plists(tmp_path, 8444, "/venv/bin/python")[weekly_auto.LABEL_REVIEW]["ProgramArguments"]
    assert drive["WatchPaths"] == [str(weekly_auto.TRIGGERS)] and drive["StartInterval"] == 300
    assert drive["ProgramArguments"][:2] == ["/usr/bin/caffeinate", "-i"] and drive["ProgramArguments"][-1] == "pending"
    assert "/opt/homebrew/bin" in drive["EnvironmentVariables"]["PATH"]
    import plistlib
    for plist in plists.values():
        assert plistlib.loads(plistlib.dumps(plist)) == plist


def test_title_table_and_speaker_registry_are_read_for_the_kickoff_page(driver):
    row = driver.title_row("2026-11-22")
    assert (row["week"], row["english"], row["speaker"], row["titles"]["zh-Hans"]) == (11, "Jesus will return", "Eric Geiger", "耶稣必再来")
    assert row["series"].startswith("启示录") and driver.title_row("2031-01-05") is None
    options = {option["value"]: option for option in driver.speaker_options()}
    assert options["eric_geiger"]["locales"] == ["zh-Hans", "ko", "es"] and options["eric_geiger"]["checkpointReady"] is True
    assert driver.page_url({"production": "p"}) == f"{BASE}/index.html?production=p"


def voices_only_at(driver, tmp_path, monkeypatch, *, home_voice: bool) -> Path:
    """Point ttsRuntime at a folder of its own and take the voice out of this checkout; the home folder is a
    fresh one, holding the voice only when asked, so the machine's own ~/tts-runtime never counts."""
    home = tmp_path / "home"
    (home / "tts-runtime").mkdir(parents=True)
    if home_voice:
        install_voice(monkeypatch, home / "tts-runtime")
    monkeypatch.setenv("HOME", str(home))
    (tmp_path / "artifacts" / "model-routing" / "macbook-tts" / "checkpoint-75d28-mlx8bit" / "model.safetensors").unlink()
    runtime = tmp_path / "voices"
    runtime.mkdir()
    driver.local["ttsRuntime"] = str(runtime)
    return runtime


def test_a_voice_only_at_tts_runtime_is_offered_as_ready_and_the_kickoff_is_accepted(driver, tmp_path, monkeypatch):
    """local.json's ttsRuntime is where dubbing looks first; the kickoff page looked only in ~/tts-runtime and refused
    every kickoff on a machine whose voices live elsewhere."""
    runtime = voices_only_at(driver, tmp_path, monkeypatch, home_voice=False)
    checkpoint = install_voice(monkeypatch, runtime)
    assert driver.checkpoint_folders() == [runtime, tmp_path / "artifacts" / "model-routing" / "macbook-tts"]
    sha = next(s for s in json.loads((ROOT / "config" / "speaker-voice-registry.json").read_text())["speakers"]
               if s["speakerId"] == "eric_geiger")["checkpoint"]["checkpointSha256"]
    assert driver.checkpoint_dir(sha) == checkpoint
    name = start(driver)["production"]
    speaker = next(c for c in driver.store.descriptor(name, "l0.decisions", REVIEWER)["data"]["choices"] if c["key"] == "speakerId")
    assert speaker["value"] == "eric_geiger" and next(o for o in speaker["options"] if o["value"] == "eric_geiger")["checkpointReady"] is True
    first = submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    driver.advance(name)
    assert driver.store.outcome(name, "l0.decisions", first["decisionId"])["outcome"] == "applied"
    assert driver.store.gate(name, "l0.decisions")["state"] == "applied"
    kickoff = json.loads((tmp_path / "artifacts/weekly-auto" / name / "kickoff.json").read_text())
    assert kickoff["decisions"]["speakerId"] == "eric_geiger"


def test_a_voice_dubbing_would_not_find_is_not_offered_as_ready(driver, tmp_path, monkeypatch):
    """With ttsRuntime set, dubbing does not look in ~/tts-runtime, so a voice there does not make the kickoff ready."""
    voices_only_at(driver, tmp_path, monkeypatch, home_voice=True)
    options = {option["value"]: option for option in driver.speaker_options()}
    assert options["eric_geiger"]["checkpointReady"] is False
    name = start(driver)["production"]
    first = submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    driver.advance(name)
    outcome = driver.store.outcome(name, "l0.decisions", first["decisionId"])
    assert outcome["outcome"] == "failed" and "声音文件还没有就位" in outcome["message"]
    assert not (tmp_path / "artifacts/weekly-auto" / name / "kickoff.json").exists()


def test_kickoff_rechecks_the_file_after_a_weight_or_precision_change(driver, tmp_path, monkeypatch):
    runtime = voices_only_at(driver, tmp_path, monkeypatch, home_voice=False)
    checkpoint = install_voice(monkeypatch, runtime)
    ready = lambda: next(o["checkpointReady"] for o in driver.speaker_options() if o["value"] == "eric_geiger")
    assert ready()
    (checkpoint / "model.safetensors").write_bytes(b"bad-weights")
    assert not ready()
    install_voice(monkeypatch, runtime)
    assert ready()
    config = json.loads((checkpoint / "config.json").read_text())
    config["quantization"]["group_size"] = 32
    (checkpoint / "config.json").write_text(json.dumps(config))
    assert not ready()


def test_kickoff_checks_the_selected_backend_and_rejects_a_later_switch(driver, tmp_path, monkeypatch):
    runtime = voices_only_at(driver, tmp_path, monkeypatch, home_voice=False)
    install_voice(monkeypatch, runtime, "torch")
    assert not next(o for o in driver.speaker_options() if o["value"] == "eric_geiger")["checkpointReady"]
    install_voice(monkeypatch, runtime, "mlx")
    name = start(driver)["production"]
    submitted = submit(driver, name, "l0.decisions", kickoff_payload(driver, name))
    driver.local["ttsBackend"] = "torch"       # both voices are present, so the ready flag stays true
    assert next(o for o in driver.speaker_options() if o["value"] == "eric_geiger")["checkpointReady"]
    driver.advance(name)
    assert driver.store.outcome(name, "l0.decisions", submitted["decisionId"])["outcome"] == "rejected_stale"
    assert driver.store.gate(name, "l0.decisions")["revision"] == 2


def test_a_kickoff_submitted_before_migration_keeps_its_torch_voice(driver, tmp_path, monkeypatch):
    install_voice(monkeypatch, tmp_path / "ckpt", "torch")
    driver.local["ttsBackend"] = "torch"
    record = start(driver)
    name = record["production"]
    old_choices = {"defaults": driver.config["defaults"], "titleRow": driver.title_row(record["sunday"]),
                   "speakers": driver.speaker_options()}
    driver.store.set_state(name, "l0.decisions", "open", bindings={
        "sourceMediaSha256": record["source"]["sha256"], "defaultsConfigSha256": weekly_auto.json_sha(old_choices)})
    submitted = submit(driver, name, "l0.decisions", kickoff_payload(driver, name))
    del driver.local["ttsBackend"]
    record = driver.advance(name)
    assert driver.store.outcome(name, "l0.decisions", submitted["decisionId"])["outcome"] == "applied"
    assert record["ttsIdentity"]["backend"] == "torch" and record["ttsIdentity"] == driver.kickoff(record)["ttsIdentity"]


def test_a_production_created_before_whisperx_keeps_its_approved_l1(driver, tmp_path):
    record = {"production": "old-sermon", "rehearsal": True,
              "sourceRun": "artifacts/sentence-first-agent/old-sermon-source",
              "stages": {"l1.anchor": {"state": "done"}}}
    assert driver.stage_l1_whisperx(record) == "done"
    assert not (tmp_path / "artifacts/sentence-first-agent/old-sermon-source/layer1/raw-whisperx.json").exists()
