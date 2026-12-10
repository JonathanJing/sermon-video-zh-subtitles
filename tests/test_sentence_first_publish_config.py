"""Unit tests for the page-config publish driver (``sfa_publish.py``).

The asset parity check is opt-in because it needs the local production artifacts:
run it with ``SFA_PARITY=1 python -m pytest tests/test_sentence_first_publish_config.py``.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTS = ROOT / "experiments" / "sentence-first-agent"
PAGES = EXPERIMENTS / "pages"


def load(name: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, EXPERIMENTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def shipped(page_id: str) -> dict:
    return json.loads((PAGES / f"{page_id}.json").read_text(encoding="utf-8"))


def tree_hashes(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.publish = load("sfa_publish")

    def load_mutated(self, page_id: str, mutate):
        data = shipped(page_id)
        mutate(data)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "page.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return self.publish.load_config(path, root=ROOT)

    def assert_invalid(self, page_id: str, mutate, needle: str):
        with self.assertRaises(ValueError) as caught:
            self.load_mutated(page_id, mutate)
        self.assertIn(needle, str(caught.exception))

    def test_shipped_configs_load_with_the_expected_identity(self):
        episode = self.publish.load_config(PAGES / "if-i-had-more-time-jesus-promises.json")
        self.assertEqual(episode.page_id, "if-i-had-more-time-jesus-promises")
        self.assertEqual(episode.environment, "production")
        self.assertEqual(episode.origin(), "https://ai-for-god-sermon-audio.web.app")
        self.assertEqual(episode.locales, ("zh-Hans", "ko", "es"))
        self.assertEqual(episode.sentences, 946)
        clip = self.publish.load_config(PAGES / "sentence-first-clip-20261023.json")
        self.assertEqual(clip.environment, "dev")
        self.assertEqual(clip.origin(), "https://ai-for-god-sermon-audio-dev.web.app")
        self.assertEqual(clip.locales, ("zh-Hans", "ko"))
        self.assertEqual(clip.english_reference_mode, "clip")

    def test_independent_podcast_audio_keeps_the_full_dub(self):
        podcast = self.publish.load_config(PAGES / "if-i-had-more-time-jesus-is-just.json", root=ROOT)
        self.assertEqual(podcast.media_type, "podcast")
        self.assertTrue(podcast.independent_audio())
        synchronized = self.publish.load_config(PAGES / "revelation-jesus-marks-his-own-20261101.json", root=ROOT)
        self.assertFalse(synchronized.independent_audio())

    def test_unknown_key_is_rejected(self):
        self.assert_invalid("if-i-had-more-time-jesus-promises",
                            lambda data: data.update({"environmnet": "dev"}),
                            "environmnet")

    def test_misspelled_nested_key_is_rejected(self):
        self.assert_invalid("if-i-had-more-time-jesus-promises",
                            lambda data: data["source"].update({"englishSourc": "x"}),
                            "englishSourc")

    def test_meta_must_cover_exactly_the_locales(self):
        def mutate(data):
            data["meta"].pop("ko")
        self.assert_invalid("if-i-had-more-time-jesus-promises", mutate, "meta must cover exactly the locales")

    def test_release_template_must_include_the_environment(self):
        self.assert_invalid("if-i-had-more-time-jesus-promises",
                            lambda data: data.update({"releasePackageId": "{pageId}-{locale}-v1"}),
                            "environment")

    def test_translation_basis_must_cover_each_locale_or_a_default(self):
        def mutate(data):
            data["candidate"]["translationBasis"] = {"ko": "ko: x"}
        self.assert_invalid("if-i-had-more-time-jesus-promises", mutate, "translationBasis needs")

    def test_default_target_locale_must_be_a_locale(self):
        self.assert_invalid("if-i-had-more-time-jesus-promises",
                            lambda data: data.update({"defaultTargetLocale": "fr"}),
                            "defaultTargetLocale")

    def test_window_must_be_ordered(self):
        def mutate(data):
            data["source"]["window"] = {"start": 10.0, "end": 5.0}
        self.assert_invalid("if-i-had-more-time-jesus-promises", mutate, "window")

    def test_approved_candidate_mode_resolves_its_path(self):
        def mutate(data):
            data["candidate"]["approved"] = {
                "zh-Hans": "artifacts/podcasts/x/layer2/zh-Hans/candidate-approved.json"}
        cfg = self.load_mutated("if-i-had-more-time-jesus-promises", mutate)
        self.assertEqual(cfg.approved_candidates["zh-Hans"],
                         ROOT / "artifacts/podcasts/x/layer2/zh-Hans/candidate-approved.json")

    def test_approved_candidate_locale_must_be_a_locale(self):
        def mutate(data):
            data["candidate"]["approved"] = {"fr": "artifacts/x.json"}
        self.assert_invalid("if-i-had-more-time-jesus-promises", mutate, "approved locale")

    def test_environment_selects_the_hosting_origin(self):
        def mutate(data):
            data["environment"] = "dev"
        dev = self.load_mutated("if-i-had-more-time-jesus-promises", mutate)
        prod = self.publish.load_config(PAGES / "if-i-had-more-time-jesus-promises.json")
        self.assertEqual(dev.origin(), "https://ai-for-god-sermon-audio-dev.web.app")
        self.assertEqual(prod.origin(), "https://ai-for-god-sermon-audio.web.app")

    def test_voices_from_speakers_are_sorted_and_explicit_lists_kept(self):
        cfg = self.publish.load_config(PAGES / "sentence-first-clip-20261023.json")
        sentences = [{"speakerId": "steve_bang_lee"}, {"speakerId": "john_thomas"}, {"speakerId": "steve_bang_lee"}]
        self.assertEqual(cfg.voices_for(sentences), ["john_thomas", "steve_bang_lee"])
        explicit = dataclasses.replace(cfg, voices=("steve_bang_lee", "john_thomas"))
        self.assertEqual(explicit.voices_for(sentences), ["steve_bang_lee", "john_thomas"])

    def test_release_id_uses_the_page_locale_and_environment(self):
        cfg = self.publish.load_config(PAGES / "if-i-had-more-time-jesus-promises.json")
        self.assertEqual(cfg.release_id("ko"),
                         "if-i-had-more-time-jesus-promises-ko-production-v1")

    def test_validate_reports_a_missing_input_before_any_write(self):
        cfg = self.publish.load_config(PAGES / "if-i-had-more-time-jesus-promises.json")
        missing = dataclasses.replace(cfg, english_source_path=Path("/nonexistent/english-source.json"))
        with self.assertRaises(ValueError) as caught:
            self.publish.cmd_validate(missing)
        self.assertIn("English source package missing", str(caught.exception))

    def test_assets_refuses_an_existing_output_directory(self):
        cfg = self.publish.load_config(PAGES / "if-i-had-more-time-jesus-promises.json")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_assets(cfg, Path(tmp))
        self.assertIn("Use a new assets directory", str(caught.exception))


class TitleTableTest(unittest.TestCase):
    def setUp(self):
        self.publish = load("sfa_publish")

    def test_parses_the_repository_title_table(self):
        table = self.publish.parse_title_table(ROOT / "docs/series-sermon-titles.zh.md")
        self.assertIn("revelation-comfort-and-hope", table)
        section = table["revelation-comfort-and-hope"]
        week6 = next(row for row in section["rows"] if row["week"] == 6)
        self.assertEqual(week6["english"], "Jesus sends and resurrects His own")
        self.assertEqual(week6["zh"], "耶稣差遣属祂的人，并使他们复活")
        self.assertEqual(week6["ko"], "예수님은 자기 백성을 보내시고 다시 살리십니다")
        self.assertEqual(section["differences"][6]["published"], "耶稣差遣并使属祂的人复活")

    def test_shipped_configs_pass_their_title_check(self):
        for page_id in ("if-i-had-more-time-jesus-promises", "sentence-first-clip-20261023"):
            with self.subTest(page=page_id):
                cfg = self.publish.load_config(PAGES / f"{page_id}.json")
                result = self.publish.cmd_check_title(cfg)
                self.assertTrue(result["ok"], result["problems"])
                self.assertEqual(result["expected"], result["actual"])
                self.assertEqual(result["mode"], "published")

    def _table_config(self, root: Path, mutate=None):
        table = root / "titles.zh.md"
        table.write_text("# 测试标题表\n\n## 测试系列（`test-series`）\n\n"
                         "| 周次 | 日期 | 英文原标题 | 经文 | 讲员 | 中文 | 韩文 | 西班牙语 |\n"
                         "|---|---|---|---|---|---|---|---|\n"
                         "| 1 | 2026-11-01 | Test episode | 约 1 | Tester | 测试标题 | 테스트 제목 | Título |\n",
                         encoding="utf-8")
        config = minimal_config(root)
        data = json.loads(config.read_text(encoding="utf-8"))
        data["meta"]["zh-Hans"] = {"title": "测试系列 · 测试标题", "series": "测试系列", "scripture": "约 1",
                                   "badge": "b", "source": "s", "note": "n"}
        data["title"] = "测试系列 · 测试标题"
        data["titleCheck"] = {"englishTitle": "Test episode", "mode": "table", "table": "titles.zh.md"}
        if mutate:
            mutate(data)
        config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return self.publish.load_config(config, root=root)

    def test_table_mode_passes_when_the_page_titles_come_from_the_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._table_config(Path(tmp))
            result = self.publish.cmd_check_title(cfg)
            self.assertTrue(result["ok"], result["problems"])
            self.assertEqual(result["expected"]["zh-Hans"], "测试系列 · 测试标题")

    def test_table_mode_reports_a_title_that_was_not_taken_from_the_table(self):
        def mutate(data):
            data["meta"]["zh-Hans"]["title"] = "测试系列 · 自造标题"
            data["title"] = "测试系列 · 自造标题"
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._table_config(Path(tmp), mutate)
            result = self.publish.cmd_check_title(cfg)
            self.assertFalse(result["ok"])
            self.assertIn("自造标题", result["problems"][0]["detail"])

    def test_approved_exception_needs_a_reason_and_an_approver(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = minimal_config(root)
            data = json.loads(config.read_text(encoding="utf-8"))
            data["titleCheck"] = {"englishTitle": "Test episode", "mode": "approved_exception",
                                  "publishedTitles": {"zh-Hans": "测试页"}, "reason": "custom title",
                                  "table": "titles.zh.md"}
            config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            cfg = self.publish.load_config(config, root=root)
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_check_title(cfg)
            self.assertIn("approvedBy", str(caught.exception))
            data["titleCheck"]["approvedBy"] = "user (chat, 2026-10-31)"
            config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            cfg = self.publish.load_config(config, root=root)
            self.assertTrue(self.publish.cmd_check_title(cfg)["ok"])

    def test_unknown_english_title_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = minimal_config(root)
            data = json.loads(config.read_text(encoding="utf-8"))
            data["titleCheck"]["englishTitle"] = "No such episode"
            config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            cfg = self.publish.load_config(config, root=root)
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_check_title(cfg)
            self.assertIn("matches 0 rows", str(caught.exception))

    def test_unknown_title_check_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = minimal_config(root)
            data = json.loads(config.read_text(encoding="utf-8"))
            data["titleCheck"]["tabel"] = "titles.zh.md"
            config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                self.publish.load_config(config, root=root)
            self.assertIn("tabel", str(caught.exception))

    def test_preflight_requires_a_title_check_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            config = minimal_config(root)
            data = json.loads(config.read_text(encoding="utf-8"))
            data.pop("titleCheck")
            config.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            cfg = self.publish.load_config(config, root=root)
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_preflight(cfg, allow_missing_decisions=True)
            self.assertIn("titleCheck", str(caught.exception))
            result = self.publish.cmd_preflight(cfg, allow_missing_decisions=True,
                                                allow_missing_title_check=True)
            self.assertTrue(result["ok"])
            self.assertIn("skipped", result["titleCheck"])


def make_staged_assets(root: Path, *, page_id: str = "test-page", locale: str = "zh-Hans"):
    """A stage1-like snapshot (assets already copied, catalog has no page) plus the assets dir."""
    snapshot, assets = root / "stage1", root / "assets"
    public = snapshot / "public"
    paths = {"page": f"/pages/{page_id}/{locale}/index.html",
             "content": f"/content/{page_id}/{locale}.json",
             "captions": f"/captions/{page_id}/{locale}.json",
             "audio": f"/media/{page_id}/{locale}.mp3"}
    payloads = {"page": b"<html>page</html>",
                "content": json.dumps({"pageId": page_id, "targetLocale": locale, "cues": []}).encode(),
                "captions": json.dumps({"pageId": page_id, "locale": locale, "cues": []}).encode(),
                "audio": b"mp3"}
    release_assets = []
    for role, path in paths.items():
        target = public / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payloads[role])
        release_assets.append({"role": role, "path": path, "sha256": sha256_bytes(payloads[role])})
    (public / "multilingual-v3.json").write_text(json.dumps({
        "schemaVersion": "sermon-multilingual-catalog-v3", "pages": []}), encoding="utf-8")
    release = {"schemaVersion": "sermon-target-language-release-package-v2",
               "pageId": page_id, "targetLocale": locale, "contentLocale": locale,
               "audioLocale": locale, "interfaceLocale": locale, "packageId": f"{page_id}-{locale}-dev-v1",
               "status": "candidate", "assets": release_assets}
    release_path = assets / "releases" / f"{locale}.json"
    release_path.parent.mkdir(parents=True, exist_ok=True)
    release_path.write_text(json.dumps(release), encoding="utf-8")
    return snapshot, assets


class FirstDeployCheckTest(unittest.TestCase):
    def setUp(self):
        self.publish = load("sfa_publish")

    def test_staged_assets_pass_before_the_first_deploy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            snapshot, assets = make_staged_assets(root)
            result = self.publish.cmd_publish_check(cfg, snapshot, assets=assets)
            self.assertTrue(result["ok"], result["problems"])
            self.assertEqual(result["mode"], "staged-assets")
            self.assertEqual(result["staleReferences"], [])

    def test_staged_assets_catch_a_changed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            snapshot, assets = make_staged_assets(root)
            (snapshot / "public/content/test-page/zh-Hans.json").write_bytes(b"tampered")
            result = self.publish.cmd_publish_check(cfg, snapshot, assets=assets)
            self.assertFalse(result["ok"])
            self.assertTrue(any("hash differs from the release" in problem["detail"]
                                for problem in result["problems"]))

    def test_staged_assets_reject_a_page_already_in_the_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            snapshot, assets = make_staged_assets(root)
            catalog = json.loads((snapshot / "public/multilingual-v3.json").read_text())
            catalog["pages"].append({"id": "test-page"})
            (snapshot / "public/multilingual-v3.json").write_text(json.dumps(catalog), encoding="utf-8")
            result = self.publish.cmd_publish_check(cfg, snapshot, assets=assets)
            self.assertFalse(result["ok"])
            self.assertTrue(any("already in a snapshot catalog" in problem["detail"]
                                for problem in result["problems"]))


class PublishGateTighteningTest(unittest.TestCase):
    def setUp(self):
        self.publish = load("sfa_publish")

    def test_preflight_fails_without_the_full_preflight_journal_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            (root / "runs/run/journal.ndjson").unlink()
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_preflight(cfg, allow_missing_decisions=True)
            self.assertIn("journal.ndjson", str(caught.exception))
            result = self.publish.cmd_preflight(cfg, allow_missing_decisions=True,
                                                allow_missing_journal_gates=True)
            self.assertTrue(result["ok"])

    def test_preflight_rejects_an_unheard_note_and_tolerates_a_naive_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            verdict = root / "verdict.json"
            data = json.loads(verdict.read_text())
            data["note"] = "未听审"
            verdict.write_text(json.dumps(data), encoding="utf-8")
            cfg = self.publish.load_config(minimal_config(root), root=root)
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_preflight(cfg, allow_missing_decisions=True)
            self.assertIn("未听审", str(caught.exception))
            data.pop("note")
            data["reviewedAt"] = "2026-10-30T00:00:00"  # no offset
            verdict.write_text(json.dumps(data), encoding="utf-8")
            result = self.publish.cmd_preflight(cfg, allow_missing_decisions=True)
            self.assertTrue(result["ok"])
            self.assertTrue(any("timezone" in warning for warning in result["warnings"]))


class AssetsParityTest(unittest.TestCase):
    """The migrated config must reproduce the legacy driver's bytes exactly."""

    CASES = (("publish_jesus_promises_page.py", "if-i-had-more-time-jesus-promises"),
             ("publish_clip_page_dev.py", "sentence-first-clip-20261023"))

    def test_legacy_and_config_driven_assets_match(self):
        if os.environ.get("SFA_PARITY") != "1":
            self.skipTest("set SFA_PARITY=1 (and keep the local artifacts) to run the byte-parity check")
        for driver, page_id in self.CASES:
            with self.subTest(page=page_id), tempfile.TemporaryDirectory() as tmp:
                if not (ROOT / "artifacts/sentence-first-agent" / shipped(page_id)["runs"]
                        [shipped(page_id)["locales"][0]]).is_dir():
                    self.skipTest("local run artifacts are missing")
                old, new = Path(tmp) / "old", Path(tmp) / "new"
                env = dict(os.environ, PYTHONPATH=os.pathsep.join(
                    [str(ROOT / "packages/production/src"), str(ROOT)]))
                subprocess.run([sys.executable, str(EXPERIMENTS / driver), "assets", "--out", str(old)],
                               cwd=ROOT, env=env, check=True, capture_output=True)
                subprocess.run([sys.executable, str(EXPERIMENTS / "sfa_publish.py"),
                                "--config", str(PAGES / f"{page_id}.json"), "assets", "--out", str(new)],
                               cwd=ROOT, check=True, capture_output=True)
                self.assertEqual(tree_hashes(old), tree_hashes(new))


if __name__ == "__main__":
    unittest.main()

def minimal_config(root: Path, *, page_id: str = "test-page", locale: str = "zh-Hans",
                   english_source: Path | None = None, verdict: Path | None = None) -> Path:
    english_source = english_source or (root / "english-source.json")
    verdict = verdict or (root / "verdict.json")
    config = {
        "schemaVersion": "sentence-first-page-config-v1",
        "pageId": page_id,
        "environment": "dev",
        "locales": [locale],
        "defaultTargetLocale": locale,
        "runsRoot": "runs",
        "runs": {locale: "run"},
        "source": {"url": "https://example.test/sermon", "date": "2026-10-31",
                   "window": {"start": 0.0, "end": 10.0},
                   "englishSource": str(english_source.relative_to(root))},
        "sentences": 1,
        "speakers": "Tester",
        "category": {"schemaVersion": "sermon-page-display-category-v1", "labels": {"zh-Hans": "测试"}},
        "title": "测试页",
        "meta": {locale: {"title": "测试页", "series": "系列", "scripture": "经文",
                          "badge": {"zh-Hans": "提前授权", "ko": "승인 배포", "es": "autorizada"}[locale],
                          "source": "来源", "note": "备注"}},
        "verdict": str(verdict.relative_to(root)),
        "candidate": {"schemaVersion": "sentence-first-episode-candidate-v1",
                      "translationBasis": {"default": "{locale}: test"}},
        "audioPackage": {"schemaVersion": "sentence-first-episode-audio-package-v1",
                         "voices": "from-speakers", "synchronization": "test"},
        "releasePackageId": "{pageId}-{locale}-{environment}-v1",
        "verify": {"schemaVersion": "sentence-first-episode-http-verification-v1"},
        "englishReference": {"mode": "full"},
    }
    table = root / "titles.zh.md"
    if not table.exists():
        table.write_text("# 测试标题表\n\n## 测试系列（`test-series`）\n\n"
                         "| 周次 | 日期 | 英文原标题 | 经文 | 讲员 | 中文 | 韩文 | 西班牙语 |\n"
                         "|---|---|---|---|---|---|---|---|\n"
                         "| 1 | 2026-11-01 | Test episode | 约 1 | Tester | 测试页 | 테스트 | Prueba |\n",
                         encoding="utf-8")
    config["titleCheck"] = {"englishTitle": "Test episode", "mode": "published",
                            "publishedTitles": {locale: "测试页"}, "reason": "test fixture",
                            "table": "titles.zh.md"}
    path = root / "pages" / f"{page_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    return path


def minimal_inputs(root: Path, *, page_id: str = "test-page", locale: str = "zh-Hans") -> tuple[Path, Path]:
    """An english source package, a verdict and one run dir, enough for the publish preflight."""
    english = root / "english-source.json"
    english.write_text(json.dumps({
        "schemaVersion": "sermon-english-source-package-v1",
        "status": "ready_for_translation", "translationEligible": True,
        "source": {"sourceUrl": "https://example.test/sermon",
                   "sourceUrlHash": hashlib.sha256(b"https://example.test/sermon").hexdigest(),
                   "media": {"sha256": "a" * 64},
                   "approvedWindow": {"humanApproval": True, "status": "approved"}},
        "review": {"humanApproval": True},
    }), encoding="utf-8")
    run = root / "runs" / "run"
    (run / "tts").mkdir(parents=True)
    for name, text in (("sentences.jsonl", '{"id": "s0001", "sourceUnitId": "u1", "start": 0, "end": 1}\n'),
                       ("translations.jsonl", '{"id": "s0001", "target": "测试"}\n'),
                       ("speech.jsonl", '{"id": "s0001", "spokenText": "测试"}\n'),
                       ("schedule.json", '{"sentences": [{"id": "s0001", "actualStart": 0, "dubSeconds": 1}]}\n')):
        (run / name).write_text(text, encoding="utf-8")
    (run / "track.wav").write_bytes(b"RIFF-track")
    (run / "journal.ndjson").write_text(
        "".join(json.dumps({"at": "2026-10-30T00:00:00+00:00", "stage": stage, "event": "finished"}) + "\n"
                for stage in ("l1.preflight", "l2.consistency")), encoding="utf-8")
    track_sha = hashlib.sha256(b"RIFF-track").hexdigest()
    verdict = root / "verdict.json"
    verdict.write_text(json.dumps({
        "schemaVersion": "sentence-first-human-review-verdict-v1", "pageId": page_id,
        "verdict": "approved", "reviewer": "tester", "reviewedAt": "2026-10-30T00:00:00+00:00",
        "locales": {locale: {"trackWavSha256": track_sha, "trackSeconds": 1.0}},
    }), encoding="utf-8")
    return english, verdict


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json_sha(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def make_publish_snapshot(root: Path, *, page_id: str = "test-page", locale: str = "zh-Hans",
                          english_sha: str, release_status: str = "published_http_verified",
                          english_reference: bool = True, announcement_release_sha: str | None = None,
                          cue_text: str = "x") -> Path:
    public = root / "public"
    content_bytes = json.dumps({"pageId": page_id, "locale": locale, "targetLocale": locale,
                                "status": "human_reviewed", "durationSeconds": 10.0,
                                "englishSourcePackageJsonSha256": english_sha,
                                "targetLanguageCandidateJsonSha256": "c" * 64,
                                "cues": [{"start": 0, "end": 1, "sourceUnitIds": ["u1"],
                                          "text": cue_text, "textGroupId": "t1"}]}, ensure_ascii=False).encode()
    captions_bytes = json.dumps({"pageId": page_id, "locale": locale, "audioPackageJsonSha256": "d" * 64,
                                 "cues": [{"start": 0, "end": 1, "sourceUnitIds": ["u1"],
                                           "text": cue_text, "textGroupId": "t1"}]}, ensure_ascii=False).encode()
    page_bytes = b"<html>page</html>"
    audio_bytes = b"mp3-bytes"
    paths = {"page": f"/pages/{page_id}/{locale}/index.html",
             "content": f"/content/{page_id}/{locale}.json",
             "captions": f"/captions/{page_id}/{locale}.json",
             "audio": f"/media/{page_id}/{locale}.mp3"}
    payloads = {"page": page_bytes, "content": content_bytes, "captions": captions_bytes, "audio": audio_bytes}
    assets = []
    for role, path in paths.items():
        target = public / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payloads[role])
        assets.append({"role": role, "path": path, "sha256": sha256_bytes(payloads[role])})
    release = {"pageId": page_id, "targetLocale": locale, "status": release_status,
               "targetLanguageCandidateJsonSha256": "c" * 64,
               "targetLanguageAudioPackageJsonSha256": "d" * 64, "assets": assets}
    release_path = public / "releases-v2" / page_id / f"{locale}.json"
    release_path.parent.mkdir(parents=True, exist_ok=True)
    release_path.write_bytes(json.dumps(release, ensure_ascii=False).encode())
    release_sha = sha256_bytes(release_path.read_bytes())
    catalog = {"schemaVersion": "sermon-multilingual-catalog-v3", "pages": [{
        "id": page_id, "sourceIdentitySha256": english_sha,
        "targets": {locale: {"releasePackageUrl": f"/releases-v2/{page_id}/{locale}.json",
                             "releasePackageJsonSha256": release_sha}}}]}
    (public / "multilingual-v3.json").write_text(json.dumps(catalog), encoding="utf-8")
    if english_reference:
        reference = {"pageId": page_id, "targets": {locale: {
            "contentSha256": sha256_bytes(content_bytes), "captionsSha256": sha256_bytes(captions_bytes),
            "releasePackageJsonSha256": release_sha,
            "blocks": [{"textGroupId": "t1", "sourceUnitIds": ["u1"], "english": cue_text}]}}}
        ref_path = public / "english-reference" / f"{page_id}.json"
        ref_path.parent.mkdir(parents=True, exist_ok=True)
        ref_path.write_text(json.dumps(reference), encoding="utf-8")
    announcements = {"schemaVersion": "tongxing-weekly-announcements-v1", "announcements": [
        {"pageID": page_id, "locale": locale,
         "releaseSHA256": announcement_release_sha or release_sha, "sourceIdentitySHA256": english_sha}]}
    (public / "weekly-announcements-v1.json").write_text(json.dumps(announcements), encoding="utf-8")
    return root


def make_stage2_inputs(root: Path, publish):
    source_path, _ = minimal_inputs(root)
    source = json.loads(source_path.read_bytes())
    cfg = publish.load_config(minimal_config(root), root=root)
    cfg = dataclasses.replace(cfg, category={
        "schemaVersion": "sermon-page-display-category-v1", "labels": {"en": "Sunday sermon"},
    })

    def evidence(name, value):
        path = root / name
        publish.write_json(path, value)
        return {"path": str(path), "sha256": publish.sha_file(path), "jsonSha256": canonical_json_sha(value)}

    transcript = evidence("segments.json", {"segments": []})
    anchors = evidence("anchors.json", {"input": {"mfaSegmentsSha256": transcript["sha256"]},
        "sourceUnits": [{"sourceUnitId": "u1", "english": "Grace to you."}]})
    checks = dict.fromkeys(("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries"), "approved")
    approval = {"humanApproval": True, "checks": checks, "reviewedSourceUnitIds": ["u1"]}
    receipt = evidence("approval.json", {**approval, "anchorManifestJsonSha256": anchors["jsonSha256"],
                                         "alignedSegmentsSha256": transcript["sha256"]})
    source["source"]["approvedWindow"]["evidence"] = evidence("window.json", {"approved": True})
    source.update(transcript={"artifact": transcript}, anchors={"artifact": anchors, "sourceUnitCount": 1},
                  review={**approval, "evidence": receipt})
    publish.write_json(source_path, source)
    source_sha = canonical_json_sha(source)

    def release_fixture(snapshot, page_id, *, already_live):
        public = make_publish_snapshot(snapshot, page_id=page_id, english_sha=source_sha, english_reference=False) / "public"
        locale = cfg.default_target_locale
        content_path = public / f"content/{page_id}/{locale}.json"
        content = json.loads(content_path.read_bytes())
        publish.write_json(content_path, {**content, "sourceMediaSha256": source["source"]["media"]["sha256"]})
        release_path = public / f"releases-v2/{page_id}/{locale}.json"
        release = json.loads(release_path.read_bytes())
        next(row for row in release["assets"] if row["role"] == "content")["sha256"] = publish.sha_file(content_path)
        pending = {"status": "not_run", "evidenceSha256": None}
        release.update(schemaVersion="sermon-target-language-release-package-v2", packageId=page_id + "-release",
                       sourceLocale="en", audioLocale=locale, contentLocale=locale, interfaceLocale=locale,
                       contentStatus="human_reviewed", audioStatus="human_reviewed", issues=[],
                       spokenTargetLanguageCandidateJsonSha256=release["targetLanguageCandidateJsonSha256"],
                       status="published_http_verified" if already_live else "candidate",
                       httpVerification={"status": "pass", "evidenceSha256": "f" * 64} if already_live else pending,
                       deviceAcceptance=pending, venueAcceptance=pending)
        publish.write_json(release_path, release)
        return release_path

    baseline = root / "baseline"
    previous = dataclasses.replace(cfg, page_id="previous-page", date="2026-10-24")
    previous_release = release_fixture(baseline, previous.page_id, already_live=True)
    historical = publish._page_entry(previous, source, source_sha, {cfg.default_target_locale: {
        "releasePackageUrl": "/" + previous_release.relative_to(baseline / "public").as_posix(),
        "releasePackageJsonSha256": publish.sha_file(previous_release), "capabilities": ["text", "captions", "audio"],
        "contentStatus": "human_reviewed", "audioStatus": "human_reviewed",
    }})
    c = publish.contract
    v5 = {"schemaVersion": c.CATALOG_V5, "defaultPageId": previous.page_id,
          "generatedAt": "2026-10-24T00:00:00Z", "pages": [historical]}
    v4 = c.project_legacy_catalog_v4(v5)
    for version, catalog in [(c.CATALOG_V5, v5), (c.CATALOG_V4, v4), (c.CATALOG_V3, c.project_human_catalog(v4))]:
        publish.write_json(baseline / "public" / c.CATALOG_FILES[version], catalog)
    # A pre-existing reference at this page's fixed URL is an allowed replacement.
    publish.write_json(baseline / f"public/english-reference/{cfg.page_id}.json", {"previous": True})
    target = publish.bl.hosting_target(cfg.environment)
    version = f"sites/{target['site']}/versions/baseline"
    publish.write_json(baseline / "firebase.json", {"hosting": {"public": "public"}})
    publish.write_json(baseline / "baseline-receipt.json", {**target, "baselineVersion": version})

    assets = root / "assets"
    candidate_release = release_fixture(assets, cfg.page_id, already_live=False)
    (assets / "releases").mkdir()
    candidate_release.rename(assets / f"releases/{cfg.default_target_locale}.json")
    for rel in ("multilingual-v3.json", "weekly-announcements-v1.json"):
        (assets / "public" / rel).unlink()
    stage1 = root / "stage1"
    publish.cmd_stage1(cfg, baseline, assets, stage1)
    publish.write_json(stage1 / "deployment-attempt-v2.json", {
        "intent": {**target, "environment": cfg.environment},
        "status": "deployed", "baselineVersion": version, "newVersion": f"sites/{target['site']}/versions/stage1",
        "catalogSha256": publish.sha_file(stage1 / "public/multilingual-v3.json"),
    })
    http_evidence = root / "http-verification.json"
    publish.write_json(http_evidence, {"status": "pass"})
    return cfg, stage1, assets, http_evidence


class StageTwoSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.publish = load("sfa_publish")
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.cfg, self.stage1, self.assets, self.evidence = make_stage2_inputs(self.root, self.publish)
        self.out = self.root / "stage2"

    def stage2(self, *, with_english=True):
        return self.publish.cmd_stage2(self.cfg, self.stage1, self.assets, self.evidence, self.out,
                                       with_english=with_english)

    def test_stage2_builds_and_seals_one_complete_snapshot(self):
        p = self.publish
        before = tree_hashes(self.stage1)
        with (mock.patch.object(p.snapshot_clone, "clone_tree", wraps=p.snapshot_clone.clone_tree) as clone,
              mock.patch.object(p.bl, "files_report", wraps=p.bl.files_report) as scan,
              mock.patch.object(p.contract, "validate_catalog_snapshot", wraps=p.contract.validate_catalog_snapshot) as validate):
            result = self.stage2()
        self.assertEqual((clone.call_count, scan.call_count, validate.call_count), (1, 1, 1))
        self.assertEqual(tree_hashes(self.stage1), before)
        reference_url = f"/english-reference/{self.cfg.page_id}.json"
        reference = self.out / "public" / reference_url.lstrip("/")
        seal = json.loads((self.out / "seal-report.json").read_bytes())
        reference_sha = p.sha_file(reference)
        self.assertIn({"path": reference_url, "sha256": reference_sha, "bytes": reference.stat().st_size}, seal["files"])
        self.assertIn(reference_url.lstrip("/"), result["changed"])
        self.assertEqual(result["englishReference"], {"path": reference_url, "sha256": reference_sha,
                                                     "blocks": {"zh-Hans": 1}})
        catalog = p.contract.validate_catalog_snapshot(self.out)
        target = next(page for page in catalog["pages"] if page["id"] == self.cfg.page_id)["targets"]["zh-Hans"]
        binding = json.loads(reference.read_bytes())["targets"]["zh-Hans"]
        self.assertEqual(binding["releasePackageJsonSha256"], target["releasePackageJsonSha256"])
        self.assertEqual(binding["blocks"][0]["english"], "Grace to you.")
        self.assertTrue(p.cmd_publish_check(self.cfg, self.out, require_english_reference=True)["ok"])
        config = json.loads((self.out / "publish-config.json").read_bytes())
        self.assertEqual(config["snapshot"], str(self.out))
        self.assertTrue(config["baseline_version"].endswith("/versions/stage1"))
        self.assertFalse(list(self.root.glob(".stage2-*")))

    def test_unbound_english_evidence_does_not_publish_a_candidate(self):
        (self.root / "approval.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Byte hash mismatch"):
            self.stage2()
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".stage2-*")))

    def test_final_seal_rejects_corrupted_assets_and_cleans_up(self):
        (self.stage1 / f"public/media/{self.cfg.page_id}/zh-Hans.mp3").write_bytes(b"different audio")
        with self.assertRaisesRegex(ValueError, "Missing baseline release asset"):
            self.stage2()
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".stage2-*")))

    def test_stage2_leaves_an_existing_output_directory_untouched(self):
        self.out.mkdir()
        sentinel = self.out / "operator-file"
        sentinel.write_text("keep")
        with self.assertRaisesRegex(ValueError, "Use a new snapshot directory"):
            self.stage2()
        self.assertEqual(list(self.out.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_text(), "keep")


class PublishGateTest(unittest.TestCase):
    def setUp(self):
        self.publish = load("sfa_publish")

    def test_preflight_passes_with_complete_inputs_and_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _ = minimal_inputs(root)
            config = minimal_config(root)
            run = root / "runs" / "run"
            (run / "decisions.json").write_text(json.dumps({
                "schemaVersion": "sentence-first-frozen-decisions-v1", "locales": ["zh-Hans"],
                "sync": False, "publish": True, "title": "测试页", "form": "clip"}), encoding="utf-8")
            cfg = self.publish.load_config(config, root=root)
            result = self.publish.cmd_preflight(cfg)
            self.assertTrue(result["ok"])
            self.assertEqual(result["decisions"]["zh-Hans"]["title"], "测试页")

    def test_preflight_fails_on_a_track_that_changed_after_the_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            (root / "runs/run/track.wav").write_bytes(b"changed-after-review")
            with self.assertRaises(ValueError) as caught:
                self.publish.cmd_preflight(cfg, allow_missing_decisions=True)
            self.assertIn("changed after the review", str(caught.exception))

    def test_publish_check_passes_on_a_consistent_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            english, _ = minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            english_sha = canonical_json_sha(json.loads(english.read_text(encoding="utf-8")))
            snapshot = make_publish_snapshot(root / "snap", english_sha=english_sha)
            result = self.publish.cmd_publish_check(cfg, snapshot, require_english_reference=True,
                                                    require_announcements=True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["problems"], [])
            self.assertEqual(result["checked"]["englishReference"]["locales"], ["zh-Hans"])

    def test_publish_check_rejects_a_reference_that_binds_older_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            english, _ = minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            english_sha = canonical_json_sha(json.loads(english.read_text(encoding="utf-8")))
            snapshot = make_publish_snapshot(root / "snap", english_sha=english_sha)
            reference = snapshot / "public/english-reference/test-page.json"
            data = json.loads(reference.read_text())
            data["targets"]["zh-Hans"]["contentSha256"] = "0" * 64
            reference.write_text(json.dumps(data), encoding="utf-8")
            result = self.publish.cmd_publish_check(cfg, snapshot)
            self.assertFalse(result["ok"])
            self.assertTrue(any("older content" in problem["detail"] for problem in result["problems"]))

    def test_publish_check_detects_a_stale_announcement_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            english, _ = minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            old_snapshot = make_publish_snapshot(root / "old", english_sha="0" * 64, cue_text="old")
            old_release = hashlib.sha256((old_snapshot / "public/releases-v2/test-page/zh-Hans.json").read_bytes()).hexdigest()
            current = make_publish_snapshot(root / "new", english_sha="0" * 64,
                                            announcement_release_sha=old_release, cue_text="new")
            result = self.publish.cmd_publish_check(cfg, current, baseline=old_snapshot)
            self.assertFalse(result["ok"])
            self.assertTrue(any("announcement binds an older release" in problem["detail"]
                                for problem in result["problems"]))
            self.assertTrue(result["staleReferences"])
            self.assertTrue(any(item["path"].endswith("weekly-announcements-v1.json")
                                for item in result["staleReferences"]))

    def test_publish_check_requires_the_english_reference_when_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            english, _ = minimal_inputs(root)
            cfg = self.publish.load_config(minimal_config(root), root=root)
            snapshot = make_publish_snapshot(root / "snap", english_sha="0" * 64, english_reference=False)
            result = self.publish.cmd_publish_check(cfg, snapshot, require_english_reference=True)
            self.assertFalse(result["ok"])
            self.assertTrue(any("required but missing" in problem["detail"] for problem in result["problems"]))


class ContentCueTest(unittest.TestCase):
    """Content cues are display-only on the source clock; the iOS reader rejects overlaps."""

    def setUp(self):
        self.publish = load("sfa_publish")

    def test_overlapping_sentence_times_are_clamped_for_the_ios_reader(self):
        sentences = [
            {"id": "s0001", "sourceUnitId": "u0001", "start": 0.0, "end": 1.5},
            {"id": "s0002", "sourceUnitId": "u0002", "start": 1.4, "end": 2.0},
            {"id": "s0003", "sourceUnitId": "u0003", "start": 2.0, "end": 2.0},
        ]
        translations = {f"s{i:04d}": {"target": f"t{i}"} for i in range(1, 4)}
        cues = self.publish.build_content_cues(0.0, sentences, translations)
        self.assertEqual(cues[1]["start"], 1.5)
        self.assertEqual(cues[1]["end"], 2.0)
        self.assertEqual(cues[2]["start"], 2.0)
        self.assertEqual(cues[2]["end"], 2.001)
        self.publish.ios_cue_check(cues, 10.0, True)

    def test_clean_times_are_kept(self):
        sentences = [{"id": "s0001", "sourceUnitId": "u0001", "start": 1.0, "end": 2.0}]
        cues = self.publish.build_content_cues(0.5, sentences, {"s0001": {"target": "x"}})
        self.assertEqual(cues[0]["start"], 1.5)
        self.assertEqual(cues[0]["end"], 2.5)
        self.publish.ios_cue_check(cues, 10.0, True)


if __name__ == "__main__":
    unittest.main()
