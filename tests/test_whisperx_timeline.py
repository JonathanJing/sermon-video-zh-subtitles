#!/usr/bin/env python3
"""Tests for the production WhisperX timeline revision producer."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "production" / "src"))
from tongxing_production.source import whisperx_timeline as timeline  # noqa: E402


def load_sfa():
    import importlib.util
    path = ROOT / "experiments" / "sentence-first-agent" / "sfa.py"
    spec = importlib.util.spec_from_file_location("sfa_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_fixture(root: Path) -> tuple[Path, Path, Path]:
    media = root / "media.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                    "-t", "3", "-c:a", "pcm_s16le", str(media)], check=True)
    units = [
        {"sourceUnitId": "u0001", "english": "Hello.", "start": 0.0, "end": 1.0,
         "boundary": {"pauseAfterSeconds": 0.2, "clauseComplete": True},
         "words": [{"text": "Hello.", "start": 0.0, "end": 1.0}]},
        {"sourceUnitId": "u0002", "english": "World.", "start": 1.2, "end": 2.2,
         "boundary": {"pauseAfterSeconds": 0.8, "clauseComplete": True},
         "words": [{"text": "World.", "start": 1.2, "end": 2.2}]},
    ]
    manifest = {
        "schemaVersion": "sermon-sentence-anchor-manifest-v2",
        "status": "machine_anchor_candidate_requires_review", "releaseEligible": False,
        "humanReview": {"englishTranscriptCompleteness": "pending",
                        "sentenceAndPauseBoundaries": "pending"},
        "policy": {"unitPolicy": "clause_stable_v3"},
        "input": {"date": "2026-11-08", "mediaSha256": sha(media), "mediaDurationSeconds": 3.0},
        "counts": {"sourceUnits": 2, "sourceWords": 2}, "sourceUnits": units,
    }
    manifest_path = root / "anchor-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    package = {
        "schemaVersion": "sermon-english-source-package-v1",
        "status": "ready_for_translation", "translationEligible": True,
        "source": {
            "sourceUrl": "https://example.test/source", "sourceUrlHash": "0" * 64,
            "date": "2026-11-08",
            "approvedWindow": {"schemaVersion": "sermon-source-window-approval-v1",
                               "humanApproval": True, "status": "approved", "start": 0.0, "end": 3.0},
            "media": {"sha256": sha(media), "durationSeconds": 3.0, "file": str(media.resolve())},
        },
        "transcript": {"model": "whisper-1", "textModel": "gpt-4o-transcribe",
                       "artifact": {"path": str(manifest_path.resolve()), "sha256": sha(manifest_path)}},
        "anchors": {"artifact": {"path": str(manifest_path.resolve()), "sha256": sha(manifest_path)},
                    "sourceUnitCount": 2, "policy": {"unitPolicy": "clause_stable_v3"}},
        "units": [{"sourceUnitId": unit["sourceUnitId"], "english": unit["english"],
                   "start": unit["start"], "end": unit["end"],
                   "pauseAfterSeconds": unit["boundary"]["pauseAfterSeconds"]} for unit in units],
        "review": {"schemaVersion": "sermon-english-source-review-v1", "humanApproval": True,
                   "reviewer": "test", "reviewedAt": "2026-11-08T04:02:23+00:00",
                   "checks": {"sourceIdentity": "approved", "transcriptCompleteness": "approved",
                              "wordAlignment": "approved", "sentenceAndPauseBoundaries": "approved"},
                   "reviewedSourceUnitIds": ["u0001", "u0002"]},
        "evidence": [],
    }
    package_path = root / "english-source.json"
    package_path.write_text(json.dumps(package, ensure_ascii=False), encoding="utf-8")
    return media, manifest_path, package_path


def fake_runtime(root: Path, *, mode: str = "ok") -> Path:
    script = root / f"fake-{mode}.py"
    body = f'''import argparse, json
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("--request", type=Path); p.add_argument("--out", type=Path)
p.add_argument("--device"); p.add_argument("--language"); p.add_argument("--align-model")
a = p.parse_args(); request = json.loads(a.request.read_text())
mode = {mode!r}
chunks = []
t = 0.1
for chunk in request["chunks"]:
    chunk_words = []
    for position, token in enumerate(chunk["text"].split()):
        start, end = t, t + 0.8
        if mode == "missing" and position == 0:
            t += 1.0
            continue
        if mode == "zero":
            end = start
        if mode == "backwards":
            start, end = 2.0, 2.5
        chunk_words.append({{"text": token, "start": round(start, 3), "end": round(end, 3)}})
        t += 1.0
    chunks.append({{"id": chunk["id"], "words": chunk_words}})
out = {{"schemaVersion": "sermon-whisperx-alignment-result-v1",
       "model": {{"whisperxVersion": "fake", "alignmentModel": "fake"}},
       "elapsedSeconds": 0.01, "attemptCounts": {{"chunk_exact": len(request["chunks"])}},
       "chunks": chunks}}
a.out.write_text(json.dumps(out))
'''
    script.write_text(body, encoding="utf-8")
    return script


def table_runtime(root: Path, table: dict, name: str = "table") -> Path:
    """A fake adapter that answers each chunk word from a table.

    ``table`` maps a token to [start, end] (or null for an untimed word); an entry
    "<chunk id>:<token>" overrides it inside that chunk only.
    """
    script = root / f"fake-{name}.py"
    script.write_text(f'''import argparse, json
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("--request", type=Path); p.add_argument("--out", type=Path)
p.add_argument("--device"); p.add_argument("--language"); p.add_argument("--align-model")
a = p.parse_args(); request = json.loads(a.request.read_text())
table = json.loads({json.dumps(json.dumps(table))})
chunks = []
for chunk in request["chunks"]:
    words = []
    for token in chunk["text"].split():
        times = table.get(chunk["id"] + ":" + token, table.get(token))
        word = {{"text": token, "start": None, "end": None}}
        if times:
            word.update(start=times[0], end=times[1], score=0.9)
        words.append(word)
    chunks.append({{"id": chunk["id"], "start": chunk["start"], "end": chunk["end"], "words": words}})
a.out.write_text(json.dumps({{"schemaVersion": "sermon-whisperx-alignment-result-v1",
    "model": {{"whisperxVersion": "fake"}}, "elapsedSeconds": 0.01,
    "attemptCounts": {{"chunk_exact": len(chunks)}}, "chunks": chunks}}))
''', encoding="utf-8")
    return script


def write_listening(out: Path, decisions: dict[str, str], *, heard: float = 1.0, manifest_sha: str | None = None) -> Path:
    """The file timeline-review.html exports: per unit a decision and how much of the clip played."""
    path = out / "timeline-listening.json"
    path.write_text(json.dumps({
        "schemaVersion": "sermon-whisperx-timeline-listening-v1",
        "anchorManifestSha256": manifest_sha or sha(out / "anchor-manifest.json"),
        "exportedAt": "2026-12-08T10:00:00Z",
        "units": {unit_id: {"decision": decision, "note": "", "heardFraction": heard,
                            "playedSeconds": 1.0, "clipSeconds": 1.0}
                  for unit_id, decision in decisions.items()},
    }), encoding="utf-8")
    return path


class TimelineTests(unittest.TestCase):
    def setUp(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is required")
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.media, self.manifest, self.package = make_fixture(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def run_tool(self, *args: str) -> int:
        return timeline.main([
            "--english-source", str(self.package), "--out", str(self.root / "out"),
            "--aligner", "whisperx",
            "--runtime-python", sys.executable, "--adapter", str(fake_runtime(self.root)),
            "--no-review-snippets", *args,
        ])

    def test_candidate_preserves_text_and_updates_time(self):
        self.assertEqual(self.run_tool(), 0)
        out = self.root / "out"
        manifest = json.loads((out / "anchor-manifest.json").read_text())
        package = json.loads((out / "english-source.json").read_text())
        self.assertEqual([unit["english"] for unit in manifest["sourceUnits"]], ["Hello.", "World."])
        self.assertEqual([unit["sourceUnitId"] for unit in manifest["sourceUnits"]], ["u0001", "u0002"])
        self.assertEqual(manifest["sourceUnits"][0]["start"], 0.1)
        self.assertEqual(package["status"], "machine_candidate_requires_review")
        self.assertFalse(package["translationEligible"])
        self.assertFalse(package["review"]["humanApproval"])
        self.assertEqual(package["anchors"]["artifact"]["sha256"], sha(out / "anchor-manifest.json"))
        self.assertEqual(package["transcript"]["artifact"]["sha256"], sha(out / "whisperx-words.json"))

    def test_check_and_approve(self):
        self.assertEqual(self.run_tool(), 0)
        out = self.root / "out"
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 0)
        write_listening(out, {"u0001": "ok", "u0002": "ok"})
        self.assertEqual(timeline.main([
            "--out", str(out), "--approve", "Tester", "--approved-at", "2026-11-28T06:00:00+00:00",
        ]), 0)
        approved = json.loads((out / "english-source.approved.json").read_text())
        self.assertEqual(approved["status"], "ready_for_translation")
        self.assertTrue(approved["translationEligible"])
        self.assertTrue(approved["review"]["humanApproval"])
        self.assertEqual(approved["review"]["reviewer"], "Tester")
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 0)

    def test_check_detects_tamper(self):
        self.assertEqual(self.run_tool(), 0)
        out = self.root / "out"
        manifest = json.loads((out / "anchor-manifest.json").read_text())
        manifest["sourceUnits"][0]["end"] += 0.01
        (out / "anchor-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 1)

    def test_missing_word_fails_closed(self):
        with self.assertRaises(timeline.TimelineError) as caught:
            self.run_tool_with_mode("missing")
        self.assertEqual(caught.exception.code, "alignment_token_count_mismatch")

    def test_zero_duration_fails_closed(self):
        with self.assertRaises(timeline.TimelineError) as caught:
            self.run_tool_with_mode("zero")
        self.assertEqual(caught.exception.code, "alignment_time_out_of_bounds")

    def test_non_monotonic_fails_closed(self):
        with self.assertRaises(timeline.TimelineError) as caught:
            self.run_tool_with_mode("backwards")
        self.assertEqual(caught.exception.code, "alignment_non_monotonic")

    def run_tool_with_mode(self, mode: str) -> int:
        return timeline.main([
            "--english-source", str(self.package), "--out", str(self.root / f"out-{mode}"),
            "--aligner", "whisperx",
            "--runtime-python", sys.executable, "--adapter", str(fake_runtime(self.root, mode=mode)),
            "--no-review-snippets",
        ])

    def test_sfa_refuses_candidate_and_accepts_approved_package(self):
        self.assertEqual(self.run_tool(), 0)
        sfa = load_sfa()
        class Args:
            timeline_package = self.root / "out" / "english-source.json"
            window_start = None
            anchor = None
            media = None
            english_package = None
            margin_before = 1.0
            margin_after = 8.0
        with self.assertRaises(sfa.SetupError):
            sfa.apply_timeline_package(Args())
        write_listening(self.root / "out", {"u0001": "ok", "u0002": "ok"})
        self.assertEqual(timeline.main([
            "--out", str(self.root / "out"), "--approve", "Tester",
            "--approved-at", "2026-11-28T06:00:00+00:00",
        ]), 0)
        args = Args()
        args.timeline_package = self.root / "out" / "english-source.approved.json"
        sfa.apply_timeline_package(args)
        self.assertEqual(args.english_package, (self.root / "out" / "english-source.approved.json").resolve())
        self.assertEqual(args.window_start, 0.0)
        self.assertTrue(args.anchor.is_file())
        self.assertTrue(args.media.is_file())
        self.assertAlmostEqual(args.margin_before, 0.1)
        self.assertAlmostEqual(args.margin_after, 1.1)

    def test_default_timeline_resolution(self):
        sfa = load_sfa()
        from unittest.mock import patch
        parent = self.root / "layer1"
        parent.mkdir()
        package = parent / "english-source.json"
        package.write_text(json.dumps({"transcript": {"model": "openai"}}), encoding="utf-8")
        approved = self.root / "layer1-whisperx" / "english-source.approved.json"
        approved.parent.mkdir()
        approved.write_text(json.dumps({"evidence": [
            {"sha256": hashlib.sha256(package.read_bytes()).hexdigest()}]}), encoding="utf-8")

        class Args:
            timeline_package = None
            allow_parent_timeline = False
            english_package = package
            anchor = None
            media = None
            window_start = None

        args = Args()
        with patch.object(sfa, "apply_timeline_package") as apply:
            sfa.resolve_timeline_package(args)
            self.assertEqual(args.timeline_package, approved)
            self.assertEqual(args.timeline_source, "default_sibling")
            apply.assert_called_once_with(args)

        wrong = Args()
        wrong.approved = approved
        wrong.timeline_package = approved
        wrong.english_package = self.root / "wrong-parent.json"
        wrong.english_package.write_text("{}", encoding="utf-8")
        with self.assertRaises(sfa.SetupError):
            sfa.resolve_timeline_package(wrong)

        missing = Args()
        missing.english_package = self.root / "other" / "english-source.json"
        missing.english_package.parent.mkdir()
        missing.english_package.write_text(json.dumps({"transcript": {"model": "openai"}}), encoding="utf-8")
        with self.assertRaises(sfa.SetupError):
            sfa.resolve_timeline_package(missing)

        parent_args = Args()
        parent_args.allow_parent_timeline = True
        parent_args.anchor = self.root / "parent-anchor.json"
        parent_args.media = self.root / "parent-media.mp4"
        parent_args.window_start = 0.0
        with patch.object(sfa, "apply_timeline_package") as apply:
            sfa.resolve_timeline_package(parent_args)
            self.assertEqual(parent_args.timeline_source, "parent_explicit")
            apply.assert_not_called()

        parent_package = Args()
        parent_package.allow_parent_timeline = True
        with patch.object(sfa, "apply_timeline_package") as apply:
            sfa.resolve_timeline_package(parent_package)
            self.assertEqual(parent_package.timeline_source, "parent_explicit")
            apply.assert_called_once_with(parent_package)

        explicit = Args()
        explicit.timeline_package = approved
        with patch.object(sfa, "apply_timeline_package") as apply:
            sfa.resolve_timeline_package(explicit)
            self.assertEqual(explicit.timeline_source, "explicit")
            apply.assert_called_once_with(explicit)

        both = Args()
        both.timeline_package = approved
        both.allow_parent_timeline = True
        with self.assertRaises(sfa.SetupError):
            sfa.resolve_timeline_package(both)

    def test_build_chunks_breaks_at_gap(self):
        units = [
            {"sourceUnitId": "u1", "english": "A.", "start": 0.0, "end": 1.0,
             "words": [{"text": "A.", "start": 0.0, "end": 1.0}]},
            {"sourceUnitId": "u2", "english": "B.", "start": 5.0, "end": 6.0,
             "words": [{"text": "B.", "start": 5.0, "end": 6.0}]},
        ]
        chunks = timeline.build_chunks(units, gap_seconds=1.0)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0]["text"], "A.")
        self.assertEqual(chunks[1]["text"], "B.")


    def run_table(self, table: dict, name: str, *args: str) -> Path:
        out = self.root / f"out-{name}"
        self.assertEqual(timeline.main([
            "--english-source", str(self.package), "--out", str(out), "--aligner", "whisperx",
            "--runtime-python", sys.executable, "--adapter", str(table_runtime(self.root, table, name)),
            "--chunk-target-seconds", "0.5", *args,
        ]), 0)
        return out

    def test_context_window_lets_a_unit_start_before_the_parent_timeline(self):
        # One chunk per unit; each chunk is aligned with its neighbour as context.
        out = self.run_table({"Hello.": [0.1, 0.9], "World.": [1.0, 2.0]}, "context")
        request = json.loads((out / "runtime-request.json").read_text())
        first, second = request["chunks"]
        self.assertEqual(first["text"], "Hello. World.")
        self.assertEqual(first["context"]["afterUnitIds"], ["u0002"])
        self.assertEqual(second["context"]["beforeUnitIds"], ["u0001"])
        self.assertLess(second["start"], 1.2)          # the parent start of u0002 no longer pins the window
        self.assertEqual(request["alignmentWindow"]["contextUnits"], 1)
        manifest = json.loads((out / "anchor-manifest.json").read_text())
        self.assertEqual(manifest["sourceUnits"][1]["start"], 1.0)
        self.assertEqual([word["text"] for unit in manifest["sourceUnits"] for word in unit["words"]],
                         ["Hello.", "World."])

    def test_context_beyond_a_long_gap_is_padding_only(self):
        units = [
            {"sourceUnitId": "u1", "english": "A.", "start": 0.0, "end": 1.0},
            {"sourceUnitId": "u2", "english": "B.", "start": 6.0, "end": 7.0},
            {"sourceUnitId": "u3", "english": "C.", "start": 7.2, "end": 8.0},
        ]
        chunks = timeline.add_context(timeline.build_chunks(units, target_seconds=0.5), units, duration=9.0)
        self.assertEqual(chunks[1]["context"]["beforeUnitIds"], [])        # 5 s gap: no context text
        self.assertEqual(chunks[1]["window"]["start"], 5.0)                # 1 s pad into the gap
        self.assertEqual(chunks[1]["context"]["afterUnitIds"], ["u3"])
        self.assertEqual(chunks[1]["alignText"], "B. C.")
        self.assertEqual(chunks[2]["window"]["end"], 9.0)                  # clipped to the window

    def test_untimed_context_word_is_ignored_but_untimed_core_word_fails(self):
        out = self.run_table({"Hello.": [0.1, 0.9], "World.": [1.0, 2.0], "c0000:World.": None}, "untimed-context")
        self.assertEqual(json.loads((out / "anchor-manifest.json").read_text())["sourceUnits"][1]["start"], 1.0)
        with self.assertRaises(timeline.TimelineError) as caught:
            self.run_table({"Hello.": [0.1, 0.9], "World.": None}, "untimed-core")
        self.assertEqual(caught.exception.code, "alignment_time_nonfinite")

    def test_small_seam_overlap_is_split_and_must_be_heard(self):
        out = self.run_table({"Hello.": [0.1, 1.2], "c0001:World.": [1.15, 2.0], "World.": [1.3, 2.0]}, "seam")
        manifest = json.loads((out / "anchor-manifest.json").read_text())
        self.assertEqual(manifest["sourceUnits"][0]["end"], 1.175)
        self.assertEqual(manifest["sourceUnits"][1]["start"], 1.175)
        receipt = json.loads((out / "whisperx-timeline-receipt.json").read_text())
        self.assertEqual(receipt["structure"]["seamOverlapsResolved"], 1)
        self.assertEqual(receipt["review"]["requiredUnitIds"], ["u0001", "u0002"])
        with self.assertRaises(timeline.TimelineError) as caught:
            self.run_table({"Hello.": [0.1, 1.2], "c0001:World.": [0.9, 2.0], "World.": [1.3, 2.0]}, "seam-large")
        self.assertEqual(caught.exception.code, "alignment_seam_overlap")

    def test_listening_page_has_every_unit_cut_at_the_exact_boundaries(self):
        out = self.run_table({"Hello.": [0.25, 0.95], "World.": [1.3, 2.05]}, "page")
        import csv
        import wave
        rows = list(csv.DictReader((out / "timeline-review.csv").read_text(encoding="utf-8-sig").splitlines()))
        self.assertEqual([row["unitId"] for row in rows], ["u0001", "u0002"])
        self.assertEqual(sorted(row["listenOrder"] for row in rows), ["1", "2"])
        for row in rows:
            with wave.open(str(out / row["clip"]), "rb") as clip:
                seconds = clip.getnframes() / clip.getframerate()
            self.assertAlmostEqual(seconds, float(row["whisperxEnd"]) - float(row["whisperxStart"]), places=3)
        page = (out / "timeline-review.html").read_text(encoding="utf-8")
        data = json.loads(page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
        self.assertEqual(data["anchorManifestSha256"], sha(out / "anchor-manifest.json"))
        self.assertEqual([row["unitId"] for row in data["rows"]], ["u0001", "u0002"])
        self.assertEqual(data["rows"][1]["previousTail"], "Hello.")
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 0)

    def approve_with(self, out: Path, *args: str) -> int:
        return timeline.main(["--out", str(out), "--approve", "Tester",
                              "--approved-at", "2026-12-08T10:00:00+00:00", *args])

    def test_approval_needs_the_exported_listening_file(self):
        self.assertEqual(self.run_tool(), 0)
        out = self.root / "out"
        with self.assertRaises(timeline.TimelineError) as caught:
            self.approve_with(out)
        self.assertEqual(caught.exception.code, "listening_file_missing")
        (out / "timeline-listening.json").write_text("unitId,english\n", encoding="utf-8")
        with self.assertRaises(timeline.TimelineError) as caught:
            self.approve_with(out)
        self.assertEqual(caught.exception.code, "json_unreadable")
        write_listening(out, {"u0001": "ok", "u0002": "ok"}, manifest_sha="0" * 64)
        with self.assertRaises(timeline.TimelineError) as caught:
            self.approve_with(out)
        self.assertEqual(caught.exception.code, "listening_file_for_another_candidate")
        self.assertFalse((out / "english-source.approved.json").exists())

    def test_approval_refuses_a_problem_or_too_little_listening(self):
        self.assertEqual(self.run_tool(), 0)
        out = self.root / "out"
        for decisions, heard, code in (
                ({"u0001": "ok", "u0002": "start_late"}, 1.0, "listening_found_problems"),
                ({"u0001": "ok"}, 1.0, "listening_too_few_units"),
                ({"u0001": "ok", "u0002": "ok"}, 0.5, "listening_too_few_units")):
            write_listening(out, decisions, heard=heard)
            with self.assertRaises(timeline.TimelineError) as caught:
                self.approve_with(out)
            self.assertEqual(caught.exception.code, code)
        self.assertFalse((out / "english-source.approved.json").exists())

    def test_approval_requires_every_required_unit_and_records_what_was_heard(self):
        out = self.run_table({"Hello.": [0.1, 1.2], "c0001:World.": [1.15, 2.0], "World.": [1.3, 2.0]},
                             "seam-approve", "--min-listened-units", "1")
        write_listening(out, {"u0001": "ok"})
        with self.assertRaises(timeline.TimelineError) as caught:
            self.approve_with(out)
        self.assertEqual(caught.exception.code, "listening_required_units_not_heard")
        write_listening(out, {"u0001": "ok", "u0002": "ok"})
        self.assertEqual(self.approve_with(out), 0)
        approval = json.loads((out / "timeline-approval-receipt.json").read_text())
        self.assertEqual(approval["listening"]["heardUnitIds"], ["u0001", "u0002"])
        self.assertEqual(approval["listening"]["mode"], "all_units")
        self.assertEqual(approval["reviewFileSha256"], sha(out / "timeline-listening.json"))
        approved = json.loads((out / "english-source.approved.json").read_text())
        self.assertEqual(approved["review"]["reviewFileSha256"], sha(out / "timeline-listening.json"))
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 0)
        (out / "timeline-listening.json").write_text("{}", encoding="utf-8")
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 1)

    def test_sampled_listening_is_recorded_as_sampled(self):
        out = self.run_table({"Hello.": [0.1, 0.9], "World.": [1.0, 2.0]}, "sampled", "--min-listened-units", "1")
        write_listening(out, {"u0002": "ok"})
        self.assertEqual(self.approve_with(out), 0)
        listening = json.loads((out / "timeline-approval-receipt.json").read_text())["listening"]
        self.assertEqual(listening["mode"], "sampled")
        self.assertEqual(listening["heardUnitIds"], ["u0002"])
        self.assertIn("1 of 2", json.loads((out / "english-source.approved.json").read_text())["review"]["note"])


def make_anchor_fixture(root: Path) -> tuple[Path, Path]:
    """A podcast-style anchor manifest in media time, with speech starting at 1.5 s."""
    media = root / "episode.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc=0.5*sin(2*PI*(200+150*t)*t):s=16000", "-t", "4", "-ac", "1",
                    "-c:a", "pcm_s16le", str(media)], check=True)
    units = [
        {"sourceUnitId": "u0001", "english": "Hello.", "start": 1.5, "end": 2.3, "speaker": "A",
         "boundary": {"pauseAfterSeconds": 0.3}, "words": [{"text": "Hello.", "start": 1.5, "end": 2.3}]},
        {"sourceUnitId": "u0002", "english": "World.", "start": 2.6, "end": 3.4, "speaker": "B",
         "boundary": {"pauseAfterSeconds": 0.0}, "words": [{"text": "World.", "start": 2.6, "end": 3.4}]},
    ]
    manifest = root / "podcast-anchor.json"
    manifest.write_text(json.dumps({
        "schemaVersion": "sermon-sentence-anchor-manifest-v2", "status": "candidate", "releaseEligible": False,
        "input": {"mediaSha256": sha(media)}, "humanReview": {}, "sourceUnits": units,
    }), encoding="utf-8")
    return media, manifest


class AnchorModeTests(unittest.TestCase):
    def setUp(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is required")
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.media, self.manifest = make_anchor_fixture(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_anchor_mode_aligns_with_context_cuts_clips_in_media_time_and_needs_listening(self):
        out = self.root / "layer1-cohere"
        # the fake adapter answers in clip time; the window starts at 1.0 s of the media
        adapter = table_runtime(self.root, {"Hello.": [0.6, 1.25], "World.": [1.7, 2.35]}, "anchor")
        self.assertEqual(timeline.main([
            "--anchor-manifest", str(self.manifest), "--media", str(self.media), "--window-start", "1.0",
            "--out", str(out), "--aligner", "whisperx", "--runtime-python", sys.executable,
            "--adapter", str(adapter), "--chunk-target-seconds", "0.5",
        ]), 0)
        request = json.loads((out / "runtime-request.json").read_text())
        self.assertEqual([chunk["context"]["afterUnitIds"] for chunk in request["chunks"]], [["u0002"], []])
        self.assertEqual([chunk["context"]["beforeUnitIds"] for chunk in request["chunks"]], [[], ["u0001"]])
        self.assertEqual(request["chunks"][1]["text"], "Hello. World.")
        units = json.loads((out / "anchor-manifest.json").read_text())["sourceUnits"]
        self.assertEqual([(unit["start"], unit["end"]) for unit in units], [(1.6, 2.25), (2.7, 3.35)])
        import wave
        with wave.open(str(out / "source-clip.wav"), "rb") as source:
            rate = source.getframerate()
            source.setpos(int(round(0.6 * rate)))
            expected = source.readframes(int(round(1.25 * rate)) - int(round(0.6 * rate)))
        with wave.open(str(out / "review-snippets" / "u0001.wav"), "rb") as snippet:
            self.assertEqual(snippet.readframes(snippet.getnframes()), expected)
        receipt = json.loads((out / "whisperx-timeline-receipt.json").read_text())
        self.assertEqual(receipt["mode"], "anchor_manifest")
        self.assertEqual(receipt["runtime"]["producerVersion"], "whisperx-timeline-v3")
        self.assertEqual(receipt["review"]["minListenedUnits"], 2)
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 0)

        approve = ["--out", str(out), "--approve", "Tester", "--approved-at", "2026-12-08T10:00:00+00:00"]
        with self.assertRaises(timeline.TimelineError) as caught:
            timeline.main(approve)
        self.assertEqual(caught.exception.code, "listening_file_missing")
        write_listening(out, {"u0001": "ok", "u0002": "end_late"})
        with self.assertRaises(timeline.TimelineError) as caught:
            timeline.main(approve)
        self.assertEqual(caught.exception.code, "listening_found_problems")
        self.assertFalse((out / "anchor-manifest.approved.json").exists())
        write_listening(out, {"u0001": "ok", "u0002": "ok"})
        self.assertEqual(timeline.main(approve), 0)
        approved = json.loads((out / "anchor-manifest.approved.json").read_text())
        self.assertEqual(approved["status"], "timing_approved")
        self.assertEqual(approved["timelineApproval"]["heardUnitIds"], ["u0001", "u0002"])
        approval = json.loads((out / "timeline-approval-receipt.json").read_text())
        self.assertEqual(approval["listening"]["mode"], "all_units")
        self.assertEqual(approval["reviewFileSha256"], sha(out / "timeline-listening.json"))
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 0)
        (out / "timeline-listening.json").write_text("{}", encoding="utf-8")
        self.assertEqual(timeline.main(["--out", str(out), "--check"]), 1)


def load_cohere_adapter():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cohere_adapter_under_test",
                                                  ROOT / "tools" / "ops" / "cohere_align_runtime.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CohereAdapterWindowTests(unittest.TestCase):
    def test_a_context_chunk_is_aligned_over_the_producer_window_and_left_alone_across_chunks(self):
        adapter = load_cohere_adapter()
        context = {"id": "c0001", "start": 4.0, "end": 9.0, "context": {"tokensBefore": 3}}
        legacy = {"id": "c0002", "start": 9.0, "end": 12.0}
        self.assertEqual(adapter.audio_window(context, 0.35, 20.0), (4.0, 9.0))
        self.assertEqual(adapter.audio_window(legacy, 0.35, 20.0), (8.65, 12.35))
        # the context chunk overlaps the chunk before it on purpose: its words stay put
        out = [{"id": "c0000", "words": [{"text": "a", "start": 5.0, "end": 6.0}]},
               {"id": "c0001", "words": [{"text": "b", "start": 4.5, "end": 5.5}]}]
        chunks = [{"id": "c0000", "start": 3.0, "end": 7.0, "context": {}},
                  {"id": "c0001", "start": 4.0, "end": 9.0, "context": {}}]
        adapter.push_legacy_chunks_forward(chunks, out, 20.0)
        self.assertEqual(out[1]["words"][0]["start"], 4.5)
        # legacy chunks are still made one monotonic stream
        out = [{"id": "c0000", "words": [{"text": "a", "start": 5.0, "end": 6.0}]},
               {"id": "c0001", "words": [{"text": "b", "start": 5.5, "end": 6.5}]}]
        adapter.push_legacy_chunks_forward([{"id": "c0000"}, {"id": "c0001"}], out, 20.0)
        self.assertEqual(out[1]["words"][0]["start"], 6.0)


if __name__ == "__main__":
    unittest.main()
