"""Anchor-manifest mode of the Layer 1 timeline producer."""
from __future__ import annotations

from pathlib import Path
import unittest

from tongxing_production.source import whisperx_timeline as producer


def unit(uid: str, english: str, words: list[tuple[str, float, float]]) -> dict:
    return {
        "sourceUnitId": uid,
        "english": english,
        "start": words[0][1],
        "end": words[-1][2],
        "boundary": {"pauseAfterSeconds": 0.0, "clauseComplete": True},
        "words": [{"text": text, "start": start, "end": end} for text, start, end in words],
    }


class ShiftTests(unittest.TestCase):
    def test_shift_is_reversible(self):
        units = [unit("u0001", "hello there", [("hello", 10.0, 10.4), ("there", 10.4, 10.9)])]
        back = producer._shift_units(producer._shift_units(units, -4.32), 4.32)
        self.assertAlmostEqual(back[0]["start"], 10.0, places=6)
        self.assertAlmostEqual(back[0]["words"][1]["end"], 10.9, places=6)
        self.assertAlmostEqual(units[0]["start"], 10.0, places=6)  # input untouched


class AnchorManifestTests(unittest.TestCase):
    def test_text_and_ids_survive_and_timing_updates(self):
        parent = {"schemaVersion": producer.ANCHOR_SCHEMA, "status": "candidate",
                  "releaseEligible": False, "input": {"mediaSha256": "x"},
                  "humanReview": {"englishTranscriptCompleteness": "pending"},
                  "sourceUnits": [unit("u0001", "hello there",
                                        [("hello", 10.0, 10.4), ("there", 10.4, 10.9)])]}
        aligned = [{"unitIndex": 0, "sourceUnitId": "u0001", "english": "hello there",
                    "words": [{"text": "hello", "start": 10.05, "end": 10.45},
                              {"text": "there", "start": 10.46, "end": 10.95}]}]
        rules = {"rulesVersion": "layer1-timeline-rules-v1", "config": {},
                 "structure": {"zeroOrNegativeDuration": 0,
                              "overlappingAdjacentPairs": 0, "nonMonotonicStarts": 0}}
        manifest = producer._build_anchor_manifest(
            parent, aligned, parent_path=Path("parent.json"), parent_sha="abc",
            words_sha="w", text_sha="t", runtime={"aligner": "cohere"}, aligner="cohere",
            rules=rules, window={"start": 0.0, "end": 20.0})
        self.assertEqual(manifest["sourceUnits"][0]["english"], "hello there")
        self.assertEqual(manifest["sourceUnits"][0]["sourceUnitId"], "u0001")
        self.assertAlmostEqual(manifest["sourceUnits"][0]["start"], 10.05, places=6)
        self.assertEqual(manifest["status"], "machine_anchor_candidate_requires_review")
        self.assertEqual(manifest["policy"]["timingBasis"], "cohere_forced_alignment")
        self.assertEqual(manifest["humanReview"]["wordAlignment"], "pending")
        self.assertFalse(manifest["releaseEligible"])
        self.assertNotIn("wordAlignment", parent["humanReview"])  # input untouched


if __name__ == "__main__":
    unittest.main()
