"""Offline speaker metrics use anonymous synthetic speakers and never call Google."""
import difflib
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/gemini-transcribe1-ab"))
try:
    import audit_speakers as audit
finally:
    sys.path.pop(0)


class Exact:
    @staticmethod
    def opcodes(a, b):
        assert a == b
        return difflib.SequenceMatcher(None, a, b).get_opcodes()


def reference():
    return [dict(start=i, english=text, speakerId=who, alternative=who, wordCount=1)
            for i, (text, who) in enumerate([("One.", "a"), ("Two", "b"), ("Three!", "c"), ("Four", "a")])]


def words():
    return [(row["english"], i, i+1, label) for i, (row, label) in
            enumerate(zip(reference(), ["spk:2", "spk:0", "spk:1", "spk:2"]))]


def test_anonymous_permutation_and_short_turns():
    s = audit.score(reference(), words(), aligner=Exact)
    assert s["speakerLabels"] == 3 and s["changesAfterPunctuation"] == 2
    a = s["attribution"]
    assert a["correctAligned"] == 4 and a["shortTurnsMajorityCorrect"] == 3
    assert a["changes"]["within200ms"] == a["predictedChanges"] == 3


def test_no_speaker_labels_means_not_evaluable():
    s = audit.score(reference(), [(*w[:3], None) for w in words()], aligner=Exact)
    assert s["attribution"] is None and s["speakerLabels"] == 0


def test_extra_clusters_are_not_merged_and_contested_edges_stay_separate():
    rows, hyp = reference(), words()
    rows[1]["alternative"] = "a"
    hyp[-1] = (*hyp[-1][:3], "spk:3")
    stats = audit.score(rows, hyp, aligner=Exact)["attribution"]
    assert stats["correctAligned"] == 3 and stats["consensusAligned"] == 3
    assert stats["consensusChanges"]["total"] == 1


def test_change_requires_correct_direction_time_and_one_to_one_matching():
    changes = [(1, 1., "a", "b", 1), (2, 1.15, "b", "a", 1), (3, 1.3, "a", "b", 2)]
    assert audit.time_hits(changes, [(1.1, "a", "b")], .2) == 1
    assert audit.time_hits(changes, [(.8, "b", "a")], .2) == 0
    assert audit.time_hits(changes, [(.8, "a", "b")], .2) == 1
    assert audit.time_hits(changes, [(.799, "a", "b")], .2) == 0


def test_merged_speakers_lose_turns_and_label_agreement():
    hyp = [(*w[:3], "spk:0") for w in words()]
    stats = audit.score(reference(), hyp, aligner=Exact)["attribution"]
    assert stats["correctAligned"] == 2 and stats["predictedChanges"] == 0
    assert stats["changes"]["within1000ms"] == 0


def test_response_requires_complete_speaker_coverage_and_valid_offsets():
    parts = [{"audioTranscription": {"speakerLabel": w[3], "text": w[0], "words": [
        {"word": w[0], "startOffset": f"{w[1]}s", "endOffset": f"{w[2]}s"}]}} for w in words()]
    raw = {"modelVersion": "gemini-transcribe-1", "candidates": [
        {"finishReason": "STOP", "content": {"parts": parts}}]}
    assert audit.read_words(raw, 4) == words()
    with pytest.raises(ValueError, match="outside"):
        audit.read_words(raw, 3.9)
    del parts[-1]["audioTranscription"]["speakerLabel"]
    with pytest.raises(ValueError, match="partially"):
        audit.read_words(raw, 4)


def test_missing_reply_is_included_in_full_denominators_and_wer():
    class WithDeletion:
        @staticmethod
        def opcodes(a, b):
            return difflib.SequenceMatcher(None, a, b).get_opcodes()

    hyp = words()
    del hyp[1]
    s = audit.score(reference(), hyp, aligner=WithDeletion)
    assert s["editDistance"] == 1 and s["wer"] == .25
    assert s["referenceLexicalCoverage"][1] == {"reference": 1, "aligned": 0}
    assert s["shortTurns"] == {"total": 3, "fullyMatched": 2, "noneMatched": 1}
    assert s["attribution"]["alignedAgreement"] == 1
    assert s["attribution"]["allReferenceCorrectShare"] == .75
