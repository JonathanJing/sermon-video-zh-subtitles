"""Unit tests for preview encoder selection and the no-video fallback (``finish_run.py``)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import pytest

HERE = Path(__file__).resolve().parents[1]
EXPERIMENTS = HERE / "experiments" / "sentence-first-agent"


def load(name: str):
    if name in sys.modules:
        return sys.modules[name]
    sys.path.insert(0, str(EXPERIMENTS))  # finish_run imports runlog from its own directory
    spec = importlib.util.spec_from_file_location(name, EXPERIMENTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    sys.modules[name] = module
    return module


def test_auto_prefers_hardware_on_macos_and_fast_elsewhere():
    mod = load("finish_run")
    assert mod.choose_preview_encoder("auto", "darwin", True) == "hardware"
    assert mod.choose_preview_encoder("auto", "darwin", False) == "fast"
    assert mod.choose_preview_encoder("auto", "linux", True) == "fast"
    assert mod.choose_preview_encoder("quality", "darwin", True) == "quality"
    assert mod.choose_preview_encoder("fast", "linux", True) == "fast"
    assert mod.choose_preview_encoder("hardware", "linux", True) == "hardware"


def test_encoder_flags_keep_the_historical_quality_path():
    mod = load("finish_run")
    assert mod.PREVIEW_ENCODER_FLAGS["quality"] == ["-c:v", "libx264", "-preset", "veryfast", "-crf", "30"]
    assert mod.PREVIEW_ENCODER_FLAGS["fast"][2:] == ["-preset", "ultrafast", "-crf", "30"]
    assert mod.PREVIEW_ENCODER_FLAGS["hardware"][:2] == ["-c:v", "h264_videotoolbox"]


def test_build_preview_falls_back_to_quality_when_the_hardware_file_has_no_video(tmp_path, monkeypatch):
    mod = load("finish_run")
    run = tmp_path
    (run / "dub.mp4").write_bytes(b"not a real video")
    calls = []

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return Result()

    seen = {"count": 0}

    def fake_has_video(path):
        seen["count"] += 1
        return seen["count"] > 1  # the first (hardware) attempt reports no video stream

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod, "preview_has_video", fake_has_video)
    encoder = mod.build_preview(run, "hardware")
    assert encoder == "quality"
    assert len(calls) == 2
    assert "h264_videotoolbox" in calls[0]
    assert "-preset" in calls[1] and "veryfast" in calls[1]


def write_audio(path, sample=b"\x00\x01", frames=24_000):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 24_000, 0, "NONE", "not compressed"))
        wav.writeframes(sample * frames)


def write_clip(run, source):
    (run / "clip.json").write_text(json.dumps({"media": str(source), "mediaStart": 0, "mediaEnd": 2}))


@pytest.fixture
def merged_track(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic video")
    write_clip(tmp_path, source)
    write_audio(tmp_path / "track.wav")
    (tmp_path / "schedule.json").write_text(json.dumps({"summary": {"placed": 1, "trackSeconds": 1.0}}))
    return tmp_path


def test_failed_preview_keeps_unfinished_videos_out_of_the_run(merged_track, monkeypatch):
    mod = load("finish_run")

    def fail_encode(dub, preview, _mode):
        preview.write_bytes(b"partial preview")
        raise subprocess.CalledProcessError(1, "ffmpeg")

    monkeypatch.setattr(mod, "mux_dub", lambda clip, track, out: out.write_bytes(b"synthetic dub"))
    monkeypatch.setattr(mod, "require_complete_video", lambda path: None)
    monkeypatch.setattr(mod, "encode_preview", fail_encode)
    assert mod.main(["--run", str(merged_track), "--video-only"]) == 1
    assert not any((merged_track / name).exists() for name in (*mod.VIDEO_FILES, mod.VIDEO_RECEIPT))
    assert "l3.preview\t" in (merged_track / "timings.tsv").read_text()
    assert not (merged_track / "outcome.json").exists()


def test_video_only_stops_before_encoding_if_the_track_was_partially_written(merged_track, monkeypatch):
    mod = load("finish_run")
    track = merged_track / "track.wav"
    with track.open("r+b") as wav:
        wav.truncate(track.stat().st_size - 100)

    def unexpected_encode(*args):
        pytest.fail("preview attempted to use a partial track")

    monkeypatch.setattr(mod, "mux_dub", unexpected_encode)
    assert mod.main(["--run", str(merged_track), "--video-only"]) == 1
    assert not (merged_track / mod.VIDEO_RECEIPT).exists()


def test_interrupted_install_reconciles_both_output_hashes_before_reuse(merged_track, monkeypatch):
    mod = load("finish_run")
    generated = []

    def mux(clip, track, out):
        generated.append(out)
        out.write_bytes(b"mux:" + track.read_bytes())

    def encode(dub, out, mode):
        out.write_bytes(b"preview:" + dub.read_bytes())
        return mode

    monkeypatch.setattr(mod, "mux_dub", mux)
    monkeypatch.setattr(mod, "require_complete_video", lambda path: None)
    monkeypatch.setattr(mod, "encode_preview", encode)
    run = merged_track
    mode = "fast"
    before = mod.finish_video(run, mode)
    assert not before["reused"]
    assert mod.finish_video(run, mode)["reused"]
    assert len(generated) == 1

    replace = mod.os.replace

    def interrupt_second_file(src, dst):
        if dst == run / mod.VIDEO_FILES[1]:
            raise OSError("interrupted at the second output")
        return replace(src, dst)

    write_audio(run / "track.wav", sample=b"\x00\x02")
    with monkeypatch.context() as patch:
        patch.setattr(mod.os, "replace", interrupt_second_file)
        with pytest.raises(OSError, match="second output"):
            mod.finish_video(run, mode)
    assert mod.sha256_file(run / mod.VIDEO_FILES[0]) != before["outputs"][mod.VIDEO_FILES[0]]
    assert json.loads((run / mod.VIDEO_RECEIPT).read_text())["outputs"] == before["outputs"]
    recovered = mod.finish_video(run, mode)
    assert not recovered["reused"] and len(generated) == 3
    assert recovered["inputs"]["trackSha256"] == mod.sha256_file(run / "track.wav")
    assert recovered["outputs"] == {name: mod.sha256_file(run / name) for name in mod.VIDEO_FILES}


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires local FFmpeg")
def test_video_only_encodes_both_media_streams_without_touching_audio(tmp_path):
    mod = load("finish_run")
    source = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=720x404:rate=12",
                    "-t", "2", "-c:v", "mpeg4", str(source)], check=True)
    write_clip(tmp_path, source)
    tts = tmp_path / "tts"
    tts.mkdir()
    write_audio(tts / "s0001.wav")
    (tmp_path / "sentences.jsonl").write_text('{"id":"s0001","start":0,"end":1,"english":"Example"}\n')
    (tmp_path / "translations.jsonl").write_text('{"id":"s0001","target":"示例"}\n')
    (tmp_path / "review.json").write_text('{"locale":"zh-Hans","speaker":"narrator"}')
    args = ["--run", str(tmp_path)]
    audio_args = ["--no-trim-silence", "--no-speed-fit"]
    assert mod.main([*args, "--no-video", *audio_args]) == 0
    audio_artifacts = ["track.wav", "schedule.json", "review.mp3", "review-player.html", "outcome.json"]
    before = {name: mod.file_version(tmp_path / name) for name in audio_artifacts}
    assert not any((tmp_path / name).exists() for name in (*mod.VIDEO_FILES, mod.VIDEO_RECEIPT))

    preview_args = ["--preview-encoder", "fast"]
    assert mod.main([*args, "--video-only", *preview_args]) == 0
    assert {name: mod.file_version(tmp_path / name) for name in audio_artifacts} == before
    receipt = json.loads((tmp_path / mod.VIDEO_RECEIPT).read_text())
    assert receipt["inputs"]["sourceSha256"] == mod.sha256_file(source)
    assert receipt["outputs"] == {name: mod.sha256_file(tmp_path / name) for name in mod.VIDEO_FILES}
    for name in mod.VIDEO_FILES:
        mod.require_complete_video(tmp_path / name)
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                           "-of", "csv=p=0", str(tmp_path / mod.VIDEO_FILES[1])], check=True, capture_output=True, text=True)
    assert info.stdout.strip() == "640"
    video_before = {name: mod.file_version(tmp_path / name) for name in mod.VIDEO_FILES}
    assert mod.main([*args, "--video-only", *preview_args]) == 0
    assert {name: mod.file_version(tmp_path / name) for name in mod.VIDEO_FILES} == video_before

    for name in (*mod.VIDEO_FILES, mod.VIDEO_RECEIPT):
        (tmp_path / name).unlink()
    assert mod.main([*args, *audio_args, *preview_args]) == 0  # manual / podcast default still encodes both videos
    assert all((tmp_path / name).is_file() for name in mod.VIDEO_FILES)
