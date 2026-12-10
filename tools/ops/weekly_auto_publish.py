#!/usr/bin/env python3
"""What tools/ops/weekly_auto.py needs to know about a page: its identity, its configuration for
experiments/sentence-first-agent/sfa_publish.py, and how the title table's scripture is written per language.

Nothing here deploys or decides anything. The page configuration is built only from decisions the
reviewer already made on the kickoff page (languages, title format, speaker) and from the title table.
"""
from __future__ import annotations

import re

LOCALES = ("zh-Hans", "ko", "es")
# The title table writes scripture the short Chinese way (启 21:9–21). A page shows the full book name per language.
_SHORT = ("创 出 利 民 申 书 士 得 撒上 撒下 王上 王下 代上 代下 拉 尼 斯 伯 诗 箴 传 歌 赛 耶 哀 结 但 何 珥 摩 俄 拿 弥 鸿 哈 番 该 亚 玛 "
          "太 可 路 约 徒 罗 林前 林后 加 弗 腓 西 帖前 帖后 提前 提后 多 门 来 雅 彼前 彼后 约一 约二 约三 犹 启").split()
_ZH = ("创世记 出埃及记 利未记 民数记 申命记 约书亚记 士师记 路得记 撒母耳记上 撒母耳记下 列王纪上 列王纪下 历代志上 历代志下 以斯拉记 尼希米记 "
       "以斯帖记 约伯记 诗篇 箴言 传道书 雅歌 以赛亚书 耶利米书 耶利米哀歌 以西结书 但以理书 何西阿书 约珥书 阿摩司书 俄巴底亚书 约拿书 弥迦书 "
       "那鸿书 哈巴谷书 西番雅书 哈该书 撒迦利亚书 玛拉基书 马太福音 马可福音 路加福音 约翰福音 使徒行传 罗马书 哥林多前书 哥林多后书 加拉太书 "
       "以弗所书 腓立比书 歌罗西书 帖撒罗尼迦前书 帖撒罗尼迦后书 提摩太前书 提摩太后书 提多书 腓利门书 希伯来书 雅各书 彼得前书 彼得后书 "
       "约翰一书 约翰二书 约翰三书 犹大书 启示录").split()
_KO = ("창세기 출애굽기 레위기 민수기 신명기 여호수아 사사기 룻기 사무엘상 사무엘하 열왕기상 열왕기하 역대상 역대하 에스라 느헤미야 에스더 욥기 시편 잠언 "
       "전도서 아가 이사야 예레미야 예레미야애가 에스겔 다니엘 호세아 요엘 아모스 오바댜 요나 미가 나훔 하박국 스바냐 학개 스가랴 말라기 마태복음 마가복음 "
       "누가복음 요한복음 사도행전 로마서 고린도전서 고린도후서 갈라디아서 에베소서 빌립보서 골로새서 데살로니가전서 데살로니가후서 디모데전서 디모데후서 "
       "디도서 빌레몬서 히브리서 야고보서 베드로전서 베드로후서 요한일서 요한이서 요한삼서 유다서 요한계시록").split()
_ES = ("Génesis|Éxodo|Levítico|Números|Deuteronomio|Josué|Jueces|Rut|1 Samuel|2 Samuel|1 Reyes|2 Reyes|1 Crónicas|2 Crónicas|Esdras|Nehemías|"
       "Ester|Job|Salmos|Proverbios|Eclesiastés|Cantares|Isaías|Jeremías|Lamentaciones|Ezequiel|Daniel|Oseas|Joel|Amós|Abdías|Jonás|Miqueas|"
       "Nahúm|Habacuc|Sofonías|Hageo|Zacarías|Malaquías|Mateo|Marcos|Lucas|Juan|Hechos|Romanos|1 Corintios|2 Corintios|Gálatas|Efesios|"
       "Filipenses|Colosenses|1 Tesalonicenses|2 Tesalonicenses|1 Timoteo|2 Timoteo|Tito|Filemón|Hebreos|Santiago|1 Pedro|2 Pedro|1 Juan|"
       "2 Juan|3 Juan|Judas|Apocalipsis").split("|")
BOOKS = {short: {"zh-Hans": zh, "ko": ko, "es": es} for short, zh, ko, es in zip(_SHORT, _ZH, _KO, _ES, strict=True)}

CATEGORY = {"schemaVersion": "sermon-page-display-category-v1",
            "labels": {"zh-Hans": "周日证道", "en": "Sunday sermon", "ko": "주일 설교", "es": "Sermón del domingo"}}
# The wording the published Sunday pages carry (pages/revelation-*.json). "已人工审核" is true of a page built
# here only because sfa_publish.py refuses a verdict that is not an approved human one.
FIXED_META = {
    "zh-Hans": {"badge": "周日证道 · AI 合成配音 · 已人工审核", "source": "英文来源 / English source",
                "note": "AI 合成配音，与原视频同步。本项目与 Mariners Church 无隶属关系。"},
    "ko": {"badge": "주일 설교 · AI 합성 음성 · 검토 완료", "source": "영어 원본 / English source",
           "note": "AI 합성 음성 더빙으로 원본 영상과 동기화됩니다. 이 프로젝트는 Mariners Church와 관련이 없습니다."},
    "es": {"badge": "Sermón del domingo · Voz sintetizada por IA · Revisado", "source": "Fuente en inglés / English source",
           "note": "Doblaje con voz sintetizada por IA, sincronizado con el video original. Este proyecto no está afiliado con Mariners Church."},
}
INDEPENDENT_NOTE = {"zh-Hans": "AI 合成配音，独立音轨，不与原视频同步。本项目与 Mariners Church 无隶属关系。",
                    "ko": "AI 합성 음성 더빙으로 원본 영상과 동기화되지 않는 독립 음성입니다. 이 프로젝트는 Mariners Church와 관련이 없습니다.",
                    "es": "Doblaje con voz sintetizada por IA, pista independiente no sincronizada con el video original. Este proyecto no está afiliado con Mariners Church."}


class PageError(ValueError):
    """Something a page needs is not known; the message says what a person has to supply."""


def scripture_names(short: str | None) -> dict:
    """`启 21:9–21` as each language writes it. Chinese keeps the en dash, Korean and Spanish use a hyphen."""
    match = re.fullmatch(r"\s*(\S+?)\s+(\d.*?)\s*", short or "")
    if not match or match.group(1) not in BOOKS:
        raise PageError(f"标题表里的经文「{short or ''}」认不出书卷，页面的经文一栏写不出来")
    book, rest = BOOKS[match.group(1)], match.group(2)
    return {"zh-Hans": f"{book['zh-Hans']} {rest}", "ko": f"{book['ko']} {rest.replace('–', '-')}", "es": f"{book['es']} {rest.replace('–', '-')}"}


def page_id(series_key: str | None, english_title: str, sunday: str) -> str:
    """`revelation-jesus-will-return-20261122`: the first word of the series key, the English title, the Sunday."""
    words = re.findall(r"[a-z0-9]+", (english_title or "").lower())
    if not words or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sunday or ""):
        raise PageError("页面编号要有英文讲题和主日日期")
    prefix = re.findall(r"[a-z0-9]+", (series_key or "sermon").lower())[0]
    return "-".join([prefix, *words])[:70].rstrip("-") + "-" + sunday.replace("-", "")


def title_section(table_text: str, english_title: str) -> dict | None:
    """The series (key and Chinese name) whose table lists this English title."""
    current = None
    for line in table_text.splitlines():
        heading = re.match(r"##\s+(.+?)（`([a-z0-9][a-z0-9-]*)`）\s*$", line.strip())
        if heading:
            current = {"zhName": heading.group(1).strip(), "key": heading.group(2)}
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if current and line.strip().startswith("|") and len(cells) == 8 and cells[0].isdigit() and cells[2].lower() == (english_title or "").lower():
            return {**current, "week": int(cells[0]), "scripture": cells[3]}
    return None


def page_config(*, production: str, environment: str, kickoff: dict, section: dict, series: dict, speaker: str, sunday: str,
                source_url: str, window_end: float, sentences: int, reviewer: str, basis: str) -> dict:
    """The page configuration sfa_publish.py reads. Paths are relative to the checkout, as that driver expects."""
    locales = [locale for locale in LOCALES if locale in kickoff["decisions"]["locales"]]
    titles, english = kickoff["title"]["titles"], kickoff["title"].get("english")
    missing = [locale for locale in locales if not (titles.get(locale) or "").strip() or not (series.get(locale) or "").strip()]
    if missing or not english:
        raise PageError(f"页面缺标题或系列名：{'、'.join(missing) or '英文讲题'}。先在标题表登记这一周")
    scripture = scripture_names(section.get("scripture"))
    series_first = kickoff["title"].get("format") == "series_dot_title"
    shown = {locale: f"{series[locale]} · {titles[locale]}" if series_first else titles[locale] for locale in locales}
    synced = kickoff["decisions"]["sync"] == "synced"
    runs = "artifacts/sentence-first-agent"
    suffix = {"zh-Hans": "zh", "ko": "ko", "es": "es"}
    check = {"englishTitle": english, "seriesKey": section["key"], "mode": "table"}
    if not series_first:                                    # the table's rule is "series · title": showing the title alone is the reviewer's decision
        check.update(mode="approved_exception", publishedTitles=shown, approvedBy=reviewer,
                     reason=f"开工确认页选择主标题只显示本篇讲题（决定 {kickoff['decisionId']}）；三语讲题取自标题表第 {section['week']} 周")
    return {
        "schemaVersion": "sentence-first-page-config-v1", "pageId": page_id(section["key"], english, sunday), "environment": environment,
        "locales": locales, "defaultTargetLocale": locales[0], "runsRoot": runs,
        "runs": {locale: f"{production}-{suffix[locale]}" for locale in locales},
        "source": {"url": source_url, "date": sunday, "window": {"start": 0.0, "end": window_end},
                   "englishSource": f"{runs}/{production}-source/layer1/english-source.json"},
        "sentences": sentences, "speakers": speaker, "category": CATEGORY, "title": shown[locales[0]],
        "meta": {locale: {"title": shown[locale], "series": series[locale], "scripture": scripture[locale], **FIXED_META[locale],
                          **({} if synced else {"note": INDEPENDENT_NOTE[locale]})} for locale in locales},
        "verdict": f"{runs}/{production}-review/human-review-verdict.json",
        "candidate": {"schemaVersion": "sentence-first-episode-candidate-v1", "translationBasis": {"default": "{locale}: " + basis}},
        "audioPackage": {"schemaVersion": "sentence-first-episode-audio-package-v1", "voices": "from-speakers",
                         "synchronization": ("unit audio placed on the English source start times (gap 0.05 s); sync gate max lag <= 8 s" if synced
                                             else "independent track at natural speech rate; not synchronized with the source video")},
        "releasePackageId": "{pageId}-{locale}-{environment}-v1",
        "verify": {"schemaVersion": "sentence-first-episode-http-verification-v1"},
        "englishReference": {"mode": "full"}, "summary": {"includeEnvironment": True}, "baseline": {"allowDefaultLocaleDrift": True},
        "mediaType": "podcast", "titleCheck": check,
    }


# ---------------------------------------------------------------- the driver's Layer 4 stages

import hashlib
from contextlib import contextmanager, suppress
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from review_gates import LOCALE_NAMES_EN, T, en  # text a reviewer reads: Chinese that carries its English
from tongxing_production.delivery import baseline as hosting_baseline, snapshot_clone

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments" / "sentence-first-agent"
PUBLISH_STAGES = ("l4.config", "l4.preflight", "l4.assets", "l4.fingerprint", "l4.stage1", "gate.publish", "wait.publish",
                  "l4.deploy1", "l4.verify", "l4.stage2", "l4.reading_pdf", "l4.deploy2", "l4.readback", "l4.gate",
                  "gate.confirm", "wait.confirm")
ENVIRONMENT = {"production_page": "production", "dev_review": "dev"}
# What the kickoff page lists (weekly_auto.DELIVERABLES, by number) and where each one stands in this driver.
DOWNLOADS_SCHEMA = "sermon-page-downloads-v1"
READING_PDF_RESULT = "reading-pdf-result.json"
READING_PDF_ARCHIVE = "reading-pdf-archive.json"
SECOND_DEPLOYMENT = "stage2-selection.json"


def reading_pdf_paths(page_id: str) -> tuple[str, str]:
    return f"/pdf/{page_id}/zh-hans-en-reading.pdf", f"/downloads/{page_id}.json"


def downloads_manifest(page_id, *, url, sha256, size, page_count, content_sha256, english_sha256, at):
    """What the page reads to show a download link: one file, bound to the bytes it was built from."""
    return {"schemaVersion": DOWNLOADS_SCHEMA, "pageId": page_id, "generatedAt": at,
            "readingPdf": {"url": url, "sha256": sha256, "bytes": size, "pageCount": page_count,
                           "qaStatus": "pass", "contentSha256": content_sha256,
                           "englishReferenceSha256": english_sha256}}


NOT_AUTOMATED = {6: T("研读手册条目还没有接到自动流程，发布后按 runbook 10.7 手工补",
                      "The study guide entry is not in the automatic flow yet; it is added by hand after publishing (runbook 10.7)"),
                 7: T("统计目录还没有接到自动流程，发布后按 runbook 10.7 手工补（补之前本页的赞踩和收听统计不可用）",
                      "The statistics catalog is not in the automatic flow yet; it is added by hand after publishing (runbook 10.7). "
                      "Until then this page has no ratings or listening statistics")}
EVIDENCE = {1: T("资产目录 + 逐文件 HTTP 核对 SHA", "assets folder + per-file checksum check over HTTP"),
            2: T("资产目录里的 release 模板，第二次部署时定稿", "release templates in the assets folder, finalized at the second deployment"),
            3: T("第二份快照 + 回读线上目录", "second snapshot + reading the live catalog back"),
            4: T("随第二次部署上线 + 回读", "goes live with the second deployment + read back"),
            5: T("/alignment/<pageId>.json + 门禁 --require-alignment", "/alignment/<pageId>.json + release checks with --require-alignment"),
            6: T("candidate 快照 + 门禁 --require-guide", "candidate snapshot + release checks with --require-guide"),
            7: T("函数更新时间 + 三语 /api/session 200", "function update time + /api/session 200 in three languages")}
NOT_CHOSEN = T("开工确认时选了本轮不交付", "Left out at kickoff")
NO_ALIGNMENT = T("独立音轨不跟原视频的时间走，做不了现场对齐", "Stand-alone audio does not follow the video's timing, so live alignment is not possible")


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporary.replace(path)


def _pdf_receipt(path: Path) -> dict:
    try:
        value = _read(path)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


@contextmanager
def reading_pdf_lock(folder: Path, phase: str):
    directory = folder / "reading-pdf"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"{phase}.lock").open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def reading_pdf_sources(snapshot: Path, page_id: str) -> tuple[Path, Path]:
    public = snapshot / "public"
    return public / "content" / page_id / "zh-Hans.json", public / "english-reference" / f"{page_id}.json"


def _reading_pdf_binding(snapshot: Path, page_id: str) -> dict:
    content, english = reading_pdf_sources(snapshot, page_id)
    return {"pageId": page_id, "contentSha256": _sha(content), "englishReferenceSha256": _sha(english)}


def _checked_pdf(pdf: Path, qa: dict, source_hashes: tuple[str, str]) -> str:
    digest = _sha(pdf)
    if (not isinstance(qa, dict) or qa.get("status") != "pass"
            or type(qa.get("pageCount")) is not int or qa["pageCount"] <= 0
            or (qa.get("contentSha256"), qa.get("englishReferenceSha256"), qa.get("pdfSha256")) != (*source_hashes, digest)):
        raise ValueError("阅读版 PDF 的 QA 或文件哈希不一致")
    return digest


def verify_reading_pdf(snapshot: Path, overlay: Path, qa: dict, page_id: str, files: dict) -> None:
    pdf_path, manifest_path = reading_pdf_paths(page_id)
    pdf, manifest = (overlay / rel.lstrip("/") for rel in (pdf_path, manifest_path))
    content, english = reading_pdf_sources(snapshot, page_id)
    source_hashes = (_sha(content), _sha(english))
    digest = _checked_pdf(pdf, qa, source_hashes)
    declared = _read(manifest)
    if not isinstance(declared, dict) or not isinstance(declared.get("generatedAt"), str):
        raise ValueError("阅读版 PDF 下载清单缺失或无效")
    expected = downloads_manifest(page_id, url=pdf_path, sha256=digest, size=pdf.stat().st_size,
                                  page_count=qa["pageCount"], content_sha256=source_hashes[0],
                                  english_sha256=source_hashes[1], at=declared["generatedAt"])
    if declared != expected or files != {pdf_path: digest, manifest_path: _sha(manifest)}:
        raise ValueError("阅读版 PDF 或下载清单与准备结果不符")


def prepare_weekly_reading_pdf(snapshot: Path, page_id: str, *, python: str, work_root: Path,
                               run, now, retry: bool = False) -> dict:
    folder = snapshot.parent
    result_path = folder / READING_PDF_RESULT
    reading = folder / "reading-pdf"
    with reading_pdf_lock(folder, "prepare") as acquired:
        if not acquired:
            return _pdf_receipt(result_path) or {"status": "preparing"}
        base = {"schemaVersion": "weekly-auto-reading-pdf-result-v1", "at": now()}
        content, english = reading_pdf_sources(snapshot, page_id)
        binding = None
        try:
            binding = _reading_pdf_binding(snapshot, page_id)
            source_hashes = (binding["contentSha256"], binding["englishReferenceSha256"])
            old = _pdf_receipt(result_path)
            overlay = reading / "overlay"
            qa_target = reading / "reading.qa.json"
            if old.get("binding") == binding:
                if old.get("status") == "ready":
                    try:
                        verify_reading_pdf(snapshot, overlay, _read(qa_target), page_id, old.get("files"))
                    except (OSError, ValueError):
                        if not retry:
                            raise
                    else:
                        return old
                if old.get("status") == "failed" and not retry:
                    return old
            _write(result_path, {**base, "status": "preparing", "binding": binding})
            with tempfile.TemporaryDirectory(prefix=".build-", dir=reading) as directory:
                pdf = Path(directory) / "reading.pdf"
                done = run([python, str(ROOT / "tools" / "ops" / "run.py"), "workflows.dual_pdf.content_json_pdf",
                            "--content", str(content), "--english-reference", str(english), "--out", str(pdf)],
                           cwd=str(work_root), capture_output=True, text=True, check=False, timeout=900)
                report = json.loads(done.stdout or "{}")
                if done.returncode != 0 or not isinstance(report, dict) or report.get("qaStatus") != "pass":
                    tail = ((done.stderr or done.stdout or "").strip().splitlines() or ["没有输出"])[-1]
                    raise ValueError(f"阅读版 PDF 没有通过 QA：{tail[-180:]}")
                qa_file = pdf.with_suffix(".qa.json")
                qa = _read(qa_file)
                digest = _checked_pdf(pdf, qa, source_hashes)
                pdf_path, manifest_path = reading_pdf_paths(page_id)
                pdf_target, manifest_target = (overlay / rel.lstrip("/") for rel in (pdf_path, manifest_path))
                manifest = downloads_manifest(page_id, url=pdf_path, sha256=digest, size=pdf.stat().st_size,
                    page_count=qa["pageCount"], content_sha256=source_hashes[0], english_sha256=source_hashes[1], at=now())
                pdf_target.parent.mkdir(parents=True, exist_ok=True)
                pdf.replace(pdf_target)
                _write(manifest_target, manifest)
                qa_file.replace(qa_target)
                files = {pdf_path: digest, manifest_path: _sha(manifest_target)}
                verify_reading_pdf(snapshot, overlay, qa, page_id, files)
            result = {**base, "status": "ready", "binding": binding, "files": files, "readyAt": now()}
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            result = {**base, "status": "failed", "binding": binding, "message": str(exc)[-240:]}
        _write(result_path, result)
        return result


class PublishStages:
    """Mixed into weekly_auto.Driver. The page goes out in two deployments, both listed on the publish
    authorization page and neither made before the reviewer has authorized them there:

      1. the page, transcript, captions and audio of each language;
      2. the releases, the shared catalogs, the English reference and the live-audio alignment.

    Everything before the first deployment only writes local files. A deployment is never made twice:
    a snapshot that already has a deployment attempt is left for a person to reconcile."""

    Error: type                                              # weekly_auto.StageError, set on the Driver

    # ---- where things are
    def publish_dir(self, record: dict) -> Path:
        return self.work_root / "artifacts" / "sentence-first-agent" / f"{record['production']}-publish"

    def page(self, record: dict) -> dict:
        return _read(self.publish_dir(record) / "page-config.json")

    def delivers(self, record: dict, n: int) -> bool:
        chosen = {item["n"]: item for item in self.kickoff(record).get("deliverables") or []}
        return n not in NOT_AUTOMATED and bool((chosen.get(n) or {"deliver": True}).get("deliver"))

    def aligns(self, record: dict) -> bool:
        """Live-audio alignment needs a dub on the source clock and a window that starts at zero (both are what this driver makes)."""
        return self.delivers(record, 5) and self.synced(record)

    def sfa_publish(self, record: dict, name: str, *args, env: dict | None = None) -> dict:
        out = self.step(record, name, [self.python, EXP / "sfa_publish.py", "--config", self.publish_dir(record) / "page-config.json", *args],
                        cwd=self.work_root, env=env)
        return json.loads(out.strip().splitlines()[-1])

    def take_baseline(self, record: dict, name: str, out: Path) -> dict:
        root = self.publish_dir(record).parent
        target = hosting_baseline.hosting_target(self.page(record)["environment"])
        candidates = []
        for pattern in ("*-publish", "*-poster"):
            for receipt in root.glob(f"{pattern}/baseline/baseline-receipt.json"):
                public = receipt.parent / "public"
                if receipt.parent == out or not public.is_dir() or public.is_symlink():
                    continue
                try:
                    if hosting_baseline.cache_matches(_read(receipt), target):
                        candidates.append((receipt.stat().st_mtime_ns, receipt))
                except (OSError, ValueError):
                    continue
        cache = []
        if candidates:
            receipt = max(candidates)[1]
            cache = ["--cache-public", receipt.parent / "public", "--cache-receipt", receipt]
        return self.sfa_publish(record, name, "baseline", "--out", out, *cache)

    def intent(self, record: dict, **changes) -> dict:
        path = self.publish_dir(record) / "publish-intent.json"
        value = {**(_read(path) or {}), **changes}
        _write(path, value)
        return value

    # ---- before anything is deployed
    def stage_l4_config(self, record: dict) -> str:
        folder = self.publish_dir(record)
        if (folder / "page-config.json").is_file():
            return "done"
        kickoff = self.kickoff(record)
        table = (ROOT / self.config["defaults"]["titleTable"]).read_text(encoding="utf-8")
        section = title_section(table, kickoff["title"].get("english") or "")
        if section is None:
            raise self.Error("unsupported", "标题表里找不到这一篇的英文讲题，页面的系列名和经文写不出来；先在标题表登记这一周", stageName="页面配置")
        package = _read(self.source_run(record) / "layer1" / "english-source.json")
        decided = kickoff.get("decidedBy") or {}
        try:
            config = page_config(
                production=record["production"], environment=ENVIRONMENT[kickoff["decisions"]["publish"]], kickoff=kickoff, section=section,
                series=self.series_names(section["zhName"]), speaker=self.speaker(record)["name"], sunday=record["sunday"],
                source_url=package["source"]["sourceUrl"], window_end=package["source"]["approvedWindow"]["end"], sentences=len(package["units"]),
                reviewer=f"{decided.get('name') or decided.get('login')} (review page, {kickoff['decidedAt']})",
                basis="Claude Code CLI Opus translation with an independent Opus audit; wording changes the track reviewer asked for are in review.json")
        except PageError as exc:
            raise self.Error("unsupported", str(exc), stageName="页面配置") from exc
        _write(folder / "page-config.json", config)
        self.intent(record, schemaVersion="weekly-auto-publish-intent-v1", id=f"{record['production']}-publish-1", pageId=config["pageId"],
                    environment=config["environment"], production=record["production"],
                    deliverables=self.deliverables(record), preparedBy="tools/ops/weekly_auto.py")
        record.setdefault("page", {}).update(pageId=config["pageId"], environment=config["environment"])
        return "done"

    def deliverables(self, record: dict) -> list[dict]:
        chosen = {item["n"]: item for item in self.kickoff(record).get("deliverables") or []}
        rows = []
        for n, label in enumerate(self.DELIVERABLE_LABELS, start=1):
            asked = (chosen.get(n) or {"deliver": True, "reason": None})
            reason = None if self.delivers(record, n) else (NOT_AUTOMATED.get(n) if asked.get("deliver") else asked.get("reason") or NOT_CHOSEN)
            if n == 5 and asked.get("deliver") and not self.synced(record):
                reason = NO_ALIGNMENT
            rows.append({"n": n, "label": label, "deliver": reason is None, "state": "ready", "evidence": EVIDENCE[n], "reason": reason})
        return rows

    def deliverables_as_planned(self, record: dict, rows: list[dict]) -> list[dict]:
        """The publish intent's rows as a page shows them. The intent file keeps Chinese only, so the English
        is put back from the same wording here; a reason someone typed has no English and stays as written."""
        worded = {row["n"]: row for row in self.deliverables(record)}
        return [{**row, **{key: worded[row["n"]][key] for key in ("label", "evidence", "reason")
                           if row["n"] in worded and isinstance(worded[row["n"]].get(key), T) and worded[row["n"]][key] == row.get(key)}}
                for row in rows]

    @staticmethod
    def deliverable_line(row: dict) -> T:
        return T(f"{row['n']}. {row['label']}：{row['reason']}", f"{row['n']}. {en(row['label'])}: {en(row['reason'])}")

    def stage_l4_preflight(self, record: dict) -> str:
        folder = self.publish_dir(record)
        self.worker(record, T("发布预检", "Publish preflight"), T("页面身份、英文包批准、听审收据、标题", "page identity, English package approval, track review records, titles"))
        self.sfa_publish(record, "页面配置核对", "validate")
        _write(folder / "preflight.json", self.sfa_publish(record, "发布预检", "preflight"))
        return "done"

    def stage_l4_assets(self, record: dict) -> str:
        folder = self.publish_dir(record)
        if (folder / "assets.json").is_file():
            return "done"
        shutil.rmtree(folder / "assets", ignore_errors=True)     # nothing is deployed yet: a half-written directory is simply made again
        self.worker(record, T("页面资产", "Page assets"), T("每种语言的页面、文稿、字幕、MP3 和 release 模板", "the page, transcript, captions, MP3 and release template for each language"))
        with self.heartbeat(record, T("页面资产", "Page assets"), lambda: T("生成中", "generating")):
            _write(folder / "assets.json", self.sfa_publish(record, "页面资产", "assets", "--out", folder / "assets"))
        return "done"

    def stage_l4_fingerprint(self, record: dict) -> str:
        """The source landmarks once, then one index per language bound to the MP3 that will be published."""
        if not self.aligns(record):
            return "done"
        folder, page = self.publish_dir(record) / "alignment", self.page(record)
        folder.mkdir(parents=True, exist_ok=True)
        package = _read(self.source_run(record) / "layer1" / "english-source.json")
        media, media_sha = self.work_root / package["source"]["media"]["file"], package["source"]["media"]["sha256"]
        tool = ["node", ROOT / "packages" / "fingerprint" / "bin" / "build_fingerprint_index.mjs"]
        window = ["--source-sha", media_sha, "--start", "0", "--end", repr(float(page["source"]["window"]["end"]))]

        def made(receipt: Path, output: Path, name: str, *args) -> dict:
            """The tool refuses an existing output; its own stdout line is kept as the receipt of a finished one."""
            done = _read(receipt)
            if done and output.is_file() and _sha(output) == done["sha256"]:
                return done
            output.unlink(missing_ok=True)
            done = json.loads(self.step(record, name, [*tool, *args, *window, "--out", output], cwd=self.work_root).strip().splitlines()[-1])
            _write(receipt, done)
            return done

        self.worker(record, T("现场对齐指纹", "Live alignment fingerprints"), T("原视频的声音指纹", "the audio fingerprint of the original video"))
        source = made(folder / "source-landmarks.receipt.json", folder / "source-landmarks.json", "原声指纹", "--mode", "precompute", "--source", media)
        for locale in page["locales"]:
            made(folder / f"index-{locale}.receipt.json", folder / f"index-{locale}.json", f"指纹绑定 {locale}", "--mode", "bind",
                 "--precomputed", folder / "source-landmarks.json", "--precomputed-sha", source["sha256"],
                 "--track", self.publish_dir(record) / "assets" / "public" / "media" / page["pageId"] / f"{locale}.mp3", "--page-id", page["pageId"])
        return "done"

    def stage_l4_stage1(self, record: dict) -> str:
        folder = self.publish_dir(record)
        if (folder / "stage1.json").is_file():
            return "done"
        for name in ("baseline", "stage1"):
            shutil.rmtree(folder / name, ignore_errors=True)
        self.worker(record, T("第一份快照", "First snapshot"), T("取线上现状，叠上本页的资产", "taking the live state and adding this page's assets"))
        with self.heartbeat(record, T("第一份快照", "First snapshot"), lambda: T("取线上现状并核对", "taking the live state and checking it")):
            self.take_baseline(record, "线上现状", folder / "baseline")
            staged = self.sfa_publish(record, "第一份快照", "stage1", "--baseline", folder / "baseline", "--assets", folder / "assets", "--out", folder / "stage1")
            check = self.sfa_publish(record, "部署前核对 1", "publish-check", "--snapshot", folder / "stage1", "--assets", folder / "assets", "--baseline", folder / "baseline")
        _write(folder / "stage1.json", {"staged": staged, "publishCheck": check, "sealSha256": _sha(folder / "stage1" / "seal-report.json")})
        return "done"

    # ---- the authorization
    def publish_bindings(self, record: dict) -> dict:
        folder, page = self.publish_dir(record), self.page(record)
        verdict = self.work_root / page["verdict"]
        return {"publishIntentId": _read(folder / "publish-intent.json")["id"], "stage1SealSha256": _sha(folder / "stage1" / "seal-report.json"),
                **{f"release.{locale}": _sha(folder / "assets" / "releases" / f"{locale}.json") for locale in page["locales"]},
                "humanReviewVerdictSha256": _sha(verdict)}

    def planned_deployments(self, record: dict) -> list[dict]:
        page = self.page(record)
        pid, count = page["pageId"], len(page["locales"])
        second = [T(f"{count} 种语言的 release", f"releases for {count} languages"), T("multilingual-v5/v4/v3 目录", "multilingual-v5/v4/v3 catalogs"),
                  f"/english-reference/{pid}.json"]
        if self.aligns(record):
            second += [f"/alignment/{pid}.json", T(f"{count} 个声音指纹索引", f"{count} audio fingerprint indexes")]
        if "zh-Hans" in page["locales"]:
            second += [T("第二次部署前已准备并通过 QA 时，一并发布这两个文件",
                         "Includes both reading PDF files if ready and QA-checked before deployment two"),
                       *reading_pdf_paths(pid)]
        return [
            {"n": 1, "label": T("页面与各语言资产", "The page and each language's assets"),
             "changes": [f"/pages/{pid}/…", f"/content/{pid}/…", f"/captions/{pid}/…", T(f"{count} 种语言的 MP3", f"MP3s for {count} languages")],
             "touchesOtherPages": False, "otherPagesNote": None,
             "verify": T("逐文件 HTTP 核对 SHA，MP3 支持按范围请求", "per-file checksum check over HTTP; the MP3s support range requests")},
            {"n": 2, "label": T("release、目录、英文对照" + ("、现场对齐" if self.aligns(record) else ""),
                                "Release, catalog, English reference" + (", live alignment" if self.aligns(record) else "")),
             "changes": second, "touchesOtherPages": True,
             "otherPagesNote": T("目录是所有页面共用的：这次把本页加进目录，默认打开的页面按规则取日期最新的一篇证道。其他页面自己的条目不变，生成快照时由机器逐页核对。",
                                 "The catalog is shared by every page: this adds the page to it, and the page opened by default is, by rule, the most recent sermon. "
                                 "Other pages' own entries do not change; the machine checks every page when the snapshot is built."),
             "verify": T("回读线上目录、release 和英文对照，再过发布完整性门禁", "reading the live catalog, release and English reference back, then the release integrity checks")}]

    def stage_gate_publish(self, record: dict) -> str:
        folder, page = self.publish_dir(record), self.page(record)
        preflight, intent = _read(folder / "preflight.json"), _read(folder / "publish-intent.json")
        reviews = {locale: _read(self.store.production_dir(record["production"]) / "reviews" / f"{locale}.json") for locale in page["locales"]}
        mode = {"whole_track": T("整轨", "full track"), "flagged_only": T("只听标记", "flagged only"), "partial": T("不完整", "incomplete")}
        names = self.LOCALE_NAMES
        heard = lambda locale: mode.get(reviews[locale]["reviewMode"], reviews[locale]["reviewMode"])
        title = preflight["titleCheck"]
        planned = self.deliverables_as_planned(record, intent["deliverables"])
        warnings = len(preflight.get("warnings") or [])
        data = {
            "intent": {"id": intent["id"], "pageId": page["pageId"], "environment": page["environment"], "origin": preflight["origin"],
                       "kindLabel": T("首次发布", "First release"), "preparedAt": self.now()},
            "page": {"date": page["source"]["date"], "speaker": page["speakers"],
                     "reviewLabel": T("AI 合成配音 · 已人工审核（human_reviewed）", "AI-synthesized dub · human reviewed (human_reviewed)"),
                     "titleCheck": {"mode": title["mode"], "ok": True,
                                    "detail": T("三语标题与标题表一致", "The titles in all three languages match the title table") if title["mode"] == "table"
                                    else T("主标题只显示本篇讲题（开工确认时的选择）；三语讲题与标题表一致",
                                           "The main title shows only this sermon's title (chosen at kickoff); the sermon titles in all three languages match the title table")},
                     "locales": [{"locale": locale, "category": page["category"]["labels"].get(locale), **{key: page["meta"][locale][key] for key in ("title", "series", "scripture", "badge", "note")},
                                  "url": f"{preflight['origin']}/pages/{page['pageId']}/{locale}/index.html"} for locale in page["locales"]]},
            "preconditions": [
                {"key": "english", "label": T("英文来源包已人工批准", "English source package approved by a person"), "ok": True,
                 "detail": T("机器核对：发布预检读了英文包和它的批准收据", "Machine check: the publish preflight read the English package and its approval record")},
                {"key": "reviews", "label": T("各语言听审收据为通过，音轨哈希与当前文件一致", "Every language's track review is approved, and the track files match"), "ok": True,
                 "detail": T("机器核对：" + "、".join(f"{names.get(locale, locale)}{heard(locale)}" for locale in page["locales"]),
                             "Machine check: " + ", ".join(f"{LOCALE_NAMES_EN.get(locale, locale)} {en(heard(locale))}" for locale in page["locales"]))},
                {"key": "preflight", "label": T("发布预检通过", "Publish preflight passed"), "ok": True,
                 "detail": T("机器核对：标题、开工决定、各语言的预检记录" + (f"；提示 {warnings} 条" if warnings else ""),
                             "Machine check: titles, kickoff decisions, each language's preflight record" + (f"; {warnings} warning(s)" if warnings else ""))},
                {"key": "publishCheck", "label": T("第一次部署前的哈希核对通过", "File-version check before the first deployment passed"), "ok": True,
                 "detail": T("机器核对：快照里的资产与 release 模板一致，目录里还没有本页",
                             "Machine check: the assets in the snapshot match the release templates, and the catalog does not list this page yet")},
                {"key": "devGate", "label": T("候选快照先在 dev 过门禁", "Candidate snapshot passes the checks on dev first"), "ok": None,
                 "detail": T("没有做：上线后在目标站点过发布完整性门禁，不过就停下并通知",
                             "Not done: the release integrity checks run on the target site after it goes live; if they fail, everything stops and a notice is sent")},
                {"key": "concurrency", "label": T("同一页面没有其他代理在改", "No other agent is changing this page"), "ok": None,
                 "detail": T("没有机器核对；线上现状在取快照之后如果变了，部署会被拒绝",
                             "No machine check; if the live site changes after the snapshot was taken, the deployment is refused")}],
            "deliverables": planned,
            "deployments": self.planned_deployments(record),
            "afterPublish": [T("回读线上文件，再过发布完整性门禁；不过就停下并通知", "Reading the live files back, then the release integrity checks; if they fail, everything stops and a notice is sent"),
                             T("推送「发布后确认」，请审核者在手机上查看", "A notice for the “After-publish check”, asking a reviewer to look on a phone"),
                             T("导出运行报告（公开仍是单独一步）", "Exporting the run report (making it public is still a separate step)")]
                            + [self.deliverable_line(row) for row in planned if row["n"] in NOT_AUTOMATED]}
        count = len(data["deployments"])
        gate = self.store.open_gate(record["production"], gate_id="l4.publish.authorization", kind="publish", title=T("发布授权", "Publish authorization"),
                                    bindings=self.publish_bindings(record), data=data,
                                    summary=T(f"{page['pageId']} · {page['environment']} · {count} 次部署", f"{page['pageId']} · {page['environment']} · {count} deployments"))
        self.notice(record, "gate.opened", kind="publish", gate_id="l4.publish.authorization", revision=gate["revision"],
                    pageId=page["pageId"], deployments=len(data["deployments"]))
        return "done"

    def stage_wait_publish(self, record: dict) -> str:
        return self.wait_for(record, ["l4.publish.authorization"])

    def apply_publish(self, record: dict, item: dict) -> tuple[str, str]:
        decision, folder = item["decision"], self.publish_dir(record)
        if decision["bindings"] != self.publish_bindings(record):
            raise self.Error("stale", T("准备好的快照、release 或听审结论在提交后变了", "The prepared snapshot, release or track decisions changed after the decision was submitted"))
        planned = [row["n"] for row in self.planned_deployments(record)]
        payload = decision["payload"]
        page = self.page(record)
        if (sorted(payload.get("authorizedDeployments") or []) != planned or payload.get("pageId") != page["pageId"]
                or payload.get("intentId") != decision["bindings"]["publishIntentId"]
                or payload.get("environment") != page["environment"]):
            raise self.Error("unsupported", T("授权里列的部署和准备好的不一致", "The deployments named in the authorization do not match the prepared ones"))
        shown = self.store.descriptor(record["production"], decision["gateId"], item["reviewer"])["data"]["deployments"]
        second = next((entry for entry in shown if entry["n"] == 2), {})
        pdf_paths = list(reading_pdf_paths(page["pageId"]))
        approved_pdf_paths = pdf_paths if all(path in second.get("changes", []) for path in pdf_paths) else []
        path = self.store.production_dir(record["production"]) / "publish-authorization.json"
        _write(path, {"schemaVersion": "weekly-auto-publish-authorization-v2", "intentId": payload["intentId"], "pageId": payload["pageId"],
                      "environment": payload["environment"], "authorizedDeployments": planned, "bindings": decision["bindings"],
                      "readingPdfPaths": approved_pdf_paths,
                      "humanApproval": True, "decisionId": item["decisionId"], "authorizedBy": item["reviewer"], "authorizedAt": item["receivedAt"],
                      "authority": self.config["authorizations"]["pageDecisions"]})
        self.intent(record, authorization={"decisionId": item["decisionId"], "by": item["reviewer"], "at": item["receivedAt"], "deployments": planned})
        return _sha(path), T("部署", "deployment")

    # ---- the two deployments
    def deploy(self, record: dict, n: int, snapshot: Path) -> str:
        """One guarded deployment. It needs the reviewer's authorization for this number and for these files,
        and it is never repeated: an attempt that did not end as deployed is for a person to reconcile."""
        name, folder = T(f"第 {n} 次部署", f"Deployment {n}"), self.publish_dir(record)
        granted = _read(self.store.production_dir(record["production"]) / "publish-authorization.json")
        if not granted or n not in granted["authorizedDeployments"] or granted["bindings"] != self.publish_bindings(record):
            raise self.Error("authorization", "没有覆盖这次部署的授权，或授权之后文件变了", stageName=name)
        attempt = _read(snapshot / "deployment-attempt-v2.json")
        if attempt and attempt.get("status") == "deployed":
            return "done"
        if attempt:
            raise self.Error("unknown_outcome", f"上一次尝试的结果是 {attempt.get('status')}：先核对线上版本，不要重试", stageName=name)
        if (n == 2 and snapshot.name == "stage2-with-reading-pdf"
                and granted.get("readingPdfPaths") != list(reading_pdf_paths(self.page(record)["pageId"]))):
            raise self.Error("authorization", "当前授权未包含第二次部署的阅读版 PDF 和下载清单", stageName=name)
        self.worker(record, name, T("带保护的发布：线上现状与取快照时不同就拒绝", "guarded publish: refused if the live site differs from the snapshot"))
        with self.heartbeat(record, name, lambda: T("上传并切换版本", "uploading and switching the version")):
            result = self.sfa_publish(record, name, "publish", "--snapshot", snapshot)
        deployments = (_read(folder / "publish-intent.json") or {}).get("deployments") or {}
        self.intent(record, deployments={**deployments, str(n): {**result, "snapshot": snapshot.name, "at": self.now()}})
        return "done"

    def stage_l4_deploy1(self, record: dict) -> str:
        return self.deploy(record, 1, self.publish_dir(record) / "stage1")

    def stage_l4_verify(self, record: dict) -> str:
        folder = self.publish_dir(record)
        self.worker(record, T("核对线上资产", "Checking the live assets"), T("逐文件取回并比对 SHA", "fetching each file and comparing checksums"))
        self.sfa_publish(record, "核对线上资产", "verify", "--assets", folder / "assets", "--out", folder / "http-verification.json")
        return "done"

    def stage_l4_stage2(self, record: dict) -> str:
        folder, page = self.publish_dir(record), self.page(record)
        if (folder / "stage2.json").is_file():
            return "done"
        if (folder / "stage2" / "deployment-attempt-v2.json").is_file():
            raise self.Error("unknown_outcome", "第二份快照已经有过部署尝试：先核对线上版本", stageName="第二份快照")
        shutil.rmtree(folder / "stage2", ignore_errors=True)
        self.worker(record, T("第二份快照", "Second snapshot"), T("release、目录、英文对照" + ("、现场对齐" if self.aligns(record) else ""),
                                     "release, catalog, English reference" + (", live alignment" if self.aligns(record) else "")))
        with self.heartbeat(record, T("第二份快照", "Second snapshot"), lambda: T("生成并核对", "building and checking")):
            staged = self.sfa_publish(record, "第二份快照", "stage2", "--stage1", folder / "stage1", "--assets", folder / "assets",
                                      "--evidence", folder / "http-verification.json", "--out", folder / "stage2", "--with-english")
            # The renderer reads content and English reference only; the following alignment
            # and catalog checks cannot change those inputs. Selection re-hashes both afterward.
            self.stage_l4_reading_pdf(record)
            if self.aligns(record):
                public = folder / "stage2" / "public"
                indexes = [part for locale in page["locales"] for part in ("--index", f"{locale}={folder / 'alignment' / f'index-{locale}.json'}")]
                self.step(record, "对齐清单", [self.python, ROOT / "tools" / "ops" / "build_alignment_sidecar.py", "--public", public,
                                             "--page-id", page["pageId"], *indexes, "--write"], cwd=self.work_root)
                self.step(record, "目录绑定对齐", [self.python, ROOT / "tools" / "ops" / "run.py", "delivery.published_alignment_catalog",
                                               "--public", public, "--page-id", page["pageId"]], cwd=self.work_root)
                # the seal lists every file and the catalog hashes: it is made again after the catalogs changed, not before
                self.step(record, "重新封存快照", [self.python, ROOT / "tools" / "ops" / "reseal_snapshot.py", "--snapshot", folder / "stage2"], cwd=self.work_root)
            check = self.sfa_publish(record, "部署前核对 2", "publish-check", "--snapshot", folder / "stage2", "--baseline", folder / "baseline",
                                     "--require-english-reference")
        _write(folder / "stage2.json", {"staged": staged, "publishCheck": check, "sealSha256": _sha(folder / "stage2" / "seal-report.json")})
        return "done"

    def prepare_reading_pdf(self, record: dict) -> dict:
        """The explicit local retry operation never changes the chosen deployment."""
        folder, page = self.publish_dir(record), self.page(record)
        if "zh-Hans" not in page["locales"]:
            result = {"schemaVersion": "weekly-auto-reading-pdf-result-v1", "at": self.now(), "status": "not_selected"}
            _write(folder / READING_PDF_RESULT, result)
            return result
        return prepare_weekly_reading_pdf(folder / "stage2", page["pageId"], python=self.python, work_root=self.work_root,
                                          run=self.run_command, now=self.now, retry=True)

    def start_reading_pdf_worker(self, record: dict, phase: str, snapshot: Path) -> bool:
        folder = self.publish_dir(record)
        command = [self.python, str(EXP / "sfa_publish.py"), "--config", str(folder / "page-config.json"),
                   "weekly-reading-pdf", "--phase", phase, "--stage2", str(snapshot)]
        try:
            with (folder / "reading-pdf-worker.log").open("ab") as log:
                subprocess.Popen(command, cwd=self.work_root, stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=log, start_new_session=True)
        except OSError:
            return False
        return True

    def stage_l4_reading_pdf(self, record: dict) -> str:
        folder, page = self.publish_dir(record), self.page(record)
        path = folder / READING_PDF_RESULT
        base = {"schemaVersion": "weekly-auto-reading-pdf-result-v1", "at": self.now()}
        try:
            if "zh-Hans" not in page["locales"]:
                _write(path, {**base, "status": "not_selected"})
                return "done"
            snapshot = folder / "stage2"
            with reading_pdf_lock(folder, "prepare") as acquired:
                if not acquired:
                    return "done"
                binding = _reading_pdf_binding(snapshot, page["pageId"])
                previous = _pdf_receipt(path)
                if previous.get("binding") == binding and previous.get("status") in ("ready", "failed"):
                    return "done"
                # An interrupted launch or renderer leaves a receipt but releases its lock.
                _write(path, {**base, "status": "queued", "binding": binding})
            if not self.start_reading_pdf_worker(record, "prepare", snapshot):
                with reading_pdf_lock(folder, "prepare") as acquired:
                    previous = _pdf_receipt(path)
                    if acquired and previous.get("binding") == binding and previous.get("status") == "queued":
                        _write(path, {**previous, "status": "failed", "message": "阅读版 PDF 后台任务无法启动"})
        except OSError as exc:
            with suppress(OSError), reading_pdf_lock(folder, "prepare") as acquired:
                if acquired and _pdf_receipt(path).get("status") != "ready":
                    _write(path, {**base, "status": "failed", "message": str(exc)[-240:]})
        return "done"

    def stage2_with_reading_pdf(self, record: dict, core: Path, files: dict) -> Path:
        folder = core.parent
        reading = folder / "reading-pdf"
        overlay = reading / "overlay"
        page_id = self.page(record)["pageId"]
        expected = reading_pdf_paths(page_id)
        qa_path = reading / "reading.qa.json"
        verify_reading_pdf(core, overlay, _read(qa_path), page_id, files)
        binding = {"coreSealSha256": _sha(core / "seal-report.json"), "files": files, "qaSha256": _sha(qa_path)}
        selected = folder / "stage2-with-reading-pdf"
        if _read(selected / "pdf-overlay.json") == binding:
            if (_sha(selected / "pdf-qa.json") == binding["qaSha256"]
                    and all(_sha(selected / "public" / rel.lstrip("/")) == files[rel] for rel in expected)):
                return selected
        if selected.exists():
            raise self.Error("identity", "上一份 PDF 快照与这次准备结果不同", stageName="中英对照 PDF")
        with tempfile.TemporaryDirectory(prefix=".stage2-pdf-", dir=folder) as directory:
            candidate = Path(directory) / "snapshot"
            snapshot_clone.clone_tree(core, candidate)
            for rel in expected:
                dest = candidate / "public" / rel.lstrip("/")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(overlay / rel.lstrip("/"), dest)
            shutil.copyfile(qa_path, candidate / "pdf-qa.json")
            config = _read(candidate / "publish-config.json")
            if not isinstance(config, dict):
                raise self.Error("identity", "第二份快照缺少部署配置", stageName="中英对照 PDF")
            _write(candidate / "publish-config.json", {**config, "snapshot": str(selected)})
            changes = _read(candidate / "staged-changes.json", {})
            changes["changedPaths"] = list(dict.fromkeys([*changes.get("changedPaths", []), *expected]))
            _write(candidate / "staged-changes.json", changes)
            self.step(record, "封存带阅读版 PDF 的快照", [self.python, ROOT / "tools" / "ops" / "reseal_snapshot.py",
                                                             "--snapshot", candidate], cwd=self.work_root)
            self.sfa_publish(record, "核对带阅读版 PDF 的快照", "publish-check", "--snapshot", candidate,
                             "--baseline", folder / "baseline", "--require-english-reference")
            _write(candidate / "pdf-overlay.json", binding)
            candidate.rename(selected)
        return selected

    def second_snapshot(self, record: dict, *, choose: bool = False) -> Path:
        folder = self.publish_dir(record)
        core = folder / "stage2"
        variants = {path.name: path for path in (core, folder / "stage2-with-reading-pdf")}
        attempted = [path for path in variants.values() if (path / "deployment-attempt-v2.json").is_file()]
        if len(attempted) > 1:
            raise self.Error("unknown_outcome", "第二次部署有两份尝试记录，请先核对线上结果", stageName="第二次部署")
        selection_path = folder / SECOND_DEPLOYMENT
        selection = _read(selection_path)
        if selection:
            name = selection["snapshot"]
            if name not in variants:
                raise self.Error("identity", "第二次部署的快照不认识", stageName="第二次部署")
            snapshot = variants[name]
            if attempted and snapshot != attempted[0]:
                raise self.Error("unknown_outcome", "选定快照与第二次部署的尝试记录不符", stageName="第二次部署")
            if _sha(snapshot / "seal-report.json") != selection["sealSha256"]:
                raise self.Error("identity", "第二次部署选定的快照已变化", stageName="第二次部署")
            return snapshot
        if attempted:
            return attempted[0]
        if not choose:
            return core
        snapshot = core
        authorization = _read(self.store.production_dir(record["production"]) / "publish-authorization.json", {})
        expected = list(reading_pdf_paths(self.page(record)["pageId"]))
        result_path = folder / READING_PDF_RESULT
        selection = {"schemaVersion": "weekly-auto-stage2-selection-v1"}
        if authorization.get("readingPdfPaths") == expected and _pdf_receipt(result_path).get("status") == "ready":
            try:
                with reading_pdf_lock(folder, "prepare") as acquired:
                    result = _pdf_receipt(result_path)
                    if acquired and result.get("status") == "ready":
                        snapshot = self.stage2_with_reading_pdf(record, core, result.get("files"))
            except (self.Error, OSError, ValueError) as exc:
                selection["readingPdfError"] = getattr(exc, "message", str(exc))[-240:]
        _write(selection_path, {**selection, "snapshot": snapshot.name, "sealSha256": _sha(snapshot / "seal-report.json")})
        return snapshot

    def stage_l4_deploy2(self, record: dict) -> str:
        return self.deploy(record, 2, self.second_snapshot(record, choose=True))

    def stage_l4_readback(self, record: dict) -> str:
        folder, page = self.publish_dir(record), self.page(record)
        self.worker(record, T("回读线上", "Reading the live site back"), T("目录、release、英文对照", "catalog, release, English reference"))
        production = page["environment"] == "production"
        quiet = {"SFA_READING_PDF": "0"} if production else {"SFA_RUN_REPORT": "0", "SFA_READING_PDF": "0"}
        snapshot = self.second_snapshot(record)
        result = self.sfa_publish(record, "回读线上", "readback", "--stage2", snapshot, env=quiet)
        attempt = _read(snapshot / "deployment-attempt-v2.json", {})
        _write(folder / "readback.json", {**result, "snapshot": snapshot.name, "sealSha256": _sha(snapshot / "seal-report.json"),
                                         "deploymentVersion": attempt.get("newVersion")})
        # If the detached prepare worker was lost, the same local operation can be resumed.
        # Deploy2 is already selected; a late result only creates local delivery evidence.
        if _pdf_receipt(folder / READING_PDF_RESULT).get("status") in ("queued", "preparing"):
            self.stage_l4_reading_pdf(record)
        if (production and os.environ.get("SFA_READING_PDF") != "0"
                and (result.get("readingPdf") or {}).get("status") == "verified"):
            if not self.start_reading_pdf_worker(record, "archive", snapshot):
                with suppress(OSError):
                    _write(folder / READING_PDF_ARCHIVE, {"status": "failed", "at": self.now(), "message": "阅读版 PDF 归档任务无法启动"})
        return "done"

    def stage_l4_gate(self, record: dict) -> str:
        folder, page = self.publish_dir(record), self.page(record)
        origin = _read(folder / "preflight.json")["origin"]
        command = [self.python, ROOT / "tools" / "ops" / "sfa_publish_gate.py", "--page-id", page["pageId"], "--origin", origin,
                   "--json-out", folder / "publish-gate.json", *(["--require-alignment"] if self.aligns(record) else [])]
        self.worker(record, T("发布完整性门禁", "Release integrity checks"), T("目录、release、资产、英文对照" + ("、对齐" if self.aligns(record) else ""),
                                                                    "catalog, release, assets, English reference" + (", alignment" if self.aligns(record) else "")))
        try:
            self.step(record, "发布完整性门禁", command, cwd=self.work_root)
        except self.Error as exc:
            report = _read(folder / "publish-gate.json") or {}         # absent when the gate itself broke (network, a missing file)
            failed = report.get("failed") or [check.get("check") for check in report.get("checks") or [] if check.get("required") and not check.get("ok")]
            raise self.Error("gate", f"发布完整性门禁没过：{'、'.join(failed[:6]) or exc.message}", event="publish.gate_failed",
                             pageId=page["pageId"], failed=len(failed) or 1, stageName="发布完整性门禁") from exc
        report = _read(folder / "publish-gate.json")
        if not report or report.get("status") != "pass":       # exit 0 without a passing report is not a pass
            raise self.Error("gate", "发布完整性门禁没有留下通过的结果文件", event="publish.gate_failed", pageId=page["pageId"], failed=1, stageName="发布完整性门禁")
        self.intent(record, gate={"path": "publish-gate.json", "sha256": _sha(folder / "publish-gate.json"), "status": report["status"],
                                  "checks": len(report.get("checks") or []), "at": self.now()})
        return "done"

    # ---- after it is live
    def stage_gate_confirm(self, record: dict) -> str:
        folder, page = self.publish_dir(record), self.page(record)
        intent, origin = _read(folder / "publish-intent.json"), _read(folder / "preflight.json")["origin"]
        last = intent["deployments"][str(max(int(n) for n in intent["deployments"]))]
        data = {"pageId": page["pageId"],
                "published": {"deployedAt": last["at"],
                              "gate": T("机器核对：通过（目录、release、资产、英文对照" + ("、对齐" if self.aligns(record) else "") + "）",
                                        "Machine check: passed (catalog, release, assets, English reference" + (", alignment" if self.aligns(record) else "") + ")"),
                              "smoke": T("没有做浏览器自动检查；回读和发布检查只核对文件", "No automated browser check was run; the read-back and the release checks only verify files")},
                "locales": [{"locale": locale, "url": f"{origin}/pages/{page['pageId']}/{locale}/index.html", "appUrl": None} for locale in page["locales"]],
                "items": [{"key": "plays", "label": T("音频能播放", "Audio plays"), "required": True},
                          {"key": "captions", "label": T("字幕跟着音频走", "Captions follow the audio"), "required": True},
                          {"key": "english", "label": T("英文对照显示", "The English reference shows"), "required": False},
                          {"key": "app", "label": T("App 里能看到本页", "The page appears in the app"), "required": False}],
                "notDelivered": [self.deliverable_line(row) for row in self.deliverables_as_planned(record, intent["deliverables"]) if not row["deliver"]]}
        pdf = (_read(folder / "readback.json", {}) or {}).get("readingPdf", {})
        if "zh-Hans" in page["locales"] and pdf.get("status") != "verified":
            data["notDelivered"].append(T("阅读版 PDF 尚未确认上线。页面与 release 已通过发布检查。",
                                          "The reading PDF has no confirmed publication. The page and release passed their publishing checks."))
        gate = self.store.open_gate(record["production"], gate_id="l4.device-confirm", kind="confirm", title=T("发布后确认", "After-publish check"),
                                    bindings={"publishIntentId": intent["id"], "publishGateJsonSha256": _sha(folder / "publish-gate.json")}, data=data,
                                    summary=T(f"{page['pageId']} 已上线，请在手机上确认", f"{page['pageId']} is live; please confirm on a phone"))
        self.notice(record, "gate.opened", kind="confirm", gate_id="l4.device-confirm", revision=gate["revision"], pageId=page["pageId"])
        return "done"

    def stage_wait_confirm(self, record: dict) -> str:
        return self.wait_for(record, ["l4.device-confirm"])

    def apply_confirm(self, record: dict, item: dict) -> tuple[str, str]:
        decision, folder = item["decision"], self.publish_dir(record)
        intent = _read(folder / "publish-intent.json")
        if decision["bindings"] != {"publishIntentId": intent["id"], "publishGateJsonSha256": _sha(folder / "publish-gate.json")}:
            raise self.Error("stale", T("发布检查的结果在提交后变了", "The release check result changed after the decision was submitted"))
        path = self.store.production_dir(record["production"]) / "device-confirmation.json"
        _write(path, {"schemaVersion": "weekly-auto-device-confirmation-v1", "pageId": self.page(record)["pageId"], "intentId": intent["id"],
                      "humanApproval": True, "checks": decision.get("checks") or {}, "items": decision["payload"], "note": decision.get("note"),
                      "decisionId": item["decisionId"], "confirmedBy": item["reviewer"], "confirmedAt": item["receivedAt"],
                      "authority": self.config["authorizations"]["pageDecisions"],
                      "scope": "这位审核人在自己的设备上看过页面；不是现场验收，也不是 App 商店版本的验收"})
        self.intent(record, confirmation={"decisionId": item["decisionId"], "by": item["reviewer"], "at": item["receivedAt"]})
        return _sha(path), T("完成", "done")


# ---------------------------------------------------------------- posters, after the page is live

POSTER_STAGES = ("poster.design", "poster.artwork", "poster.compose", "gate.poster", "wait.poster", "poster.publish")
POSTER_ROUNDS = 3                                            # each round is new image generations: stop and say so after this many
NO_PLACEMENT = T("构图检查没有结论", "The composition check gave no result")
PLACEMENT = {"ok": (True, T("构图检查通过", "Composition check passed")),
             "low": (False, T("主体偏低，可能被下方的文字区挡住", "The subject sits low and may be covered by the text area below")), "unknown": (False, NO_PLACEMENT)}


class PosterStages:
    """Mixed into weekly_auto.Driver, after the publish stages. A week's posters are drafted, drawn and
    composed without anyone, then stop at the poster page: approving one there is the instruction to
    upload it (user decision 2026-11-26), and nothing is uploaded before. Posters never hold the page:
    a failure here is recorded and announced, and the production goes on to its confirmation."""

    def poster_dir(self, record: dict) -> Path:
        return self.work_root / "artifacts" / "sentence-first-agent" / f"{record['production']}-poster"

    def poster_state(self, record: dict) -> dict:
        return record.setdefault("poster", {"state": "running", "round": 1})

    def poster_round(self, record: dict) -> Path:
        return self.poster_dir(record) / f"round-{self.poster_state(record)['round']}"

    def poster_candidates(self, record: dict) -> list[str]:
        return [f"a{n + 1}" for n in range(int((self.config.get("automation") or {}).get("posterCandidates") or 2))]

    def poster_module(self, record: dict, name: str, module: str, *args) -> dict:
        env = {"SERMON_CODEX_CLI": self.local["codexCli"]} if self.local.get("codexCli") else None
        out = self.step(record, name, [self.python, ROOT / "tools" / "ops" / "run.py", f"delivery.posters.{module}", *args], cwd=self.work_root, env=env)
        return json.loads(out.strip().splitlines()[-1])

    def poster_try(self, record: dict, name: str, work) -> str:
        """Run one poster stage. What goes wrong is the poster's problem only."""
        state = self.poster_state(record)
        if state["state"] != "running":
            return "done"
        try:
            return work()
        except (self.Error, OSError, KeyError, ValueError, StopIteration) as exc:     # a missing or malformed poster file is also only the poster's problem
            message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"[:200]
            state.update(state="failed", stage=name, message=message)
            self.notice(record, "poster.failed", once=f"poster.failed:{name}:{state['round']}", pageId=self.page(record)["pageId"], reason=f"{name}：{message}")
            return "done"

    def stage_poster_design(self, record: dict) -> str:
        def work():
            folder, page = self.poster_round(record), self.page(record)
            if (folder / "design" / "poster-design.json").is_file():
                return "done"
            for name in ("draft", "design"):
                shutil.rmtree(folder / name, ignore_errors=True)
            self.worker(record, T("海报设计", "Poster design"), T("根据已发布的文稿起草主视觉的概念", "drafting the artwork concept from the published transcript"))
            release = self.publish_dir(record) / "stage2"
            with self.heartbeat(record, T("海报设计", "Poster design"), lambda: T("起草中", "drafting")):
                self.poster_module(record, "海报概念草稿", "draft_design", "--release", release, "--page-id", page["pageId"], "--out", folder / "draft")
                self.poster_module(record, "海报设计校验", "design", "--design", folder / "draft" / "poster-design.draft.json", "--release", release,
                                   "--page-id", page["pageId"], "--out", folder / "design")
            return "done"
        return self.poster_try(record, "海报设计", work)

    def stage_poster_artwork(self, record: dict) -> str:
        def work():
            folder = self.poster_round(record)
            for index, candidate in enumerate(self.poster_candidates(record)):
                out = folder / candidate / "art"
                if (out / "art-receipt.json").is_file():
                    continue
                if (out / "started.json").is_file():        # a generation without a recorded answer: never sent again by itself
                    raise self.Error("unknown_outcome", f"{candidate} 的图像生成没有确认结果，不会自动重发")
                shutil.rmtree(out, ignore_errors=True)
                self.worker(record, T("海报主视觉", "Poster artwork"), T(f"第 {index + 1} / {len(self.poster_candidates(record))} 张", f"{index + 1} of {len(self.poster_candidates(record))}"))
                with self.heartbeat(record, T("海报主视觉", "Poster artwork"), lambda: T("图像生成中", "generating the image")):
                    self.poster_module(record, f"海报主视觉 {candidate}", "artwork", "--prompt", folder / "design" / "art-prompt.txt", "--out", out, "--retry-on-low")
            return "done"
        return self.poster_try(record, "海报主视觉", work)

    def poster_build(self, record: dict, candidate: str, *extra) -> dict:
        folder, page = self.poster_round(record) / candidate, self.page(record)
        origin = _read(self.publish_dir(record) / "preflight.json")["origin"]
        proof = [] if page["environment"] == "production" else ["--non-production-proof"]
        return self.poster_module(record, f"海报合成 {candidate}", "build", "--release", self.publish_dir(record) / "stage2", "--page-id", page["pageId"],
                                  "--origin", origin, "--art", folder / "art" / "art.png", "--art-prompt", folder / "art" / "art-prompt.txt",
                                  "--out", folder / "render", *proof, *extra)

    def stage_poster_compose(self, record: dict) -> str:
        def work():
            for candidate in self.poster_candidates(record):
                if not (self.poster_round(record) / candidate / "render" / "poster-manifest.json").is_file():
                    shutil.rmtree(self.poster_round(record) / candidate / "render", ignore_errors=True)
                    self.worker(record, T("海报合成", "Composing the poster"), T(f"{candidate}：三种语言的标题、二维码和主视觉", f"{candidate}: titles, QR codes and artwork in three languages"))
                    self.poster_build(record, candidate)
            return "done"
        return self.poster_try(record, "海报合成", work)

    def poster_bindings(self, record: dict) -> dict:
        folder = self.poster_round(record)
        return {"pageId": self.page(record)["pageId"], "catalogSha256": _sha(self.publish_dir(record) / "stage2" / "public" / "multilingual-v5.json"),
                **{f"candidate.{candidate}": _sha(folder / candidate / "render" / "poster-manifest.json") for candidate in self.poster_candidates(record)}}

    def stage_gate_poster(self, record: dict) -> str:
        def work():
            folder, page, state = self.poster_round(record), self.page(record), self.poster_state(record)
            design = _read(folder / "design" / "poster-design.json")
            chosen = next(item for item in design["candidates"] if item["id"] == design["choice"]["candidateId"])
            rejected = design["choice"].get("rejected") or {}
            pick = lambda item: {key: item.get(key) for key in ("id", "concept", "primarySubject", "anchorTier", "anchorTerm", "total")}
            candidates = []
            for index, candidate in enumerate(self.poster_candidates(record)):
                art = _read(folder / candidate / "art" / "art-receipt.json")
                ok, text = PLACEMENT.get((art.get("composition") or {}).get("placement"), (False, NO_PLACEMENT))
                receipts = {locale: _read(folder / candidate / "render" / locale / "poster-receipt.json") for locale in page["locales"]}
                candidates.append({
                    "id": candidate, "label": T(f"第 {index + 1} 张", f"No. {index + 1}"), "artSha256": art["artSha256"], "lint": {"ok": ok, "text": text},
                    "qrOk": all(receipt and receipt.get("status") in ("qr_verified_visual_review_pending", "complete") for receipt in receipts.values()),
                    "locales": [{"locale": locale, "preview": f"round-{state['round']}/{candidate}/render/{locale}/poster-preview.png",
                                 "poster": f"round-{state['round']}/{candidate}/render/{locale}/poster.png",
                                 "sha256": _sha(folder / candidate / "render" / locale / "poster.png")} for locale in page["locales"]]})
            pid = page["pageId"]
            data = {"pageId": pid, "title": page["title"], "origin": _read(self.publish_dir(record) / "preflight.json")["origin"], "round": state["round"],
                    "design": {"why": design["choice"].get("why") or "", "chosen": {**pick(chosen), "evidence": chosen["evidence"]},
                               "others": [{**pick(item), "rejected": rejected.get(item["id"])} for item in design["candidates"] if item["id"] != chosen["id"]]},
                    "candidates": candidates,
                    "upload": {"note": T("批准后，选中那一张的各语言海报会上传到站点，并写进 App 读取的公告清单。不会发到聊天或邮件。",
                                         "After approval, the chosen poster in each language is uploaded to the site and written into the announcement list the app reads. "
                                         "Nothing is sent to chat or email."),
                               "files": [T(f"/posters/{pid}/{locale}-<哈希>.png", f"/posters/{pid}/{locale}-<hash>.png") for locale in page["locales"]]
                                        + ["/weekly-announcements-v1.json", T(f"/announcement-binding-receipts/{pid}-<语言>.json", f"/announcement-binding-receipts/{pid}-<language>.json")]}}
            gate = self.store.open_gate(record["production"], gate_id="l4.poster", kind="poster", title=T("海报", "Poster"), bindings=self.poster_bindings(record), data=data,
                                        assets_root=self.poster_dir(record),
                                        summary=T(f"{pid} · {len(candidates)} 张候选 · 第 {state['round']} 轮", f"{pid} · {len(candidates)} candidates · round {state['round']}"))
            self.notice(record, "gate.opened", kind="poster", gate_id="l4.poster", revision=gate["revision"], pageId=pid, candidates=len(candidates))
            return "done"
        return self.poster_try(record, "海报审核页", work)

    def stage_wait_poster(self, record: dict) -> str:
        if self.poster_state(record)["state"] != "running":
            return "done"
        return self.wait_for(record, ["l4.poster"])

    def apply_poster(self, record: dict, item: dict) -> tuple[str, str]:
        """An approval: the reviewer picked one candidate and told us to upload it."""
        decision, state = item["decision"], self.poster_state(record)
        if decision["bindings"] != self.poster_bindings(record):
            raise self.Error("stale", T("候选海报在提交后变了", "The poster candidates changed after the decision was submitted"))
        choice = decision["payload"].get("choice")
        if choice not in self.poster_candidates(record) or not decision["checks"].get("upload"):
            raise self.Error("unsupported", T("批准里没有选中的海报，或没有上传的指示", "The approval does not name a chosen poster, or does not carry the instruction to upload"))
        path = self.store.production_dir(record["production"]) / "poster-approval.json"
        _write(path, {"schemaVersion": "weekly-auto-poster-approval-v1", "pageId": self.page(record)["pageId"], "round": state["round"], "choice": choice,
                      "artSha256": decision["payload"].get("artSha256"), "bindings": decision["bindings"], "humanApproval": True,
                      "uploadInstruction": "the approval on the poster page (user decision 2026-11-26: approving a poster there is the instruction to upload it)",
                      "decisionId": item["decisionId"], "approvedBy": item["reviewer"], "approvedAt": item["receivedAt"],
                      "authority": self.config["authorizations"].get("posterUpload") or self.config["authorizations"]["pageDecisions"]})
        state.update(choice=choice, approval=item["decisionId"])
        return _sha(path), T("上传海报", "uploading the poster")

    def poster_next(self, record: dict, item: dict) -> str:
        """None of the candidates: draw again, design again, or no poster this week."""
        state, wanted = self.poster_state(record), item["decision"]["payload"].get("next") or "redraw"
        previous_decision = state.get("reviewTransition") or {}
        if previous_decision.get("decisionId") == item["decisionId"]:
            return T(previous_decision["nextStage"], previous_decision["nextStageEn"])
        if item["decision"]["bindings"] != self.poster_bindings(record):
            raise self.Error("stale", T("候选海报在提交后变了", "The poster candidates changed after the decision was submitted"))
        if wanted == "skip":
            state.update(state="skipped", reason=item["decision"].get("note") or "审核人选择本周不发海报")
            following = T("本周不发海报", "no poster this week")
        elif state["round"] >= POSTER_ROUNDS:
            state.update(state="failed", stage="海报审核页", message=f"已经出了 {POSTER_ROUNDS} 轮候选都没有选中")
            following = T("候选轮数用完，海报改按手工流程做", "the candidate rounds are used up; the poster is now made by hand")
        else:
            next_round = state["round"] + 1
            if wanted == "redraw":                          # the same validated design, new pictures
                shutil.copytree(self.poster_round(record) / "design",
                                self.poster_dir(record) / f"round-{next_round}" / "design", dirs_exist_ok=True)
            state["round"] = next_round
            for stage in ("poster.design", "poster.artwork", "poster.compose", "gate.poster", "wait.poster", "poster.publish"):
                record["stages"].pop(stage, None)
            following = T("重新画", "drawing again") if wanted == "redraw" else T("换概念重新设计", "designing a new concept")
        state["reviewTransition"] = {"decisionId": item["decisionId"], "nextStage": str(following), "nextStageEn": following.en}
        return following

    def stage_poster_publish(self, record: dict) -> str:
        """Upload the chosen posters: mark the review, bind each language to its release, stage on a fresh
        baseline, check, deploy once, read back."""
        def work():
            state, page, folder = self.poster_state(record), self.page(record), self.poster_dir(record)
            approval = _read(self.store.production_dir(record["production"]) / "poster-approval.json")
            if not approval or approval["round"] != state["round"] or approval["bindings"] != self.poster_bindings(record):
                raise self.Error("authorization", "没有对这一轮候选的批准")
            chosen, pid = self.poster_round(record) / approval["choice"] / "render", page["pageId"]
            snapshot = folder / "stage"
            attempt = _read(snapshot / "deployment-attempt-v2.json")
            if attempt and attempt.get("status") != "deployed":
                raise self.Error("unknown_outcome", f"上一次上传的结果是 {attempt.get('status')}：先核对线上版本，不要重试")
            if not attempt:
                who = approval["approvedBy"]
                self.worker(record, T("上传海报", "Uploading the poster"), T("绑定到各语言的 release，取线上现状", "binding to each language's release and taking the live state"))
                self.poster_build(record, approval["choice"], "--visual-reviewed", "--visual-reviewer",
                                  f"{who.get('name') or who.get('login')} (review page, decision {approval['decisionId']})")
                for name in ("baseline", "overlay", "stage"):
                    shutil.rmtree(folder / name, ignore_errors=True)
                with self.heartbeat(record, T("上传海报", "Uploading the poster"), lambda: T("取线上现状并核对", "taking the live state and checking it")):
                    self.take_baseline(record, "线上现状（海报）", folder / "baseline")
                    public, overlay = folder / "baseline" / "public", folder / "overlay"
                    overlay.mkdir(parents=True)
                    if (public / "weekly-announcements-v1.json").is_file():
                        shutil.copyfile(public / "weekly-announcements-v1.json", overlay / "weekly-announcements-v1.json")
                    origin = _read(self.publish_dir(record) / "preflight.json")["origin"]
                    for locale in page["locales"]:
                        self.poster_module(record, f"海报绑定 {locale}", "announcement_sidecar", "--catalog", public / "multilingual-v5.json",
                                           "--release", public / "releases-v2" / pid / f"{locale}.json", "--poster-receipt", chosen / locale / "poster-receipt.json",
                                           "--poster-file", chosen / locale / "poster.png", "--locale", locale, "--page-id", pid, "--out", overlay, "--origin", origin)
                    staged = self.sfa_publish(record, "海报快照", "stage-posters", "--base", folder / "baseline", "--overlay", overlay, "--out", snapshot)
                    self.sfa_publish(record, "部署前核对（海报）", "publish-check", "--snapshot", snapshot, "--baseline", folder / "baseline", "--require-announcements")
                with self.heartbeat(record, T("上传海报", "Uploading the poster"), lambda: T("上传并切换版本", "uploading and switching the version")):
                    result = self.sfa_publish(record, "海报部署", "publish", "--snapshot", snapshot)
                state.update(deployment={**result, "at": self.now(), "files": staged["changed"]})
            self.sfa_publish(record, "回读海报", "readback-posters", "--snapshot", snapshot)
            state.update(state="uploaded")
            return "done"
        return self.poster_try(record, "上传海报", work)
