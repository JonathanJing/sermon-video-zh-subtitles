"""Local Cohere timing pass for the weekly pipeline."""
from __future__ import annotations

import pytest

from tests import experiment_modules


def word(text: str, start: float, end: float) -> dict:
    return {"word": text, "start": start, "end": end}


def test_group_segments_splits_on_gap_and_length():
    mod = experiment_modules.load("experiments/sentence-first-agent/l1_cohere.py")
    words = [word("a", 0.0, 0.5), word("b", 0.6, 1.0), word("c", 3.0, 3.4), word("d", 3.5, 3.9)]
    segments = mod.group_segments(words, max_seconds=30.0, gap_seconds=1.2)
    assert [segment["text"] for segment in segments] == ["a b", "c d"]
    long = [word(str(i), i * 10.0, i * 10.0 + 1.0) for i in range(4)]
    assert len(mod.group_segments(long, max_seconds=15.0, gap_seconds=1.2)) == 4


def test_raw_from_tool_keeps_words_and_rejects_bad_time():
    mod = experiment_modules.load("experiments/sentence-first-agent/l1_cohere.py")
    payload = {"schemaVersion": "sermon-cohere-asr-v1", "text": "hello world",
               "words": [word("hello", 0.0, 0.4), word("world", 0.5, 0.9)],
               "model": {"modelId": "CohereLabs/cohere-transcribe-2.0"},
               "elapsedSeconds": 3.2}
    raw = mod.raw_from_tool(payload, max_seconds=30.0, gap_seconds=1.2)
    assert raw["words"] == [{"word": "hello", "start": 0.0, "end": 0.4},
                            {"word": "world", "start": 0.5, "end": 0.9}]
    assert raw["segments"][0]["text"] == "hello world"
    assert raw["model"]["modelId"].startswith("CohereLabs/")
    bad = {"schemaVersion": "sermon-cohere-asr-v1", "text": "x",
           "words": [word("x", 1.0, 0.5)]}
    with pytest.raises(SystemExit):
        mod.raw_from_tool(bad, max_seconds=30.0, gap_seconds=1.2)
