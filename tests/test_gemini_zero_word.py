"""Only one tightly bounded repeated annotation may enter a v6 review table."""
from __future__ import annotations

from hashlib import sha256
import json
import wave

import pytest

from tongxing_production.source import gemini_layer1 as layer


def part(text="Go or or stay.", start=0):
    edges = [start + delta for delta in (0, 200, 400, 400, 600)]
    words = [{"word": token, "startOffset": f"{edges[i]/1000}s", "endOffset": f"{edges[i+1]/1000}s"}
             for i, token in enumerate(text.split())]
    return {"audioTranscription": {"text": text, "words": words}}


def response(*parts):
    return {"modelVersion": layer.MODEL, "candidates": [{"finishReason": "STOP", "content": {"parts": list(parts)}}]}


@pytest.mark.parametrize("text", ["Go or and stay.", "Go or or", "Go 42 42 stay.", "Go or? or? Stay."])
def test_zero_word_requires_an_interior_lexical_repeat(text):
    with pytest.raises(ValueError):
        layer.parse_response(response(part(text)), 16000)


@pytest.mark.parametrize(("index", "key", "value"), [
    (1, "endOffset", "0.399s"), (3, "startOffset", "0.401s"),
    (2, "startOffset", "0.399999999s"), (2, "endOffset", "0.400000001s"),
    (1, "endOffset", "0.400000001s"), (3, "startOffset", "0.400000001s"),
])
def test_only_an_exact_point_with_contiguous_offsets_is_quarantined(index, key, value):
    item = part()
    item["audioTranscription"]["words"][index][key] = value
    with pytest.raises(ValueError):
        layer.parse_response(response(item), 16000)


def test_repeats_require_whole_tokens_and_a_single_occurrence_in_the_response():
    for spelling in ("Goor or stay.", "Go oror stay.", "Go or orstay."):
        item = part()
        item["audioTranscription"]["text"] = spelling
        with pytest.raises(ValueError):
            layer.parse_response(response(item), 16000)
    with pytest.raises(ValueError, match="multiple"):
        layer.parse_response(response(part(), part(start=600)), 32000)


@pytest.fixture
def quarantined(tmp_path):
    wav, raw = tmp_path / "source.wav", tmp_path / "gemini.raw.json"
    receipt, out = tmp_path / "gemini.replay.json", tmp_path / "candidate"
    with wave.open(str(wav), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(bytes(32000))
    layer.write_json(raw, response(part()))
    source_url = "https://example.invalid/test"
    request = {"model": layer.MODEL, "temperature": 0, "audioTranscriptionConfig": {"wordTimestamp": True}}
    layer.write_json(receipt, {"schemaVersion": layer.REPLAY, "request": request, "model": layer.MODEL,
        "modelVersion": layer.MODEL, "requestSha256": layer.json_hash(request),
        "audioSha256": layer.file_hash(wav), "responseSha256": layer.file_hash(raw),
        "source": {"sourceId": "test", "date": "2026-01-01", "mediaSha256": "e" * 64,
                   "windowStart": 0., "windowEnd": 1., "mediaDurationSeconds": 1.,
                   "sourceUrlHash": sha256(source_url.encode()).hexdigest()}})
    result = layer.build_candidate(wav=wav, raw=raw, receipt=receipt, out=out, source_url=source_url)
    assert result["zeroDurationRepeats"] == 1 and result["words"] == 4
    return json.loads((out / "anchor-manifest.json").read_bytes()), raw


def test_zero_repeat_is_losslessly_reviewable_but_never_approved(quarantined):
    manifest, raw = quarantined
    unit, = manifest["sourceUnits"]
    word = unit["words"][2]
    assert word["zeroDurationRepeat"] is True
    assert word["start"] == word["end"] == word["rawStart"] == word["rawEnd"] == .4
    assert manifest["input"]["gemini"]["zeroDurationRepeatWordId"] == word["wordId"] == "p0-w2"
    assert "gemini_zero_duration_repeat" in layer.boundary_hints(manifest)["units"]["u0001"]
    assert layer.validate_response_binding(manifest, raw, require_timed_words=False) == "Go or or stay."
    with pytest.raises(ValueError, match="manual review"):
        layer.validate_response_binding(manifest, raw)


@pytest.mark.parametrize("change", ["policy", "clear", "edit", "retime", "drop", "first", "last", "human", "release"])
def test_quarantine_cannot_be_silently_removed_or_used_as_a_boundary(quarantined, change):
    manifest, raw = quarantined
    unit, = manifest["sourceUnits"]
    word = unit["words"][2]
    if change == "policy":
        manifest["policy"]["unitPolicy"] = "gemini-verbatim-clauses-v5"
    elif change == "clear":
        del word["zeroDurationRepeat"]
    elif change == "edit":
        word.update(text="and", originalText="or")
        unit["english"] = layer.join_words(unit["words"])
    elif change == "retime":
        word["end"] = .41
    elif change in ("drop", "first", "last"):
        omitted = {"drop": [2], "first": [0, 1], "last": [3]}[change]
        manifest["input"]["gemini"]["droppedWordIds"] = [unit["sourceWordIds"][i] for i in omitted]
        unit["words"] = [w for i, w in enumerate(unit["words"]) if i not in omitted]
        unit["sourceWordIds"] = [w["wordId"] for w in unit["words"]]
        unit.update(start=unit["words"][0]["start"], end=unit["words"][-1]["end"], english=layer.join_words(unit["words"]))
        manifest["counts"]["sourceWords"] = len(unit["words"])
    elif change == "human":
        manifest["humanReview"]["humanApproval"] = True
    elif change == "release":
        manifest["releaseEligible"] = True
    with pytest.raises(ValueError):
        layer.validate_manifest(manifest)
    if change == "drop":
        # Removing the manifest-level ID too still cannot bypass raw response binding.
        del manifest["input"]["gemini"]["zeroDurationRepeatWordId"]
        with pytest.raises(ValueError, match="original response"):
            layer.validate_response_binding(manifest, raw, require_timed_words=False)
