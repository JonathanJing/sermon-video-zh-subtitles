"""tools/ops/weekly_auto.py after the English table: translation, dubbing, the Opus sync ladder, track reviews.

The Claude CLI, the TTS renderer, the merge and the route's deterministic helpers are replaced; the
driver, the gate store, translate_parts.py and opus_tasks.py run for real.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from threading import Event
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import weekly_auto  # noqa: E402
from test_weekly_auto import BASE, REVIEWER, Notifier, Opener, Run, kickoff_payload, start, submit  # noqa: E402
from weekly_auto_helpers import install_voice, missing_english  # noqa: E402

NAME = "20261121-sermon"


class TrackRun(Run):
    """Adds the stages after Layer 1. `lags[locale]` is the max lag each successive merge reports."""

    def __init__(self, lags=None, memory=None):
        super().__init__()
        self.lags = {locale: list(values) for locale, values in (lags or {}).items()}
        self.memory = list(memory or [])
        self.count = {"tts": {}, "finish": {}, "preview": {}, "repair": {}}
        self.opus = []
        self.sfa = None

    def __call__(self, command, **kwargs):
        script = Path(command[1]).name if len(command) > 1 else ""
        done = lambda code=0, out="": subprocess.CompletedProcess(command, code, stdout=out, stderr="")
        arg = lambda name: command[command.index(name) + 1]
        if script == "opus_tasks.py":                       # runs for real below; kept to look at its arguments
            self.opus.append(command)
        if script == "sfa.py":
            self.calls.append("sfa.py")
            self.sfa = command
            anchor = json.loads(Path(arg("--anchor")).read_text())
            last = int(arg("--units").split(":")[1])
            shares = [command[i + 1].split("=") for i, part in enumerate(command) if part == "--share-to"]
            locales = [arg("--locale"), *[locale for locale, _ in shares]]
            names = [arg("--run"), *[name for _, name in shares]]
            for name in names:
                run = Path(kwargs["cwd"]) / "artifacts" / "sentence-first-agent" / name
                (run / "slices").mkdir(parents=True, exist_ok=True)
                units = anchor["sourceUnits"][: last + 1]
                rows = [{"id": f"s{i + 1:04d}", "english": u["english"], "start": u["start"], "end": u["end"], "sourceUnitId": u["sourceUnitId"]}
                        for i, u in enumerate(units)]
                (run / "sentences.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
                (run / "slices" / "slices.json").write_text(json.dumps([{"id": r["id"], "budgetSeconds": round(r["end"] - r["start"], 2)} for r in rows]))
                for r in rows:
                    (run / "slices" / f"{r['id']}.wav").write_bytes(b"src")
                (run / "clip.json").write_text("{}")
                (run / "decisions.json").write_text(json.dumps({
                    "run": f"artifacts/sentence-first-agent/{name}", "primaryLocale": locales[0],
                    "locales": locales, "units": arg("--units"),
                }))
            setup = {
                "schemaVersion": "sentence-first-setup-v1", "ok": True, "primaryLocale": locales[0],
                "run": f"artifacts/sentence-first-agent/{names[0]}", "locales": locales,
                "inputs": {"anchor": arg("--anchor"), "media": arg("--media"), "windowStart": float(arg("--window-start")),
                           "units": arg("--units"), "englishPackage": arg("--english-package") if "--english-package" in command else None},
                "gates": {"preflight": {locale: {"status": "pass"} for locale in locales}},
            }
            (Path(kwargs["cwd"]) / "artifacts" / "sentence-first-agent" / names[0] / "setup.json").write_text(json.dumps(setup))
            return done()
        if script in ("consistency_check.py", "spoken_forms.py", "preflight.py"):
            self.calls.append(script)
            return done()
        if script == "build_speech.py":
            run = Path(arg("--run"))
            review = json.loads((run / "review.json").read_text())
            rows = [json.loads(line) for line in (run / "translations.jsonl").read_text().splitlines()]
            for row in rows:
                row["target"] = (review["revisions"].get(row["id"]) or {}).get("target") or row["target"]
            (run / "translations.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            budget = {b["id"]: b["budgetSeconds"] for b in json.loads((run / "slices" / "slices.json").read_text())}
            over = lambda row: review["locale"] == "ko" and row["id"] in ("s0001", "s0002")       # Korean runs long before any render
            (run / "speech.jsonl").write_text("".join(json.dumps({
                "id": r["id"], "spokenText": r["target"], "language": "x", "speaker": review["speaker"], "hint": "",
                "budgetSeconds": budget[r["id"]], "estimatedSeconds": budget[r["id"]] + (1.0 if over(r) else -0.2)}, ensure_ascii=False) + "\n" for r in rows))
            return done()
        if script in ("tts_sentences.py", "tts_mlx.py"):
            run = Path(arg("--speech")).parent
            mlx = script == "tts_mlx.py"
            if "--dry-run" in command:
                ok = self.memory.pop(0) if self.memory else True
                if ok == "busy":                              # render_lock.py refuses before anything else is looked at
                    return subprocess.CompletedProcess(command, 1, stdout="", stderr="another TTS renderer is running (pid 4242, out /x/tts); the laptop allows one model copy.")
                return done(0 if ok else 1, json.dumps({"memoryAdmission": {"device": "mlx" if mlx else "mps", "availableGiB": 20.0 if ok else 6.5,
                                                                            "requiredGiB": float(arg("--min-available-gib")), "pass": ok}}) + "\n")
            self.tts = command
            self.count["tts"][run.name] = self.count["tts"].get(run.name, 0) + 1
            out = Path(arg("--out"))
            out.mkdir(parents=True, exist_ok=True)
            ids = [json.loads(line)["id"] for line in (run / "speech.jsonl").read_text().splitlines()]
            pending = [unit for unit in ids if not (out / f"{unit}.wav").exists()]
            with (out / "tts-log.jsonl").open("a") as handle:
                for unit in pending:
                    (out / f"{unit}.wav").write_bytes(b"dub")
                    identity = {"modelSha256": arg("--expect-model-sha256"), "voice": "eric_pilot"} if mlx else {"batchSize": len(pending)}
                    handle.write(json.dumps({"id": unit, "seconds": 1.0, "seed": 7, **identity}) + "\n")
            if not mlx:
                size = int(arg("--batch-size"))
                with (out / "tts-batches.jsonl").open("a") as log:
                    for index in range(0, len(pending), size):
                        window = pending[index:index + size]
                        log.write(json.dumps({"ids": window, "batchSize": len(window), "seed": 7}) + "\n")
            return done(out='{"rendered": true}\n')
        if script == "repair_sentence.py":
            run = Path(arg("--run"))
            self.repair = command
            window = [arg("--id")]
            if arg("--backend") == "torch":
                batches = (run / "tts" / "tts-batches.jsonl").read_text().splitlines()
                window = next(batch["ids"] for batch in map(json.loads, batches) if arg("--id") in batch["ids"])
            self.count["repair"].setdefault(run.name, []).append(window)
            spoken = {json.loads(line)["id"]: json.loads(line)["spokenText"] for line in (run / "speech.jsonl").read_text().splitlines()}
            for unit in window:
                (run / "tts" / f"{unit}.wav").write_bytes(f"again {spoken[unit]}".encode())
                for folder in ("tts-raw-before-trim", "tts-before-speed"):
                    (run / folder / f"{unit}.wav").unlink(missing_ok=True)
            return done(out=json.dumps({"repairedIds": window}) + "\n")
        if script == "finish_run.py":
            run = Path(arg("--run"))
            if "--video-only" in command:
                assert (run / "schedule.json").is_file() and (run / "track.wav").is_file()
                self.count["preview"][run.name] = self.count["preview"].get(run.name, 0) + 1
                (run / "dub-preview-640.mp4").write_bytes(b"mp4")
                return done()
            n = self.count["finish"][run.name] = self.count["finish"].get(run.name, 0) + 1
            locale = json.loads((run / "review.json").read_text())["locale"]
            lag = (self.lags.get(locale) or [2.0]).pop(0) if len(self.lags.get(locale) or []) > 1 else (self.lags.get(locale) or [2.0])[0]
            budget = {b["id"]: b["budgetSeconds"] for b in json.loads((run / "slices" / "slices.json").read_text())}
            rows, t = [], 0.5
            for line in (run / "speech.jsonl").read_text().splitlines():
                unit = json.loads(line)["id"]
                late = lag > 8 and unit in ("s0001", "s0005")
                rows.append({"id": unit, "plannedStart": t, "actualStart": t, "lagSeconds": lag if late else 0.2,
                             "dubSeconds": budget[unit] + (1.0 if late else 0.0), "sourceSeconds": budget[unit]})
                t += budget[unit] + 0.4
            (run / "schedule.json").write_text(json.dumps({"summary": {"sentences": len(rows), "trackSeconds": round(t, 1), "maxLagSeconds": lag,
                                                                       "sentencesOverLag8s": 2 if lag > 8 else 0, "gapSeconds": 0.05}, "sentences": rows}))
            (run / "track.wav").write_bytes(f"track {run.name} {n}".encode())
            (run / "review.mp3").write_bytes(f"mp3 {run.name} {n}".encode())
            if "--no-video" not in command:
                (run / "dub-preview-640.mp4").write_bytes(b"mp4")
            self.finish = command
            return done()
        return super().__call__(command, **kwargs)


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv("SFA_CLAUDE_BIN", str(ROOT / "tests" / "fake_claude.py"))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.ndjson"))
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    # Cohere is the default timeline backend since #1685; the fake run answers its command, and the
    # environment variable keeps the test from depending on what the machine has set
    monkeypatch.setenv("COHERE_PYTHON", sys.executable)

    def build(backend=None, **run_options):
        config = json.loads((ROOT / "config" / "weekly-sermon-auto.json").read_text(encoding="utf-8"))
        config["source"]["minBytes"] = 1000
        config["automation"]["through"] = "tracks"
        path = tmp_path / "config.json"
        path.write_text(json.dumps(config))
        install_voice(monkeypatch, tmp_path / "ckpt", backend or "mlx")
        driver = weekly_auto.Driver(tmp_path, config_path=path, local={"reviewBaseUrl": BASE, "ttsPython": "tts-python", "ttsMlxPython": "tts-mlx-python", "ttsRuntime": str(tmp_path / "ckpt"), "whisperxPython": sys.executable, "coherePython": sys.executable},
                                    run=TrackRun(**run_options), opener=Opener(), notifier=Notifier(), python=sys.executable,
                                    sleep=lambda seconds: None)
        driver.code_root = tmp_path
        if backend:
            driver.local["ttsBackend"] = backend
        return driver
    return build


def approve_layer1(driver, name=NAME):
    submit(driver, name, "l0.decisions", kickoff_payload(driver, name), key="a" * 20)
    submit(driver, name, "l1.english-review", {"edits": {"drop": ["u0007"]}, "heardUnitIds": []}, key="b" * 20)
    return driver.advance(name)


def approve_track(driver, locale, name=NAME, verdict="approved", mode="whole_track", key=None, **payload):
    gate = driver.store.descriptor(name, f"l3.review.{locale}", REVIEWER)
    assert missing_english(gate) == [] and gate["titleEn"] == "Audio track review", "every track page can be read in English"
    decision = {"schemaVersion": "sermon-review-decision-v1", "gateId": gate["gateId"], "kind": "track", "production": name, "locale": locale,
                "revision": gate["revision"], "bindings": gate["bindings"], "verdict": verdict,
                "checks": {"translation": verdict == "approved", "voice": verdict == "approved", "sync": verdict == "approved"},
                "payload": {"locale": locale, "rows": {}, "issueIds": [], "listening": {"mode": mode, "basis": "measured", "shareAt1x": 1.0}, **payload},
                "note": "", "idempotencyKey": key or (locale * 10)[:20].ljust(20, "x"), "client": {"submittedAt": "2026-11-22T06:00:00Z", "userAgent": "t"}}
    return driver.store.record_decision(decision, REVIEWER)


def test_retry_reruns_failed_setup_and_checks_every_locale_before_paid_work(make, monkeypatch):
    driver = make()
    record = start(driver)
    run = driver.locale_run(record, "zh-Hans")
    original = driver.script

    def fail_korean_preflight(record, label, script, *args):
        output = original(record, label, script, *args)
        if script == "sfa.py":
            receipt = json.loads((run / "setup.json").read_text())
            receipt["ok"] = False
            receipt["gates"]["preflight"]["ko"]["status"] = "fail"
            (run / "setup.json").write_text(json.dumps(receipt))
            raise weekly_auto.StageError("process", "fixture Korean preflight failure")
        return output

    with monkeypatch.context() as patch:
        patch.setattr(driver, "script", fail_korean_preflight)
        failed = approve_layer1(driver)
    assert failed["stages"]["l2.start"]["state"] == "failed"
    assert not driver.run_command.opus
    done = driver.advance(NAME, retry=True)
    assert done["stages"]["l2.start"]["state"] == "done"
    assert driver.run_command.calls.count("sfa.py") == 2
    assert driver.stage_l2_start(done) == "done"
    assert driver.run_command.calls.count("sfa.py") == 2

    # A successful receipt cannot stand in for a missing shared locale.
    (driver.locale_run(done, "es") / "decisions.json").unlink()
    assert driver.stage_l2_start(done) == "done"
    assert driver.run_command.calls.count("sfa.py") == 3


@pytest.mark.parametrize("fault", ["rewrite", "build_speech", "clear_render"])
def test_sync_rebuild_survives_interruption_without_resubmitting_rewrite(make, monkeypatch, fault):
    driver = make(lags={"zh-Hans": [12.0, 2.0]})
    initial = start(driver)
    run = driver.locale_run(initial, "zh-Hans")
    with monkeypatch.context() as patch:
        if fault == "rewrite":
            original = driver.rewrite

            def interrupted(record, target, locale, mode, select, *extra):
                result = original(record, target, locale, mode, select, *extra)
                if select == "measured":
                    raise KeyboardInterrupt
                return result
        elif fault == "build_speech":
            original = driver.build_speech

            def interrupted(record, target, locale):
                original(record, target, locale)
                if "syncRebuild" in record:
                    raise KeyboardInterrupt
        else:
            original = driver.clear_render

            def interrupted(target, **kwargs):
                original(target, **kwargs)
                raise KeyboardInterrupt

        patch.setattr(driver, fault, interrupted)
        with pytest.raises(KeyboardInterrupt):
            approve_layer1(driver)
    pending = driver.store.production(NAME).get("syncRebuild", {}).get("zh-Hans", {})
    assert bool(pending) == (fault != "rewrite")
    assert ("speechSha256" in pending) == (fault == "clear_render")
    assert (run / "schedule.json").is_file() == (fault != "clear_render")
    done = driver.advance(NAME)
    assert "syncRebuild" not in done
    assert done["stages"]["gate.track.zh-Hans"]["state"] == "done"
    assert driver.run_command.count["tts"][run.name] == 2
    measured = [cmd for cmd in driver.run_command.opus if "measured" in cmd]
    assert len(measured) == 1 and "colloquial" in measured[0]


def test_after_the_english_table_the_run_goes_on_to_three_track_reviews(make, tmp_path):
    driver = make(lags={"zh-Hans": [12.0, 11.0, 2.0], "es": [12.0, 3.0]})
    start(driver)
    record = approve_layer1(driver)
    stages = {name: s["state"] for name, s in record["stages"].items()}
    assert stages["wait.tracks"] == "waiting" and all(stages[f"gate.track.{l}"] == "done" for l in ("zh-Hans", "ko", "es"))
    run = driver.run_command
    sfa = run.sfa
    assert sfa[sfa.index("--units") + 1] == "0:5" and "--sync" in sfa and "--publish" in sfa and "--english-package" in sfa
    assert [part for part in sfa if part.startswith(("ko=", "es="))] == [f"ko={NAME}-ko", f"es={NAME}-es"]
    tts = run.tts
    assert tts[0] == "tts-mlx-python" and tts[tts.index("--checkpoint") + 1].endswith("checkpoint-75d28-mlx8bit")
    assert tts[tts.index("--expect-model-sha256") + 1] == record["ttsIdentity"]["modelSha256"]
    assert record["ttsIdentity"]["modelSha256"] == hashlib.sha256(b"mlx-weights").hexdigest()
    assert record["ttsIdentity"]["sourceCheckpointSha256"].startswith("75d28ce6")
    assert "--batch-size" not in tts and "--device" not in tts and "--gap" in run.finish
    # the sync ladder: Chinese needed both rewrites, Spanish one, Korean was rewritten before its first render
    assert run.count["tts"] == {f"{NAME}-zh": 3, f"{NAME}-ko": 1, f"{NAME}-es": 2}
    assert run.count["preview"] == {f"{NAME}-zh": 1, f"{NAME}-ko": 1, f"{NAME}-es": 1}
    assert record["sync"] == {"zh-Hans": ["colloquial", "condense"], "ko": ["colloquial"], "es": ["colloquial"]}
    runs = tmp_path / "artifacts" / "sentence-first-agent"
    assert json.loads((runs / f"{NAME}-ko" / "speech-ready.json").read_text())["colloquialBeforeRender"] == 1
    before_render = next(c for c in run.opus if "rewrite" in c and "estimate" in c)
    assert before_render[before_render.index("--limit") + 1] == "1000", "every sentence estimated not to fit, not the worst 160"
    report = json.loads((runs / f"{NAME}-zh" / "lag-loop-report.json").read_text())
    assert report["gate"] == {"clean": True, "maxLagSeconds": 2.0, "sentencesOverLag8s": 0} and report["rewriteTiers"] == ["colloquial", "condense"]
    zh = json.loads((runs / f"{NAME}-zh" / "review.json").read_text())["revisions"]
    assert zh["s0002"]["note"].startswith("audit high") and "sync condense" in zh["s0005"]["note"] and "sync colloquial" in zh["s0001"]["note"]
    kinds = [json.loads(line)["kind"] for line in (tmp_path / "calls.ndjson").read_text().splitlines()]
    assert kinds.count("brief") == 1 and kinds.count("translate") == 9 and kinds.count("audit") == 3 and "condense" in kinds, "6 sentences make 3 parts per language"
    # each language's review step, with what the page needs
    gate = driver.store.descriptor(NAME, "l3.review.zh-Hans", REVIEWER)
    assert gate["kind"] == "track" and gate["locale"] == "zh-Hans" and gate["state"] == "open" and len(gate["data"]["rows"]) == 6
    assert set(gate["bindings"]) == {"trackWavSha256", "reviewMp3Sha256", "sentencesJsonlSha256", "translationsJsonlSha256"}
    rows = {row["id"]: row for row in gate["data"]["rows"]}
    assert rows["s0005"]["flags"][0] == "condensed" and rows["s0005"]["spoken"] and "revised" in rows["s0002"]["flags"]
    assert rows["s0003"]["dub"] == "tts/s0003.wav" and rows["s0003"]["source"] == "slices/s0003.wav"
    assert gate["data"]["sync"] == {"mode": "synced", "maxLagSeconds": 2.0, "over8s": 0} and gate["data"]["track"]["video"] == "dub-preview-640.mp4"
    assert driver.store.asset(NAME, "l3.review.zh-Hans", "tts/s0003.wav").read_bytes() == b"dub"
    titles = driver.notifier().titles()
    assert set(titles[-3:]) == {"[同行] 可审 · 中文音轨", "[同行] 可审 · 韩语音轨", "[同行] 可审 · 西班牙语音轨"}
    assert f"{BASE}/track.html?production={NAME}&gate=l3.review.es" in [notice.url for notice in driver.notifier().messages]
    journal = [json.loads(line) for line in (tmp_path / "artifacts/weekly-auto" / NAME / "journal.ndjson").read_text().splitlines()]
    assert sum(1 for row in journal if row["stage"] == "l3.tts.zh-Hans" and row["event"] == "started") == 3


def test_ready_language_starts_dubbing_while_another_translation_is_in_flight(make, monkeypatch):
    driver = make()
    start(driver)
    korean_started, chinese_started = Event(), Event()
    translate, dub = driver.stage_l2_translate, driver.stage_l3_tts

    def hold_translation(record, locale):
        if locale == "ko":
            korean_started.set()
            assert chinese_started.wait(timeout=15)
        return translate(record, locale)

    def verify_overlap(record, locale, *, retry=False):
        if locale == "zh-Hans":
            assert korean_started.is_set()
            assert record["stages"]["l2.translate.ko"]["state"] == "running"
            assert record["stages"]["l2.speech.zh-Hans"]["state"] == "done"
            chinese_started.set()
        return dub(record, locale, retry=retry)

    monkeypatch.setattr(driver, "stage_l2_translate", hold_translation)
    monkeypatch.setattr(driver, "stage_l3_tts", verify_overlap)
    record = approve_layer1(driver)
    assert all(record["stages"][f"gate.track.{locale}"]["state"] == "done" for locale in weekly_auto.SUFFIX)


def test_local_renderer_finishes_a_ready_review_before_starting_the_next_track(make, monkeypatch):
    driver = make()
    start(driver)
    step = driver.step
    events = []

    def trace(record, name, command, **kwargs):
        script = Path(command[1]).name
        if script in ("tts_mlx.py", "finish_run.py"):
            events.append((script, name.split()[-1]))
        return step(record, name, command, **kwargs)

    monkeypatch.setattr(driver, "step", trace)
    record = approve_layer1(driver)
    first = events[0][1]
    assert events[:3] == [("tts_mlx.py", first), ("finish_run.py", first), ("finish_run.py", first)]
    assert all(record["stages"][f"gate.track.{locale}"]["state"] == "done" for locale in weekly_auto.SUFFIX)


def test_a_live_opus_child_waits_for_its_own_locale_and_resumes(make, monkeypatch):
    driver = make()
    start(driver)
    translate = driver.stage_l2_translate
    busy = True

    def hold_translation(record, locale):
        if locale == "ko" and busy:
            raise weekly_auto.OpusStageRunning
        return translate(record, locale)

    monkeypatch.setattr(driver, "stage_l2_translate", hold_translation)
    pending = approve_layer1(driver)
    assert pending["stages"]["l2.translate.ko"]["waitingOn"] == "previous Opus task"
    assert pending["stages"]["gate.track.zh-Hans"]["state"] == "done"
    assert "l3.tts.ko" not in pending["stages"]
    busy = False
    done = driver.advance(NAME)
    assert done["stages"]["gate.track.ko"]["state"] == "done"


def test_local_l2_io_failure_does_not_stop_another_locale(make, monkeypatch):
    driver = make()
    start(driver)
    translate = driver.stage_l2_translate

    def fail_chinese(record, locale):
        if locale == "zh-Hans":
            raise OSError("fixture temporary filesystem problem")
        return translate(record, locale)

    monkeypatch.setattr(driver, "stage_l2_translate", fail_chinese)
    record = approve_layer1(driver)
    assert record["state"] == "blocked" and record["stages"]["l2.translate.zh-Hans"]["errorClass"] == "process"
    assert "l3.tts.zh-Hans" not in record["stages"]
    assert record["stages"]["gate.track.ko"]["state"] == record["stages"]["gate.track.es"]["state"] == "done"


def test_preflight_retry_keeps_the_frozen_speech_candidate(make, monkeypatch):
    driver = make()
    start(driver)
    script = driver.script
    failed_once = False

    def fail_preflight(record, label, module, *args):
        nonlocal failed_once
        if label == "预检 ko" and not failed_once:
            failed_once = True
            raise weekly_auto.StageError("process", "fixture preflight failure")
        return script(record, label, module, *args)

    monkeypatch.setattr(driver, "script", fail_preflight)
    record = approve_layer1(driver)
    run = driver.locale_run(record, "ko")
    prepared = json.loads((run / "speech-preparation.json").read_text())
    assert record["stages"]["l2.speech.ko"]["state"] == "failed"
    assert record["stages"]["gate.track.zh-Hans"]["state"] == "done"
    assert "l3.tts.ko" not in record["stages"]
    assert prepared["colloquialBeforeRender"] > 0
    estimate = [cmd for cmd in driver.run_command.opus if "estimate" in cmd and "ko" in cmd]
    assert len(estimate) == 1
    assert estimate[0][estimate[0].index("--timing-profile-sha256") + 1] == prepared["timingProfileSha256"]
    done = driver.advance(NAME, retry=True)
    assert done["stages"]["gate.track.ko"]["state"] == "done"
    assert [cmd for cmd in driver.run_command.opus if "estimate" in cmd and "ko" in cmd] == estimate


def test_weekly_opus_wires_the_shared_guard_and_reconciles_an_exact_receipt(make, monkeypatch, capsys):
    driver = make()
    record = start(driver)
    marker = driver.opus_unknown_path()

    def unresolved(argv, **kwargs):
        assert kwargs["env"]["WEEKLY_OPUS_GUARDED"] == "1"
        assert kwargs["env"]["WEEKLY_OPUS_UNKNOWN_PATH"] == str(marker)
        marker.write_text('{"schemaVersion":"weekly-opus-unknown-v1","state":"unknown","requests":[]}')
        return subprocess.CompletedProcess(argv, 75, stdout="", stderr="fixture unresolved request")

    monkeypatch.setattr(driver, "run_command", unresolved)
    with pytest.raises(weekly_auto.StageError) as failed:
        driver.script(record, "翻译 ko", "opus_tasks.py", "translate")
    assert failed.value.error_class == "opus_unknown_outcome"
    args = SimpleNamespace(receipt_sha256=None)
    assert weekly_auto.cmd_reconcile_opus(driver, args) == 0
    message = json.loads(capsys.readouterr().out)
    assert message["status"] == "unknown"
    with pytest.raises(SystemExit, match="收据已变化"):
        weekly_auto.cmd_reconcile_opus(driver, SimpleNamespace(receipt_sha256="wrong"))
    digest = weekly_auto.sha256_file(marker)
    assert weekly_auto.cmd_reconcile_opus(driver, SimpleNamespace(receipt_sha256=digest)) == 0
    assert not marker.exists() and (marker.parent / "opus-reconciled" / f"{digest}.json").is_file()


def test_a_published_legacy_record_still_polls_its_pending_poster(make, monkeypatch):
    driver = make()
    record = start(driver)
    monkeypatch.setattr(driver, "publishes", lambda record: True)
    driver.config["automation"]["poster"] = True
    record["state"] = "published"
    record["stages"].update({"gate.confirm": {"state": "done"}, "handoff": {"state": "done"},
                             "wait.poster": {"state": "waiting"}})
    assert "posterQueued" not in record and driver.pending_posters(record)
    record["stages"].update({stage: {"state": "done"} for stage in weekly_auto.weekly_auto_publish.POSTER_STAGES})
    assert not driver.pending_posters(record)


@pytest.mark.parametrize("unknown", [False, True])
def test_remote_render_reserves_its_slot_but_does_not_block_another_track_merge(make, monkeypatch, unknown):
    driver = make()
    record = start(driver)
    locales = list(weekly_auto.SUFFIX)
    monkeypatch.setattr(driver, "kickoff", lambda record: {"decisions": {"locales": locales}})
    completed_inputs = [*weekly_auto.STAGES[:-1], "l2.start", "l2.brief", "l3.tts.zh-Hans"]
    completed_inputs.extend(f"{phase}.{locale}" for locale in locales for phase in weekly_auto.L2_STAGES)
    record["stages"].update({stage: {"state": "done"} for stage in completed_inputs})
    driver.save(record)
    calls = []
    recovered = False

    def run_stage(record, stage, **kwargs):
        calls.append(stage)
        if stage == "l3.tts.ko":
            route = record.setdefault("ttsDispatch", {}).setdefault("ko:render", {"jobs": {}})
            job = route["jobs"].setdefault("render", {"jobId": "ko-original", "submitIntent": True})
            if (unknown and not recovered) or "l3.finish.zh-Hans" not in calls:
                job.update(state="waiting_remote" if unknown else "running", remoteState="running")
                return "waiting"
            job.update(state="succeeded", remoteState="succeeded")
        elif stage == "l3.finish.zh-Hans":
            assert calls[0] == "l3.tts.ko"
            job = record["ttsDispatch"]["ko:render"]["jobs"]["render"]
            assert job["state"] == ("waiting_remote" if unknown else "running")
        elif stage == "l3.tts.es":
            assert record["stages"]["l3.tts.ko"]["state"] == "done"
        elif stage == "wait.tracks":
            return "waiting"
        return "done"

    monkeypatch.setattr(driver, "run_stage", run_stage)
    record = driver.advance(NAME)
    assert record["stages"]["gate.track.zh-Hans"]["state"] == "done"
    if unknown:
        assert record["stages"]["l3.tts.ko"]["waitingOn"] == "remote job reconciliation"
        assert "l3.tts.es" not in calls
        recovered = True
        record = driver.advance(NAME)
    assert record["stages"]["gate.track.es"]["state"] == "done"
    assert calls.count("l3.tts.ko") == 2


def test_track_approvals_write_the_verdict_and_a_request_without_marked_sentences_waits(make, tmp_path):
    driver = make()
    start(driver)
    approve_layer1(driver)
    approve_track(driver, "zh-Hans", mode="whole_track", approval={"mode": "default_approve_unmarked", "units": 6, "issueUnits": 0, "heardUnits": 2})
    approve_track(driver, "ko", mode="flagged_only")
    approve_track(driver, "es", verdict="changes_requested", issueIds=[])
    record = driver.advance(NAME)
    assert record["stages"]["wait.tracks"]["state"] == "waiting" and driver.store.gate(NAME, "l3.review.es")["state"] == "changes_requested"
    assert "repairs" not in record and driver.run_command.count["repair"] == {}
    assert sorted(driver.notifier().titles()[-3:]) == sorted(["[同行] 已生效 · 中文音轨", "[同行] 已生效 · 韩语音轨", "[同行] 已收到修改要求 · 西班牙语音轨"])
    zh = json.loads((tmp_path / "artifacts/weekly-auto" / NAME / "reviews" / "zh-Hans.json").read_text())
    assert zh["humanApproval"] is True and zh["reviewMode"] == "whole_track" and zh["reviewer"] == REVIEWER
    # sentences nobody marked passed by default, and the receipt says how many (a page from before 2026-11-29 sends no count)
    assert zh["reviewScope"] == {"mode": "default_approve_unmarked", "units": 6, "issueUnits": 0, "heardUnits": 2, "approvedByDefaultUnits": 6}
    ko = json.loads((tmp_path / "artifacts/weekly-auto" / NAME / "reviews" / "ko.json").read_text())
    assert ko["reviewScope"] == {"mode": "page_checks", "units": None, "issueUnits": None, "heardUnits": None, "approvedByDefaultUnits": 0}
    assert zh["trackWavSha256"] == weekly_auto.sha256_file(tmp_path / "artifacts/sentence-first-agent" / f"{NAME}-zh" / "track.wav")
    assert not (tmp_path / "artifacts/sentence-first-agent" / f"{NAME}-review").exists(), "no verdict until every language is approved"
    # a request with only a note names no sentence to repair: a person handles it and opens the step again
    assert driver.stage_gate_track(record, "es") == "done"
    assert driver.store.gate(NAME, "l3.review.es")["revision"] == 2
    approve_track(driver, "es", mode="flagged_only", key="e" * 20)
    record = driver.advance(NAME)
    assert record["state"] == "tracks_ready" and record["stages"]["l3.verdict"]["state"] == "done"
    verdict = json.loads((tmp_path / "artifacts/sentence-first-agent" / f"{NAME}-review" / "human-review-verdict.json").read_text())
    assert (verdict["schemaVersion"], verdict["verdict"], verdict["reviewMode"]) == ("sentence-first-human-review-verdict-v1", "approved", "flagged_only")
    assert set(verdict["locales"]) == {"zh-Hans", "ko", "es"} and verdict["locales"]["ko"]["reviewMode"] == "flagged_only"
    assert verdict["locales"]["zh-Hans"]["trackWavSha256"] == zh["trackWavSha256"] and verdict["reviewedAt"].endswith("+00:00")
    following = json.loads((tmp_path / "artifacts/weekly-auto" / NAME / "next-step.json").read_text())
    assert following["through"] == "tracks" and following["runs"]["ko"].endswith(f"{NAME}-ko") and following["verdict"].endswith("human-review-verdict.json")
    assert "发布没有交给自动流程" in following["note"]


def test_a_track_decision_about_a_track_that_changed_approves_nothing_and_the_track_is_shown_again(make, tmp_path):
    driver = make()
    start(driver)
    approve_layer1(driver)
    first = approve_track(driver, "zh-Hans")
    (tmp_path / "artifacts/sentence-first-agent" / f"{NAME}-zh" / "track.wav").write_bytes(b"rendered again")
    record = driver.advance(NAME)
    assert driver.store.outcome(NAME, "l3.review.zh-Hans", first["decisionId"])["outcome"] == "rejected_stale"
    assert not (tmp_path / "artifacts/weekly-auto" / NAME / "reviews").exists()
    gate = driver.store.descriptor(NAME, "l3.review.zh-Hans", REVIEWER)
    assert gate["state"] == "open" and gate["revision"] == 2 and record["stages"]["wait.tracks"]["state"] == "waiting"
    assert gate["bindings"]["trackWavSha256"] == weekly_auto.sha256_file(tmp_path / "artifacts/sentence-first-agent" / f"{NAME}-zh" / "track.wav")
    assert driver.notifier().titles()[-2:] == ["[同行] 决定没有生效 · 中文音轨", "[同行] 可审 · 中文音轨"]


def test_a_track_that_still_lags_after_both_rewrites_stops_and_says_so(make):
    driver = make(lags={"zh-Hans": [12.0]})
    start(driver)
    record = approve_layer1(driver)
    assert record["state"] == "blocked" and record["stages"]["l3.sync.zh-Hans"]["errorClass"] == "sync"
    message = next(message for message in driver.notifier().messages if message.title == "[同行] 失败 · 中文同步")
    assert message.title == "[同行] 失败 · 中文同步" and "口语化和精简之后配音仍然跟不上视频" in message.body and "12.0 秒" in message.body
    assert driver.run_command.count["tts"][f"{NAME}-zh"] == 3
    assert f"{NAME}-zh" not in driver.run_command.count["preview"]
    assert "gate.track.zh-Hans" not in record["stages"]
    assert record["stages"]["gate.track.ko"]["state"] == record["stages"]["gate.track.es"]["state"] == "done"


def test_too_little_memory_waits_and_tries_again(make):
    driver = make(memory=[False, True])
    start(driver)
    record = approve_layer1(driver)
    stage, = [stage for stage in record["stages"] if stage.startswith("l3.tts.")]
    assert record["stages"][stage]["state"] == "waiting" and record["state"] == "running"
    message = driver.notifier().messages[-1]
    assert message.title == "[同行] 配音没有开始 · 内存不够" and "6.5 GiB" in message.body and "8 GiB" in message.body
    record = driver.advance(NAME)
    assert record["stages"][stage]["state"] == "done" and record["stages"]["wait.tracks"]["state"] == "waiting"
    assert driver.notifier().titles().count("[同行] 配音没有开始 · 内存不够") == 1


def test_a_rehearsal_dubs_a_few_sentences_and_its_verdict_approves_nothing(make, tmp_path):
    driver = make()
    record = driver.start(__import__("test_weekly_auto").trigger(), rehearsal=True, production="rehearsal-x", limit_units=3)
    driver.advance("rehearsal-x")
    submit(driver, "rehearsal-x", "l0.decisions", kickoff_payload(driver, "rehearsal-x"), key="a" * 20)
    submit(driver, "rehearsal-x", "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="b" * 20)
    driver.advance("rehearsal-x")
    sfa = driver.run_command.sfa
    assert sfa[sfa.index("--units") + 1] == "0:2" and "--no-publish" in sfa and "--english-package" not in sfa
    for locale in ("zh-Hans", "ko", "es"):
        approve_track(driver, locale, name="rehearsal-x")
    record = driver.advance("rehearsal-x")
    verdict = json.loads((tmp_path / "artifacts/sentence-first-agent" / "rehearsal-x-review" / "human-review-verdict.json").read_text())
    assert record["state"] == "rehearsal_complete" and verdict["verdict"] == "rehearsal" and "不能用于发布" in verdict["note"]
    assert json.loads((tmp_path / "artifacts/weekly-auto/rehearsal-x/reviews/ko.json").read_text())["humanApproval"] is False
    with pytest.raises(SystemExit):
        driver.start(__import__("test_weekly_auto").trigger(file_id="1cXDkbTESTfileid0000000000000000b"), production="real-x", limit_units=3)


def test_the_code_and_the_artifacts_must_share_a_checkout(make):
    driver = make()
    driver.code_root = ROOT
    start(driver)
    record = approve_layer1(driver)
    assert record["stages"]["l2.start"]["errorClass"] == "layout" and driver.run_command.sfa is None


def test_the_shipped_config_runs_through_publishing_and_names_the_decisions_it_rests_on():
    config = json.loads((ROOT / "config" / "weekly-sermon-auto.json").read_text(encoding="utf-8"))
    assert config["automation"]["through"] == "publish" and config["automation"]["poster"] is True
    assert config["authorizations"]["posterUpload"]["statement"] == "算，批准即上传" and "周六打开海报" in config["authorizations"]["posterUpload"]["enabledBy"]
    assert config["authorizations"]["autoPublish"]["statement"] == "Dev 演练通过就开自动发布" and "Nothing is deployed before" in config["authorizations"]["autoPublish"]["scope"]
    assert config["authorizations"]["syncRewrite"]["statement"] == "应当调用Opus口语化译文，达不到效果，再用Opus精简译文。"


def test_a_quiet_rehearsal_records_its_notices_and_sends_none(make):
    driver = make()
    driver.start(__import__("test_weekly_auto").trigger(), rehearsal=True, production="rehearsal-q", quiet=True)
    record = driver.advance("rehearsal-q")
    assert driver.notifier().messages == [] and len(record["notices"]) == 3
    assert all(entry["quiet"] and not entry["delivered"] for entry in record["notices"].values()) and record.get("outbox", {}) == {}
    assert [entry["title"] for entry in record["notices"].values()][-1] == "[同行·演练] 待批准 · 英文表"
    with pytest.raises(SystemExit):
        driver.start(__import__("test_weekly_auto").trigger(file_id="1cXDkbTESTfileid0000000000000000c"), production="real-q", quiet=True)


def mark(note, *tags):
    return {"verdict": "issue", "tags": list(tags), "note": note}


def to_track_reviews(make, **options):
    driver = make(**options)
    start(driver)
    approve_layer1(driver)
    return driver


def test_a_track_sent_back_is_reworded_rendered_again_and_shown_again(make, tmp_path):
    driver = to_track_reviews(make)
    run = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-zh"
    (run / "tts-raw-before-trim").mkdir()                    # what the first merge kept: s0001 and s0006 were trimmed
    for unit in ("s0001", "s0006"):
        (run / "tts-raw-before-trim" / f"{unit}.wav").write_bytes(f"raw {unit}".encode())
    (run / "speed-fit.json").write_text("{}")
    first = driver.store.descriptor(NAME, "l3.review.zh-Hans", REVIEWER)
    approve_track(driver, "zh-Hans", verdict="changes_requested", key="c" * 20, issueIds=["s0002", "s0006"],
                  rows={"s0002": mark("这句不对，改成 那城有神的荣耀", "translation"), "s0006": mark("有杂音", "audio"), "s0001": {"verdict": "pass", "tags": [], "note": ""}})
    record = driver.advance(NAME)
    assert record["stages"]["l3.repair.zh-Hans"]["state"] == "done" and record["stages"]["wait.tracks"]["state"] == "waiting"
    repair = record["repairs"]["zh-Hans"][0]
    assert repair["state"] == "done" and repair["round"] == "r1" and repair["worded"]["retranslate"] == ["s0002"] and repair["worded"]["rerender"] == ["s0006"]
    calls = driver.run_command
    assert calls.count["repair"] == {f"{NAME}-zh": [["s0002"], ["s0006"]]}, "only the sentences the reviewer marked, one each"
    assert calls.repair[0] == "tts-mlx-python" and calls.repair[calls.repair.index("--voice") + 1].startswith("eric_") and "--apply" in calls.repair
    assert calls.repair[calls.repair.index("--repair-round") + 1] == "r1" and calls.repair[calls.repair.index("--backend") + 1] == "mlx"
    assert calls.repair[calls.repair.index("--expect-model-sha256") + 1] == record["ttsIdentity"]["modelSha256"]
    assert calls.count["tts"][f"{NAME}-zh"] == 1 and calls.count["finish"][f"{NAME}-zh"] == 2, "no full render; one more merge"
    # the merge starts from what the renderer wrote: nothing trimmed or sped up twice
    assert not list((run / "tts-raw-before-trim").glob("*.wav")) and not (run / "speed-fit.json").exists()
    assert (run / "tts" / "s0002.wav").read_bytes() == "again 那城有神的荣耀".encode()
    revision = json.loads((run / "review.json").read_text())["revisions"]["s0002"]
    assert revision["target"] == "那城有神的荣耀" and "review fix r1: 这句不对" in revision["note"] and revision["note"].startswith("audit high")
    report = json.loads((run / "repair" / "repair-r1-report.json").read_text())
    assert report["applied"] is True and [row["action"] for row in report["rows"]] == ["retranslate", "rerender"]
    issues = json.loads((run / "repair" / "issues-r1.json").read_text())
    assert issues["trackHashes"] == first["bindings"] and issues["listening"]["mode"] == "whole_track" and issues["reviewer"]["login"] == REVIEWER["login"]
    # the next version of the review step says what was done to which sentence
    gate = driver.store.descriptor(NAME, "l3.review.zh-Hans", REVIEWER)
    assert gate["revision"] == 2 and gate["state"] == "open" and gate["bindings"] != first["bindings"]
    rows = {row["id"]: row for row in gate["data"]["rows"]}
    assert rows["s0002"]["flags"][0] == "fixed" and rows["s0002"]["target"] == "那城有神的荣耀"
    assert rows["s0002"]["fix"] == {"asked": "这句不对，改成 那城有神的荣耀", "tags": ["译文"], "did": "照听审人写的改", "action": "retranslate",
                                    "before": rows["s0002"]["fix"]["before"]} and rows["s0002"]["fix"]["before"] != "那城有神的荣耀"
    assert rows["s0006"]["flags"][0] == "rerendered" and rows["s0006"]["fix"]["before"] is None
    assert [] == rows["s0001"]["flags"], "a sentence outside the marks is neither reworded nor re-rendered on MLX"
    assert gate["data"]["previous"] == {"revision": 1, "issues": 2, "listeningMode": "whole_track", "fixed": ["s0002"],
                                        "rerendered": ["s0006"], "unclear": []}
    titles = driver.notifier().titles()
    assert titles[-2:] == ["[同行] 已收到修改要求 · 中文音轨", "[同行] 可审 · 中文音轨"]
    # approving the second version: the receipt keeps how the first one was heard
    # only what changed was heard this time; the earlier version was heard in full, and the receipt says both
    for locale, mode in (("zh-Hans", "changed_only"), ("ko", "whole_track"), ("es", "whole_track")):
        approve_track(driver, locale, mode=mode)
    record = driver.advance(NAME)
    assert record["state"] == "tracks_ready"
    receipt = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "reviews" / "zh-Hans.json").read_text())
    assert receipt["reviewMode"] == "whole_track" and receipt["listening"]["mode"] == "changed_only"
    assert receipt["earlierRounds"][0]["listening"]["mode"] == "whole_track" and receipt["earlierRounds"][0]["round"] == "r1"
    verdict = json.loads((tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-review" / "human-review-verdict.json").read_text())
    assert verdict["reviewMode"] == "whole_track" and verdict["locales"]["zh-Hans"]["trackWavSha256"] == receipt["trackWavSha256"]
    assert receipt["earlierRounds"][0]["rerenderedIds"] == ["s0002", "s0006"]


def test_a_sentence_the_model_does_not_understand_changes_nothing_and_is_shown_as_such(make, tmp_path):
    driver = to_track_reviews(make)
    first = driver.store.descriptor(NAME, "l3.review.es", REVIEWER)
    approve_track(driver, "es", verdict="changes_requested", key="d" * 20, issueIds=["s0003"], rows={"s0003": mark("？？", "other")})
    record = driver.advance(NAME)
    assert record["repairs"]["es"][0]["worded"]["unclear"] == ["s0003"] and driver.run_command.count["repair"] == {}
    gate = driver.store.descriptor(NAME, "l3.review.es", REVIEWER)
    assert gate["revision"] == 2 and gate["data"]["previous"]["unclear"] == ["s0003"] and gate["data"]["previous"]["fixed"] == []
    row = next(row for row in gate["data"]["rows"] if row["id"] == "s0003")
    assert row["flags"][0] == "unclear" and row["fix"]["did"] == "看不出要改哪里"
    assert gate["bindings"]["translationsJsonlSha256"] == first["bindings"]["translationsJsonlSha256"]


def test_a_repair_that_leaves_the_track_behind_stops_instead_of_rewriting_the_rest(make, tmp_path):
    driver = to_track_reviews(make, lags={"zh-Hans": [2.0, 12.0]})
    approve_track(driver, "zh-Hans", verdict="changes_requested", key="e" * 20, issueIds=["s0002"], rows={"s0002": mark("太书面", "translation")})
    record = driver.advance(NAME)
    stage = record["stages"]["l3.sync.zh-Hans"]
    assert stage["state"] == "failed" and stage["errorClass"] == "sync" and "按听审意见改句之后" in stage["message"] and record["state"] == "blocked"
    assert driver.run_command.count["tts"][f"{NAME}-zh"] == 1, "the rest of the track is not rendered again"
    kinds = [json.loads(line)["kind"] for line in (tmp_path / "calls.ndjson").read_text().splitlines()]
    assert kinds.count("repair") == 1 and "condense" not in kinds
    assert driver.store.descriptor(NAME, "l3.review.zh-Hans", REVIEWER)["state"] == "changes_requested"


def test_a_repair_the_model_did_not_answer_fails_its_stage_and_resumes_on_retry(make, tmp_path, monkeypatch):
    driver = to_track_reviews(make)
    run = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-ko"
    before = (run / "review.json").read_text()
    approve_track(driver, "ko", verdict="changes_requested", key="f" * 20, issueIds=["s0004"], rows={"s0004": mark("改成 새 문장", "translation")})
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "fail_repair")
    record = driver.advance(NAME)
    assert record["stages"]["l3.repair.ko"]["state"] == "failed" and (run / "review.json").read_text() == before
    assert driver.run_command.count["repair"] == {} and driver.notifier().titles()[-1].startswith("[同行] 失败")
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    assert driver.advance(NAME)["stages"]["l3.repair.ko"]["state"] == "failed", "the timer does not retry a failed stage"
    record = driver.advance(NAME, retry=True)
    assert record["stages"]["l3.repair.ko"]["state"] == "done" and driver.store.descriptor(NAME, "l3.review.ko", REVIEWER)["revision"] == 2
    assert json.loads((run / "review.json").read_text())["revisions"]["s0004"]["target"] == "새 문장"


def test_a_repair_waits_for_memory_and_does_not_touch_the_audio_meanwhile(make, tmp_path):
    driver = to_track_reviews(make, memory=[True, True, True, False, True])
    run = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-zh"
    approve_track(driver, "zh-Hans", verdict="changes_requested", key="g" * 20, issueIds=["s0005"], rows={"s0005": mark("有杂音", "audio")})
    record = driver.advance(NAME)
    assert record["stages"]["l3.repair.zh-Hans"]["state"] == "waiting" and (run / "tts" / "s0005.wav").read_bytes() == b"dub"
    assert driver.notifier().titles()[-1] == "[同行] 配音没有开始 · 内存不够"
    record = driver.advance(NAME)
    assert record["stages"]["l3.repair.zh-Hans"]["state"] == "done" and driver.run_command.count["repair"] == {f"{NAME}-zh": [["s0005"]]}
    assert driver.store.descriptor(NAME, "l3.review.zh-Hans", REVIEWER)["revision"] == 2


def test_a_request_for_changes_about_another_version_of_the_track_repairs_nothing(make, tmp_path):
    driver = to_track_reviews(make)
    run = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-es"
    approve_track(driver, "es", verdict="changes_requested", key="h" * 20, issueIds=["s0001"], rows={"s0001": mark("改成 otra frase", "translation")})
    (run / "track.wav").write_bytes(b"another track")
    record = driver.advance(NAME)
    assert "repairs" not in record and driver.run_command.count["repair"] == {}
    assert driver.store.pending(NAME) == [] and driver.notifier().titles()[-2:] == ["[同行] 决定没有生效 · 西班牙语音轨", "[同行] 可审 · 西班牙语音轨"]
    assert driver.store.descriptor(NAME, "l3.review.es", REVIEWER)["revision"] == 2, "the track as it is now is put in front of the reviewer"


def test_torch_repair_uses_the_original_batch_even_after_local_config_changes(make, tmp_path, monkeypatch):
    driver = to_track_reviews(make, backend="torch")
    install_voice(monkeypatch, tmp_path / "ckpt", "mlx")
    driver.local["ttsBackend"] = "mlx"
    approve_track(driver, "zh-Hans", verdict="changes_requested", issueIds=["s0002", "s0006"],
                  rows={"s0002": mark("改成 那城有神的荣耀", "translation"), "s0006": mark("有杂音", "audio")})
    record = driver.advance(NAME)
    calls = driver.run_command
    ids = [f"s{i:04d}" for i in range(1, 7)]
    assert calls.count["repair"] == {f"{NAME}-zh": [ids]}
    assert calls.repair[0] == "tts-python" and calls.repair[calls.repair.index("--backend") + 1] == "torch"
    assert calls.repair[calls.repair.index("--expect-checkpoint-sha256") + 1].startswith("75d28ce6")
    assert "--expect-model-sha256" not in calls.repair
    assert record["repairs"]["zh-Hans"][0]["rerenderedIds"] == ids
    assert (driver.locale_run(record, "zh-Hans") / "tts/s0002.wav").read_bytes() == "again 那城有神的荣耀".encode()


def old_production(driver):
    record = {"production": NAME, "stages": {}}
    folder = driver.store.production_dir(NAME)
    weekly_auto.review_gates.write_json(folder / "kickoff.json", {"decisions": {"locales": ["zh-Hans", "ko"], "speakerId": "eric_geiger"}})
    out = driver.locale_run(record, "zh-Hans") / "tts"
    out.mkdir(parents=True)
    return record, out


def test_old_production_uses_another_completed_tracks_backend_and_rejects_mixed_runs(make, tmp_path, monkeypatch):
    driver = make()
    install_voice(monkeypatch, tmp_path / "ckpt", "torch")
    record, out = old_production(driver)
    (out / "tts-batches.jsonl").write_text('{"ids":["s0001"],"batchSize":1,"seed":7}\n')
    (out / "s0001.wav").write_bytes(b"torch")
    command = driver.tts_command(record, "ko")
    assert command[1].name == "tts_sentences.py" and command[command.index("--batch-size") + 1] == "8"
    assert driver.store.production(NAME)["ttsIdentity"]["backend"] == "torch"
    (out / "s0002.wav").write_bytes(b"interrupted before batch log")
    with pytest.raises(weekly_auto.StageError, match="批次记录和 WAV"):
        driver.tts_command(record, "ko")
    (out / "s0002.wav").unlink()
    other = driver.locale_run(record, "ko") / "tts"
    other.mkdir(parents=True)
    (other / "tts-log.jsonl").write_text('{"id":"s0001","modelSha256":"other"}\n')
    with pytest.raises(weekly_auto.StageError, match="混用"):
        driver.tts_command(record, "ko")


def test_resume_rejects_unbound_audio_and_different_mlx_weights_or_settings(make):
    driver = make()
    record, out = old_production(driver)
    (out / "s0001.wav").write_bytes(b"orphan")
    with pytest.raises(weekly_auto.StageError, match="配音身份"):
        driver.tts_command(record, "ko")
    manifest = out / "tts-mlx-manifest.json"
    manifest.write_text(json.dumps({"modelSha256": "wrong-model"}))
    with pytest.raises(weekly_auto.StageError, match="权重"):
        driver.tts_command(record, "ko")
    manifest.write_text(json.dumps({"seed": 9}))
    with pytest.raises(weekly_auto.StageError, match="seed"):
        driver.tts_command(record, "ko")
    assert "ttsIdentity" not in record


def test_extra_wav_cannot_mask_missing_sentence_on_resume(make):
    driver = make()
    record, out = old_production(driver)
    voice = driver.available_voices("mlx")[1]["eric_geiger"]
    (out / "tts-log.jsonl").write_text(json.dumps({"id": "s0001", "modelSha256": voice["modelSha256"]}) + "\n")
    (out / "s0001.wav").write_bytes(b"keep")
    (out / "s9999.wav").write_bytes(b"extra")
    (out.parent / "speech.jsonl").write_text('{"id":"s0001"}\n{"id":"s0002"}\n')
    assert driver.stage_l3_tts(record, "zh-Hans") == "done"
    assert (out / "s0001.wav").read_bytes() == b"keep" and (out / "s0002.wav").read_bytes() == b"dub"


def test_preflight_must_confirm_the_memory_gate_before_rendering(make):
    driver = make()
    record, out = old_production(driver)
    (out.parent / "speech.jsonl").write_text('{"id":"s0001"}\n')
    record["ttsIdentity"] = driver.available_voices("mlx")[1]["eric_geiger"]

    def unknown_memory(command, **kwargs):
        assert "--dry-run" in command and "--expect-model-sha256" in command
        return subprocess.CompletedProcess(command, 0, stdout='{"memoryAdmission":{"pass":null,"availableGiB":null}}\n', stderr="")

    driver.run_command = unknown_memory
    with pytest.raises(weekly_auto.StageError, match="可用内存读数"):
        driver.stage_l3_tts(record, "zh-Hans")


def test_bad_repair_receipt_keeps_backups_and_retry_uses_same_round(make):
    driver = make()
    record, out = old_production(driver)
    voice = driver.available_voices("mlx")[1]["eric_geiger"]
    (out / "tts-log.jsonl").write_text(json.dumps({"id": "s0001", "modelSha256": voice["modelSha256"]}) + "\n")
    (out.parent / "speech.jsonl").write_text('{"id":"s0001","spokenText":"new"}\n')
    (out / "s0001.wav").write_bytes(b"old")
    backup = out.parent / "tts-raw-before-trim/s0001.wav"
    backup.parent.mkdir()
    backup.write_bytes(b"raw")
    repair = {"state": "queued", "round": "r3", "worded": {"retranslate": [], "rerender": ["s0001"]}}
    record["repairs"] = {"zh-Hans": [repair]}
    real = driver.run_command

    def wrong_receipt(command, **kwargs):
        if Path(command[1]).name == "repair_sentence.py":
            assert command[command.index("--repair-round") + 1] == "r3"
            return subprocess.CompletedProcess(command, 0, stdout='{"repairedIds":["s0003"]}\n', stderr="")
        return real(command, **kwargs)

    driver.run_command = wrong_receipt
    with pytest.raises(weekly_auto.StageError, match="重配收据"):
        driver.stage_l3_repair(record, "zh-Hans")
    assert not repair["rendered"] and backup.read_bytes() == b"raw" and (out / "s0001.wav").read_bytes() == b"old"
    driver.run_command = real
    assert driver.stage_l3_repair(record, "zh-Hans") == "done"
    assert real.repair[real.repair.index("--repair-round") + 1] == "r3"
    assert repair["rerenderedIds"] == ["s0001"] and (out / "s0001.wav").read_bytes() == b"again new" and not backup.exists()


def test_before_a_new_merge_every_sentence_is_the_audio_the_renderer_wrote(make, tmp_path):
    driver, run = make(), tmp_path / "run"
    for name in ("tts", "tts-raw-before-trim", "tts-before-speed"):
        (run / name).mkdir(parents=True)
    for unit, state in (("s0001", "trimmed and fast"), ("s0002", "fast"), ("s0003", "as rendered"), ("s0004", "trimmed")):
        (run / "tts" / f"{unit}.wav").write_bytes(state.encode())
    (run / "tts-raw-before-trim" / "s0001.wav").write_bytes(b"raw 1")          # trimmed, then sped up
    (run / "tts-before-speed" / "s0001.wav").write_bytes(b"trimmed 1")
    (run / "tts-before-speed" / "s0002.wav").write_bytes(b"raw 2")             # only sped up
    (run / "tts-raw-before-trim" / "s0004.wav").write_bytes(b"raw 4")          # only trimmed
    (run / "tts-raw-before-trim" / "s0009.wav").write_bytes(b"no such sentence any more")
    for name in ("speed-fit.json", "tts-silence-trim.json"):
        (run / name).write_text("{}")
    driver.restore_raw(run)
    assert {p.name: p.read_bytes() for p in sorted((run / "tts").glob("*.wav"))} == {
        "s0001.wav": b"raw 1", "s0002.wav": b"raw 2", "s0003.wav": b"as rendered", "s0004.wav": b"raw 4"}
    assert not list((run / "tts-raw-before-trim").iterdir()) and not list((run / "tts-before-speed").iterdir())
    assert not (run / "speed-fit.json").exists() and not (run / "tts-silence-trim.json").exists()
    driver.restore_raw(run)                                                      # again: nothing left to do, nothing breaks


def test_another_render_on_the_machine_makes_dubbing_wait_not_fail(make, tmp_path):
    driver = make(memory=["busy", True])
    start(driver)
    record = approve_layer1(driver)
    stage, = [stage for stage in record["stages"] if stage.startswith("l3.tts.")]
    assert record["stages"][stage]["state"] == "waiting" and record["state"] != "blocked"
    assert record["worker"]["detail"].startswith("这台机器上另一条配音还在跑") and driver.run_command.count["tts"] == {}
    assert not [title for title in driver.notifier().titles() if "失败" in title or "内存" in title], "it ends by itself: nobody is called"
    record = driver.advance(NAME)
    assert record["stages"][stage]["state"] == "done" and record["stages"]["wait.tracks"]["state"] == "waiting"


def test_hearing_only_the_changes_counts_only_when_the_earlier_version_was_heard_properly(make, tmp_path):
    driver = to_track_reviews(make)
    approve_track(driver, "ko", verdict="changes_requested", mode="partial", key="k" * 20, issueIds=["s0001"], rows={"s0001": mark("有杂音", "audio")})
    driver.advance(NAME)
    gate = driver.store.descriptor(NAME, "l3.review.ko", REVIEWER)
    assert gate["revision"] == 2 and gate["data"]["previous"]["listeningMode"] == "partial"
    approve_track(driver, "ko", mode="changed_only", key="l" * 20)      # a page would not offer this; the driver does not take its word
    driver.advance(NAME)
    receipt = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "reviews" / "ko.json").read_text())
    assert receipt["reviewMode"] == "partial" and receipt["listening"]["mode"] == "changed_only"


def test_a_version_opened_again_gets_its_own_reminder(make, tmp_path, monkeypatch):
    driver = to_track_reviews(make)
    monkeypatch.setattr(weekly_auto.notices, "reminder_due", lambda kind, at, now, sent: kind == "track" and sent == 0)
    driver.advance(NAME)                                    # the first versions of all three have waited long enough
    approve_track(driver, "es", verdict="changes_requested", key="m" * 20, issueIds=["s0002"], rows={"s0002": mark("改成 otra", "translation")})
    record = driver.advance(NAME)
    record = driver.advance(NAME)
    reminders = [title for title in driver.notifier().titles() if title == "[同行] 还在等你 · 西班牙语音轨"]
    assert len(reminders) == 2 and record["reminders"]["l3.review.es"] == 1 and record["reminders"]["l3.review.es#r2"] == 1
