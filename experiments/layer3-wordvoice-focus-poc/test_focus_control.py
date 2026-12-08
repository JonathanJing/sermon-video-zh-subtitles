#!/usr/bin/env python3
"""Offline checks for the WordVoice focus POC (no torch, no model required)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import focus_control as fc

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / "plan.json").read_text(encoding="utf-8"))


class NormalisationTest(unittest.TestCase):
    def test_punctuation_is_dropped_and_every_cjk_char_is_split(self):
        chars = fc.normalize_zh_chars("而他的吼声压倒了撒但的吼声。")
        self.assertEqual(len(chars), 13)
        self.assertEqual("".join(chars), "而他的吼声压倒了撒但的吼声")

    def test_ascii_words_stay_whole(self):
        self.assertEqual(fc.normalize_zh_chars("哈利路亚 Amen!"), ["哈", "利", "路", "亚", "Amen"])


class SpanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.chars = fc.normalize_zh_chars(PLAN["binding"]["targetText"])

    def test_focus_span_resolves_to_declared_span(self):
        span = fc.resolve_span(self.chars, "压倒了", 1)
        self.assertEqual(list(span), [5, 7])

    def test_second_occurrence_is_selectable(self):
        self.assertEqual(list(fc.resolve_span(self.chars, "吼声", 2)), [11, 12])

    def test_missing_occurrence_raises(self):
        with self.assertRaises(ValueError):
            fc.resolve_span(self.chars, "吼声", 3)


class ControlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.chars = fc.normalize_zh_chars(PLAN["binding"]["targetText"])
        self.span = (5, 7)

    def test_free_mode_has_no_keys(self):
        self.assertEqual(fc.emphasis_controls(self.chars, self.span, 233.8, {"id": "W0", "dims": []}), {})

    def test_duration_is_quantised_to_40ms(self):
        controls = fc.emphasis_controls(
            self.chars, self.span, 233.8, {"id": "W1", "dims": ["dur"], "durFactor": 1.2}
        )
        self.assertEqual(controls["dur"], {5: 280, 6: 280, 7: 280})

    def test_duration_clamps_to_1400ms(self):
        controls = fc.emphasis_controls(
            self.chars, self.span, 5000.0, {"id": "W1", "dims": ["dur"], "durFactor": 2.0}
        )
        self.assertEqual(set(controls["dur"].values()), {1400})

    def test_energy_and_pitch_set_neighbours(self):
        controls = fc.emphasis_controls(
            self.chars,
            self.span,
            233.8,
            {
                "id": "W2",
                "dims": ["eng", "pit"],
                "focusEng": 0.88,
                "neighborEng": 0.38,
                "focusPit": 0.3,
                "neighborPit": -0.1,
            },
        )
        self.assertEqual(controls["eng"], {4: 0.38, 5: 0.88, 6: 0.88, 7: 0.88, 8: 0.38})
        self.assertEqual(controls["pit"], {4: -0.1, 5: 0.3, 6: 0.3, 7: 0.3, 8: -0.1})

    def test_neighbour_index_is_clamped_at_edges(self):
        controls = fc.emphasis_controls(
            self.chars,
            (0, 1),
            233.8,
            {
                "id": "W2",
                "dims": ["eng"],
                "focusEng": 0.9,
                "neighborEng": 0.3,
                "focusPit": 0.0,
                "neighborPit": 0.0,
            },
        )
        self.assertEqual(controls["eng"], {0: 0.9, 1: 0.9, 2: 0.3})

    def test_boundary_arm_requires_boundaries(self):
        with self.assertRaises(ValueError):
            fc.emphasis_controls(self.chars, self.span, 233.8, {"id": "W3", "dims": ["bnd"]})


class PlanBindingTest(unittest.TestCase):
    def test_repository_plan_validates(self):
        resolved = fc.validate_plan(PLAN, fc.REPO_ROOT, allow_missing_source_plan=True)
        self.assertEqual(resolved["span"], [5, 7])
        self.assertEqual(resolved["focusText"], "压倒了")
        self.assertEqual(resolved["controls"]["W0"], {})
        self.assertTrue(resolved["controls"]["W3"]["bnd"])

    def test_changed_baseline_hash_is_rejected(self):
        tampered = json.loads(json.dumps(PLAN))
        tampered["binding"]["baseline"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            fc.validate_plan(tampered, fc.REPO_ROOT, allow_missing_source_plan=True)

    def test_declared_span_mismatch_is_rejected(self):
        tampered = json.loads(json.dumps(PLAN))
        tampered["focus"]["charSpan"] = [4, 6]
        with self.assertRaises(ValueError):
            fc.validate_plan(tampered, fc.REPO_ROOT, allow_missing_source_plan=True)

    def test_production_flag_is_rejected(self):
        tampered = json.loads(json.dumps(PLAN))
        tampered["productionEligible"] = True
        with self.assertRaises(ValueError):
            fc.validate_plan(tampered, fc.REPO_ROOT, allow_missing_source_plan=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
