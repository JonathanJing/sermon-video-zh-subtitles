"""Offline single-model Layer 1 contracts. No media, credentials or network required."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import wave

import pytest

from tongxing_production.source import gemini_layer1 as layer


def part(text, *tokens, start=0):
    return {"text": text, "audioTranscription": {"text": text, "words": [
        {"word": word, "startOffset": f"{(start+i)/5}s", "endOffset": f"{(start+i+1)/5}s"}
        for i, word in enumerate(tokens)]}}


def response(*parts):
    return {"modelVersion": layer.MODEL, "candidates": [{"finishReason": "STOP", "content": {"parts": list(parts)}}]}


def test_clause_boundaries_preserve_original_characters_and_ownership():
    payload = response(part('“Dr. A.A. Smith', '“Dr.', 'A.A.', 'Smith'),
                       part('read Rev. 3:16?” Yes!', 'read', 'Rev.', '3:', '16?”', 'Yes!', start=3))
    text, words = layer.parse_response(payload, 32000)
    rows = layer._units(words, [0.] * 200)
    assert [r["english"] for r in rows] == ['“Dr. A.A. Smith read Rev. 3:16?”', 'Yes!']
    assert text == ' '.join(r["english"] for r in rows)
    assert len({w["wordId"] for u in rows for w in u["words"]}) == len(words) == 8
    assert rows[0]["end"] == rows[1]["start"]
    assert words[3]["wordId"] == "p1-w0"


@pytest.mark.parametrize("bad", ["noOffset", "zero", "overlap", "missing", "extra", "empty", "truncated",
                                  "wrongModel", "conflict", "multiple", "outside", "submillisecond"])
def test_unusable_response_blocks_build(bad):
    a = part("Start now?", "Start", "now?")
    b = part("End.", "End.", start=2)
    data = response(a, b)
    word = a["audioTranscription"]["words"][0]
    if bad == "noOffset":
        del word["startOffset"]
    elif bad == "zero":
        word["endOffset"] = "0s"
    elif bad == "overlap":
        b["audioTranscription"]["words"][0]["startOffset"] = "0.399s"
    elif bad == "missing":
        word["word"] = "star"
    elif bad == "extra":
        a["audioTranscription"]["words"].pop()
    elif bad == "empty":
        data["candidates"][0]["content"]["parts"] = []
    elif bad == "truncated":
        data["candidates"][0]["finishReason"] = "MAX_TOKENS"
    elif bad == "wrongModel":
        data["modelVersion"] = "unknown"
    elif bad == "conflict":
        a["text"] = "Start now."
    elif bad == "multiple":
        data["candidates"] *= 2
    elif bad == "outside":
        b["audioTranscription"]["words"][0]["endOffset"] = "1.01s"
    elif bad == "submillisecond":
        word["endOffset"] = "0.0001s"
    with pytest.raises(ValueError):
        layer.parse_response(data, 16000)


def test_tail_requires_sustained_silence_and_keeps_raw():
    w = {"start": 0., "end": .8, "rawEnd": .8}
    assert layer._tail([600.] * 24 + [0.] * 56, w, 80.) == (.32, "gemini_large_trim")
    assert layer._tail([600.] * 66 + [0.] * 14, w, 80.)[0] == .8
    assert layer._tail([0.] * 80, w, 80.)[0] == .8
    assert w["rawEnd"] == .8


def test_neighbor_onset_does_not_override_a_final_isolated_sound():
    word = {"start": 0., "end": .8, "rawEnd": .8}
    levels = [500.] * 30 + [0.] * 46 + [300.] * 4
    assert layer._tail(levels + [0.] * 10, word, 60, at_boundary=True)[0] == .8
    assert layer._tail(levels + [300.] * 10, word, 60, at_boundary=True)[0] == .38


def test_continuous_tail_needs_both_sides_and_never_enters_next_word():
    word = {"end": .5, "rawEnd": .5}
    layer._continuous_tail(word, .7, [0.] * 50 + [100.] * 50, 60.)
    assert word["end"] == .5
    layer._continuous_tail(word, .7, [100.] * 100, 60.)
    assert word == {"end": .66, "rawEnd": .5, "extendedTail": True}
    word.update(end=.5)
    layer._continuous_tail(word, 1.5, [100.] * 150, 60.)
    assert word["end"] == .8


def test_long_split_needs_real_evidence():
    rows = [{"start": i, "end": i+1, "rawEnd": i+1, "before": " ", "text": "word"} for i in range(18)]
    assert layer._cuts(rows, [100.] * 1800, 30) == [(18, "end_of_audio")]
    rows[8]["text"] = "word,"
    assert layer._cuts(rows, [100.] * 1800, 30) == [(9, "clause_punctuation"), (18, "end_of_audio")]


@pytest.fixture
def inputs(tmp_path):
    wav = tmp_path / "source.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(b"\0" * 32000)
    raw = tmp_path / "gemini.raw.json"
    layer.write_json(raw, response(part("No, not here. Next?", "No,", "not", "here.", "Next?")))
    source_url = "https://example.invalid/test"
    request = {"model": layer.MODEL, "temperature": 0, "audioTranscriptionConfig": {"wordTimestamp": True}}
    receipt = tmp_path / "gemini.replay.json"
    layer.write_json(receipt, {"schemaVersion": layer.REPLAY, "request": request, "model": layer.MODEL,
        "modelVersion": layer.MODEL, "requestSha256": layer.json_hash(request),
        "audioSha256": layer.file_hash(wav), "responseSha256": layer.file_hash(raw),
        "source": {"sourceId": "test", "date": "2026-11-08", "mediaSha256": "e" * 64,
                   "windowStart": 4., "windowEnd": 5., "mediaDurationSeconds": 12.,
                   "sourceUrlHash": sha256(source_url.encode()).hexdigest()}})
    return dict(wav=wav, receipt=receipt, source_url=source_url, raw=raw, out=tmp_path / "candidate")


def test_replay_is_window_relative_and_not_an_approval(inputs):
    summary = layer.build_candidate(**inputs)
    assert summary["replay"] and summary["units"] == 2
    m = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    assert m["input"]["gemini"]["windowStart"] == 4 and m["sourceUnits"][0]["start"] == 0
    assert m["humanReview"]["humanApproval"] is False and m["releaseEligible"] is False
    assert "gemini_negation" in layer.boundary_hints(m)["units"]["u0001"]
    assert layer.validate_response_binding(m, inputs["raw"]) == "No, not here. Next?"
    revised = deepcopy(m)
    unit = revised["sourceUnits"][0]
    layer.revise_words(unit, "No, not there!")
    layer.validate_response_binding(revised, inputs["raw"])
    assert unit["words"][-1]["originalText"] == "here."
    with pytest.raises(ValueError):
        layer.revise_words(unit, "No, there!")
    with pytest.raises(ValueError):
        layer.revise_words(unit, "not No there!")
    with pytest.raises(ValueError):
        unit["words"][-1]["originalText"] = "changed"
        layer.validate_response_binding(revised, inputs["raw"])


@pytest.mark.parametrize("field", ["audioSha256", "requestSha256", "responseSha256", "windowEnd", "sourceUrlHash"])
def test_replay_refuses_changed_inputs(inputs, field):
    value = json.loads(inputs["receipt"].read_bytes())
    if field in value:
        value[field] = "a" * 64
    else:
        value["source"][field] = 6 if field == "windowEnd" else "c" * 64
    layer.write_json(inputs["receipt"], value)
    with pytest.raises(ValueError):
        layer.build_candidate(**inputs)
    assert not inputs["out"].exists()


@pytest.mark.parametrize("change", ["duplicate", "earlyEnd", "pause", "lateWord", "dropped", "reordered"])
def test_unit_checks(inputs, change):
    layer.build_candidate(**inputs)
    m = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    u = m["sourceUnits"][0]
    if change == "duplicate":
        u["sourceWordIds"][0] = u["words"][0]["wordId"] = u["words"][1]["wordId"]
    elif change == "earlyEnd":
        u["end"] -= .2
    elif change == "pause":
        u["boundary"]["pauseAfterSeconds"] += .1
    elif change == "lateWord":
        u["words"][0]["end"] += .01
    elif change == "dropped":
        m["input"]["gemini"]["droppedWordIds"] = ["p0-w0"]
    else:
        m["sourceUnits"].reverse()
    with pytest.raises(ValueError):
        layer.validate_manifest(m)


def test_split_accounts_for_continuous_tail_without_changing_raw_words():
    words = [{"start": i, "end": i+1, "rawEnd": i+1, "before": " ", "text": "word"} for i in range(13)]
    words[5]["text"] = "word,"
    words[11].update(text="end.", end=11.90, rawEnd=11.90)
    words[12]["start"] = 12.3
    assert layer._cuts(words, [120.] * 1300, 20.) == [
        (6, "clause_punctuation"), (12, "punctuation"), (13, "end_of_audio")]
    assert words[11]["end"] == 11.9 and "extendedTail" not in words[11]
    assert layer._cuts(words, [0.] * 1300, 20.)[0] == (12, "punctuation")


def test_pause_before_sustained_onset_flagged_not_silently_trimmed():
    word = {"start": 0., "end": .8, "rawEnd": .8}
    levels = [500.] * 30 + [0.] * 34 + [300.] * 26
    assert layer._tail(levels, word, 60, at_boundary=True) == (.38, "gemini_large_trim")
    assert layer._tail(levels, word, 60)[0] == .8
