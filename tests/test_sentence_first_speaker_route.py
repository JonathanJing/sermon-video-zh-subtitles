"""Speaker route producer: pitch evidence, label assignment, sentence attribution.

The 2026-12-08 podcast had a third speaker with no reference audio. Her labels were identified by
median pitch and by a human looking at samples, and nothing recorded how. These tests pin the
producer that replaced that improvisation.
"""

import json
import math
import struct
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import speaker_route as S  # noqa: E402


def write_tone(path: Path, hertz: float, seconds: float = 2.0, rate: int = 16000):
    frames = int(rate * seconds)
    data = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * hertz * i / rate)))
                    for i in range(frames))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data)
    return path


def test_pitch_estimator_tracks_a_sine():
    for hertz in (98.0, 160.0, 220.0):
        samples = [0.4 * math.sin(2 * math.pi * hertz * i / 16000) for i in range(16000 * 2)]
        measured = S.median_pitch(samples)
        assert measured is not None
        assert abs(measured - hertz) <= 3.0, (hertz, measured)


def test_pitch_estimator_ignores_silence():
    assert S.median_pitch([0.0] * 32000) is None
    assert S.median_pitch([0.0] * 10) is None


SEGMENTS = {
    "segments": [
        {"start_time": 0.0, "end_time": 4.0, "speaker_id": "Eric Geiger"},
        {"start_time": 4.0, "end_time": 8.0, "speaker_id": "A"},
        {"start_time": 8.0, "end_time": 12.0, "speaker_id": "D"},
    ]
}


def test_label_assignment_uses_the_nearest_anchor_and_reports_unmatched():
    measured = {"Eric Geiger": {"medianHz": 94.0, "segments": 1, "seconds": 4.0},
                "A": {"medianHz": 158.0, "segments": 1, "seconds": 4.0},
                "D": {"medianHz": 95.0, "segments": 1, "seconds": 4.0}}
    anchors = {"eric_geiger": 94.0, "john_thomas": 123.0}
    mapping, unassigned = S.assign_labels(measured, anchors, {"A": "esther_chung"}, 25.0, False)
    assert mapping == {"Eric Geiger": "eric_geiger", "A": "esther_chung", "D": "eric_geiger"}
    assert unassigned == []


def test_an_unmatched_label_refuses_to_continue():
    measured = {"X": {"medianHz": 300.0, "segments": 1, "seconds": 2.0}}
    try:
        S.assign_labels(measured, {"eric_geiger": 94.0}, {}, 25.0, False)
    except SystemExit as exc:
        assert "X (300.0 Hz)" in str(exc)
        assert "--label-id" in str(exc)
    else:
        raise AssertionError("an unmatched label must stop the route")


def test_unmatched_labels_can_be_left_out(tmp_path):
    measured = {"X": {"medianHz": 300.0, "segments": 1, "seconds": 2.0}}
    mapping, unassigned = S.assign_labels(measured, {"eric_geiger": 94.0}, {}, 25.0, True)
    assert mapping == {} and unassigned == ["X"]


def test_explicit_decision_beats_pitch():
    measured = {"D": {"medianHz": 94.0, "segments": 1, "seconds": 4.0}}
    mapping, _ = S.assign_labels(measured, {"eric_geiger": 94.0}, {"D": "john_thomas"}, 25.0, False)
    assert mapping == {"D": "john_thomas"}


def test_end_to_end_route_writes_a_receipt(tmp_path):
    media = write_tone(tmp_path / "media.wav", 94.0, seconds=12.0)
    # 94 Hz throughout, so every label measures to Eric's anchor.
    segments_path = tmp_path / "segments.json"
    segments_path.write_text(json.dumps(SEGMENTS), encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    (run / "clip.json").write_text(json.dumps({"mediaStart": 0.0}), encoding="utf-8")
    (run / "sentences.jsonl").write_text(
        "".join(json.dumps({"id": f"s{i:04d}", "english": f"line {i}",
                            "start": i * 4.0, "end": (i + 1) * 4.0, "pauseAfter": 0.0}) + "\n"
                for i in range(3)), encoding="utf-8")
    argv = sys.argv
    sys.argv = ["speaker_route.py", "--run", str(run), "--segments", str(segments_path),
                "--media", str(media), "--known", "eric_geiger=94.0",
                "--label-id", "A=esther_chung", "--label-id", "D=esther_chung",
                "--confirmed-by", "Jony", "--confirmed-at", "2026-12-08T12:00:00-08:00"]
    try:
        assert S.main() == 0
    finally:
        sys.argv = argv
    route = json.loads((run / "speaker-route.json").read_text(encoding="utf-8"))
    assert route["schemaVersion"] == "sentence-first-speaker-route-v1"
    assert route["status"] == "confirmed"
    assert route["mapping"] == {"Eric Geiger": "eric_geiger", "A": "esther_chung", "D": "esther_chung"}
    assert route["speakers"] == {"eric_geiger": 1, "esther_chung": 2}
    assert route["inputs"]["segmentsSha256"] == S.sha256(segments_path)
    assert len(route["labels"]) == 3
    rows = [json.loads(line) for line in (run / "sentences.jsonl").read_text().splitlines()]
    assert [row["speakerId"] for row in rows] == ["eric_geiger", "esther_chung", "esther_chung"]
