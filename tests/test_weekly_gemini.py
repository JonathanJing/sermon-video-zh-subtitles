"""Offline, single-request weekly Layer 1. Real driver, review scripts, evidence and Google ledger."""
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_weekly_auto import REVIEWER, Response, write_wav, driver, kickoff_payload, start, submit, trigger  # noqa: E402,F401
import weekly_auto  # noqa: E402
from tongxing_production.source import gemini_transport as google  # noqa: E402

MODEL = "gemini-transcribe-1"


@pytest.fixture
def native(driver, monkeypatch, tmp_path):
    settings = driver.config["transcription"]
    assert settings.get("route") is None and settings["gemini"] == {"languageCodes": ["en-US"]}
    driver.config["transcription"].update(
        route=MODEL, gemini={**settings["gemini"], "projectAlias": "example", "credentialVersion": "v1", "authorizationId": "fixture",
                             "uploadAuthorized": True, "paidTranscriptionAuthorized": True,
                             "perRequestCapUsd": 4, "weeklyCapUsd": 8})
    env = tmp_path / "fixture.env"
    env.write_text("GOOGLE_API_KEY=fixture\n")
    driver.local["geminiEnvFile"] = str(env)
    requests = []

    def respond(method, path, key, *, data=None, headers=None):
        assert key == "fixture"
        if method == "GET":
            return {"name": "models/" + MODEL, "version": MODEL, "supportedGenerationMethods": ["generateContent"]}
        if path == "/upload/v1beta/files":
            return {"file": {"name": "files/f1", "state": "ACTIVE",
                             "uri": "https://generativelanguage.googleapis.com/v1beta/files/f1"}}
        if method == "DELETE":
            return {}
        assert path == "/v1beta/models/" + MODEL + ":generateContent"
        requests.append(json.loads(data))
        if getattr(driver, "timeout", False):
            raise TimeoutError()
        text = "Hello Jackie. Can you pray? Go now."
        words = [{"word": word, "startOffset": f"{i}s", "endOffset": f"{i}.45s"}
                 for i, word in enumerate(text.split(), 1)]
        if getattr(driver, "repeat", False):
            words.insert(4, dict(word="you", startOffset="4.45s", endOffset="4.45s"))
            words[5]["startOffset"] = "4.45s"
            text = " ".join(w["word"] for w in words)
        parts = [{"audioTranscription": {"text": text, "words": words}}]
        return {"modelVersion": MODEL, "usageMetadata": {"promptTokenCount": 650, "candidatesTokenCount": 42},
                "candidates": [{"finishReason": "STOP", "content": {"parts": parts}}]}

    monkeypatch.setattr(google, "_http", respond)
    return requests


def approve(driver, record, edits=None):
    name = record["production"]
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    submit(driver, name, "l1.english-review", {"edits": edits or {}, "heardUnitIds": []}, key="b" * 20)
    return driver.advance(name)


def test_one_native_request_with_human_review_and_explicit_timeline(driver, native, monkeypatch):
    record = start(driver)
    name = record["production"]
    assert record["stages"]["wait.review"]["state"] == "waiting", record.get("failure")
    assert all(stage not in record["stages"] for stage in ("l1.prompt", "l1.whisperx"))
    assert not any(s.startswith(("align:", "cohere", "transcribe")) for s in driver.run_command.calls)
    layer1 = driver.source_run(record) / "layer1"
    assert not (layer1 / "english-source.json").exists()
    assert not (layer1.parent / "source" / "sermon-upload.mp3").exists()
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    assert gate["bindings"]["reviewRowsSha256"] == record["geminiRows"]["rows"]
    assert [r["english"] for r in gate["data"]["rows"]] == ["Hello Jackie.", "Can you pray?", "Go now."]
    assert driver.stage_l1_transcribe(record) == "done" and len(native) == 1
    assert native[0]["generationConfig"]["audioTranscriptionConfig"]["languageCodes"] == ["en-US"]
    receipt = weekly_auto.read_json(layer1 / "gemini.receipt.json")
    assert receipt["request"]["audioTranscriptionConfig"]["languageCodes"] == ["en-US"]
    record = approve(driver, record, {"replace": {"u0001": "Hello Jack."}, "drop": ["u0003"]})
    assert record["state"] == "layer1_ready", driver.store.last_decision(name, "l1.english-review")
    package = weekly_auto.read_json(layer1 / "english-source.json")
    assert package["transcript"]["model"] == package["transcript"]["textModel"] == MODEL
    assert package["review"]["humanApproval"] is package["translationEligible"] is True
    assert [u["english"] for u in package["units"]] == ["Hello Jack.", "Can you pray?"]
    manifest = weekly_auto.read_json(layer1 / "anchor-manifest.json")
    assert manifest["input"]["gemini"]["droppedWordIds"] == ["p0-w5", "p0-w6"]
    assert manifest["sourceUnits"][0]["words"][-1]["originalText"] == "Jackie."
    assert weekly_auto.read_json(layer1 / "aligned-words.json")[1]["text"] == "Jack."
    assert len(native) == 1 and not (layer1 / "english-realign.json").exists()
    import preflight
    report = preflight.Report()
    preflight.check_english_package(layer1 / "english-source.json", {"sentences": package["units"]}, report, driver.work_root)
    assert report.result()["status"] == "pass", report.result()["errors"]
    driver.code_root = driver.work_root

    def inspect_start(*args):
        assert args[args.index("--timeline-package") + 1] == layer1 / "english-source.json"
        assert "--allow-parent-timeline" not in args and args[args.index("--pad") + 1] == "0.25"
        assert args.count("--share-to") == 2
        raise StopIteration

    monkeypatch.setattr(driver, "script", inspect_start)
    with pytest.raises(StopIteration):
        driver.stage_l2_start(record)
    (layer1 / "aligned-words.json").write_text("[]")
    with pytest.raises(weekly_auto.StageError, match="证据"):
        driver.stage_l2_start(record)


def test_existing_run_without_selection_keeps_its_route(driver, native):
    driver.config["transcription"].pop("route")
    record = driver.start(trigger())
    driver.config["transcription"]["route"] = MODEL
    assert "l1.whisperx" in driver.stage_list(record)
    assert "transcriptionRoute" not in record and not native


def test_frozen_settings_prevent_changed_requests(driver, native):
    record = driver.start(trigger())
    driver.config["transcription"]["gemini"]["projectAlias"] = "different"
    with pytest.raises(weekly_auto.StageError, match="设置已改变"):
        driver.stage_l1_transcribe(record)
    assert not native


def test_unknown_outcome_is_reconciled_on_frozen_google_ledger(driver, native):
    driver.timeout = True
    record = start(driver)
    assert len(native) == 1
    with pytest.raises(weekly_auto.StageError, match="Gemini"):
        driver.stage_l1_transcribe(record)
    with pytest.raises(ValueError):
        driver.reconcile_gemini(record, charged=False, entry_id="a" * 64)
    assert len(native) == 1 and driver.reconcile_gemini(record, charged=False) == 1
    driver.timeout = False
    assert driver.stage_l1_transcribe(record) == "done" and len(native) == 2


@pytest.mark.parametrize("name", ["gemini.raw.json", "raw-gemini.txt", "gemini.receipt.json", "../source/source.wav"])
def test_same_path_tampering_cannot_create_a_package(driver, native, name):
    record = start(driver)
    layer1 = driver.source_run(record) / "layer1"
    (layer1 / name).write_bytes(b"{}")
    record = approve(driver, record)
    assert len(native) == 1 and not (layer1 / "english-source.json").exists()
    assert record["state"] != "layer1_ready"


def test_rehearsal_cannot_enter_translation(driver, native):
    record = approve(driver, start(driver, rehearsal=True))
    package = weekly_auto.read_json(driver.source_run(record) / "layer1" / "english-source.json")
    assert package["review"]["humanApproval"] is package["translationEligible"] is False
    driver.code_root = driver.work_root
    with pytest.raises(weekly_auto.StageError, match="人工批准"):
        driver.stage_l2_start(record)


@pytest.mark.skipif(not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")), reason="SFA setup needs ffmpeg")
def test_approved_gemini_to_three_real_sfa_preflights_and_resume(driver, native, monkeypatch, tmp_path):
    """Run SFA's actual setup in a temporary checkout, with generated silence and no external services."""
    wav = tmp_path / "silence.wav"
    write_wav(wav, 26)
    driver.opener.responder = lambda request: Response(wav.read_bytes())
    driver.config["defaults"]["publish"] = "none"
    record = approve(driver, start(driver, size=wav.stat().st_size))
    assert record["state"] == "layer1_ready"
    exp = tmp_path / "experiments" / "sentence-first-agent"
    exp.mkdir(parents=True)
    for name in ("sfa", "prepare_clip", "slice_sentences", "preflight", "run_paths", "assign_speakers", "runlog"):
        shutil.copyfile(weekly_auto.EXP / f"{name}.py", exp / f"{name}.py")
    (tmp_path / "tools" / "development").mkdir(parents=True)
    shutil.copyfile(ROOT / "tools" / "development" / "run_journal.py", tmp_path / "tools" / "development" / "run_journal.py")
    monkeypatch.setattr(weekly_auto, "EXP", exp)
    driver.code_root = tmp_path
    assert driver.stage_l2_start(record) == "done"
    primary = driver.locale_run(record, "zh-Hans")
    setup = weekly_auto.read_json(primary / "setup.json")
    assert setup["inputs"]["timelinePackageSha256"] == record["geminiEnglishPackageSha256"]
    assert {l: gate["status"] for l, gate in setup["gates"]["preflight"].items()} == {
        "zh-Hans": "pass", "ko": "pass", "es": "pass"}
    assert driver.stage_l2_start(record) == "done" and driver.run_command.calls.count("sfa.py") == 1
    rows = driver.locale_run(record, "ko") / "sentences.jsonl"
    rows.write_text(rows.read_text().replace("Jackie", "James"))
    with pytest.raises(weekly_auto.StageError, match="三语"):
        driver.run_stage(record, "l2.brief")
    assert len(native) == 1


def test_same_length_wav_replacement_stops_before_upload(driver, native):
    record = driver.start(trigger())
    driver.stage_source_download(record)
    driver.stage_source_derive(record)
    wav = driver.source_run(record) / "source" / "source.wav"
    wav.write_bytes(wav.read_bytes()[:-1] + b"\x01")
    with pytest.raises(weekly_auto.StageError, match="来源文件"):
        driver.stage_l1_transcribe(record)
    assert not native and not (driver.source_run(record) / "layer1" / "gemini.request.json").exists()


def test_unmappable_edit_reopens_review_without_auto_alignment(driver, native):
    record = approve(driver, start(driver), {"replace": {"u0001": "Hello there Jackie."}})
    name = record["production"]
    assert driver.store.gate(name, "l1.english-review")["state"] == "open"
    assert not (driver.source_run(record) / "layer1" / "english-source.json").exists()
    assert not any(s.startswith("align:") for s in driver.run_command.calls)
    assert len(native) == 1


@pytest.mark.parametrize(("edits", "expected"), [
    ({"replace": {"u0002": "Can. You pray?"}}, ["Hello Jackie.", "Can.", "You pray?", "Go now."]),
    ({"mergeWithPrevious": ["u0002"]}, ["Hello Jackie. Can you pray?", "Go now."]),
])
def test_regrouped_words_are_reviewed_again_before_approval(driver, native, edits, expected):
    record = approve(driver, start(driver), edits)
    name = record["production"]
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    assert gate["revision"] == 2 and [r["english"] for r in gate["data"]["rows"]] == expected
    layer1 = driver.source_run(record) / "layer1"
    assert not (layer1 / "english-source.json").exists()
    submit(driver, name, "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="c" * 20)
    assert driver.advance(name)["state"] == "layer1_ready"
    manifest = weekly_auto.read_json(layer1 / "anchor-manifest.json")
    assert [wid for row in manifest["sourceUnits"] for wid in row["sourceWordIds"]] == [f"p0-w{i}" for i in range(7)]
    assert len(native) == 1


def test_replacing_approved_package_at_same_path_with_same_unit_count_cannot_resume(driver, native):
    record = approve(driver, start(driver))
    driver.code_root = driver.work_root
    path = driver.source_run(record) / "layer1" / "english-source.json"
    package = weekly_auto.read_json(path)
    package["units"][0]["english"] = "Hello James."
    path.write_text(json.dumps(package))
    with pytest.raises(weekly_auto.StageError, match="英文包已改变"):
        driver.stage_l2_start(record)
    assert len(native) == 1 and "sfa.py" not in driver.run_command.calls


def test_untimed_repeat_can_be_heard_but_not_approved(driver, native):
    driver.repeat = True
    record = start(driver)
    name = record["production"]
    assert record["stages"]["wait.review"]["state"] == "waiting", record.get("failure")
    gate = driver.store.descriptor(name, "l1.english-review", REVIEWER)
    row = gate["data"]["rows"][1]
    assert row["english"] == "Can you you pray?"
    assert "仅供复听" in " ".join(row["boundary"])
    record = approve(driver, record)
    assert not (driver.source_run(record) / "layer1" / "english-source.json").exists()
    assert record["state"] != "layer1_ready"
    assert len(native) == 1
