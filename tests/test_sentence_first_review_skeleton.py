"""sfa start: the review.json shell that build_speech.py needs.

On 2026-12-08 only the primary locale had a hand-written review.json, so the Korean and Spanish
audits failed on the missing file before doing any work. The shell is derived from the Registry,
never invented.
"""

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import sfa  # noqa: E402


def write_run(tmp_path: Path, speaker_ids: list[str]) -> Path:
    run = tmp_path / "run"
    run.mkdir()
    (run / "sentences.jsonl").write_text(
        "".join(json.dumps({"id": f"s{i:04d}", "english": "x", "start": 0.0, "end": 1.0,
                            "speakerId": speaker_id}) + "\n"
                for i, speaker_id in enumerate(speaker_ids)), encoding="utf-8")
    return run


def write_registry(tmp_path: Path, pairs: dict[str, str]) -> Path:
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"schemaVersion": "sermon-speaker-voice-registry-v1",
                                "speakers": [{"speakerId": key, "speakerKey": value}
                                             for key, value in pairs.items()]}), encoding="utf-8")
    return path


def test_shell_maps_ids_to_the_registry_keys(tmp_path):
    run = write_run(tmp_path, ["eric_geiger", "esther_chung"])
    registry = write_registry(tmp_path, {"eric_geiger": "eric_pilot", "esther_chung": "esther_chung"})
    result = sfa.review_skeleton(run, registry=registry)
    assert result["action"] == "write"
    shell = json.loads((run / "review.json").read_text(encoding="utf-8"))
    assert shell["speakers"] == {"eric_geiger": "eric_pilot", "esther_chung": "esther_chung"}
    assert shell["revisions"] == {} and shell["notes"] == {}


def test_an_existing_review_file_is_kept(tmp_path):
    run = write_run(tmp_path, ["eric_geiger"])
    (run / "review.json").write_text('{"speakers": {"eric_geiger": "eric_pilot"}}', encoding="utf-8")
    registry = write_registry(tmp_path, {"eric_geiger": "eric_pilot"})
    result = sfa.review_skeleton(run, registry=registry)
    assert result["action"] == "keep"
    assert json.loads((run / "review.json").read_text())["speakers"] == {"eric_geiger": "eric_pilot"}


def test_an_unknown_speaker_stops_the_step(tmp_path):
    run = write_run(tmp_path, ["nobody_registered"])
    registry = write_registry(tmp_path, {"eric_geiger": "eric_pilot"})
    with pytest.raises(sfa.SetupError) as caught:
        sfa.review_skeleton(run, registry=registry)
    assert "nobody_registered" in str(caught.value)


def test_runs_without_speakers_are_skipped(tmp_path):
    run = write_run(tmp_path, [None])
    registry = write_registry(tmp_path, {"eric_geiger": "eric_pilot"})
    result = sfa.review_skeleton(run, registry=registry)
    assert result["action"] == "skip"
    assert not (run / "review.json").exists()
