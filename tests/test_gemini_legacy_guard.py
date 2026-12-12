"""Offline checks for direct calls to the old ASR and word alignment tools."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from tongxing_production.source import whisperx_timeline as timeline

SFA = Path(__file__).resolve().parents[1] / "experiments" / "sentence-first-agent"
sys.path.insert(0, str(SFA))
import l1_anchor  # noqa: E402
import l1_transcribe  # noqa: E402


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.mark.parametrize("marker,value", [
    ("gemini.request.json", {}),
    ("gemini.receipt.json", {}),
    ("gemini.raw.json", {}),
    ("candidate/anchor-manifest.json", {"input": {"gemini": {}}}),
    ("english-source.json", {"transcript": {"model": "gemini-transcribe-1"}}),
])
@pytest.mark.parametrize("run", [l1_transcribe.run_text, l1_transcribe.run_timing])
def test_legacy_paid_pass_cannot_run_even_with_force(tmp_path, monkeypatch, marker, value, run):
    write(tmp_path / marker, value)
    monkeypatch.setattr(l1_transcribe, "client", lambda: pytest.fail("created a paid client"))
    args = l1_transcribe.build_parser().parse_args(["--audio", "unused", "--out", str(tmp_path),
                                                   "--prompt", "unused", "--force"])
    with pytest.raises(SystemExit, match="weekly_auto.py"):
        run(args)
    assert json.loads((tmp_path / marker).read_text()) == value


def test_direct_scripts_respect_the_frozen_record_before_dispatch(tmp_path):
    out = tmp_path / "sentence-first-agent" / "sample-source" / "layer1"
    write(tmp_path / "weekly-auto/sample/production.json", {"transcriptionRoute": "gemini-transcribe-1"})
    for script, args in [
        ("l1_transcribe.py", ["--audio", "unused", "--out", str(out), "--prompt-file", "unused"]),
        ("l1_transcribe.py", ["--audio", str(out.parent / "source/source.wav"), "--out", str(tmp_path / "elsewhere"), "--prompt", "test"]),
        ("l1_cohere.py", ["--audio", "unused", "--out", str(out / "raw-cohere.json"), "--runtime-python", "unused"]),
        ("l1_whisperx.py", ["--audio", "unused", "--out", str(tmp_path / "alternate.json"), "--runtime-python", "unused",
                             "--words-out", str(out / "words.json"), "--adapter", "unused", "--raw-whisper", "unused"]),
        ("l1_anchor.py", ["build", "--media", "unused", "--raw", "unused", "--out", str(out / "candidate"),
                          "--source-url", "unused", "--date", "2026-12-13", "--speaker-source", "unused"]),
    ]:
        result = subprocess.run([sys.executable, "-S", str(SFA / script), *args], cwd=tmp_path,
                                env={}, capture_output=True, text=True)
        assert result.returncode == 1 and "weekly_auto.py" in result.stderr, result.stderr
    assert not out.exists()


def test_native_manifest_refuses_both_realign_steps_and_anchor_mode(tmp_path):
    manifest = {"schemaVersion": timeline.ANCHOR_SCHEMA, "input": {"gemini": {}}}
    with pytest.raises(SystemExit, match="weekly_auto.py"):
        l1_anchor.realign_input(manifest)
    with pytest.raises(SystemExit, match="weekly_auto.py"):
        l1_anchor.realign_apply(manifest, {}, threshold=.3)
    path = tmp_path / "anchor-manifest.json"
    write(path, manifest)
    with pytest.raises(timeline.TimelineError, match="weekly_auto.py"):
        timeline._validate_anchor_manifest(path, tmp_path / "unused", None, None)


@pytest.mark.parametrize("source", [
    {"transcript": {"textModel": "gemini-transcribe-1"}},
    {"anchors": {"input": {"timingKind": "gemini_native_word_offsets"}}},
])
def test_native_english_package_is_not_a_forced_alignment_parent(tmp_path, source):
    package = {**source, "schemaVersion": timeline.PACKAGE_SCHEMA, "translationEligible": True,
               "review": {"humanApproval": True}}
    with pytest.raises(timeline.TimelineError, match="weekly_auto.py"):
        timeline._validate_parent(tmp_path / "english-source.json", package, None)
