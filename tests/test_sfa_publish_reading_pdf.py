"""Reading-PDF archive step: a passed readback also stores the weekly PDF, observing only.

The step must name the object from the page (never from a guess), report success only for a
verified upload, and never turn a publishing result into a failure.
"""
from __future__ import annotations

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
PATH = ROOT / "experiments" / "sentence-first-agent" / "sfa_publish.py"


def load():
    spec = importlib.util.spec_from_file_location("sfa_publish_reading_pdf", PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["sfa_publish_reading_pdf"] = module
    spec.loader.exec_module(module)
    return module


VERIFIED = json.dumps({
    "status": "ok", "qaStatus": "pass", "cueCount": 457,
    "gcs": {"pdf": {"uri": "gs://bkt/sundays/2026-11-22/reading-pdf/a.pdf", "verified": True},
            "qa": {"uri": "gs://bkt/sundays/2026-11-22/reading-pdf/a.qa.json", "verified": True}},
})


class Config:
    page_id = "revelation-jesus-will-return-20261122"
    date = "2026-11-22"
    title = "耶稣必再来"
    locales = ("zh-Hans", "ko", "es")
    environment = "production"

    def __init__(self, runs_root: Path):
        self.runs_root = runs_root

    def origin(self) -> str:
        return "https://example.test"

    def run_dir(self, locale: str) -> Path:
        return self.runs_root / f"20261121-jesus-will-return-{locale}"


class ReadingPdfArchiveTest(unittest.TestCase):
    def setUp(self):
        self.mod = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = Config(Path(self.tmp.name))
        self.addCleanup(os.environ.pop, "SFA_READING_PDF", None)
        self.addCleanup(os.environ.pop, "TONGXING_ARTIFACT_BUCKET", None)

    def test_object_and_local_path_come_from_the_page(self):
        local, uri = self.mod._reading_pdf_destination(self.cfg)
        self.assertEqual(uri, "gs://sermon-zh-artifacts-ai-for-god/sundays/2026-11-22/"
                              "reading-pdf/2026-11-22-耶稣必再来-中英对照阅读版.pdf")
        self.assertEqual(local.parent.name, "reading-pdf")
        self.assertEqual(local.parent.parent, self.cfg.run_dir("zh-Hans"))
        self.assertFalse(local.exists())  # the destination is named, not created, here

    def test_pdf_readback_failure_is_separate_from_the_release_checks(self):
        stage2 = Path(self.tmp.name) / "stage2"
        public = stage2 / "public"
        paths = [*self.mod.contract.CATALOG_FILES.values(),
                 *(f"releases-v2/{self.cfg.page_id}/{locale}.json" for locale in self.cfg.locales),
                 f"english-reference/{self.cfg.page_id}.json", f"downloads/{self.cfg.page_id}.json",
                 f"pdf/{self.cfg.page_id}/zh-hans-en-reading.pdf"]
        for path in paths:
            target = public / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.encode())

        def read(url):
            path = url.removeprefix(self.cfg.origin() + "/")
            return (404, b"") if path.startswith("pdf/") else (200, (public / path).read_bytes())

        with mock.patch.object(self.mod, "reader", read):
            outcome = self.mod.cmd_readback(self.cfg, stage2)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["readingPdf"]["status"], "unverified")

    def test_bucket_override_and_unsafe_title(self):
        os.environ["TONGXING_ARTIFACT_BUCKET"] = "my-bucket"
        self.cfg.title = "耶稣 / 必再来"
        local, uri = self.mod._reading_pdf_destination(self.cfg)
        self.assertTrue(uri.startswith("gs://my-bucket/sundays/2026-11-22/reading-pdf/"))
        self.assertNotIn("/", uri.split("reading-pdf/")[1])
        self.assertIn("耶稣-必再来", local.name)

    def test_verified_upload_is_reported(self):
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=VERIFIED, stderr="")
        with mock.patch.object(self.mod.subprocess, "run", return_value=completed) as run:
            report = self.mod._export_reading_pdf(self.cfg)
        self.assertEqual(report["qaStatus"], "pass")
        command = run.call_args.args[0]
        self.assertIn("workflows.dual_pdf.content_json_pdf", command)
        self.assertIn("--gcs-uri", command)
        self.assertEqual(command[command.index("--page-id") + 1], self.cfg.page_id)
        self.assertEqual(command[command.index("--base-url") + 1], self.cfg.origin())
        out = Path(command[command.index("--out") + 1])
        self.assertEqual(out.parent, self.cfg.run_dir("zh-Hans") / "reading-pdf")
        self.assertEqual(command[command.index("--gcs-uri") + 1],
                         self.mod._reading_pdf_destination(self.cfg)[1])

    def test_unverified_upload_is_not_reported_as_success(self):
        rejected = json.dumps({"qaStatus": "pass", "gcs": {"pdf": {"verified": False},
                                                          "qa": {"verified": False}}})
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=rejected, stderr="")
        with mock.patch.object(self.mod.subprocess, "run", return_value=completed):
            self.assertIsNone(self.mod._export_reading_pdf(self.cfg))

    def test_failed_export_never_raises(self):
        failed = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="boom")
        with mock.patch.object(self.mod.subprocess, "run", return_value=failed):
            self.assertIsNone(self.mod._export_reading_pdf(self.cfg))
        with mock.patch.object(self.mod.subprocess, "run", side_effect=OSError("no gcloud")):
            self.assertIsNone(self.mod._export_reading_pdf(self.cfg))

    def test_switch_skips_the_step(self):
        os.environ["SFA_READING_PDF"] = "0"
        with mock.patch.object(self.mod.subprocess, "run") as run:
            self.assertIsNone(self.mod._export_reading_pdf(self.cfg))
        run.assert_not_called()

    def weekly_snapshot(self):
        snapshot = Path(self.tmp.name) / "stage2-with-reading-pdf"
        public = snapshot / "public"
        pid = self.cfg.page_id
        content_path = f"content/{pid}/zh-Hans.json"
        english_path = f"english-reference/{pid}.json"
        pdf_path = f"pdf/{pid}/zh-hans-en-reading.pdf"
        manifest_path = f"downloads/{pid}.json"
        for relative, data in [(content_path, b"{}"), (english_path, b"{ }"), (pdf_path, b"%PDF-1.4 existing")]:
            file = public / relative
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        sha = self.mod.sha_file
        qa = {"status": "pass", "pageCount": 1, "contentSha256": sha(public / content_path),
              "englishReferenceSha256": sha(public / english_path), "pdfSha256": sha(public / pdf_path)}
        manifest = {"schemaVersion": "sermon-page-downloads-v1", "pageId": pid, "generatedAt": "2026-11-22T12:00:00Z",
                    "readingPdf": {"url": "/" + pdf_path, "sha256": qa["pdfSha256"], "bytes": (public / pdf_path).stat().st_size,
                                   "pageCount": 1, "qaStatus": "pass", "contentSha256": qa["contentSha256"],
                                   "englishReferenceSha256": qa["englishReferenceSha256"]}}
        self.mod.write_json(public / manifest_path, manifest)
        self.mod.write_json(snapshot / "pdf-qa.json", qa)
        self.mod.write_json(snapshot / "pdf-overlay.json", {"qaSha256": sha(snapshot / "pdf-qa.json"),
             "files": {"/" + name: sha(public / name) for name in (pdf_path, manifest_path)}})
        self.mod.write_json(snapshot / "seal-report.json", {"sealed": True})
        self.mod.write_json(snapshot / "deployment-attempt-v2.json", {"status": "deployed", "newVersion": "owned"})
        self.mod.write_json(snapshot.parent / "readback.json", {
            "ok": True, "snapshot": snapshot.name, "deploymentVersion": "owned", "sealSha256": sha(snapshot / "seal-report.json"),
            "readingPdf": {"status": "verified", "checks": {pdf_path: True, manifest_path: True}},
        })
        return snapshot, public / pdf_path

    def test_weekly_archive_uploads_the_verified_pdf_without_rendering_again(self):
        snapshot, pdf = self.weekly_snapshot()

        def read(url):
            return 200, (snapshot / "public" / url.removeprefix(self.cfg.origin() + "/")).read_bytes()

        def upload(existing, qa, qa_path, *, uri):
            self.assertEqual(existing.read_bytes(), pdf.read_bytes())
            self.assertEqual(qa["pdfSha256"], self.mod.sha_file(pdf))
            self.assertTrue(qa["contentSource"].startswith(self.cfg.origin()))
            qa_path.write_text(json.dumps(qa))
            return {"pdf": {"uri": uri, "verified": True}, "qa": {"uri": uri + ".qa", "verified": True}}

        with (mock.patch.object(self.mod, "reader", side_effect=read),
              mock.patch("tongxing_production.workflows.dual_pdf.content_json_pdf.publish_reading_pdf", side_effect=upload) as archive,
              mock.patch.object(self.mod.subprocess, "run") as render):
            self.assertEqual(self.mod._weekly_reading_pdf(self.cfg, snapshot, "archive")["status"], "archived")
            self.assertEqual(self.mod._weekly_reading_pdf(self.cfg, snapshot, "archive")["status"], "archived")
        archive.assert_called_once()
        render.assert_not_called()
        local, _ = self.mod._reading_pdf_destination(self.cfg)
        self.assertEqual(local.read_bytes(), pdf.read_bytes())

    def test_weekly_archive_rejects_an_unbound_pdf_or_changed_online_source(self):
        snapshot, pdf = self.weekly_snapshot()
        with mock.patch("tongxing_production.workflows.dual_pdf.content_json_pdf.publish_reading_pdf") as archive:
            with mock.patch.object(self.mod, "reader", return_value=(200, b"changed content")):
                outcome = self.mod._weekly_reading_pdf(self.cfg, snapshot, "archive")
                self.assertEqual(outcome["status"], "failed")
                self.assertIn("Live reading PDF source changed", outcome["message"])
            pdf.write_bytes(b"changed PDF")
            with mock.patch.object(self.mod, "reader") as reader:
                self.assertEqual(self.mod._weekly_reading_pdf(self.cfg, snapshot, "archive")["status"], "failed")
            reader.assert_not_called()
        archive.assert_not_called()


if __name__ == "__main__":
    unittest.main()
