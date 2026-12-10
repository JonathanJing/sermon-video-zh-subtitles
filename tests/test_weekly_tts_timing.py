"""Offline calibration and lag-gate replay with synthesized fixture WAV bytes."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "experiments" / "sentence-first-agent"
sys.path[:0] = [str(ROOT / "tools" / "ops"), str(EXP)]
import opus_tasks
import speech_timing
from speed_fit_tts import plan_speed_fit
import tts_mlx
import weekly_tts_timing


PROFILE = {"schemaVersion": "weekly-tts-identity-v1", "backend": "mlx", "speakerId": "fixture_speaker",
           "speakerKey": "fixture", "sourceCheckpointSha256": "a" * 64, "modelSha256": "b" * 64,
           "seed": 7, "temperature": 0.7, "repetitionPenalty": 1.05, "maxTokens": 768,
           "streamingIntervalSeconds": 1.0}
RATE = 24000


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_rows(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def wav(path, seconds, *, silence=False):
    frames = round(seconds * RATE)
    active = b"\xff\x11" * frames
    if silence:
        active = bytes(2 * 4800) + b"\xff\x11" * (frames - 1680) + bytes(2 * 4800)
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(active)
    return len(active) // 2


def history(tmp_path, name, index, *, scale=1.21, count=48):
    run = tmp_path / name
    takes, raw = run / "tts", run / "tts-raw-before-trim"
    takes.mkdir(parents=True)
    raw.mkdir()
    settings = {key: PROFILE[key] for key in ("seed", "temperature", "repetitionPenalty",
                                             "maxTokens", "streamingIntervalSeconds")}
    manifest = {"schemaVersion": tts_mlx.SCHEMA, **settings, "mlx": weekly_tts_timing.tts_receive.PINS["mlx"],
                "mlxAudio": weekly_tts_timing.tts_receive.PINS["mlx-audio"], "sampleRate": RATE,
                "finishedAt": "2026-12-01T01:00:00Z", "sentencesRendered": count, "sentences": {},
                "speakers": {"fixture": {"sourceSha256": PROFILE["sourceCheckpointSha256"],
                                         "modelSha256": PROFILE["modelSha256"], "bits": 8, "voice": "fixture"}}}
    speech, sentences = [], []
    start = 0.0
    for i in range(count):
        sid = f"s{i+1:04d}"
        chars = 18 + i % 13
        spoken = "한" * (chars - 2) + chr(0xAC00 + index * 60 + i) + "글."
        estimate = round(chars / 6, 2)
        actual = estimate * scale + ((i + index) % 5 - 2) * 0.007
        row = {"id": sid, "spokenText": spoken, "language": "Korean", "speaker": "fixture",
               "hint": "", "budgetSeconds": estimate, "estimatedSeconds": estimate}
        speech.append(row)
        sentences.append({"id": sid, "start": round(start, 3), "end": round(start + estimate, 3), "english": "Fixture."})
        start += estimate
        # The raw backup alone contains the committed take. The active file has already been fit.
        path = raw / f"{sid}.wav"
        frames = wav(path, actual, silence=True)
        wav(takes / f"{sid}.wav", actual / 1.15)
        manifest["sentences"][sid] = {"seed": tts_mlx.stable_seed(7, sid), "inputSha256": tts_mlx.input_hash(row),
                                      "wavSha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                      "repairRound": None, "speaker": "fixture", "voice": "fixture",
                                      "modelSha256": PROFILE["modelSha256"]}
        if i % 2:
            manifest["sentences"][sid]["frames"] = frames
    write_rows(run / "speech.jsonl", speech)
    write_rows(run / "sentences.jsonl", sentences)
    write_json(takes / tts_mlx.MANIFEST, manifest)
    return run


def replay(source, destination, seconds_by_id):
    takes = destination / "tts"
    takes.mkdir(parents=True)
    rows = tts_mlx.read_rows(source / "sentences.jsonl")
    speed_rows = []
    for i, row in enumerate(rows):
        next_start = rows[i + 1]["start"] if i + 1 < len(rows) else row["end"]
        speed_rows.append({**row, "slotSeconds": next_start - row["start"]})
    plan, _ = plan_speed_fit(speed_rows, seconds_by_id, gap=0.05)
    factors = {row["id"]: row["factor"] for row in plan}
    for sid, value in seconds_by_id.items():
        wav(takes / f"{sid}.wav", value / factors.get(sid, 1))
    subprocess.run([sys.executable, str(EXP / "merge_track.py"), "--sentences", str(source / "sentences.jsonl"),
                    "--tts", str(takes), "--out", str(destination / "track.wav"),
                    "--schedule", str(destination / "schedule.json"), "--gap", "0.05"],
                   capture_output=True, text=True, check=True)
    checked = subprocess.run([sys.executable, str(EXP / "lag_loop.py"), "--run", str(destination), "--locale", "ko",
                              "--check-only", "--require-clean"], capture_output=True, text=True)
    assert checked.stdout, checked.stderr
    gate = json.loads(checked.stdout)["gate"]
    assert checked.returncode == (0 if gate["clean"] else 1)
    return gate


def test_frozen_profile_improves_an_independent_holdout_and_replays_the_existing_lag_gate(tmp_path):
    newest, train2, train1 = [history(tmp_path, f"week-{index}", index) for index in (3, 2, 1)]
    current = tmp_path / "current"
    current.mkdir()
    path, digest = weekly_tts_timing.freeze_profile(current, "ko", PROFILE, [newest, train2, train1])
    profile, _ = speech_timing.read_profile(path, "ko", expected_sha=digest)
    assert profile["method"] == "scale"
    assert profile["model"]["factor"] == pytest.approx(1.21, abs=0.005)
    validation = profile["validation"]
    assert (validation["trainingRows"], validation["trainingTracks"], validation["holdoutRows"]) == (96, 2, 48)
    assert validation["candidate"]["maeSeconds"] < 0.05 < validation["baseline"]["maeSeconds"]
    assert validation["candidate"]["missed"] < validation["baseline"]["missed"]
    assert validation["candidate"]["extra"] == 0
    assert weekly_tts_timing.freeze_profile(current, "ko", PROFILE, []) == (path, digest)
    with pytest.raises(ValueError, match="different render identity"):
        weekly_tts_timing.freeze_profile(current, "ko", {**PROFILE, "seed": 8}, [])
    with pytest.raises(ValueError, match="does not match this locale"):
        speech_timing.read_profile(path, "es")

    _, observed = weekly_tts_timing._samples_from_track(newest, "ko", profile["renderIdentity"])
    rows = tts_mlx.read_rows(newest / "speech.jsonl")
    assert len(rows) == len(observed)
    durations = {name: {} for name in ("observed", "baseline", "calibrated")}
    for row, sample in zip(rows, observed, strict=True):
        durations["observed"][row["id"]] = sample.actual
        durations["baseline"][row["id"]] = sample.estimate
        durations["calibrated"][row["id"]] = speech_timing.adjusted(sample.estimate, profile["model"])
    gates = {name: replay(newest, tmp_path / name, series) for name, series in durations.items()}
    assert gates["baseline"]["clean"] is True
    assert gates["calibrated"]["clean"] is gates["observed"]["clean"] is False
    assert abs(gates["calibrated"]["maxLag"] - gates["observed"]["maxLag"]) < 0.12
    print(json.dumps({"validation": validation, "gates": gates}, ensure_ascii=False))


def test_incomplete_wrong_settings_and_mutated_takes_are_not_calibration_evidence(tmp_path):
    history_run = history(tmp_path, "history", 1, count=22)
    active = tmp_path / "active"
    active.mkdir()
    manifest_path = history_run / "tts" / tts_mlx.MANIFEST
    manifest = json.loads(manifest_path.read_text())
    with (history_run / "tts-raw-before-trim" / "s0001.wav").open("ab") as handle:
        handle.write(b"changed")
    valid, rows = weekly_tts_timing._samples_from_track(history_run, "ko", weekly_tts_timing._identity(PROFILE))
    assert valid["samples"] == len(rows) == 21
    write_json(manifest_path, {**manifest, "pending": {"id": "s0001"}})
    assert weekly_tts_timing._samples_from_track(history_run, "ko", weekly_tts_timing._identity(PROFILE)) is None
    write_json(manifest_path, {**manifest, "temperature": 0.6})
    path, digest = weekly_tts_timing.freeze_profile(active, "ko", PROFILE, [history_run])
    profile, _ = speech_timing.read_profile(path, "ko", expected_sha=digest)
    assert profile["method"] == "default" and profile["sources"] == []
    write_json(manifest_path, manifest)
    assert weekly_tts_timing.freeze_profile(active, "ko", PROFILE, [history_run]) == (path, digest)
    assert weekly_tts_timing._samples_from_track(history_run, "es", weekly_tts_timing._identity(PROFILE)) is None


def test_selector_binds_the_frozen_profile_and_preserves_unsupported_estimates(tmp_path, monkeypatch):
    run = tmp_path / "active"
    run.mkdir()
    write_rows(run / "sentences.jsonl", [{"id": "s0001", "english": "First."}, {"id": "s0002", "english": "Second."}])
    write_rows(run / "translations.jsonl", [{"id": "s0001", "target": "한" * 24}, {"id": "s0002", "target": "글" * 24}])
    speech = [{"id": sid, "language": "Korean", "speaker": "fixture", "spokenText": char * 24,
               "estimatedSeconds": 4.0, "budgetSeconds": 4.0, "hint": hint}
              for sid, char, hint in (("s0001", "한", ""), ("s0002", "글", "altered delivery"))]
    write_rows(run / "speech.jsonl", speech)
    write_json(run / "review.json", {"revisions": {}})
    profile = {"schemaVersion": speech_timing.SCHEMA, "locale": "ko", "renderIdentity": PROFILE,
               "measurement": speech_timing.MEASUREMENT, "method": "scale",
               "model": {"factor": 1.2, "estimateRangeSeconds": [1, 8]}}
    path = run / weekly_tts_timing.PROFILE
    write_json(path, profile)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert not opus_tasks.select_rows(run, "estimate", margin=0.5)
    selected = opus_tasks.select_rows(run, "estimate", margin=0.5, timing_profile=profile)
    assert [(row["id"], row["dubSeconds"]) for row in selected] == [("s0001", 4.8)]
    monkeypatch.setattr(opus_tasks, "run_claude", lambda *args, **kwargs: {"exit": 0, "stderr": "", "tail": "", "seconds": 0})
    candidate = run / "candidate.json"
    args = ["rewrite", "--run", str(run), "--locale", "ko", "--mode", "colloquial", "--select", "estimate",
            "--margin", "0.5", "--stage-review", str(candidate), "--timing-profile", str(path),
            "--timing-profile-sha256", digest]
    assert opus_tasks.main(args) == 0
    data = json.loads(candidate.read_text())
    assert data["timingProfileSha256"] == digest and data["selectedIds"] == ["s0001"]
    write_json(path, {**profile, "model": {**profile["model"], "factor": 1.21}})
    with pytest.raises(ValueError, match="SHA-256 differs"):
        opus_tasks.main(args)
