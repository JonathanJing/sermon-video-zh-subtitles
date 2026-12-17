"""Layer 1 timeline rules and slice margins."""
from __future__ import annotations

import unittest

from tongxing_production.source import timeline_rules as rules
from tests import experiment_modules


def unit(uid: str, words: list[tuple[str, float, float]]) -> dict:
    return {
        "sourceUnitId": uid,
        "english": " ".join(text for text, _, _ in words),
        "start": words[0][1],
        "end": words[-1][2],
        "words": [{"text": text, "start": start, "end": end} for text, start, end in words],
    }


class SilenceParsingTests(unittest.TestCase):
    def test_parses_start_and_end_pairs(self):
        stderr = (
            "[silencedetect @ 0x1] silence_start: 12.34\n"
            "[silencedetect @ 0x1] silence_end: 15.67 | silence_duration: 3.33\n"
            "[silencedetect @ 0x1] silence_start: 20.0\n"
        )
        self.assertEqual(rules.parse_silencedetect(stderr),
                         [{"start": 12.34, "end": 15.67, "seconds": 3.33}])

    def test_ignores_end_without_start(self):
        self.assertEqual(rules.parse_silencedetect("silence_end: 4.0 | silence_duration: 1.0"), [])


class SnapTests(unittest.TestCase):
    def test_snaps_start_to_silence_midpoint(self):
        units = [unit("u0001", [("hello", 10.00, 10.40), ("there", 10.40, 10.90)])]
        silences = [{"start": 9.90, "end": 10.20, "seconds": 0.30}]
        out, stats = rules.snap_unit_edges(units, silences, config={"snap": True})
        self.assertEqual(stats["starts"], 1)
        self.assertAlmostEqual(out[0]["words"][0]["start"], 10.05, places=6)
        self.assertEqual(out[0]["words"][1]["start"], 10.40)

    def test_ignores_short_or_distant_silence(self):
        units = [unit("u0001", [("hello", 10.00, 10.40)])]
        short = [{"start": 9.95, "end": 10.05, "seconds": 0.10}]
        far = [{"start": 10.25, "end": 10.45, "seconds": 0.20}]
        self.assertEqual(rules.snap_unit_edges(units, short, config={"snap": True})[1]["starts"], 0)
        self.assertEqual(rules.snap_unit_edges(units, far, config={"snap": True})[1]["starts"], 0)

    def test_shift_is_capped(self):
        units = [unit("u0001", [("hello", 10.00, 10.40)])]
        silences = [{"start": 9.70, "end": 10.28, "seconds": 0.58}]  # midpoint 9.99, distance 0.01
        out, stats = rules.snap_unit_edges(units, silences, config={"snap": True, "snapMaxShiftSeconds": 0.02})
        self.assertGreaterEqual(out[0]["words"][0]["start"], 9.98 - 1e-9)
        self.assertEqual(stats["starts"], 1)

    def test_never_overlaps_previous_unit(self):
        units = [
            unit("u0001", [("first", 10.00, 10.60)]),
            unit("u0002", [("second", 10.62, 11.00)]),
        ]
        silences = [{"start": 10.40, "end": 10.60, "seconds": 0.20}]  # midpoint 10.50 < prev end
        out, _ = rules.snap_unit_edges(units, silences, config={"snap": True})
        self.assertGreaterEqual(out[1]["words"][0]["start"], out[0]["words"][-1]["end"])

    def test_snap_is_off_by_default(self):
        units = [unit("u0001", [("hello", 10.00, 10.40)])]
        silences = [{"start": 9.90, "end": 10.20, "seconds": 0.30}]
        out, stats = rules.snap_unit_edges(units, silences, config={})
        self.assertEqual(stats["starts"], 0)
        self.assertEqual(out[0]["words"][0]["start"], 10.00)

    def test_disabled_snap_changes_nothing(self):
        units = [unit("u0001", [("hello", 10.00, 10.40)])]
        silences = [{"start": 9.90, "end": 10.20, "seconds": 0.30}]
        out, stats = rules.snap_unit_edges(units, silences, config={"snap": False})
        self.assertEqual(stats["starts"], 0)
        self.assertEqual(out[0]["words"][0]["start"], 10.00)


class NormalizeTests(unittest.TestCase):
    def test_fixes_zero_duration_and_overlap(self):
        units = [unit("u0001", [("a", 1.00, 1.00), ("b", 0.90, 1.10), ("c", 1.05, 1.30)])]
        out, stats = rules.normalize_words(units, window_start=0.0, duration=10.0, config={})
        words = out[0]["words"]
        self.assertGreater(words[0]["end"], words[0]["start"])
        for left, right in zip(words, words[1:]):
            self.assertGreaterEqual(right["start"] + 1e-9, left["end"])
            self.assertGreater(right["end"], right["start"])
        self.assertGreaterEqual(stats["clampedWords"], 1)

    def test_clamps_to_window(self):
        units = [unit("u0001", [("late", 9.99, 10.50)])]
        out, _ = rules.normalize_words(units, window_start=0.0, duration=10.0, config={})
        self.assertLessEqual(out[0]["words"][-1]["end"], 10.0)

    def test_apply_reports_clean_structure(self):
        units = [unit("u0001", [("a", 1.0, 1.0), ("b", 0.9, 1.1)])]
        out, stats = rules.apply(units, silences=[], window_start=0.0, duration=5.0, config={})
        self.assertEqual(stats["rulesVersion"], rules.RULES_VERSION)
        self.assertEqual(stats["structure"]["zeroOrNegativeDuration"], 0)
        self.assertEqual(stats["structure"]["overlappingAdjacentPairs"], 0)
        self.assertEqual(stats["structure"]["nonMonotonicStarts"], 0)
        self.assertEqual(out[0]["start"], out[0]["words"][0]["start"])


class SliceMarginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = experiment_modules.load("experiments/sentence-first-agent/slice_sentences.py")

    def test_pad_default_is_clamped_into_evidence_range(self):
        rows = [{"id": "s0001", "start": 1.0, "end": 2.0}]
        self.assertEqual(self.module.clamp_pad(0.01), 0.08)
        self.assertEqual(self.module.clamp_pad(5.0), 0.50)
        self.assertEqual(self.module.clamp_pad(0.25), 0.25)

    def test_bounds_do_not_cross_neighbours(self):
        rows = [{"id": "s0001", "start": 1.0, "end": 2.0},
                {"id": "s0002", "start": 2.05, "end": 3.0}]
        start, end = self.module.slice_bounds(rows, 0, total=10.0, pad=0.25)
        self.assertEqual((start, end), (0.75, 2.05))

    def test_slice_rows_record_margins(self):
        rows = [{"id": "s0001", "start": 1.0, "end": 2.0}]
        report = self.module._slice_row(rows[0], 0.75, 2.05, 1.30, "s0001.wav")
        self.assertAlmostEqual(report["leftMarginSeconds"], 0.25)
        self.assertAlmostEqual(report["rightMarginSeconds"], 0.05)


if __name__ == "__main__":
    unittest.main()
