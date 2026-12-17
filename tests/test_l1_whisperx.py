"""l1_whisperx.py: replace whisper-1 word times before the English review."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from weekly_auto_helpers import make_raw, write_wav  # noqa: E402

SCRIPT = ROOT / "experiments" / "sentence-first-agent" / "l1_whisperx.py"
ANCHOR = ROOT / "experiments" / "sentence-first-agent" / "l1_anchor.py"


def fake_adapter(root: Path, *, mismatch: bool = False) -> Path:
    path = root / "fake_adapter.py"
    path.write_text(f'''import argparse, json
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("--request", type=Path); p.add_argument("--out", type=Path)
p.add_argument("--device"); p.add_argument("--language")
a = p.parse_args()
request = json.loads(a.request.read_text())
chunks = []
for chunk in request["chunks"]:
    tokens = chunk["text"].split()
    if {mismatch!r}:
        tokens = tokens[:-1]
    words = []
    for index, token in enumerate(tokens):
        start = chunk["start"] + index * 0.1
        words.append({{"text": token, "start": round(start, 3), "end": round(start + 0.08, 3)}})
    chunks.append({{"id": chunk["id"], "start": chunk["start"], "end": chunk["end"], "words": words}})
a.out.write_text(json.dumps({{"schemaVersion": "sermon-whisperx-alignment-result-v1",
    "model": {{"whisperxVersion": "fake"}}, "elapsedSeconds": 0.01, "attemptCounts": {{"chunk_exact": len(chunks)}},
    "chunks": chunks}}))
''', encoding="utf-8")
    return path


def test_whisperx_raw_feeds_the_anchor_builder(tmp_path):
    raw = make_raw()
    raw_path = tmp_path / "raw-whisper.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    audio = tmp_path / "source.wav"
    write_wav(audio, raw["duration"])
    out = tmp_path / "raw-whisperx.json"
    words = tmp_path / "words.json"
    command = [sys.executable, str(SCRIPT), "--raw-whisper", str(raw_path), "--audio", str(audio),
               "--out", str(out), "--words-out", str(words), "--runtime-python", sys.executable,
               "--adapter", str(fake_adapter(tmp_path))]
    subprocess.run(command, check=True, capture_output=True, text=True)
    aligned = json.loads(out.read_text())
    assert aligned["timingQuality"] == "whisperx_wav2vec2_forced_alignment"
    assert len(aligned["words"]) == len(raw["words"])
    assert len(json.loads(words.read_text())) == len(raw["words"])
    anchor = tmp_path / "anchor"
    subprocess.run([sys.executable, str(ANCHOR), "build", "--raw", str(out),
                    "--media-sha256", "a" * 64, "--media-duration", repr(raw["duration"]),
                    "--out", str(anchor), "--source-url", "https://example.test/source",
                    "--date", "2026-11-22", "--speaker-source", "test",
                    "--timing-basis", "WhisperX test", "--timing-source", "raw-whisperx.json"],
                   check=True, capture_output=True, text=True)
    manifest = json.loads((anchor / "anchor-manifest.json").read_text())
    assert manifest["policy"]["timingBasis"] == "WhisperX test"
    assert manifest["input"]["source"] == "raw-whisperx.json"


def test_a_token_mismatch_stops_the_stage(tmp_path):
    raw = make_raw()
    raw_path = tmp_path / "raw-whisper.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    audio = tmp_path / "source.wav"
    write_wav(audio, raw["duration"])
    proc = subprocess.run([sys.executable, str(SCRIPT), "--raw-whisper", str(raw_path), "--audio", str(audio),
                           "--out", str(tmp_path / "raw-whisperx.json"),
                           "--runtime-python", sys.executable,
                           "--adapter", str(fake_adapter(tmp_path, mismatch=True))],
                          capture_output=True, text=True)
    assert proc.returncode != 0
    assert "token_sequence_mismatch" in (proc.stderr or "")


def load_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("l1_whisperx_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEGMENTS = [
    {"start": 0.5, "end": 2.0, "text": " One two."},
    {"start": 2.1, "end": 3.0, "text": " Three."},
    {"start": 9.0, "end": 10.0, "text": " Four five."},
]


def answer(chunks, times):
    """A WhisperX result: each chunk's words timed from ``times`` (token -> (start, end) or None)."""
    result = []
    for chunk in chunks:
        words = []
        for token in chunk["alignText"].split():
            span = times.get((chunk["id"], token), times.get(token))
            words.append({"text": token, "start": span[0] if span else None, "end": span[1] if span else None,
                          **({"score": 0.8} if span else {})})
        result.append({"id": chunk["id"], "words": words})
    return {"chunks": result}


def test_each_chunk_is_aligned_with_its_neighbours_and_keeps_only_its_own_words():
    module = load_module()
    chunks = module.add_context(module.build_chunks(SEGMENTS, target_seconds=1.0), SEGMENTS, duration=11.0)
    assert [chunk["alignText"] for chunk in chunks] == ["One two. Three.", "One two. Three.", "Four five."]
    assert chunks[1]["window"]["start"] < 2.1          # no longer starts at the whisper-1 segment boundary
    assert chunks[2]["window"]["start"] == 8.0          # 6 s gap: padding only, no context text
    times = {"One": (0.6, 0.9), "two.": (1.0, 1.9), "Three.": (1.95, 2.9), "Four": (9.1, 9.4), "five.": (9.5, 9.9),
             ("c0000", "Three."): None}             # an untimed context word is fine
    words, seams = module.validate(chunks, answer(chunks, times), 11.0)
    assert [word["text"] for word in words] == ["One", "two.", "Three.", "Four", "five."]
    assert words[2]["start"] == 1.95 and words[2]["score"] == 0.8
    assert seams == []


def test_a_small_seam_overlap_is_split_and_a_large_one_stops():
    module = load_module()
    chunks = module.add_context(module.build_chunks(SEGMENTS, target_seconds=1.0), SEGMENTS, duration=11.0)
    base = {"One": (0.6, 0.9), "two.": (1.0, 2.0), "Three.": (2.1, 2.9), "Four": (9.1, 9.4), "five.": (9.5, 9.9)}
    words, seams = module.validate(chunks, answer(chunks, {**base, ("c0001", "Three."): (1.9, 2.9)}), 11.0)
    assert words[1]["end"] == words[2]["start"] == 1.95
    assert seams and seams[0]["chunkId"] == "c0001"
    with pytest.raises(module.AlignmentError, match="overlap"):
        module.validate(chunks, answer(chunks, {**base, ("c0001", "Three."): (1.5, 2.9)}), 11.0)
    with pytest.raises(module.AlignmentError, match="invalid aligned word"):
        module.validate(chunks, answer(chunks, {**base, ("c0001", "Three."): None}), 11.0)


def test_the_request_and_output_record_the_window_policy(tmp_path):
    raw = make_raw()
    raw_path = tmp_path / "raw-whisper.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    audio = tmp_path / "source.wav"
    write_wav(audio, raw["duration"])
    out = tmp_path / "raw-whisperx.json"
    subprocess.run([sys.executable, str(SCRIPT), "--raw-whisper", str(raw_path), "--audio", str(audio),
                    "--out", str(out), "--runtime-python", sys.executable, "--adapter", str(fake_adapter(tmp_path)),
                    "--target-seconds", "1"], check=True, capture_output=True, text=True)
    request = json.loads((tmp_path / "whisperx-request.json").read_text())
    assert request["alignmentWindow"]["contextSegments"] == 1
    assert any(chunk["context"]["tokensBefore"] for chunk in request["chunks"])
    aligned = json.loads(out.read_text())
    assert aligned["whisperx"]["alignmentWindow"]["contextPadSeconds"] == 1.0
    assert len(aligned["words"]) == len(raw["words"])
