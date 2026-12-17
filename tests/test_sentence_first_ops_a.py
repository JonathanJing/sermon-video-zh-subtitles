"""A-group fixes from the 2026-12-08 three-speaker podcast run.

Each test stands for a mistake that actually cost time that day:

  run path      prepare_clip.py --run <bare name> wrote a whole run into the repository root
  speaker name  --only-speaker was given the Registry speakerId and every row was filtered out
  host load     three unrelated processes held the CPU and the render ran at 0.85x realtime
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import prepare_clip as P  # noqa: E402
import render_lock as R  # noqa: E402
import run_paths  # noqa: E402
import tts_sentences as T  # noqa: E402


def test_run_paths_resolves_a_bare_name_under_the_artifact_root():
    resolved = run_paths.resolve_run("20261206-christmas-podcast-zh")
    assert resolved == run_paths.ARTIFACT_ROOT / "20261206-christmas-podcast-zh"


def test_run_paths_accepts_a_repo_relative_path():
    value = "artifacts/sentence-first-agent/20261206-christmas-podcast-zh"
    assert run_paths.resolve_run(value) == run_paths.ARTIFACT_ROOT / "20261206-christmas-podcast-zh"


def test_run_paths_accepts_an_absolute_path_inside_the_root(tmp_path):
    inside = run_paths.ARTIFACT_ROOT / "example-run"
    assert run_paths.resolve_run(str(inside)) == inside.resolve()


def test_run_paths_refuses_a_path_outside_the_root():
    with pytest.raises(run_paths.RunPathError):
        run_paths.resolve_run("/tmp/not-a-run")


def test_prepare_clip_shares_the_same_rule():
    assert P.run_directory("demo-run") == run_paths.ARTIFACT_ROOT / "demo-run"
    with pytest.raises(SystemExit) as caught:
        P.run_directory("/tmp/not-a-run")
    assert "artifacts/sentence-first-agent/" in str(caught.value)


ROWS = [
    {"id": "s0001", "speaker": "eric_pilot", "speakerId": "eric_geiger"},
    {"id": "s0002", "speaker": "john_thomas", "speakerId": "john_thomas"},
    {"id": "s0003", "speaker": "esther_chung", "speakerId": "esther_chung"},
]


def test_filter_by_speaker_accepts_the_registry_id():
    assert [r["id"] for r in T.filter_by_speaker(ROWS, "eric_geiger")] == ["s0001"]


def test_filter_by_speaker_accepts_the_speech_key():
    assert [r["id"] for r in T.filter_by_speaker(ROWS, "eric_pilot")] == ["s0001"]


def test_filter_by_speaker_without_a_filter_keeps_everything():
    assert T.filter_by_speaker(ROWS, None) == ROWS


def test_filter_by_speaker_lists_both_names_when_nothing_matches():
    with pytest.raises(SystemExit) as caught:
        T.filter_by_speaker(ROWS, "eric")
    message = str(caught.value)
    assert "eric_geiger -> eric_pilot" in message
    assert "john_thomas -> john_thomas" in message


def test_heavy_processes_reports_the_top_consumers(monkeypatch):
    listing = " 104.2 /Applications/DeepSeek Harness.app/Helper (Renderer)\n" \
              "  78.1 /Library/Audinate/dvsd\n" \
              "   3.0 /usr/libexec/someone-quiet\n"
    monkeypatch.setattr(R.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(stdout=listing))
    rows = R.heavy_processes(threshold=25.0)
    assert [name for name, _ in rows] == ["Helper (Renderer)", "dvsd"]


def test_heavy_processes_survives_a_missing_ps(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("ps missing")
    monkeypatch.setattr(R.subprocess, "run", boom)
    assert R.heavy_processes() == []
    assert R.load_warning() is None


def test_load_warning_names_the_consumer(monkeypatch):
    monkeypatch.setattr(R, "heavy_processes", lambda *a, **k: [("dvsd", 78.1)])
    warning = R.load_warning()
    assert warning is not None
    assert "dvsd 78%" in warning and "CPU" in warning
