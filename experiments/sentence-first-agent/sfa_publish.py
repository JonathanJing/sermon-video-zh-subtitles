#!/usr/bin/env python3
"""Publish one sentence-first page from a page config (one driver for the page family).

The page identity, its runs, English source, verdict and output schema names live in
``pages/<pageId>.json`` (validated against ``pages/page-config.schema.json``). This file
holds the machinery that used to be copied per page; a new page is a new config, not a
new 500-line driver (runbook §10, DEV-SF-004).

Steps keep the historical subcommand order:

  validate  print the resolved identity and check the inputs exist
  assets    build page/content/captions/MP3, packages and releases per locale
  baseline  take a complete live Hosting snapshot
  stage1    baseline + new assets, catalogs unchanged, publish config
  publish   run the guarded publisher on a staged snapshot
  verify    GET/SHA every new asset and Range-check each MP3 on the live site
  stage2    stage1 + releases + appended catalogs (optionally the English reference)
  readback  compare the live catalogs/releases (and the English reference when staged)
  stage-posters     a live baseline + this page's posters, announcement entries and binding receipts
  readback-posters  compare those files on the live site with the staged ones

Config paths are repository-relative unless absolute. The driver never writes
translations/review/speech or the single-writer files; it reads them. Special repair
paths (retract, alignment sidecar, fix-content, archived editions) stay in the legacy
per-page drivers.

  python3 $EXP/sfa_publish.py --config $EXP/pages/<pageId>.json validate
  python3 $EXP/sfa_publish.py --config $EXP/pages/<pageId>.json assets --out <dir>
  ... baseline / stage1 / publish / verify / stage2 / readback / stage-english-reference
"""
from __future__ import annotations

import argparse
from contextlib import suppress
import copy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
WT = HERE.parents[1]
for entry in (str(WT), str(WT / "packages/production/src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)
from scripts import tongxing_host  # noqa: E402,F401  binds the production package ports
from tongxing_production.delivery import baseline as bl, contract, publication as pub  # noqa: E402
from tongxing_production.delivery import published_english_reference as english_reference  # noqa: E402
from tongxing_production.delivery import snapshot_clone  # noqa: E402
from tools.ops import set_catalog_default_page as default_page  # noqa: E402
from tools.ops import page_heading  # noqa: E402

CONFIG_SCHEMA = HERE / "pages" / "page-config.schema.json"
TITLE_TABLE_DEFAULT = "docs/series-sermon-titles.zh.md"
READING_PDF_DEFAULT_BUCKET = "sermon-zh-artifacts-ai-for-god"
READING_PDF_UNSAFE = re.compile(r"[\\/:*?\"<>|\s]+")
PUBLISH_EVIDENCE = {
    "validate": "E1", "preflight": "E2", "check-title": "E2", "publish-check": "E2",
    "assets": "E1", "baseline": "E1", "stage1": "E1", "stage2": "E1",
    "stage-english-reference": "E1", "publish": "E4", "verify": "E5", "readback": "E5",
    "stage-posters": "E1", "readback-posters": "E5",
}


def _status_run(cfg) -> Path | None:
    try:
        run = cfg.run_dir(cfg.locales[0])
    except Exception:  # noqa: BLE001 - status is optional
        return None
    return run if run.exists() else None


def _mark_publish(cfg, cmd: str, event: str, **kwargs) -> None:
    """Observation only: publish gates and exit codes are unchanged."""
    if cfg is None:
        return
    run = _status_run(cfg)
    if run is None:
        return
    try:
        from run_status import safe_mark
        safe_mark(run, f"l4.{cmd}", event, source="sfa_publish", **kwargs)
    except Exception:  # noqa: BLE001 - status is a sidecar
        pass


def _export_report(cfg, publish_dir: Path | None) -> dict | None:
    """Observation only: a passed readback leaves the production's run report and private evidence.

    Writes the redacted digest under ignored ``artifacts/run-reports/`` and uploads the run
    directories' text evidence to the private evidence store. Publishing the report stays a
    separate command. ``SFA_RUN_REPORT=0`` turns it off. Never raises, never changes an exit code.
    """
    if cfg is None or os.environ.get("SFA_RUN_REPORT", "1") == "0":
        return None
    try:
        from tools.development.export_production_report import export_production
        seeds = [cfg.run_dir(locale) for locale in cfg.locales if cfg.run_dir(locale).is_dir()]
        if not seeds:
            return None
        also = [path for path in (publish_dir, cfg.verdict_path.parent, cfg.english_source_path.parent)
                if path is not None and Path(path).is_dir()]
        result = export_production(seeds, also=also)
        for problem in result.get("problems", []):
            print(f"sfa_publish: run report: {problem}", file=sys.stderr)
        for report in result.get("reports", []):
            print(f"sfa_publish: run report written; publish it with tools/development/publish_run_report.sh {report}",
                  file=sys.stderr)
        return result
    except Exception as exc:  # noqa: BLE001 - the publish result must stand
        print(f"sfa_publish: run report not written ({exc}); "
              "run tools/development/export_production_report.py by hand", file=sys.stderr)
        return None


def _reading_pdf_destination(cfg) -> tuple[Path, str] | None:
    """Local path and private-bucket object for this page's reading PDF, or None if it cannot be named."""
    date = str(cfg.date or "").strip()
    title = READING_PDF_UNSAFE.sub("-", str(cfg.title or cfg.page_id)).strip("-")
    if not (date and title):
        return None
    locale = "zh-Hans" if "zh-Hans" in cfg.locales else cfg.locales[0]
    bucket = os.environ.get("TONGXING_ARTIFACT_BUCKET") or READING_PDF_DEFAULT_BUCKET
    name = f"{date}-{title}-中英对照阅读版.pdf"
    return cfg.run_dir(locale) / "reading-pdf" / name, f"gs://{bucket}/sundays/{date}/reading-pdf/{name}"


def _export_reading_pdf(cfg, page_id: str | None = None) -> dict | None:
    """Observation only: a passed readback also exports and archives this week's reading PDF.

    The PDF is rendered from the published content (no retranslation) and stored with a verified
    MD5 in the private bucket beside its QA report; the QA report lands in the run directory, so
    the evidence store keeps that text copy too. ``SFA_READING_PDF=0`` turns it off. Never raises
    and never changes an exit code: the publish result stands on its own gates.
    """
    if cfg is None or os.environ.get("SFA_READING_PDF", "1") == "0":
        return None
    destination = _reading_pdf_destination(cfg)
    if destination is None:
        return None
    local, uri = destination
    try:
        local.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [sys.executable, str(WT / "tools/ops/run.py"), "workflows.dual_pdf.content_json_pdf",
             "--page-id", page_id or cfg.page_id, "--base-url", cfg.origin(),
             "--out", str(local), "--gcs-uri", uri],
            capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            line = ((result.stderr or result.stdout).strip().splitlines() or ["no output"])[-1]
            print(f"sfa_publish: reading PDF not archived ({line})", file=sys.stderr)
            return None
        report = json.loads(result.stdout)
        upload = report.get("gcs") or {}
        if not (report.get("qaStatus") == "pass"
                and (upload.get("pdf") or {}).get("verified") is True
                and (upload.get("qa") or {}).get("verified") is True):
            print(f"sfa_publish: reading PDF left at {local} without a verified archive object; "
                  "rerun the export with --gcs-uri", file=sys.stderr)
            return None
        print(f"sfa_publish: reading PDF archived at {upload['pdf']['uri']}", file=sys.stderr)
        return report
    except Exception as exc:  # noqa: BLE001 - the publish result must stand
        print(f"sfa_publish: reading PDF not archived ({exc}); run "
              "tools/ops/run.py workflows.dual_pdf.content_json_pdf by hand", file=sys.stderr)
        return None


def _weekly_reading_pdf(cfg, snapshot: Path, phase: str) -> dict:
    """A local renderer or a private archive job started outside the weekly release driver."""
    ops = str(WT / "tools" / "ops")
    if ops not in sys.path:
        sys.path.insert(0, ops)
    import weekly_auto_publish as weekly

    def now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    if "zh-Hans" not in cfg.locales:
        return {"status": "not_selected"}
    if phase == "prepare":
        return weekly.prepare_weekly_reading_pdf(snapshot, cfg.page_id, python=sys.executable, work_root=Path.cwd(),
                                                 run=subprocess.run, now=now)
    if cfg.environment != "production" or os.environ.get("SFA_READING_PDF", "1") == "0":
        return {"status": "skipped"}

    folder = snapshot.parent
    result_path = folder / weekly.READING_PDF_ARCHIVE
    base = {"schemaVersion": "weekly-auto-reading-pdf-archive-v1", "at": now()}
    with weekly.reading_pdf_lock(folder, "archive") as acquired:
        if not acquired:
            return weekly._pdf_receipt(result_path) or {"status": "archiving"}
        try:
            result = _archive_verified_weekly_pdf(cfg, snapshot, weekly)
        except (Exception, SystemExit) as exc:  # the private archive is independent of the release
            result = {"status": "failed", "message": str(exc)[-240:]}
        weekly._write(result_path, {**base, **result})
        return result


def _archive_verified_weekly_pdf(cfg, snapshot: Path, weekly) -> dict:
    from tongxing_production.workflows.dual_pdf.content_json_pdf import publish_reading_pdf

    readback = bl.read(snapshot.parent / "readback.json")
    attempt = bl.read(snapshot / "deployment-attempt-v2.json")
    paths = weekly.reading_pdf_paths(cfg.page_id)
    seal_sha = sha_file(snapshot / "seal-report.json")
    checks = (readback.get("readingPdf") or {}).get("checks") or {}
    contract.require(readback.get("ok") is True and readback.get("snapshot") == snapshot.name
                     and readback.get("sealSha256") == seal_sha
                     and attempt.get("status") == "deployed" and bool(attempt.get("newVersion"))
                     and readback.get("deploymentVersion") == attempt["newVersion"]
                     and all(checks.get(rel.lstrip("/")) is True for rel in paths),
                     "The selected deployment has no matching online PDF readback")
    bound = bl.read(snapshot / "pdf-overlay.json")
    qa_path = snapshot / "pdf-qa.json"
    contract.require(bound.get("qaSha256") == sha_file(qa_path), "The selected reading PDF QA changed")
    qa = bl.read(qa_path)
    public, files = snapshot / "public", bound["files"]
    weekly.verify_reading_pdf(snapshot, public, qa, cfg.page_id, files)
    published_pdf = public / paths[0].lstrip("/")
    receipt = {"pdfSha256": files[paths[0]], "sealSha256": seal_sha, "deploymentVersion": attempt["newVersion"]}
    previous = weekly._pdf_receipt(snapshot.parent / weekly.READING_PDF_ARCHIVE)
    if previous.get("status") == "archived" and all(previous.get(key) == value for key, value in receipt.items()):
        return previous
    # Archive only the exact public PDF. Refresh the source byte evidence in this background
    # job as well, so the QA copy can name the stable URLs rather than a machine-local path.
    content, english = weekly.reading_pdf_sources(snapshot, cfg.page_id)
    for key, source, sha_key in (("contentSource", content, "contentSha256"),
                                 ("englishReferenceSource", english, "englishReferenceSha256")):
        url = cfg.origin() + "/" + source.relative_to(public).as_posix()
        status, raw = reader(url)
        contract.require(status == 200 and hashlib.sha256(raw).hexdigest() == qa[sha_key],
                         "Live reading PDF source changed before archival")
        qa[key] = url
    destination = _reading_pdf_destination(cfg)
    contract.require(destination is not None, "Reading PDF archive destination is missing")
    local, uri = destination
    local.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".archive-", dir=local.parent) as directory:
        pdf = Path(directory) / local.name
        qa_file = pdf.with_suffix(".qa.json")
        shutil.copyfile(published_pdf, pdf)
        contract.require(sha_file(pdf) == receipt["pdfSha256"], "Reading PDF changed before archival")
        upload = publish_reading_pdf(pdf, qa, qa_file, uri=uri)
        contract.require(all((upload.get(key) or {}).get("verified") is True for key in ("pdf", "qa")),
                         "Reading PDF archive objects were not verified")
        pdf.replace(local)
        qa_file.replace(local.with_suffix(".qa.json"))
    return {"status": "archived", **receipt, "gcs": upload}


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def json_sha(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def reader(url):
    with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=120) as response:
        return response.status, response.read()


def static_heading_html(content: dict) -> str:
    """Header lines of the static page, from the content JSON the apps read.

    Same lines and order as web and iOS (tools/ops/page_heading.py): series, title,
    date · speaker, scripture. sfa_publish_gate checks the published page against it.
    """
    title, series = page_heading.heading_lines(content.get("title"), content.get("series"))
    parts = [f'<p class="series">{html.escape(series)}</p>' if series else "",
             f"<h1>{html.escape(title)}</h1>",
             f'<p class="details">{html.escape(page_heading.details_line(content.get("date"), content.get("speaker")))}</p>']
    scripture = (content.get("scripture") or "").strip()
    if scripture:
        parts.append(f'<p class="scripture">{html.escape(scripture)}</p>')
    return "".join(parts)


def build_content_cues(window_start: float, sentences, translations) -> list[dict]:
    """Content cues on the source clock, made safe for the iOS reader.

    The ASR sentence table can carry sub-50 ms overlaps from word rounding; the reader rejects
    any overlap (start >= previous end). Display cues therefore start no earlier than the
    previous cue's end, and a zero-length cue gets a 1 ms tail. Captions (dub clock) come from
    the schedule and are built separately.
    """
    cues, previous_end = [], 0.0
    for s in sentences:
        start = max(round(window_start + s["start"], 3), previous_end)
        end = max(round(window_start + s["end"], 3), round(start + 0.001, 3))
        cues.append({"start": start, "end": end, "sourceUnitIds": [s["sourceUnitId"]],
                     "text": translations[s["id"]]["target"], "textGroupId": "translation-" + s["sourceUnitId"]})
        previous_end = end
    return cues


def ios_cue_check(cues, duration, requires_units):
    """The iOS reader's validateCues (PublishedTranscript.swift), so a bad file never ships again."""
    contract.require(0 < len(cues) <= 10_000, "cue count")
    previous, ids = 0.0, set()
    for cue in cues:
        contract.require(cue["start"] >= previous and cue["start"] < cue["end"] and cue["end"] <= duration + 0.001
                         and cue["text"].strip() and cue["textGroupId"] not in ids,
                         f"iOS would reject cue {cue['textGroupId']} ({cue['start']}–{cue['end']} vs {duration})")
        contract.require(not requires_units or bool(cue.get("sourceUnitIds")), "missing sourceUnitIds")
        ids.add(cue["textGroupId"])
        previous = cue["end"]


# --- page config ---------------------------------------------------------------

@dataclass(frozen=True)
class PageConfig:
    path: Path
    root: Path
    page_id: str
    environment: str
    locales: tuple[str, ...]
    default_target_locale: str
    runs_root: Path
    runs: dict[str, Path]
    source_url: str
    date: str
    window_start: float
    window_end: float
    english_source_path: Path
    approved_candidates: dict[str, Path]
    sentences: int
    speakers: str
    category: dict
    title: str
    meta: dict[str, dict]
    verdict_path: Path
    candidate_schema: str
    translation_basis: dict[str, str]
    audio_schema: str
    voices: str | tuple[str, ...]
    synchronization: str
    release_package_id: str
    verify_schema: str
    english_reference_mode: str
    include_environment_in_summary: bool
    allow_default_locale_drift: bool
    media_type: str
    source_mode: str
    title_check: dict | None
    title_table_path: Path

    def origin(self) -> str:
        return bl.hosting_target(self.environment)["origin"]

    def run_dir(self, locale: str) -> Path:
        return self.runs_root / self.runs[locale]

    def translation_basis_for(self, locale: str) -> str:
        template = self.translation_basis.get(locale) or self.translation_basis.get("default")
        contract.require(bool(template), f"candidate.translationBasis needs {locale} or default")
        return template.format(locale=locale)

    def independent_audio(self) -> bool:
        """Podcast pages published with a natural-rate track, not the source-video clock.

        Those pages keep the source-timed text cues and publish the full dub as a
        separate clock; padding/truncating the MP3 to the source window would cut a
        longer dub and drop audio the review receipt binds.
        """
        return self.media_type == "podcast" and "not on the source video clock" in self.synchronization.lower()

    def voices_for(self, sentences: list[dict]) -> list[str]:
        if self.voices == "from-speakers":
            return sorted({sentence["speakerId"] for sentence in sentences})
        return list(self.voices)

    def release_id(self, locale: str) -> str:
        return self.release_package_id.format(pageId=self.page_id, locale=locale, environment=self.environment)

    def english_source(self) -> tuple[dict, str]:
        value = json.loads(self.english_source_path.read_text(encoding="utf-8"))
        return value, json_sha(value)

    def require_inputs(self) -> None:
        contract.require(self.english_source_path.is_file(), f"English source package missing: {self.english_source_path}")
        contract.require(self.verdict_path.is_file(), f"Human review verdict missing: {self.verdict_path}")
        for locale in self.locales:
            run = self.run_dir(locale)
            for name in ("sentences.jsonl", "translations.jsonl", "speech.jsonl", "schedule.json", "track.wav"):
                contract.require((run / name).is_file(), f"{locale}: run file missing: {run / name}")
        for locale, path in self.approved_candidates.items():
            contract.require(path.is_file(), f"{locale}: approved candidate missing: {path}")

    def identity(self) -> dict:
        return {"pageId": self.page_id, "environment": self.environment, "origin": self.origin(),
                "locales": list(self.locales), "defaultTargetLocale": self.default_target_locale,
                "runs": {locale: str(self.run_dir(locale)) for locale in self.locales},
                "englishSource": str(self.english_source_path), "verdict": str(self.verdict_path),
                "candidateApproved": {locale: str(path) for locale, path in self.approved_candidates.items()},
                "englishReference": self.english_reference_mode, "sentences": self.sentences}


def _resolve(value: str, root: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (root / path)


def _schema_errors(data) -> list[str]:
    from jsonschema import Draft202012Validator
    schema = json.loads(CONFIG_SCHEMA.read_text(encoding="utf-8"))
    errors = []
    for error in sorted(Draft202012Validator(schema).iter_errors(data), key=lambda e: list(e.path)):
        where = "/".join(str(part) for part in error.path) or "(root)"
        errors.append(f"{where}: {error.message}")
    return errors


def load_config(path: Path | str, root: Path = WT) -> PageConfig:
    path = _resolve(str(path), root)
    contract.require(path.is_file(), f"page config not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    errors = _schema_errors(data)
    contract.require(not errors, "page config invalid: " + " | ".join(errors))

    locales = tuple(data["locales"])
    runs = {locale: data["runs"][locale] for locale in locales}
    config = PageConfig(
        path=path, root=root,
        page_id=data["pageId"], environment=data["environment"],
        locales=locales, default_target_locale=data["defaultTargetLocale"],
        runs_root=_resolve(data["runsRoot"], root), runs=runs,
        source_url=data["source"]["url"], date=data["source"]["date"],
        window_start=float(data["source"]["window"]["start"]), window_end=float(data["source"]["window"]["end"]),
        english_source_path=_resolve(data["source"]["englishSource"], root),
        approved_candidates={locale: _resolve(value, root)
                             for locale, value in data["candidate"].get("approved", {}).items()},
        sentences=int(data["sentences"]), speakers=data["speakers"],
        category=data["category"], title=data["title"], meta=data["meta"],
        verdict_path=_resolve(data["verdict"], root),
        candidate_schema=data["candidate"]["schemaVersion"],
        translation_basis=data["candidate"]["translationBasis"],
        audio_schema=data["audioPackage"]["schemaVersion"],
        voices=data["audioPackage"]["voices"],
        synchronization=data["audioPackage"]["synchronization"],
        release_package_id=data["releasePackageId"],
        verify_schema=data["verify"]["schemaVersion"],
        english_reference_mode=data["englishReference"]["mode"],
        include_environment_in_summary=bool(data.get("summary", {}).get("includeEnvironment", True)),
        allow_default_locale_drift=bool(data.get("baseline", {}).get("allowDefaultLocaleDrift", True)),
        media_type=data.get("mediaType", "podcast"),
        source_mode=data.get("sourceMode", "single_source"),
        title_check=data.get("titleCheck"),
        title_table_path=_resolve((data.get("titleCheck") or {}).get("table", TITLE_TABLE_DEFAULT), root),
    )
    _check_consistency(config)
    return config


def _check_consistency(cfg: PageConfig) -> None:
    contract.require(set(cfg.runs) == set(cfg.locales), "runs must cover exactly the locales")
    contract.require(cfg.default_target_locale in cfg.locales, "defaultTargetLocale must be one of locales")
    contract.require(set(cfg.meta) == set(cfg.locales), "meta must cover exactly the locales")
    for locale in cfg.locales:
        contract.require(locale in cfg.translation_basis or "default" in cfg.translation_basis,
                         f"candidate.translationBasis needs {locale} or default")
    for locale in cfg.approved_candidates:
        contract.require(locale in cfg.locales, f"candidate.approved locale {locale} is not in locales")
    contract.require(cfg.window_start < cfg.window_end, "source.window.start must be < end")
    for locale in cfg.locales:
        release_id = cfg.release_id(locale)
        contract.require(cfg.page_id in release_id and locale in release_id,
                         f"releasePackageId does not include pageId/locale ({locale})")
        contract.require(cfg.environment in release_id, f"releasePackageId does not include the environment ({locale})")
        contract.require(cfg.origin().startswith("https://"), f"unknown Hosting origin for {cfg.environment}")


# --- preflight gates -----------------------------------------------------------

RECEIPT_SCHEMA = "sentence-first-human-review-verdict-v1"
DECISION_SCHEMA = "sentence-first-frozen-decisions-v1"


def _english_source_checks(cfg: PageConfig) -> tuple[dict, str]:
    esp, esp_sha = cfg.english_source()
    contract.require(esp.get("schemaVersion") == "sermon-english-source-package-v1",
                     "Unsupported English source package")
    contract.require(esp.get("status") == "ready_for_translation",
                     "English source is not approved for translation")
    contract.require(esp.get("translationEligible") is True, "English source is not translation-eligible")
    contract.require((esp.get("review") or {}).get("humanApproval") is True, "English source needs human approval")
    window = esp["source"]["approvedWindow"]
    contract.require(window.get("humanApproval") is True and window.get("status") == "approved",
                     "Source window is not approved")
    contract.require(hashlib.sha256(cfg.source_url.encode()).hexdigest() == esp["source"]["sourceUrlHash"],
                     "source.url differs from the English package's sourceUrlHash")
    return esp, esp_sha


def _receipt_checks(cfg: PageConfig) -> dict:
    receipt = json.loads(cfg.verdict_path.read_text(encoding="utf-8"))
    contract.require(receipt.get("schemaVersion") == RECEIPT_SCHEMA, "Unsupported review verdict schema")
    contract.require(receipt.get("verdict") == "approved", "Human review verdict is not approved")
    contract.require(receipt.get("pageId") in (None, cfg.page_id), "Verdict pageId differs from the config")
    warnings = []
    try:
        reviewed_at = datetime.fromisoformat(str(receipt.get("reviewedAt", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        contract.require(False, f"reviewedAt is not ISO-8601: {exc}")
    if reviewed_at.tzinfo is None:
        reviewed_at = reviewed_at.replace(tzinfo=timezone.utc)
        warnings.append("reviewedAt has no timezone offset; treated as UTC")
    contract.require(reviewed_at <= datetime.now(timezone.utc) + timedelta(seconds=120),
                     "reviewedAt is in the future")
    note = str(receipt.get("note") or "")
    contract.require("未听审" not in note, "review verdict note still says 未听审")
    locales = receipt.get("locales") or {}
    for locale in cfg.locales:
        entry = locales.get(locale)
        contract.require(isinstance(entry, dict), f"Review verdict has no entry for {locale}")
        track = cfg.run_dir(locale) / "track.wav"
        contract.require(entry.get("trackWavSha256") == sha_file(track),
                         f"{locale}: track.wav changed after the review; the receipt no longer binds the audio")
        review_mp3 = cfg.run_dir(locale) / "review.mp3"
        if review_mp3.is_file() and entry.get("reviewMp3Sha256"):
            contract.require(entry["reviewMp3Sha256"] == sha_file(review_mp3),
                             f"{locale}: review.mp3 changed after the review")
        elif entry.get("reviewMp3Sha256") and not review_mp3.is_file():
            warnings.append(f"{locale}: verdict binds a review.mp3 that is not in the run directory")
    return {"reviewedAt": receipt.get("reviewedAt"), "reviewer": receipt.get("reviewer"),
            "verdict": receipt, "warnings": warnings}


def _decision_checks(cfg: PageConfig, *, allow_missing: bool) -> dict:
    decisions, warnings = {}, []
    for locale in cfg.locales:
        path = cfg.run_dir(locale) / "decisions.json"
        if not path.is_file():
            if allow_missing:
                warnings.append(f"{locale}: decisions.json missing (allowed by --allow-missing-decisions)")
                continue
            contract.require(False, f"{locale}: decisions.json missing; start the run with sfa.py start "
                                    "or pass --allow-missing-decisions for a legacy run")
        data = json.loads(path.read_text(encoding="utf-8"))
        contract.require(data.get("schemaVersion") == DECISION_SCHEMA, f"{locale}: unsupported decisions schema")
        contract.require(data.get("publish") is True, f"{locale}: decisions say publish=false")
        contract.require(isinstance(data.get("sync"), bool), f"{locale}: sync decision is not recorded")
        contract.require(isinstance(data.get("title"), str) and bool(data["title"].strip()),
                         f"{locale}: the frozen title is empty")
        contract.require(locale in (data.get("locales") or []), f"{locale}: decisions do not list this locale")
        decisions[locale] = {key: data.get(key) for key in ("form", "sync", "publish", "title")}
    return {"decisions": decisions, "warnings": warnings}


TITLE_COLUMNS = {"zh-Hans": "zh", "ko": "ko", "es": "es"}


def parse_title_table(path: Path) -> dict:
    """Sections of docs/series-sermon-titles.zh.md: main rows plus the published-difference table."""
    sections, current = {}, None
    heading = re.compile(r"^##\s+(.+?)（`([a-z0-9][a-z0-9-]*)`）\s*$")
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        match = heading.match(line)
        if match:
            current = sections.setdefault(match.group(2), {"key": match.group(2), "zhName": match.group(1),
                                                           "rows": [], "differences": {}})
            continue
        if not line.startswith("|") or current is None:
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 8 and cells[0].isdigit():
            current["rows"].append({"week": int(cells[0]), "date": cells[1], "english": cells[2],
                                    "scripture": cells[3], "speaker": cells[4],
                                    "zh": cells[5], "ko": cells[6], "es": cells[7]})
        elif len(cells) == 3 and cells[0].isdigit():
            current["differences"][int(cells[0])] = {"table": cells[1], "published": cells[2]}
    contract.require(bool(sections), f"no title table found in {path}")
    return sections


def find_title_row(sections: dict, english_title: str, series_key: str | None = None):
    wanted = english_title.strip().casefold()
    matches = [(section, row) for section in sections.values()
               if not series_key or section["key"] == series_key
               for row in section["rows"] if row["english"].strip().casefold() == wanted]
    contract.require(len(matches) == 1,
                     f"English title {english_title!r} matches {len(matches)} rows in the title table")
    return matches[0]


def cmd_check_title(cfg: PageConfig) -> dict:
    """Check the page titles against the title table, or against the explicitly frozen published titles."""
    spec = cfg.title_check
    contract.require(spec is not None,
                     "page config has no titleCheck block (mode table|published|approved_exception)")
    mode = spec["mode"]
    published = spec.get("publishedTitles") or {}
    if mode != "table":
        missing = [locale for locale in cfg.locales if locale not in published]
        contract.require(not missing, f"titleCheck.publishedTitles misses {missing} for mode {mode}")
        contract.require(bool((spec.get("reason") or "").strip()), f"titleCheck mode {mode} needs a reason")
        if mode == "approved_exception":
            contract.require(bool((spec.get("approvedBy") or "").strip()),
                             "titleCheck mode approved_exception needs approvedBy")
    contract.require(cfg.title_table_path.is_file(), f"title table not found: {cfg.title_table_path}")
    sections = parse_title_table(cfg.title_table_path)
    section, row = find_title_row(sections, spec["englishTitle"], spec.get("seriesKey"))
    actual = {locale: cfg.meta[locale]["title"] for locale in cfg.locales}
    expected, problems, warnings = {}, [], []
    if mode == "table":
        for locale in cfg.locales:
            expected[locale] = f"{cfg.meta[locale]['series']} · {row[TITLE_COLUMNS[locale]]}"
        if "zh-Hans" in cfg.locales and cfg.meta["zh-Hans"]["series"] != section["zhName"]:
            problems.append({"locale": "zh-Hans",
                             "detail": f"series {cfg.meta['zh-Hans']['series']!r} differs from the table "
                                       f"section {section['zhName']!r}"})
    else:
        expected = {locale: published[locale] for locale in cfg.locales}
    difference = section["differences"].get(row["week"])
    if difference:
        warnings.append(f"week {row['week']} has a published-title difference: table {difference['table']!r} "
                        f"vs published {difference['published']!r}")
    for locale in cfg.locales:
        if actual[locale] != expected[locale]:
            problems.append({"locale": locale,
                             "detail": f"page title {actual[locale]!r} differs from the title table value {expected[locale]!r}"})
    if cfg.title != cfg.meta[cfg.default_target_locale]["title"]:
        problems.append({"locale": cfg.default_target_locale,
                         "detail": f"config.title {cfg.title!r} differs from meta.title "
                                   f"{cfg.meta[cfg.default_target_locale]['title']!r}"})
    return {"ok": not problems, "mode": mode, "series": section["key"], "week": row["week"],
            "englishTitle": row["english"], "tableRow": row, "expected": expected, "actual": actual,
            "problems": problems, "warnings": warnings}


def _journal_checks(cfg: PageConfig, *, allow_missing: bool) -> list[str]:
    """The runbook's pre-publish journal gates: full preflight (fail) and consistency (warn)."""
    warnings = []
    for locale in cfg.locales:
        path = cfg.run_dir(locale) / "journal.ndjson"
        if not path.is_file():
            contract.require(allow_missing, f"{locale}: journal.ndjson missing; cannot prove l1.preflight ran")
            warnings.append(f"{locale}: journal.ndjson missing (allowed by --allow-missing-journal-gates)")
            continue
        finished = {json.loads(line)["stage"] for line in path.read_text(encoding="utf-8").splitlines()
                    if line.strip() and json.loads(line).get("event") == "finished"}
        contract.require("l1.preflight" in finished,
                         f"{locale}: journal has no finished l1.preflight; run the full preflight before TTS")
        if "l2.consistency" not in finished:
            warnings.append(f"{locale}: journal has no finished l2.consistency (consistency_check.py)")
    return warnings


REVIEWED_BADGE = {"zh-Hans": "已人工审核", "ko": "검토 완료", "es": "revisión", "en": "reviewed"}
AUTHORIZED_BADGE = {"zh-Hans": "提前授权", "ko": "승인 배포", "es": "autorizada", "en": "advanced authorization"}


def _badge_checks(cfg: PageConfig, verdict: dict) -> list[dict]:
    """Does each locale's badge state the review that actually happened?

    2026-12-08 shipped a page whose Chinese badge said "已人工审核" while the Korean and Spanish
    ones said "사용자 승인 배포 / Publicación autorizada", even though the user had listened to all
    three tracks. The badge is hand-written config text, so nothing compared it with the receipt.
    This does: whole_track means every locale shows the reviewed wording, and an
    advancedAuthorizationLocales entry means that locale shows the authorized-only wording.
    """
    problems: list[dict] = []
    review_mode = (verdict.get("reviewMode") or "").strip()
    advanced = set(verdict.get("advancedAuthorizationLocales") or [])
    meta = cfg.meta or {}
    for locale in cfg.locales:
        badge = ((meta.get(locale) or {}).get("badge") or "").strip()
        if not badge:
            problems.append({"locale": locale, "detail": "meta.<locale>.badge is empty"})
            continue
        reviewed = REVIEWED_BADGE.get(locale, "reviewed")
        authorized = AUTHORIZED_BADGE.get(locale, "advanced authorization")
        if review_mode == "whole_track" and locale not in advanced:
            if authorized.lower() in badge.lower():
                problems.append({"locale": locale,
                                 "detail": f"whole-track review, but the badge says {authorized!r}: {badge!r}"})
            elif reviewed.lower() not in badge.lower():
                problems.append({"locale": locale,
                                 "detail": f"whole-track review, but the badge does not say {reviewed!r}: {badge!r}"})
        else:
            if authorized.lower() not in badge.lower():
                problems.append({"locale": locale,
                                 "detail": f"no whole-track listening for this locale, so the badge must say "
                                           f"{authorized!r}: {badge!r}"})
    return problems


def cmd_preflight(cfg: PageConfig, *, allow_missing_decisions: bool = False,
                  allow_missing_title_check: bool = False,
                  allow_missing_journal_gates: bool = False,
                  allow_badge_mismatch: bool = False) -> dict:
    """The publish gate before assets: identity, English approval, receipt freshness, decisions."""
    cfg.require_inputs()
    esp, esp_sha = _english_source_checks(cfg)
    receipt = _receipt_checks(cfg)
    decision_info = _decision_checks(cfg, allow_missing=allow_missing_decisions)
    journal_warnings = _journal_checks(cfg, allow_missing=allow_missing_journal_gates)
    if cfg.title_check is None:
        contract.require(allow_missing_title_check,
                         "page config has no titleCheck block; add it or pass --allow-missing-title-check")
        title_info = {"skipped": "no titleCheck block (legacy config)"}
    else:
        title_info = cmd_check_title(cfg)
        contract.require(title_info["ok"], "title check failed: "
                         + " | ".join(problem["detail"] for problem in title_info["problems"]))
    badge_problems = _badge_checks(cfg, receipt["verdict"])
    if badge_problems and not allow_badge_mismatch:
        contract.require(False, "badge does not match the review receipt: "
                         + " | ".join(f"{item['locale']}: {item['detail']}" for item in badge_problems))
    return {"ok": True, "pageId": cfg.page_id, "environment": cfg.environment, "origin": cfg.origin(),
            "locales": list(cfg.locales), "englishSourceJsonSha256": esp_sha,
            "badgeCheck": {"ok": not badge_problems, "problems": badge_problems},
            "sourceMediaSha256": esp["source"]["media"]["sha256"],
            "verdict": {"reviewedAt": receipt["reviewedAt"], "reviewer": receipt["reviewer"]},
            "decisions": decision_info["decisions"],
            "titleCheck": {"mode": title_info.get("mode"), "series": title_info.get("series"),
                           "week": title_info.get("week"), "expected": title_info.get("expected"),
                           "actual": title_info.get("actual"), "skipped": title_info.get("skipped")},
            "warnings": receipt["warnings"] + decision_info["warnings"] + journal_warnings
                        + title_info.get("warnings", [])}


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _public_file(public: Path, rel: str, problems: list) -> Path | None:
    cleaned = rel.lstrip("/")
    if ".." in Path(cleaned).parts:
        problems.append({"path": rel, "detail": "unsafe public path"})
        return None
    return public / cleaned


def _check_staged_assets(cfg: PageConfig, snapshot: Path, assets: Path,
                         baseline: Path | None) -> dict:
    """Pre-first-deploy check: releases live in the assets dir, the catalog has no page yet."""
    public = snapshot / "public"
    contract.require(public.is_dir(), f"not a snapshot: {snapshot}")
    problems, warnings, current = [], [], set()
    for name, catalog in sorted((name, _read_json(public / name)) for name in contract.CATALOG_FILES.values()
                                if (public / name).is_file()):
        if any(page.get("id") == cfg.page_id for page in catalog.get("pages", [])):
            problems.append({"path": name, "detail": "page is already in a snapshot catalog before the first deploy"})
    for locale in cfg.locales:
        release_path = assets / "releases" / f"{locale}.json"
        if not release_path.is_file():
            problems.append({"path": f"assets/releases/{locale}.json", "detail": "release file missing from the assets directory"})
            continue
        release = _read_json(release_path)
        if release.get("pageId") != cfg.page_id or release.get("targetLocale") != locale:
            problems.append({"path": f"assets/releases/{locale}.json", "detail": "release identity mismatch"})
        try:
            contract.validate_v2_asset_paths(release, cfg.page_id, locale)
        except ValueError as exc:
            problems.append({"path": f"assets/releases/{locale}.json", "detail": str(exc)})
        for asset in release.get("assets", []):
            target = _public_file(public, asset.get("path", ""), problems)
            if target is None or not target.is_file():
                problems.append({"path": asset.get("path", ""), "detail": f"{locale}: staged asset missing"})
                continue
            digest = sha_file(target)
            current.add(digest)
            if digest != asset.get("sha256"):
                problems.append({"path": asset["path"], "detail": f"{locale}: staged asset hash differs from the release"})
    stale = []
    if baseline is not None:
        baseline_public = baseline / "public"
        old_hashes = set()
        old_catalog = baseline_public / "multilingual-v3.json"
        if old_catalog.is_file():
            for entry in _read_json(old_catalog).get("pages", []):
                if entry.get("id") == cfg.page_id:
                    warnings.append("page already exists in the baseline catalog; this is a rebuild, not a first deploy")
                    for target in (entry.get("targets") or {}).values():
                        if target.get("releasePackageJsonSha256"):
                            old_hashes.add(target["releasePackageJsonSha256"])
        for path in sorted(public.rglob("*")):
            if not path.is_file() or path.suffix not in (".json", ".html", ".txt", ".xml"):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for digest in sorted(old_hashes - current):
                if digest in text:
                    stale.append({"path": "/" + path.relative_to(public).as_posix(), "hash": digest})
        problems.extend({"path": item["path"], "detail": "still references an old release hash"} for item in stale)
    return {"ok": not problems, "pageId": cfg.page_id, "environment": cfg.environment,
            "snapshot": str(snapshot), "mode": "staged-assets", "problems": problems,
            "warnings": warnings, "staleReferences": stale,
            "checked": {"catalog": "must not contain the page yet", "locales": list(cfg.locales),
                        "assets": str(assets), "baselineScanned": baseline is not None}}


def cmd_publish_check(cfg: PageConfig, snapshot: Path, *, baseline: Path | None = None,
                      require_english_reference: bool = False,
                      require_announcements: bool = False,
                      assets: Path | None = None) -> dict:
    """Verify every cross-artifact hash binding before a deploy, and scan for stale old hashes.

    With ``assets`` set, check the first deploy instead: releases still live in the assets
    directory and the snapshot catalog must not contain the page yet.
    """
    if assets is not None:
        return _check_staged_assets(cfg, snapshot, assets, baseline)
    public = snapshot / "public"
    contract.require(public.is_dir(), f"not a snapshot: {snapshot}")
    problems, warnings = [], []
    _, esp_sha = cfg.english_source()
    catalog_path = public / "multilingual-v3.json"
    contract.require(catalog_path.is_file(), "snapshot has no multilingual-v3.json")
    catalog = _read_json(catalog_path)
    pages = [page for page in catalog.get("pages", []) if page.get("id") == cfg.page_id]
    contract.require(len(pages) == 1, f"page appears {len(pages)} times in the live catalog")
    page = pages[0]
    if page.get("sourceIdentitySha256") != esp_sha:
        problems.append({"path": "multilingual-v3.json", "detail": "catalog source identity differs from the English package"})
    v5_path = public / "multilingual-v5.json"
    if v5_path.is_file():
        v5_pages = [entry for entry in _read_json(v5_path).get("pages", []) if entry.get("id") == cfg.page_id]
        if len(v5_pages) != 1:
            problems.append({"path": "multilingual-v5.json", "detail": "page missing from the v5 catalog"})
        else:
            for locale in cfg.locales:
                if ((v5_pages[0].get("targets") or {}).get(locale) or {}).get("releasePackageJsonSha256") != \
                        ((page.get("targets") or {}).get(locale) or {}).get("releasePackageJsonSha256"):
                    problems.append({"path": "multilingual-v5.json", "detail": f"{locale}: v5 release hash differs from v3"})

    content_by_locale, current_hashes = {}, set()
    for locale in cfg.locales:
        target = (page.get("targets") or {}).get(locale)
        if not isinstance(target, dict):
            problems.append({"path": "multilingual-v3.json", "detail": f"{locale}: no target"})
            continue
        release_rel = target.get("releasePackageUrl", "")
        release_path = _public_file(public, release_rel, problems)
        if release_path is None or not release_path.is_file():
            problems.append({"path": release_rel, "detail": f"{locale}: release file missing"})
            continue
        release_sha = sha_file(release_path)
        if release_sha != target.get("releasePackageJsonSha256"):
            problems.append({"path": release_rel, "detail": f"{locale}: release hash differs from the catalog"})
        current_hashes.add(release_sha)
        release = _read_json(release_path)
        if release.get("pageId") != cfg.page_id or release.get("targetLocale") != locale:
            problems.append({"path": release_rel, "detail": f"{locale}: release identity mismatch"})
        if release.get("status") != "published_http_verified":
            problems.append({"path": release_rel, "detail": f"{locale}: release status is {release.get('status')!r}"})
        assets = {}
        for role in ("page", "content", "captions", "audio"):
            matches = [asset for asset in release.get("assets", []) if asset.get("role") == role]
            if len(matches) != 1:
                problems.append({"path": release_rel, "detail": f"{locale}: expected one {role} asset"})
                continue
            asset = matches[0]
            asset_path = _public_file(public, asset.get("path", ""), problems)
            if asset_path is None or not asset_path.is_file():
                problems.append({"path": asset.get("path", ""), "detail": f"{locale}: {role} file missing"})
                continue
            digest = sha_file(asset_path)
            if digest != asset.get("sha256"):
                problems.append({"path": asset["path"], "detail": f"{locale}: {role} hash differs from the release"})
            assets[role] = (asset_path, digest)
            current_hashes.add(digest)
        content_path, content_digest = assets.get("content", (None, None))
        captions_path, captions_digest = assets.get("captions", (None, None))
        if content_path is None or captions_path is None:
            continue
        content, captions = _read_json(content_path), _read_json(captions_path)
        content_by_locale[locale] = (content, content_digest, captions_digest)
        if content.get("englishSourcePackageJsonSha256") != esp_sha:
            problems.append({"path": str(content_path.relative_to(public)), "detail": f"{locale}: content source hash mismatch"})
        if content.get("targetLanguageCandidateJsonSha256") != release.get("targetLanguageCandidateJsonSha256"):
            problems.append({"path": str(content_path.relative_to(public)), "detail": f"{locale}: content candidate hash mismatch"})
        cues = content.get("cues") or []
        if not cues:
            problems.append({"path": str(content_path.relative_to(public)), "detail": f"{locale}: content has no cues"})
        elif cues[-1]["end"] > float(content.get("durationSeconds", 0)) + 0.001:
            problems.append({"path": str(content_path.relative_to(public)), "detail": f"{locale}: last cue ends after durationSeconds"})
        group_ids = [cue.get("textGroupId") for cue in cues]
        if len(set(group_ids)) != len(group_ids):
            problems.append({"path": str(content_path.relative_to(public)), "detail": f"{locale}: duplicate textGroupId"})
        if [cue.get("textGroupId") for cue in captions.get("cues", [])] != group_ids:
            problems.append({"path": str(captions_path.relative_to(public)), "detail": f"{locale}: captions group order differs from content"})
        if captions.get("audioPackageJsonSha256") != release.get("targetLanguageAudioPackageJsonSha256"):
            problems.append({"path": str(captions_path.relative_to(public)), "detail": f"{locale}: captions audio-package hash mismatch"})

    english_path = public / "english-reference" / f"{cfg.page_id}.json"
    english_info = {"present": english_path.is_file(), "locales": []}
    if english_path.is_file():
        reference = _read_json(english_path)
        if reference.get("pageId") != cfg.page_id:
            problems.append({"path": str(english_path.relative_to(public)), "detail": "English reference pageId mismatch"})
        for locale in cfg.locales:
            target = (reference.get("targets") or {}).get(locale)
            if not isinstance(target, dict):
                problems.append({"path": str(english_path.relative_to(public)), "detail": f"{locale}: English reference misses the locale"})
                continue
            english_info["locales"].append(locale)
            content, content_digest, captions_digest = content_by_locale.get(locale, (None, None, None))
            if target.get("contentSha256") != content_digest or target.get("captionsSha256") != captions_digest:
                problems.append({"path": str(english_path.relative_to(public)),
                                 "detail": f"{locale}: English reference binds older content/captions"})
            blocks = target.get("blocks") or []
            if content is not None and len(blocks) != len(content.get("cues") or []):
                problems.append({"path": str(english_path.relative_to(public)),
                                 "detail": f"{locale}: English reference has {len(blocks)} blocks for {len(content.get('cues') or [])} cues"})
    elif require_english_reference:
        problems.append({"path": f"english-reference/{cfg.page_id}.json", "detail": "English reference is required but missing"})
    else:
        warnings.append("English reference is not staged yet (the third deploy adds it)")

    announcements_info = {"present": (public / "weekly-announcements-v1.json").is_file(), "entries": 0}
    ann_path = public / "weekly-announcements-v1.json"
    if ann_path.is_file():
        announcements = _read_json(ann_path).get("announcements", [])
        for locale in cfg.locales:
            target = (page.get("targets") or {}).get(locale) or {}
            release_sha = target.get("releasePackageJsonSha256")
            entries = [item for item in announcements
                       if item.get("pageID") == cfg.page_id and item.get("locale") == locale]
            if not entries:
                (problems if require_announcements else warnings).append(
                    f"{locale}: no weekly-announcements entry for this page")
                continue
            for entry in entries:
                announcements_info["entries"] += 1
                if entry.get("releaseSHA256") != release_sha:
                    problems.append({"path": "weekly-announcements-v1.json",
                                     "detail": f"{locale}: announcement binds an older release hash"})
                if entry.get("sourceIdentitySHA256") != esp_sha:
                    problems.append({"path": "weekly-announcements-v1.json",
                                     "detail": f"{locale}: announcement source identity differs"})
    elif require_announcements:
        problems.append({"path": "weekly-announcements-v1.json", "detail": "announcement sidecar is required but missing"})
    else:
        warnings.append("weekly-announcements-v1.json is not in this snapshot")

    stale = []
    if baseline is not None:
        baseline_public = baseline / "public"
        old_hashes = set()
        old_catalog = baseline_public / "multilingual-v3.json"
        if old_catalog.is_file():
            for entry in _read_json(old_catalog).get("pages", []):
                if entry.get("id") != cfg.page_id:
                    continue
                for target in (entry.get("targets") or {}).values():
                    if target.get("releasePackageJsonSha256"):
                        old_hashes.add(target["releasePackageJsonSha256"])
        old_reference = baseline_public / "english-reference" / f"{cfg.page_id}.json"
        if old_reference.is_file():
            for target in (_read_json(old_reference).get("targets") or {}).values():
                for key in ("contentSha256", "captionsSha256", "releasePackageJsonSha256"):
                    if target.get(key):
                        old_hashes.add(target[key])
        stale_hashes = sorted(old_hashes - current_hashes)
        if stale_hashes:
            for path in sorted(public.rglob("*")):
                if not path.is_file() or path.suffix not in (".json", ".html", ".txt", ".xml"):
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for digest in stale_hashes:
                    if digest in text:
                        stale.append({"path": "/" + path.relative_to(public).as_posix(), "hash": digest})
    if stale:
        for item in stale:
            problems.append({"path": item["path"], "detail": "still references an old release/content/captions hash"})

    return {"ok": not problems, "pageId": cfg.page_id, "environment": cfg.environment,
            "snapshot": str(snapshot), "problems": problems, "warnings": warnings,
            "staleReferences": stale,
            "checked": {"catalog": "multilingual-v3.json", "locales": list(cfg.locales),
                        "englishReference": english_info, "announcements": announcements_info,
                        "baselineScanned": baseline is not None}}


# --- assets --------------------------------------------------------------------

def cmd_validate(cfg: PageConfig) -> dict:
    cfg.require_inputs()
    english, _ = cfg.english_source()
    digest = hashlib.sha256(cfg.source_url.encode()).hexdigest()
    contract.require(digest == english["source"]["sourceUrlHash"],
                     "source.url differs from the English package's sourceUrlHash")
    result = {"ok": True, **cfg.identity(), "sourceUrlHash": digest,
              "sourceMediaSha256": english["source"]["media"]["sha256"]}
    if cfg.title_check is not None:
        title_check = cmd_check_title(cfg)
        result["titleCheck"] = title_check
        result["ok"] = result["ok"] and title_check["ok"]
    return result


def cmd_assets(cfg: PageConfig, out: Path, *, allow_missing_journal_gates: bool = False) -> dict:
    contract.require(not out.exists(), "Use a new assets directory")
    cfg.require_inputs()
    esp, esp_sha = cfg.english_source()
    media = esp["source"]["media"]["sha256"]
    contract.require(hashlib.sha256(cfg.source_url.encode()).hexdigest() == esp["source"]["sourceUrlHash"],
                     "Source URL differs from the source package")
    # Repeat the preflight's receipt and journal gates here: a track re-rendered after the
    # review (repair, lag loop, finish_run) must not ship as human_reviewed because
    # preflight ran earlier or was skipped.
    _receipt_checks(cfg)
    _journal_checks(cfg, allow_missing=allow_missing_journal_gates)
    verdict = cfg.verdict_path
    # The page-level banner is a same-origin asset (the CSP allows `script-src 'self'` only):
    # WeChat cannot launch the app from its webview, so the page explains the browser route.
    script = out / f"public/pages/{cfg.page_id}/app-link.js"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_bytes((HERE / "app-link.js").read_bytes())
    summary = {}
    for locale in cfg.locales:
        run = cfg.run_dir(locale)
        sent = rows(run / "sentences.jsonl")
        tr = {row["id"]: row for row in rows(run / "translations.jsonl")}
        sp = {row["id"]: row for row in rows(run / "speech.jsonl")}
        sched = {row["id"]: row for row in json.loads((run / "schedule.json").read_text())["sentences"]}
        # Single-speaker runs carry the voice on each speech row instead of a sentence speakerId.
        for sentence in sent:
            sentence.setdefault("speakerId", sp[sentence["id"]].get("speaker") or "")
        contract.require(len(sent) == cfg.sentences
                         and all(sched.get(s["id"], {}).get("actualStart") is not None for s in sent),
                         f"{locale}: sentence table or schedule incomplete")
        approved = cfg.approved_candidates.get(locale)
        if approved:
            candidate_sha = json_sha(json.loads(approved.read_text(encoding="utf-8")))
        else:
            candidate = {"schemaVersion": cfg.candidate_schema, "pageId": cfg.page_id, "targetLocale": locale,
                         "englishSourcePackageJsonSha256": esp_sha,
                         "translationBasis": cfg.translation_basis_for(locale),
                         "humanReview": {"verdictSha256": sha_file(verdict), "status": "approved"},
                         "groups": [{"id": s["id"], "sourceUnitId": s["sourceUnitId"], "speakerId": s["speakerId"],
                                     "english": s["english"], "targetText": tr[s["id"]]["target"],
                                     "spokenText": sp[s["id"]]["spokenText"]} for s in sent]}
            write_json(out / f"packages/{locale}-candidate.json", candidate)
            candidate_sha = json_sha(candidate)
        mp3 = out / f"public/media/{cfg.page_id}/{locale}.mp3"
        mp3.parent.mkdir(parents=True, exist_ok=True)
        # A synchronized dub may end a few seconds before the source window when the last
        # sentences were trimmed; the published track still has to cover the video, so pad it
        # with silence to the window end (the run's track.wav, which the review receipt binds,
        # is left untouched).
        ffmpeg_mp3 = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(run / "track.wav")]
        if cfg.independent_audio():
            # Natural-rate podcast track: keep the whole dub, do not pad or truncate it to the
            # source window; the content cues stay on the source clock and captions use the dub.
            ffmpeg_mp3 += ["-c:a", "libmp3lame", "-b:a", "192k", str(mp3)]
        else:
            ffmpeg_mp3 += ["-af", "apad", "-t", f"{cfg.window_end:.3f}",
                           "-c:a", "libmp3lame", "-b:a", "192k", str(mp3)]
        subprocess.run(ffmpeg_mp3, check=True)
        audio_seconds = round(float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(mp3)],
            capture_output=True, text=True, check=True).stdout.strip()), 3)
        audio_package = {"schemaVersion": cfg.audio_schema, "pageId": cfg.page_id, "targetLocale": locale,
                         "targetLanguageCandidateJsonSha256": candidate_sha,
                         "voices": cfg.voices_for(sent),
                         "track": {"wavSha256": sha_file(run / "track.wav"), "mp3Sha256": sha_file(mp3),
                                   "mp3DurationSeconds": audio_seconds},
                         "synchronization": cfg.synchronization,
                         "humanReview": {"verdictSha256": sha_file(verdict), "status": "approved"},
                         "units": [{"id": s["id"], "sourceUnitId": s["sourceUnitId"], "speakerId": s["speakerId"],
                                    "wavSha256": sha_file(run / f"tts/{s['id']}.wav"),
                                    "plannedStart": sched[s["id"]]["actualStart"],
                                    "seconds": sched[s["id"]]["dubSeconds"]} for s in sent]}
        write_json(out / f"packages/{locale}-audio-package.json", audio_package)
        audio_sha = json_sha(audio_package)
        captions = {"schemaVersion": "sermon-target-language-captions-v1", "pageId": cfg.page_id, "locale": locale,
                    "audioPackageJsonSha256": audio_sha,
                    "timingBasis": "concatenated target audio; natural unit durations; no source-video synchronization",
                    "cues": [{"start": round(sched[s["id"]]["actualStart"], 3),
                              "end": round(sched[s["id"]]["actualStart"] + sched[s["id"]]["dubSeconds"], 3),
                              "sourceUnitIds": [s["sourceUnitId"]], "text": tr[s["id"]]["target"],
                              "textGroupId": "translation-" + s["sourceUnitId"]} for s in sent]}
        write_json(out / f"public/captions/{cfg.page_id}/{locale}.json", captions)
        meta = cfg.meta[locale]
        content_cues = build_content_cues(cfg.window_start, sent, tr)
        content = {"schemaVersion": "sermon-full-video-text-content-v2", "pageId": cfg.page_id, "locale": locale,
                   "targetLocale": locale, "sourceLocale": "en", "status": "human_reviewed",
                   "contentStatus": "human_reviewed", "audioStatus": "human_reviewed", "reviewMode": "formal",
                   "date": cfg.date, "title": meta["title"], "series": meta["series"], "scripture": meta["scripture"],
                   "speaker": cfg.speakers, "durationSeconds": cfg.window_end, "audioDurationSeconds": audio_seconds,
                   # 2026-11-21: sermon pages carry the approved source window so the field-audio
                   # alignment sidecar can bind it; the older pages already had this block.
                   "sourceWindow": source_window_block(cfg.window_start, cfg.window_end, media),
                   "englishSourcePackageJsonSha256": esp_sha, "sourceMediaSha256": media,
                   "targetLanguageCandidateJsonSha256": candidate_sha,
                   "targetLanguageAudioPackageJsonSha256": audio_sha,
                   "cues": content_cues}
        ios_cue_check(content["cues"], content["durationSeconds"], True)
        ios_cue_check(captions["cues"], audio_seconds, False)
        write_json(out / f"public/content/{cfg.page_id}/{locale}.json", content)
        body = "".join(f"<p>{html.escape(tr[s['id']]['target'])}</p>" for s in sent)
        page = (f'<!doctype html><html lang="{locale}"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(meta["title"])}</title>'
                '<style>body{max-width:48rem;margin:auto;padding:1.2rem;font:1.1rem/1.7 system-ui}audio{width:100%}'
                '.series,.scripture{color:#666;margin:.2rem 0}</style></head>'
                f'<body>{static_heading_html(content)}'
                f'<p>{html.escape(meta["badge"])}</p>'
                f'<audio controls preload="none" src="/media/{cfg.page_id}/{locale}.mp3"></audio>'
                f'<p><a href="{cfg.source_url}">{html.escape(meta["source"])}</a></p>'
                f'<p>{html.escape(meta["note"])}</p>{body}'
                f'<script src="/pages/{cfg.page_id}/app-link.js" defer></script></body></html>')
        page_path = out / f"public/pages/{cfg.page_id}/{locale}/index.html"
        page_path.parent.mkdir(parents=True, exist_ok=True)
        page_path.write_text(page, encoding="utf-8")
        release = {"schemaVersion": "sermon-target-language-release-package-v2", "packageId": cfg.release_id(locale),
                   "pageId": cfg.page_id, "sourceLocale": "en", "targetLocale": locale, "interfaceLocale": locale,
                   "contentLocale": locale, "audioLocale": locale,
                   "targetLanguageCandidateJsonSha256": candidate_sha,
                   "spokenTargetLanguageCandidateJsonSha256": candidate_sha,
                   "targetLanguageAudioPackageJsonSha256": audio_sha, "status": "candidate",
                   "contentStatus": "human_reviewed", "audioStatus": "human_reviewed",
                   "assets": [{"role": role, "path": path, "sha256": sha_file(out / "public" / path.lstrip("/"))}
                              for role, path in (("page", f"/pages/{cfg.page_id}/{locale}/index.html"),
                                                 ("content", f"/content/{cfg.page_id}/{locale}.json"),
                                                 ("audio", f"/media/{cfg.page_id}/{locale}.mp3"),
                                                 ("captions", f"/captions/{cfg.page_id}/{locale}.json"))],
                   "httpVerification": {"status": "not_run", "evidenceSha256": None},
                   "deviceAcceptance": {"status": "not_run", "evidenceSha256": None},
                   "venueAcceptance": {"status": "not_run", "evidenceSha256": None}, "issues": []}
        contract.validate_release_schema(release)
        write_json(out / f"releases/{locale}.json", release)
        summary[locale] = {"cues": len(sent), "audioSeconds": audio_seconds, "mp3Bytes": mp3.stat().st_size}
    assets_summary = {"pageId": cfg.page_id, "englishSourcePackageJsonSha256": esp_sha,
                      "sourceMediaSha256": media, "locales": summary}
    if cfg.include_environment_in_summary:
        assets_summary["environment"] = cfg.environment
    write_json(out / "assets-summary.json", assets_summary)
    write_json(out / "catalog-handoff.json", catalog_handoff(cfg, out, summary))
    return summary


def catalog_handoff(cfg: PageConfig, assets: Path, summary: dict) -> dict:
    """What the statistics catalog of another repository needs, written next to the assets.

    The listening/favourites statistics live in `sermon-feedback-api`, a separate repository whose
    `catalog.json` must carry each published track's current MP3 hash. That sync has been missed
    three times (2026-11-08, 2026-11-22, 2026-12-06); until the repository is reachable from here,
    the least fragile fix is to hand the operator a machine-readable entry list at build time
    instead of asking them to copy hashes out of a snapshot by hand.
    """
    entries = []
    for locale in cfg.locales:
        mp3 = assets / "public" / "media" / cfg.page_id / f"{locale}.mp3"
        content = json.loads((assets / "public" / "content" / cfg.page_id / f"{locale}.json").read_text(encoding="utf-8"))
        entries.append({
            "pageId": cfg.page_id,
            "targetLocale": locale,
            "title": content.get("title"),
            "date": content.get("date"),
            "audioUrl": f"/media/{cfg.page_id}/{locale}.mp3",
            "audioSha256": sha_file(mp3),
            "audioBytes": mp3.stat().st_size,
            "durationSeconds": summary.get(locale, {}).get("audioSeconds"),
            "contentSha256": sha_file(assets / "public" / "content" / cfg.page_id / f"{locale}.json"),
            "captionsSha256": sha_file(assets / "public" / "captions" / cfg.page_id / f"{locale}.json"),
        })
    return {"schemaVersion": "sentence-first-catalog-handoff-v1",
            "pageId": cfg.page_id, "environment": cfg.environment, "origin": cfg.origin(),
            "note": ("Merge each entry into sermon-feedback-api's catalog.json (the statistics API "
                     "rejects a page whose audio hash is stale), then verify /api/session returns 200 "
                     "for every locale. This file is a hand-off, not a claim that the sync happened."),
            "entries": entries}


def source_window_block(window_start: float, window_end: float, media_sha256: str) -> dict:
    """The approved source window a sermon page carries for the field-audio alignment sidecar.

    2026-11-21: sfa_publish only ever published podcast pages, so its content omitted this block;
    the v4/v5 catalog then refused the fingerprint binding with "Fingerprint source/window mismatch".
    Keep one helper so the shape cannot drift from what published_alignment_catalog._window_matches
    expects.
    """
    return {"schemaVersion": "sermon-original-recording-window-v1",
            "mediaSha256": media_sha256, "startSeconds": window_start, "endSeconds": window_end}


# --- staging and deployment ----------------------------------------------------

def _overlay_files(public: Path, files: dict[str, bytes], replace: frozenset[str]) -> list[str]:
    for rel, data in files.items():
        target = public / rel
        contract.require(not target.exists() or rel in contract.CATALOG_FILES.values() or rel in replace,
                         "Refusing to overwrite: " + rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return ["/" + rel for rel in files]


def _stage_public(base: Path, out: Path, add_public: Path | None,
                  files: dict[str, bytes], replace: frozenset[str]) -> list[str]:
    contract.require(not out.exists(), "Use a new snapshot directory")
    out.mkdir(parents=True)
    snapshot_clone.clone_tree(base / "public", out / "public")
    shutil.copyfile(base / "firebase.json", out / "firebase.json")
    shutil.copyfile(base / "baseline-receipt.json", out / "baseline-receipt.json")
    added = []
    if add_public is not None:
        for src in sorted(add_public.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(add_public)
            target = out / "public" / rel
            contract.require(not target.exists(), "Refusing to overwrite an existing published file: " + str(rel))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
            added.append("/" + str(rel))
    return added + _overlay_files(out / "public", files, replace)


def _seal_stage(cfg: PageConfig, base: Path, out: Path, changed: list[str], *, destination: Path) -> None:
    report = {**bl.catalog_report(out / "public"), "files": bl.files_report(out / "public")}
    bl.write(out / "seal-report.json", report)
    contract.validate_catalog_snapshot(out)
    bl.write(out / "publish-config.json", bl.publication_config(base, destination, environment=cfg.environment))
    write_json(out / "staged-changes.json", {"pageId": cfg.page_id, "environment": cfg.environment,
                                            "changedPaths": changed, "base": str(base)})


def stage(cfg: PageConfig, base: Path, out: Path, add_public: Path | None,
          files: dict[str, bytes] | None = None, replace: frozenset[str] = frozenset()) -> None:
    changed = _stage_public(base, out, add_public, files or {}, replace)
    _seal_stage(cfg, base, out, changed, destination=out)


def cmd_stage1(cfg: PageConfig, baseline_dir: Path, assets: Path, out: Path) -> dict:
    public = baseline_dir / "public"
    read = lambda name: json.loads((public / contract.CATALOG_FILES[name]).read_text())
    v4, v3, changes = contract.repair_projected_defaults(read(contract.CATALOG_V5), read(contract.CATALOG_V4),
                                                         read(contract.CATALOG_V3))
    files = {}
    if changes:
        for name, value in ((contract.CATALOG_V4, v4), (contract.CATALOG_V3, v3)):
            files[contract.CATALOG_FILES[name]] = (
                json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    stage(cfg, baseline_dir, out, assets / "public", files)
    write_json(out / "catalog-default-locale-repair.json",
               {"reason": "live v4/v3 default locales re-projected from live v5", "changes": changes})
    return {"staged": str(out),
            "files": len(json.loads((out / "staged-changes.json").read_text())["changedPaths"]),
            "defaultLocaleChanges": len(changes)}


def cmd_publish(snapshot: Path) -> dict:
    config = bl.read(snapshot / "publish-config.json")
    contract.require(not (snapshot / "deployment-attempt-v2.json").exists(),
                     "This snapshot already has a deployment attempt; reconcile it, never retry")
    result = pub.publish(**config, request=pub.authenticated_transport(), reader=reader)
    return {key: result.get(key) for key in ("status", "newVersion", "baselineVersion", "catalogSha256")}


def cmd_verify(cfg: PageConfig, assets: Path, out: Path) -> dict:
    origin = cfg.origin()
    checks = []
    for locale in cfg.locales:
        release = json.loads((assets / f"releases/{locale}.json").read_text())
        for asset in release["assets"]:
            status, data = reader(origin + asset["path"])
            digest = hashlib.sha256(data).hexdigest()
            row = {"path": asset["path"], "status": status, "sha256": digest,
                   "pass": status == 200 and digest == asset["sha256"]}
            if asset["role"] == "audio":
                with urlopen(Request(origin + asset["path"],
                                     headers={"Range": "bytes=0-1023", "Cache-Control": "no-cache"}),
                             timeout=120) as response:
                    part = response.read()
                    row.update(rangeStatus=response.status, contentRange=response.headers.get("Content-Range"),
                               contentType=response.headers.get("Content-Type"))
                row["pass"] = (row["pass"] and row["rangeStatus"] == 206 and len(part) == 1024
                               and row["contentRange"] == f"bytes 0-1023/{len(data)}")
            checks.append(row)
    evidence = {"schemaVersion": cfg.verify_schema, "origin": origin, "pageId": cfg.page_id,
                "checks": checks, "status": "pass" if all(check["pass"] for check in checks) else "fail"}
    write_json(out, evidence)
    return {"ok": evidence["status"] == "pass", "status": evidence["status"], "checks": len(checks),
            "failed": [check["path"] for check in checks if not check["pass"]]}


# The page config only allows a technical media type of ``podcast``/``clip``,
# so sermon pages published through this driver were tagged ``podcast`` and the
# iOS picker listed them under the podcast tab (2026-11-16 incident). The
# locale-independent kind is derived from the authoring category instead.
CONTENT_KIND_BY_CATEGORY_LABEL = {
    "Sunday sermon": "sermon",
    "Archive edition": "sermon",
    "Sermon clip": "clip",
    "Sermon Podcast": "podcast",
    "Podcast": "podcast",
    "Experiment clip": "clip",
}


def content_kind(category: dict) -> str:
    labels = (category or {}).get("labels") or {}
    for label in (labels.get("en"), labels.get("zh-Hans")):
        if label in CONTENT_KIND_BY_CATEGORY_LABEL:
            return CONTENT_KIND_BY_CATEGORY_LABEL[label]
    raise SystemExit(f"unknown display category {sorted(labels.values())}: "
                     "add it to CONTENT_KIND_BY_CATEGORY_LABEL rather than guessing")


def _page_entry(cfg: PageConfig, esp: dict, esp_sha: str, targets: dict) -> dict:
    entry = {"id": cfg.page_id, "date": cfg.date, "title": cfg.title,
             "defaultTargetLocale": cfg.default_target_locale, "displayCategory": cfg.category,
             "contentKind": content_kind(cfg.category),
             "sourceLocale": "en", "sourceIdentitySha256": esp_sha,
             "sourceMediaSha256": esp["source"]["media"]["sha256"], "sourceMode": cfg.source_mode,
             "sourceUrl": cfg.source_url, "targets": targets}
    # Keep the technical tag only where it means something: the publish gate relaxes
    # its two-clock check for podcast pages without alignment.
    if entry["contentKind"] == "podcast":
        entry["mediaType"] = cfg.media_type
    return entry


def build_reference(cfg: PageConfig, public: Path) -> dict:
    if cfg.english_reference_mode == "clip":
        return _build_clip_reference(cfg, public)
    return english_reference.build_reference(public, cfg.page_id, cfg.english_source_path)


def cmd_stage2(cfg: PageConfig, stage1: Path, assets: Path, evidence_path: Path, out: Path,
               with_english: bool = False) -> dict:
    evidence = json.loads(evidence_path.read_text())
    contract.require(evidence["status"] == "pass", "HTTP verification did not pass")
    attempt = json.loads((stage1 / "deployment-attempt-v2.json").read_text())
    contract.require(attempt.get("status") == "deployed", "Stage 1 is not deployed")
    evidence_sha = sha_file(evidence_path)
    esp, esp_sha = cfg.english_source()
    files, targets = {}, {}
    for locale in cfg.locales:
        release = json.loads((assets / f"releases/{locale}.json").read_text())
        release.update(status="published_http_verified",
                       httpVerification={"status": "pass", "evidenceSha256": evidence_sha})
        contract.validate_release_schema(release)
        data = (json.dumps(release, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode()
        files[f"releases-v2/{cfg.page_id}/{locale}.json"] = data
        targets[locale] = {"audioStatus": "human_reviewed", "capabilities": ["text", "captions", "audio"],
                           "contentStatus": "human_reviewed",
                           "releasePackageJsonSha256": hashlib.sha256(data).hexdigest(),
                           "releasePackageUrl": f"/releases-v2/{cfg.page_id}/{locale}.json"}
    public = stage1 / "public"
    old = {name: json.loads((public / contract.CATALOG_FILES[name]).read_text()) for name in contract.CATALOG_FILES}
    contract.require(all(page["id"] != cfg.page_id for value in old.values() for page in value["pages"]),
                     "Page already in a live catalog")
    page = _page_entry(cfg, esp, esp_sha, targets)
    v5 = copy.deepcopy(old[contract.CATALOG_V5])
    v5["pages"].append(page)
    # The default is the newest published sermon (docs/catalog-content-kind.zh.md): a podcast,
    # a clip or an older sermon published late never takes it. The v4/v3 projections inherit it.
    v5["defaultPageId"] = default_page.latest_sermon(v5)["id"]
    contract.validate_catalog_schema(v5)
    v4 = contract.project_legacy_catalog_v4(v5)
    v3 = contract.project_human_catalog(v4)
    for name, new in ((contract.CATALOG_V4, v4), (contract.CATALOG_V3, v3)):
        contract.require(sum(entry["id"] == cfg.page_id for entry in new["pages"]) == 1,
                         name + ": page missing from projection")
        contract.require([entry for entry in new["pages"] if entry["id"] != cfg.page_id] == old[name]["pages"],
                         name + ": projection changed other pages")
        contract.require({key: value for key, value in new.items() if key not in ("pages", "defaultPageId")}
                         == {key: value for key, value in old[name].items() if key not in ("pages", "defaultPageId")},
                         name + ": projection changed catalog metadata")
    for locale in cfg.locales:
        release = json.loads(files[f"releases-v2/{cfg.page_id}/{locale}.json"])
        contract.validate_v2_release_target(release, page, locale)
        contract.validate_content_target(
            json.loads((public / f"content/{cfg.page_id}/{locale}.json").read_text()), page, locale)
    for name, value in ((contract.CATALOG_V5, v5), (contract.CATALOG_V4, v4), (contract.CATALOG_V3, v3)):
        files[contract.CATALOG_FILES[name]] = (
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    reference = None
    contract.require(not out.exists() and not out.is_symlink(), "Use a new snapshot directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{out.name}-", dir=out.parent) as temp:
        candidate = Path(temp) / "snapshot"
        changed = _stage_public(stage1, candidate, None, files, frozenset())
        if with_english:
            # The reference binds the release, content and captions in this candidate.
            # Seal the complete tree only after those reference bytes have been written.
            reference = build_reference(cfg, candidate / "public")
            rel = f"english-reference/{cfg.page_id}.json"
            data = (json.dumps(reference, ensure_ascii=False, indent=2) + "\n").encode()
            changed += _overlay_files(candidate / "public", {rel: data}, frozenset([rel]))
            files[rel] = data
        _seal_stage(cfg, stage1, candidate, changed, destination=out)
        # Reserve the name exclusively after verification so a directory created
        # by another process during staging cannot be replaced by rename().
        try:
            out.mkdir()
        except FileExistsError as exc:
            raise ValueError("Use a new snapshot directory") from exc
        try:
            candidate.rename(out)
        except BaseException:
            with suppress(OSError):
                out.rmdir()
            raise
    result = {"staged": str(out), "changed": sorted(files), "defaultPageId": v3["defaultPageId"]}
    if reference is not None:
        rel = f"english-reference/{cfg.page_id}.json"
        result["englishReference"] = {"path": "/" + rel, "sha256": sha_file(out / "public" / rel),
                                      "blocks": {locale: len(value["blocks"])
                                                 for locale, value in reference["targets"].items()}}
    return result


def cmd_stage_english_reference(cfg: PageConfig, base: Path, out: Path) -> dict:
    reference = build_reference(cfg, base / "public")
    rel = f"english-reference/{cfg.page_id}.json"
    data = (json.dumps(reference, ensure_ascii=False, indent=2) + "\n").encode()
    stage(cfg, base, out, None, {rel: data}, replace=frozenset([rel]))
    return {"staged": str(out), "path": "/" + rel, "sha256": hashlib.sha256(data).hexdigest(),
            "blocks": {locale: len(value["blocks"]) for locale, value in reference["targets"].items()}}


def _poster_paths(cfg: PageConfig, folder: Path) -> list[str]:
    """The files of one page's posters under a public directory: nothing else may ride this deployment."""
    allowed = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder).as_posix()
        ok = (rel == "weekly-announcements-v1.json"
              or (rel.startswith(f"posters/{cfg.page_id}/") and rel.endswith(".png"))
              or (rel.startswith(f"announcement-binding-receipts/{cfg.page_id}-") and rel.endswith(".json")))
        contract.require(ok, "Not a poster file of this page: " + rel)
        allowed.append(rel)
    return allowed


def cmd_stage_posters(cfg: PageConfig, base: Path, overlay: Path, out: Path) -> dict:
    """Stage the output of delivery.posters.announcement_sidecar (run per locale into `overlay`) on a live baseline.

    The sidecar and this page's binding receipts may replace what is live (a rebind writes them again);
    a poster image is content-addressed and is never overwritten.
    """
    paths = _poster_paths(cfg, overlay)
    contract.require("weekly-announcements-v1.json" in paths, "overlay has no weekly-announcements-v1.json")
    posters = [rel for rel in paths if rel.startswith("posters/")]
    contract.require(len(posters) >= 1, "overlay has no poster image")
    sidecar = json.loads((overlay / "weekly-announcements-v1.json").read_text(encoding="utf-8"))
    mine = [item for item in sidecar.get("announcements", []) if item.get("pageID") == cfg.page_id]
    contract.require(sorted(item.get("locale") for item in mine) == sorted(set(item.get("locale") for item in mine)) and mine,
                     "sidecar has no announcement for this page")
    live = base / "public" / "weekly-announcements-v1.json"
    if live.is_file():                                      # every other page's announcement is carried over unchanged
        before = [item for item in json.loads(live.read_text(encoding="utf-8")).get("announcements", []) if item.get("pageID") != cfg.page_id]
        after = [item for item in sidecar["announcements"] if item.get("pageID") != cfg.page_id]
        contract.require(before == after, "sidecar changes another page's announcement")
    files = {rel: (overlay / rel).read_bytes() for rel in paths}
    stage(cfg, base, out, None, files, replace=frozenset(rel for rel in paths if not rel.startswith("posters/")))
    return {"staged": str(out), "changed": ["/" + rel for rel in paths], "posters": len(posters),
            "announcements": {item["locale"]: item["poster"]["url"] for item in mine}}


def cmd_readback_posters(cfg: PageConfig, snapshot: Path) -> dict:
    changed = json.loads((snapshot / "staged-changes.json").read_text(encoding="utf-8"))["changedPaths"]
    origin, results = cfg.origin(), {}
    for path in changed:
        status, data = reader(origin + path)
        results[path] = status == 200 and hashlib.sha256(data).hexdigest() == sha_file(snapshot / "public" / path.lstrip("/"))
    return {"ok": bool(results) and all(results.values()), "pass": bool(results) and all(results.values()), "checks": results}


def cmd_readback(cfg: PageConfig, stage2: Path) -> dict:
    origin = cfg.origin()
    results = {}
    for rel in [*contract.CATALOG_FILES.values(),
                *(f"releases-v2/{cfg.page_id}/{locale}.json" for locale in cfg.locales)]:
        status, data = reader(origin + "/" + rel)
        results[rel] = status == 200 and hashlib.sha256(data).hexdigest() == sha_file(stage2 / "public" / rel)
    extra = stage2 / "public" / "english-reference" / f"{cfg.page_id}.json"
    if extra.exists():
        status, data = reader(origin + f"/english-reference/{cfg.page_id}.json")
        results[f"english-reference/{cfg.page_id}.json"] = (
            status == 200 and hashlib.sha256(data).hexdigest() == sha_file(extra))
    result = {"ok": all(results.values()), "pass": all(results.values()), "checks": results}
    paths = (f"downloads/{cfg.page_id}.json", f"pdf/{cfg.page_id}/zh-hans-en-reading.pdf")
    targets = {rel: stage2 / "public" / rel for rel in paths}
    if any(path.is_file() for path in targets.values()):
        pdf_checks = {}
        for rel, file in targets.items():
            try:
                status, data = reader(origin + "/" + rel) if file.is_file() else (0, b"")
                pdf_checks[rel] = status == 200 and hashlib.sha256(data).hexdigest() == sha_file(file)
            except OSError:
                pdf_checks[rel] = False
        result["readingPdf"] = {"status": "verified" if all(pdf_checks.values()) else "unverified",
                                "checks": pdf_checks}
    return result


def _build_clip_reference(cfg: PageConfig, public: Path) -> dict:
    """English comparison for a clip page: a contiguous ordered subset of the approved units."""
    er = english_reference
    source = er.read_json(cfg.english_source_path)
    er.require(source.get("schemaVersion") == "sermon-english-source-package-v1", "Unsupported source package")
    er.require(source.get("status") == "ready_for_translation" and source.get("translationEligible") is True,
               "English source is not approved for translation")
    review = source.get("review", {})
    er.require(review.get("humanApproval") is True, "English source needs human approval")
    checks = ("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries")
    er.require(all(review.get("checks", {}).get(key) == "approved" for key in checks), "Incomplete source approval")
    window = source["source"]["approvedWindow"]
    er.require(window.get("humanApproval") is True and window.get("status") == "approved", "Unapproved source window")
    er.read_evidence(window["evidence"])
    er.read_evidence(source["transcript"]["artifact"])
    anchors = er.read_evidence(source["anchors"]["artifact"])
    receipt = er.read_evidence(review["evidence"])
    er.require(receipt.get("humanApproval") is True
               and all(receipt.get("checks", {}).get(key) == "approved" for key in checks),
               "Incomplete approval receipt")
    er.require(receipt.get("anchorManifestJsonSha256") == source["anchors"]["artifact"]["jsonSha256"],
               "Approval receipt does not cover these anchors")
    er.require(receipt.get("alignedSegmentsSha256") == source["transcript"]["artifact"]["sha256"]
               == anchors.get("input", {}).get("mfaSegmentsSha256"), "Transcript binding mismatch")
    units = anchors["sourceUnits"]
    unit_ids = [unit["sourceUnitId"] for unit in units]
    er.require(unit_ids and len(set(unit_ids)) == len(unit_ids), "Duplicate or absent source units")
    er.require(len(unit_ids) == source["anchors"]["sourceUnitCount"], "Source unit count mismatch")
    er.require(review.get("reviewedSourceUnitIds") == unit_ids, "Source review does not cover all ordered units")
    er.require(receipt.get("reviewedSourceUnitIds") == unit_ids, "Receipt does not cover all ordered units")
    english = {unit["sourceUnitId"]: unit["english"] for unit in units}
    er.require(all(isinstance(text, str) and text.strip() for text in english.values()), "Empty English unit")
    source_sha = er.canonical_sha(source)
    media_sha = source["source"]["media"]["sha256"]
    catalog = er.published_catalog(public)
    allowed = er.PUBLISHED_CONTENT[catalog["schemaVersion"]]
    pages = [page for page in catalog["pages"] if page["id"] == cfg.page_id]
    er.require(len(pages) == 1, "Page must occur exactly once in catalog")
    page = pages[0]
    er.require(page["sourceIdentitySha256"] == source_sha, "Catalog source identity mismatch")
    targets = {}
    for locale, target in page["targets"].items():
        release = er.read_json(er.public_path(public, target["releasePackageUrl"]),
                               sha256=target["releasePackageJsonSha256"])
        er.require(release.get("status") == "published_http_verified"
                   and release.get("contentStatus") in allowed,
                   f"Unpublished or unreviewed release: {locale}")
        er.require(release.get("pageId") == cfg.page_id and release.get("targetLocale") == locale
                   and release.get("contentLocale") == locale, f"Release identity mismatch: {locale}")
        assets = {}
        for role in ("content", "captions"):
            matches = [asset for asset in release["assets"] if asset["role"] == role]
            er.require(len(matches) == 1, f"Expected one {role} asset: {locale}")
            asset = matches[0]
            assets[role] = (er.read_json(er.public_path(public, asset["path"]), sha256=asset["sha256"]),
                            asset["sha256"])
        content, content_sha = assets["content"]
        captions, captions_sha = assets["captions"]
        er.require(content.get("pageId") == cfg.page_id and content.get("targetLocale") == locale
                   and content.get("status") == release["contentStatus"],
                   f"Content identity/status mismatch: {locale}")
        er.require(content.get("englishSourcePackageJsonSha256") == source_sha
                   and content.get("sourceMediaSha256") == media_sha, f"Content source mismatch: {locale}")
        er.require(content.get("targetLanguageCandidateJsonSha256") == release.get("targetLanguageCandidateJsonSha256"),
                   f"Content candidate mismatch: {locale}")
        groups = content["cues"]
        group_ids = [group["textGroupId"] for group in groups]
        er.require(len(set(group_ids)) == len(group_ids), f"Duplicate translation groups: {locale}")
        er.require([cue["textGroupId"] for cue in captions["cues"]] == group_ids,
                   f"Spoken captions do not match translation group order: {locale}")
        mapped_ids = [unit_id for group in groups for unit_id in group["sourceUnitIds"]]
        er.require(all(group["sourceUnitIds"] for group in groups), f"Empty source mapping: {locale}")
        er.require(mapped_ids and all(unit_id in english for unit_id in mapped_ids),
                   f"Page maps an unapproved source unit: {locale}")
        lo = unit_ids.index(mapped_ids[0])
        er.require(mapped_ids == unit_ids[lo:lo + len(mapped_ids)],
                   f"Page cues are not a contiguous ordered subset of the approved units: {locale}")
        blocks = [{"textGroupId": group["textGroupId"], "sourceUnitIds": group["sourceUnitIds"],
                   "english": " ".join(english[unit_id] for unit_id in group["sourceUnitIds"])}
                  for group in groups]
        targets[locale] = {"contentSha256": content_sha, "captionsSha256": captions_sha,
                           "releasePackageJsonSha256": target["releasePackageJsonSha256"], "blocks": blocks}
    er.require(targets, "Page has no published targets")
    return {"schemaVersion": "sermon-published-english-reference-v1", "pageId": cfg.page_id,
            "sourceIdentitySha256": source_sha, "sourceMediaSha256": media_sha,
            "reviewState": "human_approved", "targets": targets}


# --- command line --------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, required=True, help="pages/<pageId>.json")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate", help="print the resolved page identity and check inputs")
    preflight = sub.add_parser("preflight", help="publish gate: English approval, receipt freshness, decisions, titles")
    preflight.add_argument("--allow-missing-decisions", action="store_true",
                           help="legacy run without decisions.json (recorded in run.md instead)")
    preflight.add_argument("--allow-missing-title-check", action="store_true",
                           help="legacy config without a titleCheck block")
    preflight.add_argument("--allow-missing-journal-gates", action="store_true",
                           help="legacy run without the l1.preflight journal gate")
    preflight.add_argument("--allow-badge-mismatch", action="store_true",
                           help="page whose meta badges were written before the review receipt existed")
    title = sub.add_parser("check-title", help="check the page titles against the title table")
    title.add_argument("--allow-missing", action="store_true", help="do not fail when titleCheck is absent")
    check = sub.add_parser("publish-check", help="verify hash bindings and hunt stale hashes before a deploy")
    check.add_argument("--snapshot", type=Path, required=True)
    check.add_argument("--assets", type=Path,
                       help="first-deploy mode: verify the assets directory against the staged snapshot")
    check.add_argument("--baseline", type=Path, help="live baseline snapshot; enables the old-hash scan")
    check.add_argument("--require-english-reference", action="store_true")
    check.add_argument("--require-announcements", action="store_true")
    assets = sub.add_parser("assets"); assets.add_argument("--out", type=Path, required=True)
    assets.add_argument("--allow-missing-journal-gates", action="store_true",
                        help="legacy run without the l1.preflight journal gate")
    baseline = sub.add_parser("baseline"); baseline.add_argument("--out", type=Path, required=True)
    baseline.add_argument("--cache-public", type=Path); baseline.add_argument("--cache-receipt", type=Path)
    stage1 = sub.add_parser("stage1")
    stage1.add_argument("--baseline", type=Path, required=True)
    stage1.add_argument("--assets", type=Path, required=True)
    stage1.add_argument("--out", type=Path, required=True)
    publish = sub.add_parser("publish"); publish.add_argument("--snapshot", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--assets", type=Path, required=True); verify.add_argument("--out", type=Path, required=True)
    stage2 = sub.add_parser("stage2")
    stage2.add_argument("--stage1", type=Path, required=True); stage2.add_argument("--assets", type=Path, required=True)
    stage2.add_argument("--evidence", type=Path, required=True); stage2.add_argument("--out", type=Path, required=True)
    stage2.add_argument("--with-english", action="store_true",
                        help="build and stage the English reference in this same deploy")
    readback = sub.add_parser("readback"); readback.add_argument("--stage2", type=Path, required=True)
    weekly_pdf = sub.add_parser("weekly-reading-pdf", help="prepare or archive a reading PDF outside the release driver")
    weekly_pdf.add_argument("--phase", choices=("prepare", "archive"), required=True)
    weekly_pdf.add_argument("--stage2", type=Path, required=True)
    english = sub.add_parser("stage-english-reference")
    english.add_argument("--base", type=Path, required=True); english.add_argument("--out", type=Path, required=True)
    posters = sub.add_parser("stage-posters", help="stage this page's posters and announcement entries on a live baseline")
    posters.add_argument("--base", type=Path, required=True); posters.add_argument("--overlay", type=Path, required=True)
    posters.add_argument("--out", type=Path, required=True)
    sub.add_parser("readback-posters", help="compare the staged poster files with the live site").add_argument("--snapshot", type=Path, required=True)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    for name in ("out", "baseline", "assets", "snapshot", "stage1", "stage2", "evidence", "base",
                 "cache_public", "cache_receipt", "overlay"):
        value = getattr(args, name, None)
        if isinstance(value, Path):
            setattr(args, name, value.expanduser().resolve())
    config_path = args.config.expanduser()
    if not config_path.is_absolute():
        config_path = (Path.cwd() / config_path).resolve()
    cfg = None
    try:
        cfg = load_config(config_path)
        if args.cmd == "weekly-reading-pdf":
            result = _weekly_reading_pdf(cfg, args.stage2, args.phase)
            print(json.dumps(result, ensure_ascii=False))
            return int(result["status"] == "failed")
        _mark_publish(cfg, args.cmd, "started")
        if args.cmd == "validate":
            result = cmd_validate(cfg)
        elif args.cmd == "preflight":
            result = cmd_preflight(cfg, allow_missing_decisions=args.allow_missing_decisions,
                                   allow_missing_title_check=args.allow_missing_title_check,
                                   allow_missing_journal_gates=args.allow_missing_journal_gates,
                                   allow_badge_mismatch=getattr(args, "allow_badge_mismatch", False))
        elif args.cmd == "check-title":
            if cfg.title_check is None and args.allow_missing:
                result = {"ok": True, "skipped": "no titleCheck block"}
            else:
                result = cmd_check_title(cfg)
        elif args.cmd == "publish-check":
            result = cmd_publish_check(cfg, args.snapshot, baseline=args.baseline,
                                       require_english_reference=args.require_english_reference,
                                       require_announcements=args.require_announcements,
                                       assets=args.assets)
        elif args.cmd == "assets":
            result = cmd_assets(cfg, args.out, allow_missing_journal_gates=args.allow_missing_journal_gates)
        elif args.cmd == "baseline":
            result = bl.baseline(args.out, cache_public=args.cache_public, cache_receipt=args.cache_receipt,
                                 environment=cfg.environment,
                                 allow_default_locale_drift=cfg.allow_default_locale_drift)
        elif args.cmd == "stage1":
            result = cmd_stage1(cfg, args.baseline, args.assets, args.out)
        elif args.cmd == "publish":
            result = cmd_publish(args.snapshot)
        elif args.cmd == "verify":
            result = cmd_verify(cfg, args.assets, args.out)
        elif args.cmd == "stage2":
            result = cmd_stage2(cfg, args.stage1, args.assets, args.evidence, args.out,
                                with_english=args.with_english)
        elif args.cmd == "stage-english-reference":
            result = cmd_stage_english_reference(cfg, args.base, args.out)
        elif args.cmd == "stage-posters":
            result = cmd_stage_posters(cfg, args.base, args.overlay, args.out)
        elif args.cmd == "readback-posters":
            result = cmd_readback_posters(cfg, args.snapshot)
        else:
            result = cmd_readback(cfg, args.stage2)
    except ValueError as exc:
        _mark_publish(cfg, args.cmd, "failed", error_class="gate", message=str(exc),
                      resume=f"rerun sfa_publish.py {args.cmd} and fix the named gate")
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        print(f"sfa_publish: {exc}", file=sys.stderr)
        return 1
    ok = bool(result.get("ok", True))
    if ok:
        _mark_publish(cfg, args.cmd, "finished", evidence_level=PUBLISH_EVIDENCE.get(args.cmd, "E1"))
        if args.cmd == "readback":
            _export_report(cfg, args.stage2.parent)
            _export_reading_pdf(cfg)
    else:
        _mark_publish(cfg, args.cmd, "failed", error_class="gate",
                      message=str(result)[:300], resume=f"rerun sfa_publish.py {args.cmd}")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
