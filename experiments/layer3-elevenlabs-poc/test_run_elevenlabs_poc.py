"""Offline tests for the ElevenLabs POC runner. No network, no API key."""

import json
import re
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_elevenlabs_poc as poc


class PcmWavTest(unittest.TestCase):
    def test_header_is_canonical_44_byte_riff(self):
        pcm = b"\x01\x00" * 2400
        wav = poc.pcm16_to_wav(pcm)
        self.assertEqual(len(wav), 44 + len(pcm))
        self.assertEqual(wav[0:4], b"RIFF")
        self.assertEqual(wav[8:12], b"WAVE")
        self.assertEqual(struct.unpack("<I", wav[4:8])[0], len(wav) - 8)
        self.assertEqual(struct.unpack("<I", wav[40:44])[0], len(pcm))
        channels, rate = struct.unpack("<HI", wav[22:28])
        self.assertEqual((channels, rate), (1, 24000))

    def test_rejects_empty_and_partial_frames(self):
        with self.assertRaises(poc.PocError):
            poc.pcm16_to_wav(b"")
        with self.assertRaises(poc.PocError):
            poc.pcm16_to_wav(b"\x00\x00\x01")


class BodyTest(unittest.TestCase):
    def test_body_carries_model_seed_and_context(self):
        plan = {"modelId": "eleven_v4", "seed": 42}
        unit = {"text": "你好", "previousText": "上句", "nextText": "下句"}
        body = poc.build_body(plan, unit)
        self.assertEqual(body["model_id"], "eleven_v4")
        self.assertEqual(body["seed"], 42)
        self.assertEqual(body["previous_text"], "上句")
        self.assertEqual(body["next_text"], "下句")

    def test_body_omits_absent_context(self):
        body = poc.build_body({"modelId": "eleven_v4", "seed": 7}, {"text": "hi"})
        self.assertNotIn("previous_text", body)
        self.assertNotIn("language_code", body)


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((Path(__file__).with_name("plan.json")).read_text(encoding="utf-8"))

    def test_voice_and_model_are_pinned(self):
        self.assertRegex(self.plan["voiceId"], r"^[A-Za-z0-9]{20}$")
        self.assertEqual(self.plan["modelId"], "eleven_v4")
        self.assertEqual(self.plan["outputFormat"], "pcm_24000")

    def test_units_have_frozen_text_hashes(self):
        ids = [u["id"] for u in self.plan["units"]]
        self.assertEqual(len(ids), len(set(ids)))
        for unit in self.plan["units"]:
            self.assertRegex(unit["targetTextSha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(unit["text"].strip())

    def test_determinism_repeat_matches_its_source(self):
        units = {u["id"]: u for u in self.plan["units"]}
        repeat = units["zh-u001-repeat"]
        self.assertEqual(repeat["repeatOf"], "zh-u001")
        self.assertEqual(repeat["text"], units["zh-u001"]["text"])
        self.assertEqual(repeat["targetTextSha256"], units["zh-u001"]["targetTextSha256"])

    def test_no_release_claims(self):
        self.assertFalse(self.plan["status"]["productionEligible"])
        self.assertFalse(self.plan["status"]["humanApproval"])


class DryRunTest(unittest.TestCase):
    def test_dry_run_never_resolves_a_key(self):
        original = poc.resolve_key
        poc.resolve_key = lambda: (_ for _ in ()).throw(AssertionError("key resolved"))
        try:
            plan_path = Path(__file__).with_name("plan.json")
            out = Path(self._tmpdir())
            manifest = poc.run(plan_path, out, "zh-u001", dry_run=True)
        finally:
            poc.resolve_key = original
        self.assertEqual(len(manifest["units"]), 1)
        self.assertTrue(manifest["units"][0]["dryRun"])

    def _tmpdir(self) -> str:
        import tempfile
        return tempfile.mkdtemp(prefix="elevenlabs-poc-test-")


if __name__ == "__main__":
    unittest.main()