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
    (tmp_path / "tools" / "ops").symlink_to(ROOT / "tools" / "ops", target_is_directory=True)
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


@pytest.fixture
def dated_grant(driver, native, monkeypatch, tmp_path):
    """Exercise the same local opt-in as an installed driver, without a real project."""
    for rel in ["docs/series-sermon-titles.zh.md", "config/speaker-voice-registry.json"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, tmp_path / rel)
    monkeypatch.setattr(weekly_auto, "ROOT", driver.work_root)
    monkeypatch.setattr(weekly_auto, "CONFIG", driver.config_path)
    settings = driver.config["transcription"]
    settings.pop("route")
    ledger = tmp_path / "shared" / "google" / "example" / "ledger.json"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(json.dumps(google._ledger(ledger)))
    driver.local.update(workRoot=str(driver.work_root),
                        weeklyGemini={**settings["gemini"], "saturday": trigger()["window"],
                                      "budgetDir": str(tmp_path / "shared")})
    settings["gemini"] = {"languageCodes": ["en-US"]}
    return ledger


def test_saturday_opt_in_reuses_one_project_after_restart(driver, native, dated_grant):
    record = start(driver)
    assert weekly_auto.uses_gemini(record) and len(native) == 1
    assert record["stages"]["wait.review"]["state"] == "waiting"
    assert len(google._ledger(dated_grant)["entries"]) == 1
    assert not (driver.store.root / "budget/google").exists()
    restarted = weekly_auto.Driver(driver.work_root, config_path=driver.config_path,
                                   local=dict(driver.local), push=False, run=driver.run_command)
    assert restarted.stage_l1_transcribe(restarted.store.production(record["production"])) == "done"
    assert len(native) == 1
    driver.local["weeklyGemini"]["budgetDir"] += "-other"
    with pytest.raises(weekly_auto.StageError, match="设置已改变"):
        driver.stage_l1_transcribe(record)


def test_saturday_opt_in_stays_local_and_out_of_rehearsals(driver, dated_grant, tmp_path):
    assert not weekly_auto.uses_gemini(driver.start(trigger(), rehearsal=True))
    assert not weekly_auto.uses_gemini(driver.start({**trigger(), "window": "2026-11-28", "sunday": "2026-11-29"}))
    with pytest.raises(weekly_auto.StageError, match="正式生产"):
        driver.start({**trigger(), "sunday": "2026-12-06"})
    with pytest.raises(weekly_auto.StageError, match="正式生产"):
        driver.start(trigger(), production="other")
    elsewhere = weekly_auto.Driver(tmp_path / "other", config_path=driver.config_path, local=driver.local)
    with pytest.raises(weekly_auto.StageError, match="已部署"):
        elsewhere.start(trigger())
    fixture = weekly_auto.Driver(tmp_path, config_path=ROOT / "config/weekly-sermon-auto.json", local=driver.local)
    with pytest.raises(weekly_auto.StageError, match="默认配置"):
        fixture.start(trigger(size=200_000_000))          # a source the real config accepts: the config path itself is refused
    grant = driver.local.pop("weeklyGemini")
    driver.start(trigger())
    driver.local["weeklyGemini"] = grant
    assert not weekly_auto.uses_gemini(driver.start(trigger()))  # already frozen on the other route


def test_saturday_opt_in_cannot_fall_back_to_a_fresh_budget(driver, native, dated_grant):
    del driver.local["weeklyGemini"]["budgetDir"]
    with pytest.raises(weekly_auto.StageError, match="正式生产"):
        driver.start(trigger())
    assert not native


def test_saturday_opt_in_requires_the_shared_ledger(driver, native, dated_grant):
    dated_grant.unlink()
    record = start(driver)
    assert record["stages"]["l1.transcribe"]["state"] == "failed" and not native
    assert not dated_grant.exists()


def test_saturday_opt_in_reconciles_on_the_same_ledger(driver, native, dated_grant):
    driver.timeout = True
    record = start(driver)
    assert len(native) == 1
    entry, = google._ledger(dated_grant)["entries"]
    assert entry["state"] == "unknown"
    assert driver.reconcile_gemini(record, charged=True, entry_id=entry["requestSha256"]) == 1
    assert google._ledger(dated_grant)["entries"][0]["state"] == "charged"
    with pytest.raises(weekly_auto.StageError):
        driver.stage_l1_transcribe(record)
    assert len(native) == 1


def test_read_only_route_shares_the_ledger_without_starting_a_run(driver, native, dated_grant):
    day = weekly_auto.dt.date.fromisoformat(trigger()["window"])
    before = dated_grant.read_bytes()
    preview = driver.route_info(day)
    assert preview["route"] == MODEL and preview["languageCodes"] == ["en-US"]
    assert preview["reserveMicrousd"] == google.RESERVE and preview["budgetAvailableNow"]
    assert not preview["frozen"] and driver.store.productions() == []
    assert driver.route_info(day + weekly_auto.dt.timedelta(days=7))["route"] == "legacy"
    assert not native and dated_grant.read_bytes() == before
    driver.local["weeklyGemini"]["weeklyCapUsd"] = 0.1
    short = driver.route_info(day)                        # a shortfall is reported with the route, not raised
    assert short["route"] == MODEL and short["budgetAvailableNow"] is False and "cap" in short["budgetReason"]
    driver.local["weeklyGemini"]["weeklyCapUsd"] = 8
    driver.start(trigger())
    assert driver.route_info(day)["frozen"]
    driver.local["weeklyGemini"]["languageCodes"] = []
    with pytest.raises(weekly_auto.StageError, match="已改变"):
        driver.route_info(day)
    assert not native and dated_grant.read_bytes() == before


def test_saturday_pending_manual_and_review_apply_share_one_request(driver, native, dated_grant, tmp_path):
    from types import SimpleNamespace

    inbox = tmp_path / "triggers"
    inbox.mkdir()
    name = trigger()["window"].replace("-", "") + "-sermon"
    with pytest.raises(weekly_auto.StageError, match="正式生产名"):
        driver.start(trigger(), rehearsal=True, production=name)
    with pytest.raises(weekly_auto.StageError, match="正式生产名"):
        driver.start(dict(trigger(), window="2026-11-28", sunday="2026-11-29"), production=name)
    wrong = trigger(file_id="001-image", mime="image/jpeg")
    with pytest.raises(weekly_auto.StageError, match="不是视频"):
        driver.start(wrong)
    assert not driver.store.productions()
    rehearsal = driver.start(trigger(), rehearsal=True)
    rehearsal["state"] = "rehearsal_complete"
    driver.save(rehearsal)
    for n, row in enumerate([wrong, trigger(), trigger(file_id="zz-second")]):
        (inbox / f"{n}.json").write_text(json.dumps(row))
    args = SimpleNamespace(triggers=inbox)
    assert weekly_auto.cmd_pending(driver, args) == 0
    record = driver.start(trigger())
    assert record["source"]["fileId"] == trigger()["file"]["id"]
    assert record["stages"]["wait.review"]["state"] == "waiting"
    with pytest.raises(weekly_auto.StageError, match="另一个来源"):
        driver.start(trigger(file_id="zz-second"))
    assert weekly_auto.cmd_pending(driver, args) == 0
    assert len(native) == 1 and len(google._ledger(dated_grant)["entries"]) == 1
    assert approve(driver, record)["state"] == "layer1_ready"
    assert len(native) == 1


def weekly_trigger(day="2026-12-19"):
    saturday = weekly_auto.dt.date.fromisoformat(day)
    sunday = saturday + weekly_auto.dt.timedelta(days=1)
    row = trigger(file_id=f"drive-weekly-{saturday:%Y%m%d}")
    row.update(window=day, sunday=sunday.isoformat(), firstSeenPT=f"{day}T19:22:40-08:00")
    return row


@pytest.fixture
def standing(driver, dated_grant, monkeypatch):
    single = driver.local["weeklyGemini"]
    single["saturday"] = "2026-12-12"
    settings = {k: v for k, v in single.items() if k != "saturday"}
    settings.update(authorizationId="standing", customVocabulary=[], perRequestCapUsd=3.2768, weeklyCapUsd=4.153215)
    driver.local["weeklyGeminiDefault"] = dict(enabled=True, fromSaturday="2026-12-19",
                                               folderId=trigger()["folderId"], settings=settings)
    driver.today = lambda: weekly_auto.dt.date(2026, 12, 19)
    monkeypatch.setattr(google, "_week", lambda: driver.today().strftime("%G-W%V"))
    return dated_grant


def test_standing_saturdays_retain_their_own_identity_and_share_the_project(driver, native, standing):
    single = dict(driver.local["weeklyGemini"])
    assert driver.config["transcription"]["formalDefault"] == {"fromSaturday": "2026-12-19", "route": MODEL}
    assert driver.dated_grant("2026-12-05") is None
    assert driver.dated_grant("2026-12-12") == single
    assert driver.dated_grant("2026-12-19", rehearsal=True) is None
    first = driver.start(weekly_trigger("2026-12-12"))
    assert first["geminiSettingsSha256"] == weekly_auto.json_sha(single)
    digests = set()
    for day in ("2026-12-19", "2026-12-26", "2027-01-02", "2027-01-09"):
        driver.today = lambda value=day: weekly_auto.dt.date.fromisoformat(value)
        info = driver.route_info(driver.today())
        assert info["productionWeek"] == info["budgetWeek"] and info["budgetAvailableNow"]
        assert info["route"] == MODEL and info["languageCodes"] == ["en-US"]
        record = driver.start(weekly_trigger(day))
        assert driver.transcription_settings(record)["gemini"]["saturday"] == day
        digests.add(record["geminiSettingsSha256"])
        assert driver.gemini_budget(record) == standing.parents[2]
        assert driver.advance(record["production"])["stages"]["wait.review"]["state"] == "waiting"
        assert driver.route_info(driver.today())["frozen"]
        assert driver.stage_l1_transcribe(driver.store.production(record["production"])) == "done"
    assert driver.transcription_settings(first)["gemini"] == single
    assert len(digests) == len(native) == 4
    assert [e["week"] for e in google._ledger(standing)["entries"]] == [
        "2026-W51", "2026-W52", "2026-W53", "2027-W01"]
    assert not any(c in driver.run_command.calls for c in ("transcribe", "cohere", "whisperx"))


@pytest.mark.parametrize("change", ["missing", "paused", "wrong_folder", "wrong_start", "wrong_language",
                                    "no_upload", "no_payment", "changed_config"])
def test_standing_grant_cannot_downgrade_or_enroll_a_different_source(driver, native, standing, change):
    policy = driver.local["weeklyGeminiDefault"]
    if change == "missing":
        del driver.local["weeklyGeminiDefault"]
    elif change == "paused":
        policy["enabled"] = False
    elif change == "wrong_folder":
        policy["folderId"] = "unapproved"
    elif change == "wrong_start":
        policy["fromSaturday"] = "2027-01-09"
    elif change == "wrong_language":
        policy["settings"]["languageCodes"] = []
    elif change == "no_upload":
        policy["settings"]["uploadAuthorized"] = False
    elif change == "no_payment":
        policy["settings"]["paidTranscriptionAuthorized"] = False
    else:
        del driver.config["transcription"]["formalDefault"]
    with pytest.raises(weekly_auto.StageError, match="Gemini"):
        driver.start(weekly_trigger())
    assert not driver.store.productions() and not native
    assert driver.dated_grant("2026-12-12") == driver.local["weeklyGemini"]


def test_standing_grant_pause_keeps_pending_trigger_and_restarts_once(driver, native, standing, tmp_path):
    from types import SimpleNamespace

    inbox = tmp_path / "triggers"
    inbox.mkdir()
    row = weekly_trigger()
    name = "20261219-sermon"
    with pytest.raises(weekly_auto.StageError, match="正式生产名"):
        driver.start(row, rehearsal=True, production=name)
    with pytest.raises(weekly_auto.StageError, match="正式生产名"):
        driver.start(trigger(), production=name)
    rehearsal = driver.start(row, rehearsal=True)
    assert not weekly_auto.uses_gemini(rehearsal)
    rehearsal["state"] = "rehearsal_complete"
    driver.save(rehearsal)
    (inbox / "source.json").write_text(json.dumps(row))
    args = SimpleNamespace(triggers=inbox)
    driver.local["weeklyGeminiDefault"]["enabled"] = False
    assert weekly_auto.cmd_pending(driver, args) == 1
    assert name not in driver.store.productions() and not native
    assert not list((driver.store.root / "drive-intake").glob("*.json"))
    driver.local["weeklyGeminiDefault"]["enabled"] = True
    assert weekly_auto.cmd_pending(driver, args) == weekly_auto.cmd_pending(driver, args) == 0
    assert driver.start(row)["stages"]["wait.review"]["state"] == "waiting"
    assert len(native) == 1


def test_standing_grant_no_early_dispatch_and_revocation_preserves_reconciliation(driver, native, standing):
    record = driver.start(weekly_trigger())
    name = record["production"]
    driver.today = lambda: weekly_auto.dt.date(2026, 12, 18)
    assert driver.advance(name)["stages"]["l1.transcribe"]["state"] == "failed"
    assert not native
    driver.today = lambda: weekly_auto.dt.date(2026, 12, 19)
    driver.timeout = True
    record = driver.advance(name, retry=True)
    entry, = google._ledger(standing)["entries"]
    assert entry["state"] == "unknown" and len(native) == 1
    driver.today = lambda: weekly_auto.dt.date(2026, 12, 26)
    with pytest.raises(google.GeminiError, match="reconciliation"):
        driver.route_info(driver.today())
    driver.local["weeklyGeminiDefault"]["enabled"] = False
    assert driver.reconcile_gemini(record, charged=False, entry_id=entry["requestSha256"]) == 1
    with pytest.raises(weekly_auto.StageError, match="停用"):
        driver.stage_l1_transcribe(record)
    assert google._ledger(standing)["entries"][0]["state"] == "released" and len(native) == 1


def test_revocation_during_download_stops_the_loaded_driver(driver, native, standing, tmp_path, monkeypatch):
    monkeypatch.setattr(weekly_auto, "SUPPORT", tmp_path)
    path = tmp_path / "local.json"
    path.write_text(json.dumps(driver.local))
    loaded = weekly_auto.Driver(driver.work_root, config_path=driver.config_path, push=False,
                                run=driver.run_command, opener=driver.opener, notifier=driver.notifier(),
                                python=sys.executable, today=driver.today)
    record = loaded.start(weekly_trigger())
    driver.local["weeklyGeminiDefault"]["enabled"] = False
    path.write_text(json.dumps(driver.local))
    blocked = loaded.advance(record["production"])
    assert "授权已更改" in blocked["stages"]["l1.transcribe"]["message"]
    assert not native and not google._ledger(standing)["entries"]


def test_route_reads_the_production_week_and_reports_a_shortfall(driver, native, standing):
    """This week's experiments on the shared project must not hide next Saturday's route; a true shortfall is shown."""
    ledger = google._ledger(standing)
    ledger["entries"].append({"week": "2026-W50", "state": "settled", "costMicrousd": 6_000_000,
                              "requestSha256": "e" * 64, "requestedAt": "2026-12-11T20:00:00Z"})
    standing.write_text(json.dumps(ledger))
    driver.today = lambda: weekly_auto.dt.date(2026, 12, 12)
    this_week = driver.route_info(driver.today())          # single-date grant, cap 8: 6 + 3.2768 does not fit
    assert this_week["budgetWeek"] == "2026-W50" and this_week["committedMicrousd"] == 6_000_000
    assert this_week["route"] == MODEL and this_week["budgetAvailableNow"] is False and "cap" in this_week["budgetReason"]
    coming = driver.route_info(weekly_auto.dt.date(2026, 12, 19))
    assert coming["budgetWeek"] == coming["productionWeek"] == "2026-W51"
    assert coming["committedMicrousd"] == 0 and coming["budgetAvailableNow"] and "budgetReason" not in coming
    assert not native and driver.store.productions() == []


def test_manual_start_rejects_the_source_before_judging_the_grant(driver, native, dated_grant):
    with pytest.raises(weekly_auto.StageError) as failure:
        driver.start(trigger(folder="another-folder"))
    assert failure.value.error_class == "source" and failure.value.fields["reason"] == "不在授权的来源文件夹里"
    with pytest.raises(weekly_auto.StageError) as failure:
        driver.start(trigger(mime="application/pdf"))
    assert failure.value.error_class == "source" and not native and driver.store.productions() == []


def test_source_recovery_keeps_the_saturday_on_the_google_route(driver, native, dated_grant):
    """A production rejected at source.accept keeps its evidence; the week's valid file still gets this Saturday's route."""
    first = driver.start(trigger(file_id="a" * 30))
    first["stages"] = {"source.accept": {"state": "failed", "errorClass": "source", "message": "不是视频文件"}}
    first["state"] = "blocked"
    driver.save(first)
    record = driver.start(trigger(file_id="v" * 30))
    assert record["production"] == first["production"] + "-source-recovery" and weekly_auto.uses_gemini(record)
    assert driver.transcription_settings(record)["gemini"]["saturday"] == "2026-11-21"
    record = driver.advance(record["production"])
    assert record["stages"]["wait.review"]["state"] == "waiting" and len(native) == 1
    assert driver.store.production(first["production"])["source"]["fileId"] == "a" * 30
    with pytest.raises(weekly_auto.StageError, match="正式生产"):
        driver.start(trigger(file_id="w" * 30), production=first["production"] + "-source-recovery", rehearsal=True)
