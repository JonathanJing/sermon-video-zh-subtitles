"""Synthetic offline checks without experimental media, rapidfuzz or cloud access."""
from pathlib import Path
import sys
import wave

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/gemini-transcribe1-ab"))
try:
    import audit_layer1 as audit
    import audit_weekly as weekly
    import compare_layer1_edges as compare
    import listen_layer1 as listen
finally:
    sys.path.pop(0)


def units(texts):
    rows = []
    index = 0
    for i, sentence in enumerate(texts):
        words = []
        for token in sentence.split():
            words.append({"text": token, "wordId": f"p0-w{index}", "start": index, "end": index + 1,
                          "rawStart": index, "rawEnd": index + 1})
            index += 1
        rows.append({"words": words, "sourceWordIds": [w["wordId"] for w in words],
                     "sourceUnitId": f"u{i}", "start": words[0]["start"],
                     "end": index, "english": sentence, "boundary": {"pauseAfterSeconds": 0}})
    return rows


def test_full_denominators_include_unmapped_ends_and_non_punctuation_cuts():
    ref = units(["A. B. C.", "Here now."])
    candidate = units(["A. B. X.", "Here", "now."])
    _, mapping = audit.map_words(audit.flatten(ref), audit.flatten(candidate))
    assert audit.sentence_scores(ref, candidate, mapping) == {
        "approved": 2, "candidate": 3, "hits": 1, "precision": .333333,
        "recall": .5, "unmappedApproved": 1, "unmappedCandidate": 1}


def test_same_edge_not_nearest_edge_and_mfa_guard():
    ref = units(["A B.", "C D."])
    candidate = units(["A", "B. C D."])
    mapped, _ = audit.map_words(audit.flatten(ref), audit.flatten(candidate))
    kept = audit.kept_mfa({"chunks": [{"chunkId": "c", "start": 0, "end": 6}],
                           "words": [{"chunkId": "c", "start": i+0.75, "end": i+1.75, "tokenIndex": i}
                                     for i in range(5)]})
    assert set(kept) == {0, 1, 2, 3}
    pair_count, result = audit.compare_edges(ref, candidate, kept, mapped)
    assert pair_count == 2
    assert set(result["end"]) == {3} and set(result["start"]) == {0}
    assert audit.errors_ms([-201, -200, 200, 201])["within200ms"] == .5
    assert audit.errors_ms([])["within200ms"] is None


def test_structure_rejects_dropped_punctuation_and_corrupted_words():
    raw = {"candidates": [{"content": {"parts": [
        {"audioTranscription": {"text": "How? Yes.", "words": [
            {"word": "How?", "startOffset": "0s", "endOffset": "1s"},
            {"word": "Yes.", "startOffset": "1s", "endOffset": "2s"}]}}]}}]}
    rows = units(["How?", "Yes."])
    assert not any(audit.structure(rows, raw, 2)["errors"].values())
    rows[0]["english"] = "How"
    rows[1]["words"][0].update(wordId="p0-w0", start=.8, rawStart=.9)
    errors = audit.structure(rows, raw, 2)["errors"]
    assert all(errors[k] == 1 for k in ("invalidWordIds", "wordUnitEdgeMismatch", "overlaps",
                                         "responseTextMismatch", "unitWordTextMismatch", "rawWordMismatch"))


def test_exact_pcm_not_just_clip_duration(tmp_path):
    def wav(path, data):
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, 4, 0, "NONE", "not compressed"))
            f.writeframes(data)
    source = tmp_path / "source.wav"
    wav(source, bytes(range(16)))
    wav(tmp_path / "u0.wav", bytes(range(8)))
    wav(tmp_path / "u1.wav", bytes(range(8)))
    assert audit.check_slices(units(["one.", "two."]), tmp_path, source) == ["u1"]


def test_negation_and_digit_hints_are_not_verdicts():
    assert audit.risk_flags(["doesn't", "two"], ["does", "2"]) == ["negation", "number"]
    assert not audit.risk_flags(["no", "six"], ["no", "six"])


def test_compressed_run_uses_one_continuous_excerpt_through_the_gap(tmp_path):
    rows = units(["A B.", "C D.", "E."])
    for word in audit.flatten(rows)[1:4]:
        word["driftHint"] = True
    rows[-1]["words"][0]["rawStart"] = 7.
    assert listen.drift_spans(rows) == {"u0": ("u0", 1, 7.), "u1": ("u0", 1, 7.)}
    source, piece = tmp_path / "audio.wav", tmp_path / "drift/u0.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setparams((1, 2, 4, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(range(80)))
    with wave.open(str(source)) as audio:
        listen.excerpt_with_context(audio, piece, 1, 7.)
    with wave.open(str(piece)) as excerpt:
        assert excerpt.readframes(40) == bytes(range(64))


def test_fixed_cohort_counts_missing_as_failures_and_ignores_new_boundaries():
    ref = units(["A B.", "C D."])
    changed = units(["A", "B. C D."])
    kept = {i: {"start": i, "end": i+1} for i in range(4)}
    fixed = compare.fixed_pairs(ref, ref, changed, kept)
    assert [r["wordId"] for r in fixed["end"]] == ["p0-w1", "p0-w3"]
    score = compare.score(fixed["end"])
    assert score["regressions"] == 1 and score["after"]["missing"] == 1
    assert score["after"]["within200ms"] == .5
    del kept[2]
    additional = compare.fixed_pairs(ref, ref, changed, kept)["extraEnd"]
    assert len(additional) == 1 and additional[0]["wordId"] == "p0-w3"


def test_weekly_clock_guard_edits_and_inconsistent_historical_times():
    ref = units(["One two.", "Three four.", "Five six."])
    original = [dict(w) for w in audit.flatten(ref)]
    original[3]["text"] = "for."
    ref[2]["english"] = "Five seven."
    chunks = [{"start": 0, "end": 6, "words": original}]
    full, kept, edits = weekly.reference_words(ref, chunks)
    assert edits == {3} and set(kept) == {1, 2, 3, 4} and set(full) == set(range(5))
    # Keep the baseline denominator even when a historical label was revised.
    fixed, edges = weekly.scores(ref, ref, ref, kept)
    assert fixed["end"]["denominator"] == 1 and edges["end"][0]["index"] == 3
    original[3]["end"] += .01
    with pytest.raises(ValueError, match="clock"):
        weekly.reference_words(ref, chunks)
    original.pop()
    with pytest.raises(ValueError, match="length"):
        weekly.reference_words(ref, chunks)


def test_weekly_replay_never_writes_outside_artifacts(tmp_path):
    with pytest.raises(ValueError, match="private"):
        weekly.evaluate(tmp_path, tmp_path, tmp_path / "candidate", tmp_path)
    assert not (tmp_path / "candidate").exists()


def test_boundary_kinds_must_agree_and_unmapped_ends_remain_in_denominators():
    ref, candidate = units(["A now.", "Here,", "go."]), units(["A now.", "Here,", "gone."])
    for row, label in zip(ref, ("source_sentence_end", "punctuation", "source_sentence_end")):
        row["boundary"]["splitEvidence"] = {"kind": label}
    for row in candidate:
        row["boundary"]["basis"] = "punctuation"
    result = compare.segmentation(ref, candidate)
    assert result["all"]["hits"] == 2 and result["all"]["f1"] == .666667
    assert result["clause"]["hits"] == 0 and result["sentence"]["hits"] == 1
    assert result["crossType"] == result["unmappedApproved"] == result["unmappedCandidate"] == 1
    for row in ref:
        row["boundary"] = {"clauseComplete": True}
    assert compare.segmentation(ref, candidate)["labels"] == "clauseCompleteProxy"
