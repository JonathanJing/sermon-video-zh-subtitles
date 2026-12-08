#!/usr/bin/env python3
"""Offline checks for the marker extractor (no model, no GPU)."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import extract_markers as em


class QuantizeTest(unittest.TestCase):
    def test_duration_ratio_bins(self):
        self.assertEqual([em.quantize(v, em.THRESHOLDS["dur_ratio"]) for v in (0.5, 0.7, 1.0, 1.4, 2.0)], [0, 1, 2, 3, 4])

    def test_pitch_semitone_bins(self):
        self.assertEqual([em.quantize(v, em.THRESHOLDS["f0_semitones"]) for v in (-4, -2, 0, 2, 4)], [0, 1, 2, 3, 4])

    def test_energy_bins(self):
        self.assertEqual([em.quantize(v, em.THRESHOLDS["eng_db"]) for v in (-4, 0, 4)], [0, 1, 2])

    def test_pause_bins(self):
        self.assertEqual([em.quantize(v, em.THRESHOLDS["pause_seconds"]) for v in (0.01, 0.1, 0.3, 0.7, 1.5)], [0, 1, 2, 3, 4])


class MarkerTest(unittest.TestCase):
    def setUp(self):
        self.chars = list("而他的吼声")

    def test_defaults_emit_nothing(self):
        bins = [{key: em.DEFAULT_BIN[key] for key in em.ALL_DIMS} for _ in self.chars]
        self.assertEqual(em.emit_markers(self.chars, bins), "".join(self.chars))

    def test_round_trip_preserves_bins(self):
        bins = [
            {"dur": 3, "f0": 2, "eng": 1, "shape": 1, "pause": 0},
            {"dur": 2, "f0": 4, "eng": 0, "shape": 2, "pause": 2},
            {"dur": 2, "f0": 2, "eng": 1, "shape": 1, "pause": 0},
            {"dur": 4, "f0": 0, "eng": 2, "shape": 0, "pause": 4},
            {"dur": 2, "f0": 2, "eng": 1, "shape": 1, "pause": 1},
        ]
        marked = em.emit_markers(self.chars, bins)
        parsed_chars, parsed_bins = em.parse_markers(marked)
        self.assertEqual(parsed_chars, self.chars)
        self.assertEqual(parsed_bins, bins)

    def test_pause_marker_attaches_to_previous_character(self):
        bins = [{key: em.DEFAULT_BIN[key] for key in em.ALL_DIMS} for _ in self.chars]
        bins[2]["pause"] = 3
        parsed_chars, parsed_bins = em.parse_markers(em.emit_markers(self.chars, bins))
        self.assertEqual(parsed_bins[2]["pause"], 3)
        self.assertEqual(parsed_bins[3]["pause"], 0)

    def test_unknown_dim_is_rejected(self):
        bins = [{key: em.DEFAULT_BIN[key] for key in em.ALL_DIMS}]
        with self.assertRaises(ValueError):
            em.emit_markers(["而"], bins, dims=("dur", "loudness"))

    def test_length_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            em.emit_markers(["而", "他"], [{key: em.DEFAULT_BIN[key] for key in em.ALL_DIMS}])


class TextTest(unittest.TestCase):
    def test_numbers_and_punctuation_are_dropped(self):
        self.assertEqual(em.chars_of("第3章16节，阿们！"), list("第章节阿们"))

    def test_latin_is_dropped(self):
        self.assertEqual(em.chars_of("吼声 amen"), list("吼声"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
