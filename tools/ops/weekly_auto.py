#!/usr/bin/env python3
"""Drive the weekly sermon from a new Drive file to an approved English table (Layer 1).

    weekly_auto.py pending                         what launchd runs: start new triggers, move productions on
    weekly_auto.py start --trigger FILE [--rehearsal]
    weekly_auto.py run --production NAME [--retry] move one production on (apply decisions first)
    weekly_auto.py status [--production NAME]
    weekly_auto.py reconcile --production NAME --outcome charged|not_charged
    weekly_auto.py rebuild-english --production NAME [--fixes FILE]
    weekly_auto.py agents print|install|uninstall|status
    weekly_auto.py url

Use `route --saturday YYYY-MM-DD` to check a formal run without dispatching.
New weekly sermons use one Gemini Transcribe 1 response for text and word times.
Other runs retain their configured text and timing backends. The kickoff and English
table decisions still gate translation. The configured endpoint and later human
approvals determine whether the driver continues to tracks or publication.

Rules it keeps:
  - Every step is skipped when its output is already there; a stopped run resumes.
  - A failed step is not retried by the timer. `run --retry` retries it once, by a person.
  - Before a paid request the weekly ledger reserves its cost; over the cap nothing is sent.
    A paid step that ends without a clear result stops all paid work until `reconcile`.
  - A rehearsal writes the same files but approves nothing (humanApproval false, not eligible
    for translation) and says "演练" in every notice.

The standing authorizations (source folder, weekly cap, page decisions) are in
config/weekly-sermon-auto.json. This Mac's own settings (where the artifacts live, the review
port and address) are in ~/Library/Application Support/org.sermonvideo.weekly-auto/local.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import replace
import fcntl
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "development"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "production" / "src"))
import notify  # noqa: E402
import run_journal  # noqa: E402
import production_notices as notices  # noqa: E402
import review_events  # noqa: E402
import review_gates  # noqa: E402
from review_gates import T  # noqa: E402  (text a reviewer reads: Chinese that carries its English)
from review_gate_server import tailnet_name  # noqa: E402
import weekly_auto_publish  # noqa: E402
import weekly_title  # noqa: E402
sys.path.append(str(Path(__file__).resolve().parents[2] / "experiments" / "sentence-first-agent"))
import l1_scripture  # noqa: E402
import l1_review_rows  # noqa: E402
import l2_scripture  # noqa: E402
import tts_identity  # noqa: E402
import tts_remote  # noqa: E402
import tts_receive  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments" / "sentence-first-agent"
CONFIG = ROOT / "config" / "weekly-sermon-auto.json"
SUPPORT = Path.home() / "Library" / "Application Support" / "org.sermonvideo.weekly-auto"
TRIGGERS = Path.home() / "Library" / "Application Support" / "org.sermonvideo.drive-upload-watch" / "triggers"
LABEL_REVIEW = "org.sermonvideo.weekly-auto.review"
LABEL_DRIVER = "org.sermonvideo.weekly-auto.driver"
AGENT_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
TZ = notices.TZ
GEMINI_ROUTE = "gemini-transcribe-1"
# The text pass (experiments/sentence-first-agent/l1_transcribe.py) and what it writes.
TEXT_PASS = ("gpt-transcribe-chunks.json", "raw-gpt-transcribe.txt")
# A run started before 2026-12-08 has its text pass under the earlier model's file names. They are
# only read, so that run can finish; nothing new is written under them.
LEGACY_TEXT_PASS = ("gpt-4o-chunks.json", "raw-gpt-4o-transcribe.txt", "gpt-4o-transcribe")
# What one revision of the sentence table writes next to its anchor-manifest.json.
CANDIDATE_FILES = ("anchor-manifest.json", "english-review.csv", "layer1-summary.json", "english-edits-applied.json",
                   "english-crosscheck.json", "english-boundaries.json", "english-realign.json")
ALIGNERS = {"cohere": ("coherePython", "COHERE_PYTHON", "cohere_align_runtime.py", "cohereDevice", "mps"),
            "whisperx": ("whisperxPython", "WHISPERX_PYTHON", "whisperx_align_runtime.py", "whisperxDevice", "cpu")}
# Who gives the word times / the cross-check reading, as the notes and pages name them.
RECOGNIZERS = {"cohere": ("Cohere Transcribe 2（本地）", "local Cohere Transcribe 2"),
               "whisperx": ("WhisperX wav2vec2", "WhisperX wav2vec2"), "whisper-1": ("whisper-1", "whisper-1")}
STAGES = ("source.accept", "source.download", "source.derive", "gate.decisions", "l1.prompt", "l1.transcribe",
          "l1.whisperx", "l1.anchor", "l1.scripture", "l1.rows", "gate.english", "wait.review", "handoff")
DELIVERABLES = (T("页面 + 三语 assets（page/content/audio/captions）", "Page + assets in three languages (page/content/audio/captions)"),
                T("release 包", "Release package"), T("目录（multilingual-v5/v4/v3）", "Catalog (multilingual-v5/v4/v3)"),
                T("英文对照 /english-reference/<pageId>.json", "English reference /english-reference/<pageId>.json"),
                T("现场对齐（sidecar + 每语指纹索引）", "Live alignment (sidecar + per-language fingerprint index)"),
                T("研读手册条目", "Study guide entry"), T("统计目录", "Statistics catalog"))
MAX_NOTICE_ATTEMPTS = 6
NEXT_AFTER_ENGLISH = T("翻译和配音（还没有自动化，按 runbook 从 sfa.py start 继续）", "translation and dubbing (not automated yet; continued by hand from sfa.py start in the runbook)")
NEXT_AFTER_TRACKS = T("发布授权（还没有自动化，按 runbook 第 10 步继续）", "publish authorization (not automated yet; continued by hand from step 10 of the runbook)")


def locale_name(locale: str) -> T:
    return T(notices.LOCALE_NAMES.get(locale, locale), review_gates.LOCALE_NAMES_EN.get(locale, locale))
SUFFIX = {"zh-Hans": "zh", "ko": "ko", "es": "es"}
NOTICE_GAP_MINUTES = 10                        # one notice per step and kind within this long (several reviewers on one step)
LOCALE_STAGES = ("l3.tts.", "l3.repair.", "l3.finish.", "l3.sync.", "gate.track.")   # one of each per language, in kickoff order
LAG_THRESHOLD = 8.0


class StageError(Exception):
    """A stage stopped. `message` is what the person reads; `fields` fill the notice for `event`."""

    def __init__(self, error_class: str, message: str, *, event: str = "stage.failed", **fields):
        super().__init__(message)
        self.error_class, self.message, self.event, self.fields = error_class, message, event, fields


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def reminder_record(entry) -> tuple[int, str | None]:
    """(how many reminders went out, when the last one did). Older records only counted."""
    if isinstance(entry, dict):
        return int(entry.get("count", 0)), entry.get("lastAt")
    return int(entry or 0), None


def json_sha(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def gemini_source(record: dict) -> tuple[str, dict]:
    """The whole-file weekly window, bound to a specific Drive file, never just its folder."""
    source = record["source"]
    url = source.get("url") or f"https://drive.google.com/file/d/{source['fileId']}/view"
    return url, {"sourceId": source["fileId"], "sourceUrlHash": hashlib.sha256(url.encode()).hexdigest(),
                 "mediaSha256": source["sha256"], "date": record["sunday"],
                 "windowStart": 0.0, "windowEnd": source["durationSeconds"]}


def uses_gemini(record: dict) -> bool:
    """A configuration change cannot enroll an existing production in the Google route."""
    route = record.get("transcriptionRoute")
    if route is None and "geminiSettingsSha256" not in record:
        return False
    if route != GEMINI_ROUTE or not record.get("geminiSettingsSha256"):
        raise StageError("config", "本期冻结的转写路线不完整")
    return True


def voice_profile(entry: dict, backend: str) -> dict:
    """Versioned weekly settings shared by kickoff, the first render and later review rounds."""
    sha = entry["checkpoint"]["checkpointSha256"]
    settings = ({"streamingIntervalSeconds": 1.0} if backend == "mlx"
                else {"device": "mps", "dtype": "float32", "batchSize": 8})
    return {"schemaVersion": "weekly-tts-identity-v1", "backend": backend,
            "speakerId": entry["speakerId"], "speakerKey": entry["speakerKey"], "sourceCheckpointSha256": sha,
            "modelSha256": tts_identity.mlx_model_sha256(sha) if backend == "mlx" else sha,
            "seed": 7, "temperature": 0.7, "repetitionPenalty": 1.05, "maxTokens": 768, **settings}


def check_weekly_mlx(out: Path, profile: dict) -> None:
    """A weekly sermon has one voice, including tracks completed before the driver was upgraded."""
    manifest = read_json(out / "tts-mlx-manifest.json", {})
    for key in ("seed", "temperature", "repetitionPenalty", "maxTokens", "streamingIntervalSeconds"):
        if key in manifest and manifest[key] != profile[key]:
            raise ValueError(f"{out.parent.name} 的 MLX 参数 {key} 与开工记录不同")
    speakers = manifest.get("speakers", {})
    if speakers and set(speakers) != {profile["speakerKey"]}:
        raise ValueError(f"{out.parent.name} 的 MLX 讲员与开工记录不同")
    receipts = [*speakers.values(), *manifest.get("sentences", {}).values()]
    if "modelSha256" in manifest:
        receipts.append(manifest)
    log = out / "tts-log.jsonl"
    if log.is_file():
        receipts.extend(json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip())
    if manifest and not receipts:
        raise ValueError(f"{out.parent.name} 的 MLX 清单缺少权重记录")
    if any(row.get("modelSha256") != profile["modelSha256"] or row.get("voice", profile["speakerKey"]) != profile["speakerKey"]
           for row in receipts):
        raise ValueError(f"{out.parent.name} 的 MLX 权重或声音与开工记录不同")


def torch_windows(out: Path, profile: dict) -> list[list[str]]:
    """A Torch process may stop after writing a WAV but before recording its original window."""
    log = out / "tts-batches.jsonl"
    windows = []
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            batch = json.loads(line)
            ids = batch["ids"]
            if (not isinstance(ids, list) or not ids or not all(isinstance(unit, str) for unit in ids)
                    or batch["seed"] != profile["seed"] or not len(ids) <= batch["batchSize"] <= profile["batchSize"]):
                raise ValueError(f"{out.parent.name} 的 Torch 批次记录与开工配置不一致")
            windows.append(ids)
    recorded = {unit for window in windows for unit in window}
    takes = {path.stem for path in out.glob("*.wav") if not path.name.endswith(".partial.wav")}
    if recorded != takes:
        raise ValueError(f"{out.parent.name} 的 Torch 批次记录和 WAV 不匹配")
    return windows


def read_json(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def clock_text(seconds: float) -> str:
    return T(f"{int(seconds // 60)} 分 {int(seconds % 60)} 秒", f"{int(seconds // 60)} min {int(seconds % 60)} s")


@contextmanager
def file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def sync_file_and_directory(path: Path) -> None:
    with path.open("rb") as handle:
        os.fsync(handle.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


# ---------------------------------------------------------------- weekly budget ledger

class Budget:
    """One file per ISO week: what paid work was reserved, what it cost, what is still unknown.

    The week is the week the money is spent in (Pacific time), not the week the sermon belongs to:
    a rehearsal or a late rerun of an older file counts against this week's cap."""

    def __init__(self, work_root: Path, cap_usd: float, when: dt.date):
        year, week, _ = when.isocalendar()
        self.path = work_root / review_gates.ROOT_NAME / "budget" / f"openai-{year}-W{week:02d}.json"
        self.lock = self.path.parent / "openai.lock"
        self.cap = float(cap_usd)

    def _load(self) -> dict:
        return read_json(self.path, {"schemaVersion": "weekly-auto-budget-v1", "capUsd": self.cap, "entries": []})

    def committed(self, ledger: dict | None = None) -> float:
        entries = (ledger or self._load())["entries"]
        return round(sum(e["actualUsd"] if e["state"] == "settled" else e["reservedUsd"] for e in entries
                         if e["state"] in ("settled", "reserved", "unknown")), 4)

    def _ledgers(self):
        for path in sorted(self.path.parent.glob("openai-????-W??.json")):
            yield path, read_json(path)

    @staticmethod
    def _unsettled(ledger: dict):
        return (entry for entry in ledger["entries"] if entry["state"] in ("reserved", "unknown"))

    def unknown(self) -> list[dict]:
        with file_lock(self.lock):
            return [entry for _, ledger in self._ledgers() for entry in self._unsettled(ledger)]

    @staticmethod
    def _persist(path: Path, ledger: dict) -> None:
        review_gates.write_json(path, ledger)
        sync_file_and_directory(path)

    def reserve(self, production: str, stage: str, usd: float) -> str:
        with file_lock(self.lock):
            if any(next(self._unsettled(value), None) is not None for _, value in self._ledgers()):
                raise StageError("unknown_outcome", "之前有一次付费请求结果未知，先对账",
                                 event="paid.unknown_outcome", stageName="英文转写")
            ledger = self._load()
            spent = self.committed(ledger)
            if spent + usd > self.cap + 1e-9:
                raise StageError("budget", "超过每周预算上限", event="budget.blocked",
                                 spent=f"{spent:.2f}", reserve=f"{usd:.2f}", cap=f"{self.cap:g}")
            entry_id = f"{self.path.stem}:{production}:{stage}:{len(ledger['entries']) + 1}"
            ledger["entries"].append({"id": entry_id, "production": production, "stage": stage, "state": "reserved",
                                      "reservedUsd": round(usd, 4), "actualUsd": None, "at": review_gates.now_iso()})
            self._persist(self.path, ledger)
        return entry_id

    @staticmethod
    def _settle(entry: dict, state: str, actual_usd: float | None) -> None:
        entry.update(state=state, actualUsd=None if actual_usd is None else round(actual_usd, 4), closedAt=review_gates.now_iso())

    def close(self, entry_id: str, state: str, actual_usd: float | None = None) -> None:
        with file_lock(self.lock):
            ledger = self._load()
            entry = next((entry for entry in self._unsettled(ledger) if entry["id"] == entry_id), None)
            if entry is None:
                raise StageError("unknown_outcome", "找不到本次付费预留，先对账",
                                 event="paid.unknown_outcome", stageName="英文转写")
            self._settle(entry, state, actual_usd)
            self._persist(self.path, ledger)

    def reconcile(self, production: str, *, charged: bool, entry_id: str | None = None) -> int:
        with file_lock(self.lock):
            pending = {}
            for path, ledger in self._ledgers():
                for entry in self._unsettled(ledger):
                    if entry["production"] == production:
                        key = entry["id"]
                        if not key.startswith(path.stem + ":"):
                            key = f"{path.stem}:{key}"       # disambiguate entries written before the ID included the week
                        pending[key] = (path, ledger, entry)
            if entry_id is None and len(pending) > 1:
                raise ValueError("有多笔未结项，请用 --entry-id 指定其中一笔：" + "、".join(pending))
            if entry_id is not None and entry_id not in pending:
                raise ValueError("本期没有这个未结项：" + entry_id)
            if not pending:
                return 0
            path, ledger, entry = pending[entry_id] if entry_id else next(iter(pending.values()))
            self._settle(entry, "settled" if charged else "released", entry["reservedUsd"] if charged else None)
            self._persist(path, ledger)
            return 1


# ---------------------------------------------------------------- the driver

class Driver(weekly_auto_publish.PublishStages, weekly_auto_publish.PosterStages):
    Error = StageError                                      # what the publish stages raise
    DELIVERABLE_LABELS = DELIVERABLES
    LOCALE_NAMES = notices.LOCALE_NAMES
    now = staticmethod(review_gates.now_iso)

    def __init__(self, work_root: Path, *, config_path: Path = CONFIG, push: bool = True, local: dict | None = None,
                 run=subprocess.run, opener=urllib.request.urlopen, notifier=None, python: str | None = None,
                 sleep=time.sleep, today=lambda: dt.datetime.now(TZ).date()):
        self.work_root = Path(work_root).resolve()
        self.config_path = Path(config_path)
        self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.local_path = SUPPORT / "local.json" if local is None else None
        self.local = local if local is not None else read_json(self.local_path, {})
        self.store = review_gates.Store(self.work_root)
        self.run_command, self.opener, self.push, self.sleep, self.today = run, opener, push, sleep, today
        self.python = python or self.local.get("python") or sys.executable
        self.code_root = ROOT
        self._notifier = notifier
        self._remote: tts_remote.RemoteTts | None | bool = False
        self.remote_error: str | None = None

    @property
    def remote(self) -> "tts_remote.RemoteTts | None":
        """Where the MLX renderer runs: another Mac when `ttsHost` is set, otherwise this one."""
        if self._remote is False:
            host = self.local.get("ttsHost")
            if not host:
                self._remote = None
            elif self.tts_runtime() != "mlx":
                raise StageError("config", "ttsHost 只支持 backend=mlx（Torch 回退只在本机跑）", stageName="配音")
            else:
                self._remote = self.render_mac(self.remote_config())
        return None if self._remote is False else self._remote

    @remote.setter
    def remote(self, value: "tts_remote.RemoteTts | None") -> None:
        self._remote = value

    def remote_config(self) -> dict:
        return {"host": self.local.get("ttsHost"), "root": self.local.get("ttsRemoteRoot") or "~/sfa-l3",
                "python": self.local.get("ttsRemotePython") or "~/tts-runtime/mlx/venv/bin/python",
                "runtime": self.local.get("ttsRemoteRuntime") or "~/tts-runtime"}

    def render_mac(self, config: dict) -> tts_remote.RemoteTts:
        return tts_remote.RemoteTts(**config, run=self.run_command, exp=EXP)

    # ---- small helpers
    def log(self, production: str, event: str, *, event_directory: Path | None = None, **fields) -> None:
        path = (event_directory or self.store.production_dir(production)) / "events.ndjson"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": review_gates.now_iso(), "event": event, **fields}, ensure_ascii=False) + "\n")

    def save(self, record: dict) -> None:
        self.store.write_production(record)

    def save_submit_intent(self, record: dict) -> None:
        self.save(record)
        sync_file_and_directory(self.store.production_dir(record["production"]) / "production.json")

    def journal(self, production: str, stage: str, event: str, waiting_on: str | None = None) -> None:
        """Stage transitions for the run report (compute, waiting, rework). Never fails the production."""
        try:
            run_journal.append(self.store.production_dir(production), stage, event, waiting_on=waiting_on)
        except Exception as exc:  # noqa: BLE001
            self.log(production, "journal.failed", stage=stage, error=type(exc).__name__)

    def write_outcome(self, record: dict) -> None:
        failed = {name: state.get("errorClass") for name, state in record["stages"].items() if state.get("state") == "failed"}
        review_gates.write_json(self.store.production_dir(record["production"]) / "outcome.json", {
            "schemaVersion": "weekly-auto-outcome-v1", "production": record["production"], "status": record.get("state"),
            "exitCode": 1 if failed else 0, "rehearsal": bool(record.get("rehearsal")),
            "deliveryType": "test (rehearsal)" if record.get("rehearsal") else "four_layer_release, " + {
                "layer1": "Layer 1 only", "tracks": "Layers 1 to 3 (to the track reviews)", "publish": "Layers 1 to 4 (to the published page)"}[self.through(record)],
            # true only once every review this production asked for has an applied human decision
            "humanApproval": record.get("state") in ("layer1_ready", "tracks_ready", "published"),
            "page": record.get("page"),
            "stages": {name: state.get("state") for name, state in record["stages"].items()}, "failedStages": failed,
            "notices": {"sent": len(record.get("notices", {})), "undelivered": len(record.get("outbox", {}))},
            "at": review_gates.now_iso()})

    def worker(self, record: dict, stage: str, detail: str, state: str = T("在线", "Online")) -> None:
        """What the overview shows under "production progress". Every reviewer reads it, so stage, detail and
        state are T pairs wherever the driver wrote the words; a file name or a child's error stays as it is."""
        record["worker"] = review_gates.with_english({"lastSeenAt": review_gates.now_iso(), "state": state, "stage": stage, "detail": detail})
        self.save(record)

    def source_run(self, record: dict) -> Path:
        return self.work_root / record["sourceRun"]

    def step(self, record: dict, name: str, command: list[str], *, cwd: Path | None = None, env: dict | None = None) -> str:
        """Run one child step from the code checkout; a non-zero exit is a failed stage."""
        self.log(record["production"], "step.started", step=name)
        done = self.run_command([str(part) for part in command], cwd=str(cwd or ROOT), capture_output=True, text=True, check=False,
                                env={**os.environ, "PATH": f"{AGENT_PATH}:{os.environ.get('PATH', '')}",
                                     "PYTHONPATH": f"{ROOT / 'packages' / 'production' / 'src'}:{ROOT}", **(env or {})})
        self.log(record["production"], "step.finished", step=name, exit=done.returncode)
        if done.returncode != 0:
            tail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or [""]
            raise StageError("process", f"{name} 退出码 {done.returncode}：{tail[0][:160]}", stageName=name)
        return done.stdout

    def review_base(self) -> str | None:
        if self.local.get("cloudReviewBaseUrl"):            # the hosted pages (review_cloud_sync.py agent install)
            return str(self.local["cloudReviewBaseUrl"]).rstrip("/")
        if self.local.get("reviewBaseUrl"):
            return str(self.local["reviewBaseUrl"]).rstrip("/")
        name = tailnet_name()
        return f"https://{name}:{self.local.get('port', self.config['review']['port'])}" if name else None

    def page_url(self, record: dict, kind: str | None = None, gate_id: str | None = None) -> str | None:
        base = self.review_base()
        if not base:
            return None
        if kind is None:
            return f"{base}/index.html?production={record['production']}"
        return f"{base}/{notices.GATES[kind]['page']}?production={record['production']}&gate={gate_id}"

    def notifier(self):
        if self._notifier is None:
            self._notifier = (notify.Notifier(notify.keychain_keys(), mail=notify.configured_mail()) if self.push
                              else notify.Notifier({}, push=False))
        return self._notifier

    def notice(self, record: dict, event: str, *, kind: str | None = None, gate_id: str | None = None,
               locale: str | None = None, once: str | None = None, include_url: bool = True, **fields) -> None:
        """Send one catalog notice, once per key. A notice never fails the production."""
        try:
            built = notices.build(event, production=record["production"], kind=kind, locale=locale,
                                  url=self.page_url(record, kind, gate_id) if include_url else None,
                                  rehearsal=bool(record.get("rehearsal")), **fields)
            key = once or built["key"]
            if key in record.setdefault("notices", {}):
                return
            if built["linkMissing"] and include_url:
                built["body"] += " 审核页地址暂时拿不到，请在生产机上查看。"
            if record.get("quiet"):                         # an agent's own rehearsal: nothing goes to anyone's phone
                record["notices"][key] = {"at": review_gates.now_iso(), "event": event, "level": built["level"], "delivered": False,
                                          "channels": [], "attempts": 0, "quiet": True, "title": built["title"]}
                self.log(record["production"], "notice.quiet", key=key, title=built["title"])
                return
            self.deliver(record, key, built, 1)
        except Exception as exc:  # noqa: BLE001
            self.log(record["production"], "notice.failed", noticeEvent=event, error=type(exc).__name__)

    def mail_thread(self, record: dict) -> dict:
        """One email conversation per production (user decision 2026-11-30).

        The first email names the week; every later one is a reply to the previous one, so a
        reviewer's mailbox holds one thread per production instead of one per step. Only message
        ids the server accepted are kept: a failed send is retried with the same parent."""
        thread = record.get("mailThread")
        if not thread:
            prefix = "[同行·演练]" if record.get("rehearsal") else "[同行]"
            thread = {"subject": f"{prefix} {record.get('sunday') or record['production']} 主日 · 本期审核", "ids": []}
            record["mailThread"] = thread
        return thread

    def threaded(self, record: dict, built: dict):
        """The Message to send, plus the Message-ID when it goes by email."""
        message = notices.to_message(built)
        if not built.get("email", built["level"] != "passive"):
            return message, None
        thread = self.mail_thread(record)
        identifier = notify.message_id()
        message = replace(message, subject=(f"Re: {thread['subject']}" if thread["ids"] else thread["subject"]),
                          email_body=notices.email_body(built, rehearsal=bool(record.get("rehearsal"))),
                          message_id=identifier, in_reply_to=thread["ids"][-1] if thread["ids"] else None,
                          references=" ".join(thread["ids"][-20:]) or None)
        return message, identifier

    def deliver(self, record: dict, key: str, built: dict, attempt: int) -> None:
        """Send; a notice no channel took stays in the outbox and is tried again on the next run."""
        message, identifier = self.threaded(record, built)
        results = self.notifier().send(message)
        delivered = notify.delivered(results) or bool(results.get("printed"))
        if identifier and results.get("email") is True:     # only an accepted email extends the thread
            ids = self.mail_thread(record)["ids"]
            ids.append(identifier)
            del ids[:-50]                                  # keep the record small on a long wait
        record["notices"][key] = {"at": review_gates.now_iso(), "event": built["event"], "level": built["level"], "delivered": delivered,
                                  "channels": sorted(name for name, ok in results.items() if ok), "attempts": attempt}
        outbox = record.setdefault("outbox", {})
        if delivered or attempt >= MAX_NOTICE_ATTEMPTS:
            outbox.pop(key, None)
        else:
            outbox[key] = {**{name: built.get(name) for name in ("event", "level", "title", "body", "url", "email", "link", "stage")},
                           "attempts": attempt}
        self.log(record["production"], "notice", key=key, level=built["level"], delivered=delivered,
                 channels=record["notices"][key]["channels"], attempt=attempt)

    def flush_outbox(self, record: dict) -> None:
        for key, item in list(record.get("outbox", {}).items()):
            try:
                self.deliver(record, key, item, item["attempts"] + 1)
            except Exception as exc:  # noqa: BLE001
                self.log(record["production"], "notice.failed", noticeEvent=item.get("event"), error=type(exc).__name__)

    # ---- starting
    def grant_kind(self, saturday: str) -> str | None:
        """Select policy by production date, independently of permission to dispatch."""
        if (self.local.get("weeklyGemini") or {}).get("saturday") == saturday:
            return "weeklyGemini"
        policy = self.config["transcription"].get("formalDefault") or {}
        standing = self.local.get("weeklyGeminiDefault") or {}
        # Either side can require the route. A missing counterpart cannot re-enable legacy ASR.
        if any(start and saturday >= start for start in (policy.get("fromSaturday"), standing.get("fromSaturday"))):
            return "weeklyGeminiDefault"
        return None

    def dated_grant(self, saturday: str, rehearsal: bool = False, *, recovery: bool = False) -> dict | None:
        """Keep existing single-date hashes intact. Scope the standing grant to one weekly identity."""
        kind = None if rehearsal else self.grant_kind(saturday)
        if kind is None:
            return None
        grant = self.local.get(kind) or {}
        if kind == "weeklyGeminiDefault":
            policy = self.config["transcription"].get("formalDefault") or {}
            source = self.config["source"]
            settings = grant.get("settings") or {}
            if (policy.get("route") != GEMINI_ROUTE or not grant.get("fromSaturday")
                    or not all(settings.get(k) for k in ("authorizationId", "credentialVersion", "projectAlias",
                                                           "perRequestCapUsd", "weeklyCapUsd"))
                    or grant["fromSaturday"] != policy.get("fromSaturday")
                    or not grant.get("folderId") or grant["folderId"] != source.get("folderId")
                    or source.get("window") != "whole_media" or self.config["defaults"].get("form") != "full"
                    or settings.get("languageCodes") != ["en-US"] or settings.get("customVocabulary", []) != []
                    or settings.get("uploadAuthorized") is not True or settings.get("paidTranscriptionAuthorized") is not True):
                raise StageError("config", "Gemini 周更授权缺失或与正式证道配置不符，未切换其他模型")
            if not recovery and grant.get("enabled") is not True:
                raise StageError("config", "Gemini 周更授权已停用，未发起转写")
            # The switch is independent of the digest so a pause never prevents reconciliation.
            grant = {**settings, "saturday": saturday, "folderId": grant["folderId"],
                     "fromSaturday": grant["fromSaturday"]}
        if (not grant.get("budgetDir") or not self.local.get("workRoot")
                or Path(self.local["workRoot"]).resolve() != self.work_root
                or self.work_root != ROOT or self.config_path.resolve() != CONFIG.resolve()
                or dt.date.fromisoformat(saturday).weekday() != 5):
            raise StageError("config", "本机 Gemini 授权只用于指定周六的正式生产，请使用已部署检出和默认配置")
        return grant

    def transcription_settings(self, record: dict, *, recovery: bool = False) -> dict:
        """Resume against the frozen production date, even after the weekend."""
        weekly = self.dated_grant(record["saturday"], record.get("rehearsal", False), recovery=recovery)
        if not weekly:
            return self.config["transcription"]
        saturday = dt.date.fromisoformat(record["saturday"])
        if (record["saturday"] != saturday.isoformat()
                or record["sunday"] != (saturday + dt.timedelta(days=1)).isoformat()
                or record["production"] not in (f"{saturday:%Y%m%d}-sermon", f"{saturday:%Y%m%d}-sermon-source-recovery")
                or record["trigger"].get("window") != record["saturday"]
                or record["trigger"].get("sunday") != record["sunday"]
                or ("folderId" in weekly and record["trigger"].get("folderId") != weekly["folderId"])
                or record["source"]["fileId"] != record["trigger"]["file"]["id"]):
            raise StageError("config", "本机 Gemini 授权只用于指定周六的正式生产")
        return {"route": GEMINI_ROUTE, "gemini": weekly}

    def route_info(self, saturday: dt.date) -> dict:
        """Read the frozen choice or preview a new formal run. No triggers, uploads or reservations."""
        if saturday.weekday() != 5:
            raise StageError("config", "请提供洛杉矶时区的周六日期")
        name = f"{saturday:%Y%m%d}-sermon"
        record = read_json(self.store.production_dir(name) / "production.json")
        result = {"production": name, "saturday": saturday.isoformat(), "frozen": record is not None}
        if record is not None and not uses_gemini(record):
            return dict(result, route="legacy")
        settings = self.dated_grant(saturday.isoformat(), recovery=record is not None)
        if not settings:
            settings = self.config["transcription"]
            if settings.get("route") != GEMINI_ROUTE:
                if record is not None:
                    raise StageError("config", "缺少已冻结的 Gemini 配置")
                return dict(result, route="legacy")
            settings = settings["gemini"]
        from tongxing_production.source import gemini_transport as google

        if record is not None:
            self.gemini_budget(record)  # also checks the pinned digest
        result.update(route=GEMINI_ROUTE, productionWeek=saturday.strftime("%G-W%V"),
                      languageCodes=settings.get("languageCodes", ["en-US"]),
                      timing="gemini_native_word_offsets", englishReviewRequired=True,
                      perRequestCapUsd=settings.get("perRequestCapUsd"), weeklyCapUsd=settings.get("weeklyCapUsd"))
        if record is not None:
            # Never require a second reservation to recover an existing result.
            return dict(result, state=record.get("state"))
        if (settings.get("uploadAuthorized") is not True or settings.get("paidTranscriptionAuthorized") is not True
                or not self.local.get("geminiEnvFile")):
            raise StageError("config", "缺少 Google 上传、付费授权或凭据配置")
        for field in ("projectAlias", "credentialVersion", "authorizationId"):
            google._alias(settings.get(field))
        google._load_key(Path(self.local["geminiEnvFile"]).expanduser())
        root = self.project_budget(settings)
        ledger = google._ledger(root / "google" / settings["projectAlias"] / "ledger.json")
        # The request is paid in the Saturday's own ISO week, so that week's ledger is the one to read.
        # A shortfall is reported, not raised: the operator can still see the route the week would take.
        week = saturday.strftime("%G-W%V")
        try:
            google._check_budget(settings, ledger, week)
            available, reason = True, None
        except google.GeminiError as exc:
            if exc.kind != "budget":
                raise
            available, reason = False, str(exc)
        spent = sum(item["costMicrousd"] for item in ledger["entries"] if item["week"] == week)
        return dict(result, budgetWeek=week, committedMicrousd=spent, reserveMicrousd=google.RESERVE,
                    budgetAvailableNow=available, **({"budgetReason": reason} if reason else {}))

    def gemini_budget(self, record: dict) -> Path:
        """Transcribe and reconcile must share the existing project lock, ledger and cache."""
        settings = self.transcription_settings(record, recovery=True).get("gemini")
        if not settings or json_sha(settings) != record["geminiSettingsSha256"]:
            raise StageError("config", "本期 Gemini 设置已改变")
        return self.project_budget(settings)

    def project_budget(self, settings: dict) -> Path:
        if "budgetDir" not in settings:
            return self.store.root / "budget"
        root = Path(settings["budgetDir"])
        if not root.is_absolute() or not (root / "google" / settings["projectAlias"] / "ledger.json").is_file():
            raise StageError("config", "找不到本期 Gemini 共用的项目账本")
        return root

    def start(self, trigger: dict, *, rehearsal: bool = False, production: str | None = None,
              through: str | None = None, limit_units: int | None = None, quiet: bool = False) -> dict:
        file = trigger["file"]
        saturday = dt.date.fromisoformat(trigger["window"])
        name = production or (f"rehearsal-{dt.datetime.now(TZ):%Y%m%d-%H%M}" if rehearsal else f"{saturday:%Y%m%d}-sermon")
        if re.fullmatch(r"[0-9]{8}-sermon(-source-recovery)?", name):
            named_day = f"{name[:4]}-{name[4:6]}-{name[6:8]}"
            if self.grant_kind(named_day) and (rehearsal or saturday.isoformat() != named_day):
                raise StageError("config", "指定周六的正式生产名不能用于演练或其他日期")
        with file_lock(self.store.root / "drive-production.lock"):
            folder = self.store.production_dir(name)
            if (folder / "production.json").is_file():
                current = self.store.production(name)
                if drive_trigger_file_id(current) == file["id"]:
                    return current
                rejected = current.get("stages", {}).get("source.accept", {})
                if (not production and not rehearsal and rejected.get("errorClass") == "source"
                        and rejected.get("state") == "failed" and set(current["stages"]) == {"source.accept"}):
                    self.check_source(trigger)
                    # Retain the rejected production and its evidence at their original paths.
                    name += "-source-recovery"
                    folder = self.store.production_dir(name)
                if (folder / "production.json").is_file():
                    current = self.store.production(name)
                    if drive_trigger_file_id(current) == file["id"]:
                        return current
                    raise StageError("source_conflict", "该生产已绑定另一个来源文件",
                                     production=name, boundFileId=drive_trigger_file_id(current))
            return self.create_production(trigger, name, rehearsal=rehearsal, through=through,
                                          limit_units=limit_units, quiet=quiet)

    def create_production(self, trigger: dict, name: str, *, rehearsal: bool,
                          through: str | None, limit_units: int | None, quiet: bool) -> dict:
        file = trigger["file"]
        record = {"schemaVersion": "weekly-auto-production-v1", "production": name, "rehearsal": rehearsal,
                  "saturday": trigger["window"], "sunday": trigger["sunday"], "createdAt": review_gates.now_iso(),
                  "trigger": trigger, "sourceRun": str(Path("artifacts") / "sentence-first-agent" / f"{name}-source"),
                  "episode": {"sunday": trigger["sunday"], "title": None, "speaker": None},
                  "source": {"fileId": file["id"], "name": file["name"], "sizeBytes": file.get("sizeBytes"),
                             "mime": file.get("mime"), "url": file.get("url"), "folderUrl": trigger.get("folderUrl"),
                             "uploadedAt": file.get("latestTimePT")},
                  "stages": {}, "notices": {}, "reminders": {}, "state": "running", "worker": {}}
        if quiet:
            if not rehearsal:
                raise SystemExit("--quiet is for rehearsals only")
            record["quiet"] = True
        if not rehearsal and self.grant_kind(record["saturday"]):
            self.check_source(trigger)  # reject invalid manual triggers before claiming the week's name
        settings = self.transcription_settings(record)
        route = settings.get("route")
        if route is not None:
            if route != GEMINI_ROUTE or not isinstance(settings.get("gemini"), dict):
                raise StageError("config", "未知的转写路线或缺少 transcription.gemini 设置")
            # Pin non-secret configuration by digest. Never copy credentials into production.json.
            record.update(transcriptionRoute=route, geminiSettingsSha256=json_sha(settings["gemini"]))
            if rehearsal:
                through = "layer1"
        if through:
            record["through"] = through
        if limit_units:
            if not rehearsal:
                raise SystemExit("--limit-units is for rehearsals only")
            record["limitUnits"] = int(limit_units)
        self.save_submit_intent(record)
        self.log(name, "production.created", fileId=file["id"], rehearsal=rehearsal)
        return record

    # ---- stages
    def check_source(self, trigger: dict) -> None:
        source, rules = trigger["file"], self.config["source"]
        if trigger.get("folderId") != rules["folderId"]:
            raise StageError("source", "不在授权的来源文件夹里", event="source.rejected", fileName=source["name"],
                             reason="不在授权的来源文件夹里")
        if not any(str(source.get("mime") or "").startswith(prefix) for prefix in rules["acceptMimePrefixes"]):
            raise StageError("source", "不是视频文件", event="source.rejected", fileName=source["name"], reason="不是视频文件")
        if source.get("sizeBytes") is not None and source["sizeBytes"] < rules["minBytes"]:
            raise StageError("source", "文件太小", event="source.rejected", fileName=source["name"],
                             reason=f"只有 {source['sizeBytes'] / 1e6:.0f} MB，不像一场证道")

    def stage_source_accept(self, record: dict) -> str:
        self.check_source(record["trigger"])
        source = record["source"]
        self.notice(record, "production.started", sunday=record["sunday"], fileName=source["name"],
                    sizeGb=f"{(source.get('sizeBytes') or 0) / 1e9:.2f}", eta="Gemini 转写完成后" if uses_gemini(record) else "转写完成后（通常 15–20 分钟）")
        return "done"

    def download(self, record: dict, target: Path) -> None:
        """Public Drive file by id, resumable; an HTML answer means Drive refused the file."""
        source = record["source"]
        url = f"https://drive.usercontent.google.com/download?id={source['fileId']}&export=download&confirm=t"
        part = target.with_name(target.name + ".part")
        expected = source.get("sizeBytes")
        last_error = "没有开始"
        for attempt in range(1, 4):
            have = part.stat().st_size if part.exists() else 0
            if expected and have >= expected:
                break
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **({"Range": f"bytes={have}-"} if have else {})})
            try:
                with self.opener(request, timeout=120) as response:
                    if str(response.headers.get("Content-Type", "")).startswith("text/html"):
                        raise StageError("download", "Drive 返回了网页而不是文件", event="source.download_failed",
                                         fileName=source["name"], reason="Drive 返回了网页而不是文件（可能超过下载配额或已取消公开）", attempts=attempt)
                    resumed = getattr(response, "status", 200) == 206
                    with part.open("ab" if resumed else "wb") as handle:
                        written = have if resumed else 0
                        mark = written
                        for block in iter(lambda: response.read(1 << 20), b""):
                            handle.write(block)
                            written += len(block)
                            if written - mark >= 100 * (1 << 20):
                                mark = written
                                self.worker(record, T("下载", "Downloading"), f"{written / 1e6:.0f} MB" + (f" / {expected / 1e6:.0f} MB" if expected else ""))
                if not expected or part.stat().st_size >= expected:
                    break
                last_error = f"只下到 {part.stat().st_size} / {expected} 字节"
            except (urllib.error.URLError, OSError) as exc:
                last_error = f"{type(exc).__name__}"
                self.sleep(min(30, 5 * attempt))
        size = part.stat().st_size if part.exists() else 0
        if not size or (expected and size != expected):
            raise StageError("download", last_error, event="source.download_failed", fileName=source["name"],
                             reason=f"{last_error}；大小 {size}，应为 {expected}", attempts=3)
        os.replace(part, target)

    def stage_source_download(self, record: dict) -> str:
        folder = self.source_run(record) / "source"
        folder.mkdir(parents=True, exist_ok=True)
        media = folder / "episode.mp4"
        identity = folder / "source.json"
        if not identity.is_file():
            if not media.is_file():
                self.worker(record, T("下载", "Downloading"), record["source"]["name"])
                self.download(record, media)
            self.worker(record, T("核对文件", "Checking the file"), T("计算哈希和时长", "working out its checksum and length"))
            probe = self.step(record, "ffprobe", ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(media)])
            review_gates.write_json(identity, {
                "schemaVersion": "weekly-auto-source-v1", "fileId": record["source"]["fileId"], "name": record["source"]["name"],
                "url": record["source"].get("url"), "folderUrl": self.config["source"]["folderUrl"],
                "sizeBytes": media.stat().st_size, "sha256": sha256_file(media), "durationSeconds": float(probe.strip()),
                "attribution": self.config["source"]["attribution"], "downloadedAt": review_gates.now_iso(),
                "authorization": self.config["authorizations"]["sourceAutoStart"]})
        saved = read_json(identity)
        if uses_gemini(record) and (saved.get("fileId") != record["source"]["fileId"]
                                    or saved.get("url") != record["source"].get("url")
                                    or not media.is_file() or saved["sizeBytes"] != media.stat().st_size):
            raise StageError("identity", "已保存的媒体与本期 Drive 文件不一致")
        record["source"].update({k: v for k, v in saved.items() if k in ("sha256", "durationSeconds", "sizeBytes")})
        return "done"

    def stage_source_derive(self, record: dict) -> str:
        folder = self.source_run(record) / "source"
        media, wav, mp3 = folder / "episode.mp4", folder / "source.wav", folder / "sermon-upload.mp3"
        native = uses_gemini(record)
        if not wav.is_file() or (native and not record.get("geminiWavSha256")):
            self.worker(record, T("切音频", "Extracting the audio"), T("16 kHz 单声道", "16 kHz mono"))
            self.step(record, "ffmpeg wav", ["ffmpeg", "-v", "error", "-y", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000",
                                             "-c:a", "pcm_s16le", str(wav) + ".tmp.wav"])
            os.replace(str(wav) + ".tmp.wav", wav)
            if native:
                record["geminiWavSha256"] = sha256_file(wav)
        if not native and not mp3.is_file():
            limits = self.config["transcription"]
            duration = record["source"]["durationSeconds"]
            rate = next((k for k in limits["uploadBitratesKbps"] if k * 125 * duration <= limits["uploadMaxBytes"]), None)
            if rate is None:
                raise StageError("source", f"{clock_text(duration)} 的音频放不进一次上传", stageName="切音频")
            self.step(record, "ffmpeg mp3", ["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ac", "1", "-b:a", f"{rate}k", str(mp3) + ".tmp.mp3"])
            os.replace(str(mp3) + ".tmp.mp3", mp3)
        return "done"

    def title_table(self) -> str:
        return (ROOT / self.config["defaults"]["titleTable"]).read_text(encoding="utf-8")

    def table_title_row(self, sunday: str) -> dict | None:
        series = None
        for line in self.title_table().splitlines():
            heading = re.match(r"##\s+(.+?)（`", line)
            if heading:
                series = heading.group(1).strip()
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if line.startswith("|") and len(cells) >= 8 and cells[1].startswith(sunday) and cells[0].isdigit():
                return {"week": int(cells[0]), "english": cells[2], "scripture": cells[3], "speaker": cells[4],
                        "titles": {"zh-Hans": cells[5], "ko": cells[6], "es": cells[7]}, "series": series}
        return None

    def title_slot(self, sunday: str) -> dict | None:
        """This Sunday's title record (weekly_title), which can be filled before or after the kickoff."""
        try:
            return weekly_title.read_slot(self.store.root, sunday)
        except (ValueError, OSError) as exc:
            raise StageError("process", f"这一周的标题记录读不出来（{type(exc).__name__}）；用 weekly_auto.py title show 查看", stageName="标题记录") from exc

    def title_row(self, sunday: str) -> dict | None:
        """What is known about this Sunday's sermon before anyone decides: the title table's row with the
        week's title record over it. A week without a record reads exactly as the table has it."""
        row, values = self.table_title_row(sunday), (self.title_slot(sunday) or {}).get("values") or {}
        if not values:
            return row
        english = values.get("english")
        if english and (not row or row["english"].lower() != english.lower()):
            # the record names another sermon than the table dated for this Sunday: the table's row for that sermon, if it has one
            found = weekly_title.table_row(self.title_table(), english=english)
            row = found and {"week": found["week"], "english": found["english"], "scripture": found["scripture"], "speaker": found["speaker"],
                             "titles": dict(found["titles"]), "series": found["seriesZh"]}
        merged = {**(row or {"week": None, "english": None, "scripture": None, "speaker": None, "series": None}),
                  "titles": dict((row or {}).get("titles") or {})}
        for name in ("english", "scripture", "speaker", "week"):
            if values.get(name) not in (None, ""):
                merged[name] = values[name]
        merged["series"] = values.get("series.zh-Hans") or merged["series"]
        for locale in weekly_title.LOCALES:
            if values.get(f"title.{locale}"):
                merged["titles"][locale] = values[f"title.{locale}"]
        return merged if merged == row else {**merged, "basis": "title_slot"}

    def resolved_title(self, record: dict) -> dict:
        """This production's title from the kickoff decision, the week's title record and the title table,
        with what a page still lacks (weekly_title.resolve). Nothing before the page configuration needs it complete."""
        kickoff = self.kickoff(record)
        chosen = ((kickoff or {}).get("decisions") or {}).get("locales") or self.config["defaults"]["locales"]
        return weekly_title.resolve(sunday=record["sunday"], locales=[locale for locale in weekly_auto_publish.LOCALES if locale in chosen],
                                    slot=self.title_slot(record["sunday"]), kickoff=kickoff, table_text=self.title_table(),
                                    series_names=self.series_names, scripture_names=weekly_auto_publish.scripture_names)

    def title_report(self, sunday: str) -> dict:
        """The week's title as it stands: the record, and for each production of that Sunday what its page
        would carry, what is still missing and what nobody has approved."""
        slot, productions = self.title_slot(sunday), []
        for name in self.store.productions():
            record = self.store.production(name)
            if record.get("sunday") != sunday:
                continue
            title, folder = self.resolved_title(record), self.publish_dir(record)
            productions.append({"production": name, "state": record.get("state"), "rehearsal": bool(record.get("rehearsal")),
                                **{key: title[key] for key in ("english", "scripture", "seriesKey", "series", "titles", "missing", "problems", "unapproved")},
                                "pagePrepared": (folder / "page-config.json").is_file(),
                                "publishAuthorized": (self.store.production_dir(name) / "publish-authorization.json").is_file()})
        report = {"sunday": sunday, "path": str(weekly_title.slot_path(self.store.root, sunday).relative_to(self.work_root)),
                  "record": slot and {key: slot.get(key) for key in ("values", "filled", "approval", "updatedAt", "updatedBy")},
                  "approved": weekly_title.approved(slot), "productions": productions}
        if not productions:                                  # before the source arrives: what a production would start from
            preview = weekly_title.resolve(sunday=sunday, locales=list(self.config["defaults"]["locales"]), slot=slot, kickoff=None,
                                           table_text=self.title_table(), series_names=self.series_names,
                                           scripture_names=weekly_auto_publish.scripture_names)
            report["preview"] = {key: preview[key] for key in ("english", "scripture", "seriesKey", "series", "titles", "missing", "problems")}
        return report

    def set_title(self, sunday: str, values: dict, *, by: str, source: str | None = None, approved_by: str | None = None,
                  note: str | None = None) -> dict:
        """Fill this Sunday's title record. Allowed from before the source arrives until a production of
        that Sunday has its publish authorization; a production waiting for the title goes on at the
        driver's next pass, and a page already prepared is prepared again from the new values."""
        if values.get("scripture"):
            try:
                weekly_auto_publish.scripture_names(values["scripture"])
            except weekly_auto_publish.PageError as exc:
                raise weekly_title.TitleError(f"经文「{values['scripture']}」认不出书卷；写成标题表的简称形式，例如「路 2:1–7」「启 19:11–21:8」") from exc
        current = (self.title_slot(sunday) or {}).get("values") or {}
        if any(current.get(name) != weekly_title._clean(name, value) for name, value in values.items()):
            authorized = [name for name in self.store.productions() if self.store.production(name).get("sunday") == sunday
                          and (self.store.production_dir(name) / "publish-authorization.json").is_file()]
            if authorized:
                raise weekly_title.TitleError(f"{'、'.join(authorized)} 的发布已经授权，标题不能再从这里改；改已发布的标题要另做一次发布")
        weekly_title.fill(self.store.root, sunday, values, by=by, source=source, approved_by=approved_by, note=note)
        return self.title_report(sunday)

    def authorized_voices(self) -> list[dict]:
        registry = json.loads((ROOT / "config" / "speaker-voice-registry.json").read_text(encoding="utf-8"))
        return [speaker for speaker in registry["speakers"] if speaker["authorization"]["status"] == "authorized"
                and "multilingual_dubbing" in speaker["authorization"]["purposes"]]

    def available_voices(self, backend: str) -> tuple[list[dict], dict]:
        """Use the renderer's resolver, keeping model hashes out of the reviewer-facing options."""
        options, profiles = [], {}
        for speaker in self.authorized_voices():
            sha = speaker["checkpoint"]["checkpointSha256"]
            if self.checkpoint_dir(sha, backend) is not None:
                profiles[speaker["speakerId"]] = voice_profile(speaker, backend)
            options.append({"value": speaker["speakerId"], "label": speaker["displayName"],
                            "locales": [c["targetLocale"] for c in speaker["localeCapabilities"] if c.get("status") == "human_reviewed"],
                            "checkpointReady": speaker["speakerId"] in profiles})
        return options, profiles

    def speaker_options(self) -> list[dict]:
        return self.available_voices(self.tts_runtime())[0]

    def kickoff_bindings(self, record: dict, *, legacy: bool = False) -> dict:
        """What a kickoff decision is about: this media file and the choices the page offered. Only those
        parts of the configuration are hashed: a decision is not about the rest of the file (2026-11-25: a
        deployment that changed another setting made a reviewer's submitted approval stale)."""
        backend = "torch" if legacy else self.tts_runtime()
        speakers, profiles = self.available_voices(backend)
        offered = {"defaults": self.config["defaults"], "titleRow": self.title_row(record["sunday"]), "speakers": speakers}
        if not legacy:
            offered["tts"] = {"backend": backend, "profiles": profiles}
        return {"sourceMediaSha256": record["source"]["sha256"], "defaultsConfigSha256": json_sha(offered)}

    def stage_gate_decisions(self, record: dict) -> str:
        source, defaults = record["source"], self.config["defaults"]
        row = self.title_row(record["sunday"])
        speakers = self.speaker_options()
        named = next((o["value"] for o in speakers if row and o["label"] == row["speaker"]), None)
        speaker_id = named or defaults["speakerId"]
        assets = self.source_run(record) / "review" / "decisions"
        (assets / "window").mkdir(parents=True, exist_ok=True)
        wav, duration = self.source_run(record) / "source" / "source.wav", source["durationSeconds"]
        for name, start in (("head", 0.0), ("tail", max(0.0, duration - 15.0))):
            clip = assets / "window" / f"{name}.mp3"
            if not clip.is_file():
                self.step(record, f"ffmpeg {name}", ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-t", "15", "-i", str(wav),
                                                    "-ac", "1", "-b:a", "64k", str(clip)])
        minutes = round(duration * 1.28 / 60)
        # The week's reading starts as what the title table says, so the scripture marks do not wait for
        # this page; what the reviewer declares here replaces it (apply_kickoff).
        offered = l1_scripture.read_passages([row["scripture"]] if row and row.get("scripture") else [])
        if (record.get("scripture") or {}).get("source") != "kickoff_page":
            record["scripture"] = {"passages": offered["understood"], "source": "title_table" if offered["understood"] else "none"}
        granted = self.config["authorizations"]["sourceAutoStart"]["grantedAt"]
        data = {
            "source": {"fileName": source["name"], "sizeBytes": source["sizeBytes"], "durationSeconds": duration,
                       "video": "source/episode.mp4" if (self.source_run(record) / "source" / "episode.mp4").is_file() else None,
                       "uploadedAt": source.get("uploadedAt"), "sha256": source["sha256"], "fileUrl": source.get("url"),
                       "attribution": self.config["source"]["attribution"],
                       "authorization": T(f"默认配置里的来源自动开工授权（{granted} 用户决定）", f"The source auto-start authorization in the default configuration (the owner's decision of {granted})")},
            "choices": [
                {"key": "form", "label": T("形态", "Format"), "multi": False, "value": defaults["form"],
                 "options": [{"value": "full", "label": T("整期", "Full sermon")},
                             {"value": "clip", "label": T("10 分钟片段", "10-minute clip"),
                              "help": T("片段目前不能自动处理，选它会停下来等人工处理。", "Clips can't be processed automatically yet; choosing this pauses for manual work.")}]},
                {"key": "locales", "label": T("语言", "Languages"), "multi": True, "value": defaults["locales"],
                 "options": [{"value": code, "label": locale_name(code)} for code in ("zh-Hans", "ko", "es")]},
                {"key": "sync", "label": T("同步", "Sync"), "multi": False, "value": "synced" if defaults["sync"] else "independent", "options": [
                    {"value": "synced", "label": T("跟视频同步", "Synced to the video"),
                     "help": T("每句放在英文的时间点上。放不下时先去静音，再逐句加速到 1.15 倍以内，最后才做最小删字。",
                               "Each sentence is placed at the time of its English original. When it does not fit, silences are trimmed first, then the "
                               "sentence is sped up to at most 1.15×, and only as a last resort are a few words cut.")},
                    {"value": "independent", "label": T("独立音轨", "Stand-alone audio"),
                     "help": T("自然语速，不精简；配音比原片长，不跟画面。", "Natural pace with nothing condensed; the dub runs longer than the original and does not follow the picture.")}]},
                {"key": "publish", "label": T("发布", "Publishing"), "multi": False, "value": defaults["publish"], "options": [
                    {"value": "production_page", "label": T("正式页", "Public page"),
                     "help": T("以 human_reviewed 发布：每条整轨都需要有人听完，并审过译文。", "Published as human_reviewed: someone has to listen to every full track and review its translation.")},
                    {"value": "dev_review", "label": T("只出 Dev 审核", "Dev review only")}, {"value": "none", "label": T("不出页面", "No page")}]},
                {"key": "speakerId", "label": T("讲员", "Speaker"), "multi": False, "value": speaker_id, "options": speakers,
                 "evidence": (T(f"标题表这一周登记的讲员是 {row['speaker']}。", f"The title table lists {row['speaker']} as this week's speaker.") if named
                              else T("标题表没有登记这一周的讲员，先按默认值；请听开头 15 秒确认。", "The title table has no speaker for this week, so the default is used; please listen to the first 15 seconds to confirm."))}],
            "title": {"basis": row.get("basis", "title_table") if row else "missing", "week": row["week"] if row else None,
                      "english": row["english"] if row else None, "scripture": row["scripture"] if row else None,
                      "series": {"zh-Hans": row["series"]} if row and row["series"] else {}, "format": "title_only",
                      "titles": row["titles"] if row else {}},
            "passages": {"basis": "title_table" if offered["understood"] else "unparsed" if offered["unparsed"] else "missing",
                         "value": offered["understood"], "unparsed": offered["unparsed"], "chapters": offered["chapters"],
                         "detect": self.scripture_enabled(), "books": l1_scripture.book_table()},
            "window": {"start": 0.0, "end": duration, "mediaDuration": duration, "head": "window/head.mp3", "tail": "window/tail.mp3"},
            "deliverables": [{"n": n + 1, "label": label, "deliver": True, "reason": None} for n, label in enumerate(DELIVERABLES)],
            "plan": [{"label": T("英文表", "English transcript"), "when": T("转写和拆句完成后", "once transcription and sentence splitting are done"),
                      "effort": T("审 10–20 分钟", "10–20 minutes to review")},
                     {"label": T("每种语言的整轨", "The full track in each language"), "when": T("英文表批准后逐条配好", "one at a time after the English transcript is approved"),
                      "effort": T(f"每条整轨约 {minutes} 分钟，只跟标记约 {max(10, minutes // 2)} 分钟",
                                  f"about {minutes} minutes for a full track, about {max(10, minutes // 2)} minutes for the flagged sentences only")},
                     {"label": T("发布授权", "Publish authorization"), "when": T("每条音轨都有结论之后", "once every track has a decision"), "effort": T("约 5 分钟", "about 5 minutes")},
                     {"label": T("发布后确认", "After-publish check"), "when": T("发布之后", "after publishing"), "effort": T("约 10 分钟", "about 10 minutes")}]}
        titled = bool(row) and all((row["titles"].get(locale) or "").strip() for locale in defaults["locales"])
        summary = T("整期 · 三语 · 同步 · 正式页" + ("" if titled else " · 讲题待补"),
                    "Full sermon · three languages · synced · public page" + ("" if titled else " · sermon title to be filled in"))
        events, index = self.review_events_for("decisions"), None
        if events:
            # Each answer is kept under a key that holds what the page offered: when the title table or a
            # default changes, the other answers stay and only that one is asked again.
            offered = review_events.kickoff_offers(data)
            index = review_events.fields_table(data, offered, review_events.EventStore(self.store).indexes(record["production"], "l0.decisions"))
        gate = self.store.open_gate(record["production"], gate_id="l0.decisions", kind="decisions", title=T("开工确认", "Kickoff decisions"), summary=summary,
                                    bindings=self.kickoff_bindings(record), data=data, assets_root=assets, events=events, index=index)
        record["episode"].update(title=(row or {}).get("titles", {}).get("zh-Hans"),
                                 speaker=next((o["label"] for o in speakers if o["value"] == speaker_id), speaker_id))
        self.notice(record, "gate.opened", kind="decisions", gate_id="l0.decisions", revision=gate["revision"],     # each version is announced
                    summary="默认值已填好：" + summary + ("" if titled else "；讲题可以现在填，也可以在发布前补，不影响转写、翻译和配音"))
        return "done"

    def stage_l1_prompt(self, record: dict) -> str:
        layer1 = self.source_run(record) / "layer1"
        layer1.mkdir(parents=True, exist_ok=True)
        if uses_gemini(record):
            return "done"     # pure audio request; vocabulary is part of the frozen settings
        row = self.title_row(record["sunday"])
        prompt = self.config["transcription"]["basePrompt"]
        if row:
            prompt += f' Episode: "{row["english"]}".'
        (layer1 / "prompt.txt").write_text(prompt + "\n", encoding="utf-8")
        return "done"

    def budget(self, record: dict) -> Budget:
        return Budget(self.work_root, self.config["budget"]["weeklyCapUsd"], self.today())

    def text_pass(self, layer1: Path) -> dict:
        """The text pass's files and model; a run started before 2026-12-08 keeps the files it already has."""
        chunks, text = (layer1 / name for name in TEXT_PASS)
        legacy = [layer1 / name for name in LEGACY_TEXT_PASS[:2]]
        if not chunks.is_file() and all(path.is_file() for path in legacy):
            return {"chunks": legacy[0], "text": legacy[1], "model": LEGACY_TEXT_PASS[2]}
        records = read_json(chunks, []) or []
        models = sorted({str(row.get("model")) for row in records if row.get("model")})
        return {"chunks": chunks, "text": text, "model": "/".join(models) or self.config["transcription"]["textModel"]}

    def reference_raw(self, layer1: Path) -> Path:
        """The recognizer whose word times place the text and whose reading is the cross-check."""
        return layer1 / ("raw-cohere.json" if self.timeline_backend() == "cohere" else "raw-whisper.json")

    def stage_l1_transcribe(self, record: dict) -> str:
        layer1 = self.source_run(record) / "layer1"
        if uses_gemini(record):
            return self.transcribe_gemini(record)
        backend = self.timeline_backend()
        files = self.text_pass(layer1)
        # Cohere replaces the paid whisper-1 timing pass: its local words are made first (free), so the
        # paid text pass can cut its chunks at Cohere's pauses and knows how many words to expect.
        outputs = [files["chunks"], files["text"]]
        if backend != "cohere":
            outputs += [layer1 / "raw-whisper.json", layer1 / "words.json"]
        if all(path.is_file() for path in outputs):
            return "done"
        if backend == "cohere":
            self.cohere_words(record)
        budget, limits = self.budget(record), self.config["transcription"]
        minutes = record["source"]["durationSeconds"] / 60
        rates = limits["estimatedUsdPerAudioMinute"]
        usage_path = layer1 / "transcribe-usage.json"
        before = read_json(usage_path, {"models": {}})["models"]
        cost = lambda usage: sum(rates.get(model, 0.0) * row["audioSeconds"] / 60 for model, row in usage.items())
        timing_rate = 0.0 if backend == "cohere" else rates[limits["timingModel"]]
        estimate = minutes * (timing_rate + rates[limits["textModel"]] * limits["textMaxAttempts"])
        entry = budget.reserve(record["production"], "l1.transcribe", estimate)
        length = clock_text(record["source"]["durationSeconds"])
        passes = T("一遍文字", "one text pass") if backend == "cohere" else T("两遍", "two passes")
        self.worker(record, T("英文转写", "English transcription"), T(f"{length} 的音频，{passes}", f"{length.en} of audio, {passes.en}"))
        env_file = Path(self.local.get("envFile") or self.work_root / ".env.openai")
        command = [self.python, str(ROOT / "tools" / "ops" / "run_with_openai_environment.py"), "--environment", limits["environment"],
                   "--env-file", str(env_file), "--",
                   self.python, str(EXP / "l1_transcribe.py"), "--audio", str(self.source_run(record) / "source" / "sermon-upload.mp3"),
                   "--out", str(layer1), "--prompt-file", str(layer1 / "prompt.txt"), "--timing-model", limits["timingModel"],
                   "--text-model", limits["textModel"], "--chunk-seconds", str(limits["chunkSeconds"]), "--max-attempts", str(limits["textMaxAttempts"])]
        if backend == "cohere":
            command += ["--pass", "text", "--reference-raw", str(self.reference_raw(layer1))]
        try:
            self.step(record, "英文转写", command, cwd=self.work_root)
        except StageError as exc:
            budget.close(entry, "unknown")
            raise StageError("unknown_outcome", exc.message, event="paid.unknown_outcome", stageName="英文转写") from exc
        budget.close(entry, "settled", cost(read_json(usage_path, {"models": {}})["models"]) - cost(before))
        if not all(path.is_file() for path in [layer1 / name for name in TEXT_PASS] + outputs[2:]):
            raise StageError("process", "转写结束了但缺少输出文件", stageName="英文转写")
        return "done"

    def transcribe_gemini(self, record: dict) -> str:
        from tongxing_production.source import gemini_transport

        settings = self.transcription_settings(record).get("gemini")
        if settings and settings.get("fromSaturday") and self.today() < dt.date.fromisoformat(record["saturday"]):
            raise StageError("config", "尚未到本期授权的周六，未上传音频")
        env = self.local.get("geminiEnvFile")
        if not env or json_sha(settings) != record["geminiSettingsSha256"]:
            raise StageError("config", "缺少 local.json 的 geminiEnvFile 或本期 Gemini 设置已改变")
        run = self.source_run(record)
        _, source = gemini_source(record)
        if (not (run / "source" / "episode.mp4").is_file() or not (run / "source" / "source.wav").is_file()
                or sha256_file(run / "source" / "episode.mp4") != source["mediaSha256"]
                or sha256_file(run / "source" / "source.wav") != record.get("geminiWavSha256")):
            raise StageError("identity", "来源文件在转写前已改变")
        self.worker(record, T("Gemini 英文转写", "Gemini transcription"),
                    T("一次请求获取逐字稿及词时间", "One request for the transcript and word times"))
        # The download can outlive a change to the standing permission.
        if settings.get("fromSaturday") and self.local_path:
            current = read_json(self.local_path, {})
            if (current.get("weeklyGeminiDefault") != self.local.get("weeklyGeminiDefault")
                    or current.get("geminiEnvFile") != env or current.get("workRoot") != self.local.get("workRoot")):
                raise StageError("config", "Google 周更授权已更改，未上传音频")
        try:
            gemini_transport.transcribe(
                wav=run / "source" / "source.wav", out=run / "layer1", source=source, settings=settings,
                env_file=Path(env).expanduser(), budget_dir=self.gemini_budget(record))
        except gemini_transport.GeminiError as exc:
            event = "paid.unknown_outcome" if exc.kind == "unknown_outcome" else "stage.failed"
            raise StageError(exc.kind, str(exc), event=event, stageName="Gemini 英文转写") from exc
        receipt = run / "layer1" / "gemini.receipt.json"
        if not receipt.is_file():
            raise StageError("identity", "Gemini 没有留下可核实的转写收据")
        record["geminiReceiptSha256"] = sha256_file(receipt)
        return "done"

    def reconcile_gemini(self, record: dict, *, charged: bool, entry_id: str | None = None) -> int:
        from tongxing_production.source import gemini_transport

        intent = read_json(self.source_run(record) / "layer1" / "gemini.request.json", {})
        digest = intent.pop("requestSha256", None)
        if (digest != json_sha(intent) or intent.get("source") != gemini_source(record)[1]
                or intent.get("audioSha256") != record.get("geminiWavSha256")
                or not intent.get("projectAlias") or (entry_id is not None and entry_id != digest)):
            raise ValueError("无法核实这一期的 Gemini 请求身份，未对账")
        try:
            gemini_transport.reconcile(budget_dir=self.gemini_budget(record), project_alias=intent["projectAlias"],
                                       request_sha256=digest, charged=charged)
        except gemini_transport.GeminiError as exc:
            raise ValueError(str(exc)) from exc
        return 1

    def check_gemini(self, record: dict, manifest: dict, *, review_only: bool = False) -> None:
        """Refuse experiment imports, changed source bytes and stale transcription evidence."""
        from tongxing_production.source.gemini_layer1 import validate_response_binding

        run = self.source_run(record)
        layer1 = run / "layer1"
        url, source = gemini_source(record)
        try:
            if not review_only and manifest["input"]["gemini"].get("zeroDurationRepeatWordId"):
                raise StageError("stale", T(
                    "重复词缺少有效时长。请先人工核对原声并定位，未解决前不能批准。",
                    "An untimed repeat needs manual audio review and timing before approval."))
            text = validate_response_binding(manifest, layer1 / "gemini.raw.json",
                                             require_timed_words=not review_only)
            meta = manifest["input"]["gemini"]
            receipt = layer1 / "gemini.receipt.json"
            proof = read_json(receipt)
            if (proof["schemaVersion"] != "gemini-transcribe-receipt-v1" or meta.get("replay") is not False
                    or proof["source"] != source or manifest["input"]["sourceUrl"] != url
                    or any(source[k] != manifest["input"][k] for k in ("sourceId", "date", "mediaSha256"))
                    or any(source[k] != meta[k] for k in ("windowStart", "windowEnd"))
                    or manifest["input"]["mediaDurationSeconds"] != source["windowEnd"]
                    or meta["receiptSha256"] != record["geminiReceiptSha256"]
                    or meta["receiptSha256"] != sha256_file(receipt)
                    or any(meta[k] != proof[k] for k in ("model", "modelVersion", "requestSha256", "responseSha256", "audioSha256"))
                    or meta["audioSha256"] != record["geminiWavSha256"]
                    or meta["audioSha256"] != sha256_file(run / "source" / "source.wav")
                    or (layer1 / "raw-gemini.txt").read_bytes() != (text + "\n").encode()
                    or sha256_file(layer1 / "raw-gemini.txt") != record["geminiTextSha256"]):
                raise ValueError("identity mismatch")
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise StageError("identity", "Gemini 句表、来源或转写证据与本期不符") from exc

    def timeline_backend(self) -> str:
        backend = str(self.config["transcription"].get("timelineBackend") or "cohere")
        if backend not in ("cohere", "whisperx", "whisper-1"):
            raise StageError("config", f"未知的 transcription.timelineBackend: {backend}", stageName="对齐")
        return backend

    def text_base(self) -> str:
        """Which pass is the English text: gpt-transcribe, force-aligned locally (default), or the timing pass's own text."""
        base = str(self.config["transcription"].get("textBase") or "gpt-transcribe")
        if base not in ("gpt-transcribe", "timing-pass"):
            raise StageError("config", f"未知的 transcription.textBase: {base}", stageName="拆句")
        if base == "gpt-transcribe" and self.timeline_backend() == "whisper-1":
            raise StageError("config", "gpt-transcribe 底稿要在本地强制对齐：timelineBackend 用 cohere 或 whisperx，或把 textBase 设为 timing-pass",
                             stageName="拆句")
        return base

    def aligner(self) -> dict:
        """The local aligner of this backend: its runtime, adapter and device (local.json or the environment)."""
        name = self.timeline_backend()
        key, env, adapter, device_key, device = ALIGNERS[name]
        runtime = self.local.get(key) or os.environ.get(env)
        if not runtime or not Path(runtime).is_file():
            raise StageError("config", f"{name} runtime 未配置：在 local.json 写 {key}，或设 {env}", stageName="对齐")
        return {"name": name, "runtime": str(runtime), "adapter": ROOT / "tools" / "ops" / adapter,
                "device": str(self.local.get(device_key) or device)}

    def align(self, record: dict, raw: Path, out: Path, words_out: Path, prefix: str) -> None:
        """Force-align the text of a whisper-shaped raw file (l1_whisperx.py) with this backend's aligner."""
        aligner = self.aligner()
        command = [self.python, str(EXP / "l1_whisperx.py"), "--raw-whisper", str(raw),
                   "--audio", str(self.source_run(record) / "source" / "source.wav"), "--out", str(out), "--words-out", str(words_out),
                   "--runtime-python", aligner["runtime"], "--adapter", str(aligner["adapter"]), "--aligner", aligner["name"],
                   "--device", aligner["device"], "--evidence-prefix", prefix]
        self.step(record, "强制对齐", command, cwd=self.work_root)
        if not out.is_file():
            raise StageError("process", "对齐结束了但缺少输出文件", stageName="强制对齐")

    def cohere_words(self, record: dict) -> None:
        """Local Cohere recognition: raw-cohere.json (word times, segments, its own reading) and words.json."""
        layer1 = self.source_run(record) / "layer1"
        output = layer1 / "raw-cohere.json"
        if output.is_file():
            return
        runtime = self.local.get("coherePython") or os.environ.get("COHERE_PYTHON")
        if not runtime or not Path(runtime).is_file():
            raise StageError("config", "Cohere runtime 未配置：在 local.json 写 coherePython，或设 COHERE_PYTHON",
                             stageName="Cohere 词时间")
        device = str(self.local.get("cohereDevice") or "mps")
        self.worker(record, T("Cohere 词时间", "Cohere word timing"),
                    T("本地转写并给出词级时间，替代付费 whisper-1", "local transcription and word times, replacing the paid whisper-1 pass"))
        command = [self.python, str(EXP / "l1_cohere.py"),
                   "--audio", str(self.source_run(record) / "source" / "source.wav"), "--out", str(output),
                   "--words-out", str(layer1 / "words.json"),
                   "--runtime-python", str(runtime), "--device", device]
        self.step(record, "Cohere 词时间", command, cwd=self.work_root)
        if not output.is_file() or not (layer1 / "words.json").is_file():
            raise StageError("process", "Cohere 结束了但缺少输出文件", stageName="Cohere 词时间")

    def stage_l1_whisperx(self, record: dict) -> str:
        """Build the word timeline locally before the English review.

        cohere (default): the local Cohere pass (normally already made before the text pass) gives the
        reference word times; the text itself is aligned when the sentence table is built.
        whisperx: with the gpt-transcribe base the text is aligned when the table is built, so this stage
        has nothing to do; with the timing-pass base it aligns the whisper-1 timing segments (older path).
        """
        if uses_gemini(record):
            return "done"
        backend = self.timeline_backend()
        if backend not in ("cohere", "whisperx"):
            return "done"
        if record.get("stages", {}).get("l1.anchor", {}).get("state") == "done":
            # A production created before this stage existed already has an approved
            # L1 table. Never replace that table while resuming an old run.
            return "done"
        if backend == "cohere":
            self.cohere_words(record)
            return "done"
        layer1 = self.source_run(record) / "layer1"
        output = layer1 / "raw-whisperx.json"
        if output.is_file() or self.text_base() == "gpt-transcribe":
            return "done"
        self.worker(record, T("WhisperX 对齐", "WhisperX alignment"), T("用批准文本前的词级时间替换 whisper-1", "replacing the whisper-1 word timings before the text is approved"))
        self.align(record, layer1 / "raw-whisper.json", output, layer1 / "words.json", "whisperx")
        if not (layer1 / "words.json").is_file():
            raise StageError("process", "WhisperX 结束了但缺少输出文件", stageName="WhisperX 对齐")
        return "done"

    def sync_words(self, manifest_path: Path, words_path: Path) -> None:
        manifest = read_json(manifest_path)
        words = [{"text": word["text"], "start": word["start"], "end": word["end"]}
                 for unit in manifest["sourceUnits"] for word in unit["words"]]
        review_gates.write_json(words_path, words)

    def crosscheck_args(self, layer1: Path, manifest: dict | None = None) -> list[str]:
        """What a table's per-unit cross-check reads: the recognizer for a text base, the text pass otherwise."""
        if "gemini" in (manifest or {}).get("input", {}):
            return []
        text_based = bool((manifest or {}).get("input", {}).get("textBase")) if manifest is not None else self.text_base() == "gpt-transcribe"
        if text_based:
            return ["--crosscheck-raw", str(self.reference_raw(layer1))]
        return ["--text-chunks", str(self.text_pass(layer1)["chunks"])]

    def build_candidate(self, record: dict) -> dict:
        run, source = self.source_run(record), record["source"]
        layer1, candidate = run / "layer1", run / "layer1" / "candidate"
        if uses_gemini(record):
            from tongxing_production.source.gemini_layer1 import build_candidate

            url, _ = gemini_source(record)
            try:
                return build_candidate(wav=run / "source" / "source.wav", raw=layer1 / "gemini.raw.json",
                                       receipt=layer1 / "gemini.receipt.json", out=candidate, source_url=url)
            except (OSError, KeyError, ValueError, TypeError) as exc:
                raise StageError("process", f"Gemini 句表构建失败：{exc}", stageName="拆句") from exc
        backend = self.timeline_backend()
        command = [self.python, str(EXP / "l1_anchor.py"), "build",
                   "--media-sha256", source["sha256"], "--media-duration", repr(source["durationSeconds"]), "--out", str(candidate),
                   "--source-url", self.config["source"]["folderUrl"], "--date", record["sunday"],
                   "--speaker-source", "single speaker; identity confirmed by the reviewer on the kickoff page; no diarization pass"]
        if self.text_base() == "gpt-transcribe":
            # DEV-L1-005/006: the gpt-transcribe text, force-aligned with context windows, cut on the aligned times
            text_base, aligned = layer1 / "raw-text-base.json", layer1 / "raw-aligned.json"
            self.step(record, "文本底稿", [self.python, str(EXP / "l1_anchor.py"), "base", "--reference", str(self.reference_raw(layer1)),
                                       "--text-chunks", str(self.text_pass(layer1)["chunks"]), "--duration", repr(source["durationSeconds"]),
                                       "--out", str(text_base)])
            done = read_json(aligned)
            if not done or done.get("textBase") != read_json(text_base)["textBase"]:      # the same base is aligned once
                self.worker(record, T("强制对齐", "Forced alignment"), T("把 gpt-transcribe 文本对齐到原声", "aligning the gpt-transcribe text to the audio"))
                self.align(record, text_base, aligned, layer1 / "words.json", "raw-aligned")
            label = {"cohere": "Cohere Transcribe 2", "whisperx": "WhisperX wav2vec2"}[backend]
            command += ["--raw", str(aligned), "--timing-source", "raw-aligned.json",
                        "--timing-basis", f"{label} forced alignment of the gpt-transcribe text (local, context windows)",
                        "--crosscheck-raw", str(self.reference_raw(layer1))]
        else:
            raw = layer1 / {"cohere": "raw-cohere.json", "whisperx": "raw-whisperx.json"}.get(backend, "raw-whisper.json")
            command += ["--raw", str(raw), "--text-chunks", str(self.text_pass(layer1)["chunks"])]
            if backend == "cohere":
                command += ["--timing-basis", "Cohere Transcribe 2 word timestamps (local, no whisper-1 pass)",
                            "--timing-source", "raw-cohere.json"]
            elif backend == "whisperx":
                command += ["--timing-basis", "WhisperX wav2vec2 forced alignment of the whisper-1 timing-pass segments",
                            "--timing-source", "raw-whisperx.json"]
        if (layer1 / "english-fixes.json").is_file():
            command += ["--fixes", str(layer1 / "english-fixes.json")]
        return json.loads(self.step(record, "拆句", command).strip().splitlines()[-1])

    def stage_l1_anchor(self, record: dict) -> str:
        run = self.source_run(record)
        # Rebuild from the immutable response after interruption, even if some derived files exist.
        if uses_gemini(record) or not (run / "layer1" / "candidate" / "anchor-manifest.json").is_file():
            self.worker(record, T("拆句", "Splitting into sentences"), T("按词时间切成句子", "cutting sentences at the word timings"))
            self.build_candidate(record)
        if uses_gemini(record):
            record["geminiTextSha256"] = sha256_file(run / "layer1" / "raw-gemini.txt")
            self.check_gemini(record, read_json(run / "layer1" / "candidate" / "anchor-manifest.json"),
                              review_only=True)
        # the table's words are the timeline from here on (aligned text, or the timing pass)
        self.sync_words(run / "layer1" / "candidate" / "anchor-manifest.json", run / "layer1" / "words.json")
        return "done"

    def timeline_notes(self, layer1: Path, manifest: dict) -> dict:
        """How the words and the text of this table were made, for the review page and the package (zh, en)."""
        if "gemini" in manifest["input"]:
            return l1_review_rows.GEMINI_NOTES
        backend, model = self.timeline_backend(), self.text_pass(layer1)["model"]
        timing = RECOGNIZERS[backend]
        if (manifest.get("input") or {}).get("textBase"):
            reference = RECOGNIZERS["cohere" if backend == "cohere" else "whisper-1"]
            zh = (f"{model} 文本为底稿，{timing[0]} 对底稿强制对齐（带上下文窗口）给出词级时间；"
                  f"{reference[0]} 识别只作第二遍文字核对；不是 MFA 音素对齐。")
            en = (f"{model} gives the text; {timing[1]} forced alignment of that text (with context windows) gives the word timings; "
                  f"{reference[1]} recognition checks the text in a second pass; this is not MFA alignment")
        else:
            zh = f"{timing[0]} 提供词级时间与文本，{model} 做第二遍文字核对；不是 MFA 音素对齐。"
            en = f"{timing[1]} gives the word timings and the text, and {model} checks the text in a second pass; this is not MFA alignment"
        return {"zh": zh, "en": en}

    def scripture_enabled(self) -> bool:
        return bool((self.config.get("scripture") or {}).get("detect", True))

    def declared_passages(self, record: dict) -> list[str]:
        """The week's reading as declared so far: the reviewer's from the kickoff page, else the title table's."""
        return list((record.get("scripture") or {}).get("passages") or [])

    def stage_l1_scripture(self, record: dict) -> str:
        """Mark scripture readings in the candidate table (machine evidence; text and times unchanged)."""
        candidate = self.source_run(record) / "layer1" / "candidate"
        out = candidate / "scripture.json"
        if not self.scripture_enabled():
            out.unlink(missing_ok=True)
            return "done"
        self.worker(record, T("读经标记", "Marking Scripture readings"), T("找直接读经的句子，对到节", "finding sentences read straight from Scripture and matching them to verses"))
        command = [self.python, str(EXP / "l1_scripture.py"), "--manifest", str(candidate / "anchor-manifest.json"), "--out", str(out)]
        for passage in self.declared_passages(record):
            command += ["--passage", passage]
        self.step(record, "读经标记", command)
        return "done"

    def english_bindings(self, record: dict, manifest: dict) -> dict:
        """What an English decision is bound to: the table, the media and, when marked, the scripture spans."""
        bindings = {"anchorManifestJsonSha256": json_sha(manifest), "sourceMediaSha256": record["source"]["sha256"]}
        if uses_gemini(record):
            bindings["reviewRowsSha256"] = sha256_file(self.source_run(record) / "review" / "english" / "rows.json")
        scripture = read_json(self.source_run(record) / "layer1" / "candidate" / "scripture.json")
        if scripture is not None:
            bindings["scriptureJsonSha256"] = json_sha(scripture)
        return bindings

    def stage_l1_rows(self, record: dict) -> str:
        run = self.source_run(record)
        candidate, out = run / "layer1" / "candidate", run / "review" / "english"
        self.worker(record, T("准备英文审核页", "Preparing the English review page"), T("切每句的原声", "cutting the original audio for each sentence"))
        manifest = read_json(candidate / "anchor-manifest.json")
        if uses_gemini(record):
            from tongxing_production.source.gemini_layer1 import boundary_hints
            self.check_gemini(record, manifest, review_only=True)
            if read_json(candidate / "english-boundaries.json") != boundary_hints(manifest):
                raise StageError("identity", "句界提示与 Gemini 句表不符")
        notes = self.timeline_notes(run / "layer1", manifest)
        command = [self.python, str(EXP / "l1_review_rows.py"), "--manifest", str(candidate / "anchor-manifest.json"),
                   "--audio", str(run / "source" / "source.wav"), "--out", str(out), "--file-name", record["source"]["name"],
                   "--reviewer-edits", str(candidate / "english-edits-applied.json"),
                   "--transcription", notes["zh"], "--transcription-en", notes["en"]]
        if not uses_gemini(record):
            command += ["--crosscheck", str(candidate / "english-crosscheck.json"),
                        "--fixes-applied", str(candidate / "english-fixes-applied.json")]
        for name, flag in (("english-boundaries.json", "--boundaries"), ("english-realign.json", "--realign")):
            if (candidate / name).is_file():
                command += [flag, str(candidate / name)]
        if (candidate / "scripture.json").is_file():
            command += ["--scripture", str(candidate / "scripture.json")]
            if (run / "layer1" / "scripture-carry.json").is_file():
                command += ["--scripture-carry", str(run / "layer1" / "scripture-carry.json")]
        self.step(record, "英文审核数据", command)
        if uses_gemini(record):
            record["geminiRows"] = {"anchor": json_sha(manifest), "rows": sha256_file(out / "rows.json")}
        return "done"

    def review_events_for(self, kind: str) -> dict | None:
        """Whether steps of this kind save each reviewer's actions as they happen, and under which policy
        (config review.events; docs/design/multi-reviewer-review-events.zh.md)."""
        settings = (self.config.get("review") or {}).get("events") or {}
        if kind not in (settings.get("kinds") or []):
            return None
        return {"enabled": True, "policy": dict(settings.get("policy") or {})}

    def stage_gate_english(self, record: dict) -> str:
        run = self.source_run(record)
        manifest = read_json(run / "layer1" / "candidate" / "anchor-manifest.json")
        if uses_gemini(record) and record.get("geminiRows") != {
                "anchor": json_sha(manifest), "rows": sha256_file(run / "review" / "english" / "rows.json")}:
            raise StageError("identity", "当前 Gemini 句表与英文审核页内容不符")
        data = read_json(run / "review" / "english" / "rows.json")
        data["video"] = "source/episode.mp4" if (run / "source" / "episode.mp4").is_file() else None
        flagged = sum(1 for row in data["rows"] if row["flags"])
        events, index = self.review_events_for("english"), None
        if events:
            # content keys, computed here and nowhere else; and what each new sentence came from
            # A table that was aligned again after an edit has every sentence timed anew. An edge that moved
            # less than what the alignment itself calls "moved" is the same edge: the sentence keeps its key.
            before = review_events.EventStore(self.store).indexes(record["production"], "l1.english-review")
            index = review_events.english_table(data, manifest, read_json(run / "layer1" / "candidate" / "scripture.json"),
                                                record["source"]["sha256"], earlier=before[-1] if before else None,
                                                tolerance_ms=0 if uses_gemini(record) else int(round(float(self.config["transcription"].get("realignReviewSeconds", 0.3)) * 1000)))
            review_events.prepare_revision(self.store, record["production"], "l1.english-review", "english", data, index)
        gate = self.store.open_gate(record["production"], gate_id="l1.english-review", kind="english", title=T("英文表批准", "English transcript approval"),
                                    bindings=self.english_bindings(record, manifest), events=events, index=index,
                                    data=data, assets_root=run / "review" / "english", summary=T(f"{len(data['rows'])} 句 · {flagged} 句有标记", f"{len(data['rows'])} sentences · {flagged} flagged"))
        self.notice(record, "gate.opened", kind="english", gate_id="l1.english-review", revision=gate["revision"],
                    units=len(data["rows"]), flagged=flagged, minutes=max(10, min(30, round(flagged * 0.3))))
        self.worker(record, T("等待审核", "Waiting for review"), T("开工确认和英文表", "kickoff decisions and the English transcript"), state=T("等待", "Waiting"))
        return "done"

    def stage_wait_review(self, record: dict) -> str:
        return self.wait_for(record, ["l0.decisions", "l1.english-review"])

    def wait_for(self, record: dict, gate_ids: list[str]) -> str:
        """Done when every named step has an applied approval; otherwise remind once per step and wait."""
        gates = {gate["gateId"]: gate for gate in self.store.gates(record["production"])}
        waiting = [gates[gate_id] for gate_id in gate_ids if gate_id in gates and gates[gate_id]["state"] != "applied"]
        if not waiting and all(gate_id in gates for gate_id in gate_ids):
            return "done"
        now = dt.datetime.now(dt.timezone.utc)
        for gate in waiting:
            if gate["state"] != "open" or not gate.get("openedAt"):
                continue
            opened = dt.datetime.fromisoformat(gate["openedAt"])
            key = gate["gateId"] if gate["revision"] == 1 else f"{gate['gateId']}#r{gate['revision']}"      # a new version waits anew
            sent, last_at = reminder_record(record.setdefault("reminders", {}).get(key))
            if notices.reminder_due(gate["kind"], opened, now, sent,
                                    last_sent_at=dt.datetime.fromisoformat(last_at) if last_at else None):
                waited = int((now - opened).total_seconds() // 60)
                self.notice(record, "gate.reminder", kind=gate["kind"], gate_id=gate["gateId"], locale=gate.get("locale"),
                            once=f"reminder:{gate['gateId']}:{gate['revision']}:{sent + 1}",   # every half hour is a new reply
                            waited=f"{waited} 分钟" if waited < 120 else f"{waited // 60} 小时")
                record["reminders"][key] = {"count": sent + 1, "lastAt": now.isoformat(timespec="seconds")}
        reworking = [gate["title"] for gate in waiting if gate["state"] in ("changes_requested", "stale")]
        self.worker(record, T("等修改后重出", "Waiting for the revised version") if reworking and len(reworking) == len(waiting) else T("等待审核", "Waiting for review"),
                    T("、".join(gate["title"] + (f"（{locale_name(gate['locale'])}）" if gate.get("locale") else "") for gate in waiting),
                      ", ".join((gate.get("titleEn") or gate["title"]) + (f" ({locale_name(gate['locale']).en})" if gate.get("locale") else "") for gate in waiting)),
                    state=T("等待", "Waiting"))
        return "waiting"

    def check_gemini_handoff(self, record: dict, package: dict, kickoff: dict) -> None:
        """Verify both applied review decisions and every approved input before reusing a setup."""
        run, name = self.source_run(record), record["production"]
        layer1 = run / "layer1"
        try:
            if (record.get("rehearsal") or not package or not kickoff
                    or sha256_file(layer1 / "english-source.json") != record.get("geminiEnglishPackageSha256")
                    or package["status"] != "ready_for_translation" or package["translationEligible"] is not True
                    or package["review"]["humanApproval"] is not True or kickoff["humanApproval"] is not True
                    or kickoff["sourceMediaSha256"] != record["source"]["sha256"]):
                raise StageError("identity", "Gemini 人工批准缺失或英文包已改变，不能进入翻译")
            for gate_id, decision_id, path in (
                    ("l0.decisions", kickoff["decisionId"], self.store.production_dir(name) / "kickoff.json"),
                    ("l1.english-review", package["review"]["decision"]["decisionId"], layer1 / "english-approval-receipt.json")):
                outcome = self.store.outcome(name, gate_id, decision_id) or {}
                if outcome.get("outcome") != "applied" or outcome.get("receiptSha256") != sha256_file(path):
                    raise StageError("identity", "Gemini 所需的两项审核尚未生效或批准收据已改变")
            self.check_gemini(record, read_json(layer1 / "anchor-manifest.json"))
            if sha256_file(run / "source" / "episode.mp4") != record["source"]["sha256"] or any(
                    sha256_file(self.work_root / ref["path"]) != ref["sha256"] for ref in package["evidence"]):
                raise StageError("identity", "Gemini 英文包证据已改变")
        except (KeyError, OSError, ValueError, TypeError) as exc:
            raise StageError("identity", "Gemini 英文包证据缺失") from exc

    def stage_handoff(self, record: dict) -> str:
        run = self.source_run(record)
        package = read_json(run / "layer1" / "english-source.json")
        kickoff = read_json(self.store.production_dir(record["production"]) / "kickoff.json")
        if not package or not kickoff:
            raise StageError("process", "审核已通过但缺少开工记录或英文包", stageName="交接")
        if uses_gemini(record) and not record.get("rehearsal"):
            self.check_gemini_handoff(record, package, kickoff)
        locales = kickoff["decisions"]["locales"]
        review_gates.write_json(self.store.production_dir(record["production"]) / "next-step.json", {
            "schemaVersion": "weekly-auto-next-step-v1", "rehearsal": bool(record.get("rehearsal")),
            "note": ("演练结束。这些文件没有人工批准，不能用于翻译或发布。" if record.get("rehearsal")
                     else "页面已发布，并经审核人在设备上确认。研读手册条目、统计目录和海报不在这条自动流程里，见 publish-intent.json。" if self.publishes(record)
                     else "三种语言的整轨已有听审结论。发布没有交给自动流程，按 runbook 第 10 步继续。" if self.to_tracks(record)
                     else "Layer 1 完成。翻译、配音和发布还没有自动化，按 runbook 继续。"),
            "through": self.through(record),
            "runs": {locale: str(self.locale_run(record, locale).relative_to(self.work_root)) for locale in locales} if self.to_tracks(record) else None,
            "verdict": (str(Path("artifacts") / "sentence-first-agent" / f"{record['production']}-review" / "human-review-verdict.json")
                        if self.to_tracks(record) else None),
            "englishSource": str((run / "layer1" / "english-source.json").relative_to(self.work_root)),
            "anchorManifest": str((run / "layer1" / "anchor-manifest.json").relative_to(self.work_root)),
            "media": str((run / "source" / "episode.mp4").relative_to(self.work_root)),
            "kickoff": kickoff["decisions"], "title": kickoff["title"],
            "sfaStart": {"locales": locales, "units": f"0:{len(package['units']) - 1}", "windowStart": 0.0,
                         "sync": kickoff["decisions"]["sync"] == "synced", "publish": kickoff["decisions"]["publish"] == "production_page"}})
        tracks, published = self.to_tracks(record), self.publishes(record)
        record["state"] = "rehearsal_complete" if record.get("rehearsal") else "published" if published else ("tracks_ready" if tracks else "layer1_ready")
        self.worker(record, T("已发布", "Published") if published else T("整轨听审完成", "Track reviews done") if tracks else T("Layer 1 完成", "Layer 1 done"),
                    T("演练结束", "Rehearsal finished") if record.get("rehearsal")
                    else T("页面已上线，并已在设备上确认", "The page is live and was confirmed on a device") if published
                    else (T("等待按 runbook 发布", "Waiting to be published by hand from the runbook") if tracks
                          else T("等待按 runbook 继续翻译", "Waiting for translation to continue by hand from the runbook")), state=T("空闲", "Idle"))
        if published:
            page = self.page(record)
            self.notice(record, "production.completed", once=f"completed:{page['pageId']}", title=page["title"],
                        wall=self.elapsed(record["createdAt"]), waiting="见运行报告")
        return "done"

    def elapsed(self, since: str) -> str:
        minutes = int((dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(since)).total_seconds() // 60)
        return f"{minutes // 60} 小时 {minutes % 60} 分"


    # ---- translation, dubbing and track review
    # The route's scripts find run directories, the render lock and credentials relative to the
    # checkout they are in, so from here on the code checkout must also hold the artifacts.
    def kickoff(self, record: dict) -> dict:
        return read_json(self.store.production_dir(record["production"]) / "kickoff.json")

    def through(self, record: dict) -> str:
        return record.get("through") or (self.config.get("automation") or {}).get("through") or "layer1"

    def to_tracks(self, record: dict) -> bool:
        return self.through(record) in ("tracks", "publish")

    def publishes(self, record: dict) -> bool:
        """The page is published by this driver: asked for at the start, a real run, and a page was chosen at kickoff.
        A rehearsal never reaches here: its verdict and its English package approve nothing, and the publish driver refuses both."""
        kickoff = self.kickoff(record) or {}
        return (self.through(record) == "publish" and not record.get("rehearsal")
                and (kickoff.get("decisions") or {}).get("publish") in weekly_auto_publish.ENVIRONMENT)

    def stage_list(self, record: dict) -> list[str]:
        stages = list(STAGES[:-1])
        if uses_gemini(record):
            stages.remove("l1.prompt")
            stages.remove("l1.whisperx")
        if self.to_tracks(record) and self.kickoff(record):
            stages += ["l2.start", "l2.brief", "l2.translate", "l2.audit", "l2.scripture", "l2.speech"]
            for locale in self.kickoff(record)["decisions"]["locales"]:
                stages += [prefix + locale for prefix in LOCALE_STAGES]
            stages += ["wait.tracks", "l3.verdict"]
            if self.publishes(record):
                stages += list(weekly_auto_publish.PUBLISH_STAGES)
                if (self.config.get("automation") or {}).get("poster"):     # posters come after the page is live and before the last wait
                    at = stages.index("wait.confirm")
                    stages[at:at] = list(weekly_auto_publish.POSTER_STAGES)
                    # their concept and artwork are made ahead, once every track is voiced and waits for its reviewer
                    at = stages.index("wait.tracks")
                    stages[at:at] = list(weekly_auto_publish.POSTER_EARLY_STAGES)
        return stages + ["handoff"]

    def run_stage(self, record: dict, stage: str, *, retry: bool = False) -> str:
        if stage in ("l2.brief", "l2.translate") and uses_gemini(record):
            self.stage_l2_start(record, verify_only=True)
        for prefix in LOCALE_STAGES:
            if stage.startswith(prefix):
                handler = getattr(self, "stage_" + prefix.rstrip(".").replace(".", "_"))
                if retry and prefix in ("l3.tts.", "l3.repair."):
                    return handler(record, stage[len(prefix):], retry=True)
                return handler(record, stage[len(prefix):])
        return getattr(self, "stage_" + stage.replace(".", "_").replace("-", "_"))(record)

    def locale_run(self, record: dict, locale: str) -> Path:
        return self.work_root / "artifacts" / "sentence-first-agent" / f"{record['production']}-{SUFFIX[locale]}"

    def synced(self, record: dict) -> bool:
        return self.kickoff(record)["decisions"]["sync"] == "synced"

    def script(self, record: dict, name: str, script: str, *args) -> str:
        return self.step(record, name, [self.python, EXP / script, *args], cwd=self.work_root)

    def speaker(self, record: dict) -> dict:
        registry = json.loads((ROOT / "config" / "speaker-voice-registry.json").read_text(encoding="utf-8"))
        wanted = self.kickoff(record)["decisions"]["speakerId"]
        entry = next(item for item in registry["speakers"] if item["speakerId"] == wanted)
        return {"id": wanted, "key": entry["speakerKey"], "name": entry["displayName"], "sha": entry["checkpoint"]["checkpointSha256"]}

    def checkpoint_folders(self) -> list[Path]:
        """Where voice checkpoints are looked for, in order: ttsRuntime from local.json (default ~/tts-runtime),
        then this checkout's macbook-tts folder. The kickoff page's checkpointReady and dubbing both use this."""
        return [Path(self.local.get("ttsRuntime") or Path.home() / "tts-runtime"),
                self.work_root / "artifacts" / "model-routing" / "macbook-tts"]

    def checkpoint_dir(self, sha: str, backend: str | None = None, *, remote: bool | None = None) -> Path | None:
        if (backend or self.tts_runtime()) == "mlx":
            if not tts_identity.mlx_model_sha256(sha):
                return None
            if remote is not False and self.remote is not None and (remote or not self.remote_error):
                try:
                    name = self.remote.find_checkpoint(sha)
                except tts_remote.RemoteUnavailable as exc:
                    if remote:
                        raise
                    self.remote_error = str(exc)
                except tts_remote.RemoteError as exc:
                    raise StageError("identity", str(exc), stageName="配音") from exc
                else:
                    if name or remote:
                        return Path(name) if name else None
            return tts_identity.find_mlx_checkpoint(self.checkpoint_folders(), sha)
        for folder in self.checkpoint_folders():
            for path in sorted(folder.glob("checkpoint-*")) if folder.is_dir() else []:
                prefix = path.name.removeprefix("checkpoint-")
                if prefix and sha.startswith(prefix) and (path / "model.safetensors").is_file():
                    return path
        return None

    def tts_runtime(self) -> str:
        """MLX is the production renderer since 2026-12-08; torch stays as an explicit rollback."""
        backend = str(self.local.get("ttsBackend") or "mlx").lower()
        if backend not in ("mlx", "torch"):
            raise StageError("config", f"不认识的 ttsBackend：{backend}", stageName="配音")
        return backend

    def series_names(self, zh_series: str | None) -> dict:
        """The series name per language, from the newest published page config of the same series."""
        for path in sorted((EXP / "pages").glob("*.json"), reverse=True):
            meta = (read_json(path) or {}).get("meta") or {}
            if zh_series and (meta.get("zh-Hans") or {}).get("series") == zh_series:
                return {locale: value["series"] for locale, value in meta.items() if value.get("series")}
        return {"zh-Hans": zh_series} if zh_series else {}

    @contextmanager
    def heartbeat(self, record: dict, stage: str, detail):
        """Keep the hub's 'last report' fresh while one long child step runs."""
        stop = threading.Event()

        def beat():
            while not stop.wait(30):
                try:
                    self.worker(record, stage, detail())
                except Exception:  # noqa: BLE001 - a status write must not stop the render
                    pass
        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=5)

    def l2_setup_complete(self, record: dict, locales: list[str], inputs: dict) -> bool:
        primary = self.locale_run(record, locales[0])
        try:
            receipt = read_json(primary / "setup.json") or {}
            gates = (receipt.get("gates") or {}).get("preflight") or {}
            if (receipt.get("schemaVersion") != "sentence-first-setup-v1" or receipt.get("ok") is not True
                    or receipt.get("locales") != locales or receipt.get("primaryLocale") != locales[0]
                    or self.work_root / receipt.get("run", "") != primary
                    or any((receipt.get("inputs") or {}).get(key) != value for key, value in inputs.items())):
                return False
            for locale in locales:
                target = self.locale_run(record, locale)
                decisions = read_json(target / "decisions.json") or {}
                if (gates.get(locale, {}).get("status") != "pass" or decisions.get("locales") != locales
                        or decisions.get("primaryLocale") != locales[0] or decisions.get("units") != inputs["units"]
                        or self.work_root / decisions.get("run", "") != target
                        or not all((target / name).is_file() for name in ("clip.json", "sentences.jsonl", "slices/slices.json"))):
                    return False
                if "timelinePackageSha256" in inputs:
                    clip = read_json(target / "clip.json")
                    units = read_json(Path(inputs["anchor"]))["sourceUnits"]
                    rows = [json.loads(line) for line in (target / "sentences.jsonl").read_text(encoding="utf-8").splitlines()]
                    delta = clip["mediaStart"] - inputs["windowStart"]
                    if (clip["media"] != inputs["media"] or clip["anchor"] != inputs["anchor"]
                            or clip["windowStart"] != inputs["windowStart"] or len(rows) != len(units)
                            or any(row["sourceUnitId"] != unit["sourceUnitId"] or row["english"] != unit["english"]
                                   or abs(row["start"] + delta - unit["start"]) > .001
                                   or abs(row["end"] + delta - unit["end"]) > .001
                                   for row, unit in zip(rows, units))):
                        return False
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return False
        return True

    def stage_l2_start(self, record: dict, *, verify_only: bool = False) -> str:
        if self.work_root != self.code_root:
            raise StageError("layout", "翻译和配音的脚本按代码所在的检出找运行目录：代码和产物必须在同一个检出里", stageName="建运行目录")
        kickoff, run = self.kickoff(record), self.source_run(record)
        package_path = run / "layer1" / "english-source.json"
        package = read_json(package_path)
        native = uses_gemini(record)
        if native:
            self.check_gemini_handoff(record, package, kickoff)
        locales = kickoff["decisions"]["locales"]
        primary = self.locale_run(record, locales[0])
        units = package["units"]
        count = min(len(units), int(record.get("limitUnits") or len(units)))
        rehearsal = bool(record.get("rehearsal"))
        anchor, media = run / "layer1" / "anchor-manifest.json", run / "source" / "episode.mp4"
        inputs = {"anchor": str(anchor), "media": str(media), "windowStart": 0.0, "units": f"0:{count - 1}",
                  "englishPackage": None if rehearsal else str(package_path)}
        if native:
            inputs.update(timelinePackage=str(package_path), timelinePackageSha256=record["geminiEnglishPackageSha256"],
                          timelineSource="explicit", windowStart=package["source"]["approvedWindow"]["start"])
            existing = read_json(primary / "setup.json") or {}
            prior_sha = (existing.get("inputs") or {}).get("timelinePackageSha256")
            if prior_sha != inputs["timelinePackageSha256"] and (existing or any(
                    (self.locale_run(record, locale) / artifact).exists()
                    for locale in locales for artifact in ("clip.json", "clip.wav", "sentences.jsonl"))):
                raise StageError("identity", "此目录已有不同时间轴，请保留原运行并为当前英文包建立新运行")
        if self.l2_setup_complete(record, locales, inputs):
            return "done"
        if verify_only or (native and existing.get("ok") is True):
            raise StageError("identity", "三语运行与已批准的 Gemini 英文包不一致")
        known = self.resolved_title(record)                 # a line for run.md: the title if it is known by now, else the production's name
        title = known["titles"].get(locales[0]) or known["english"] or record["production"]
        command = ["start", "--run", primary.name, "--locale", locales[0]]
        for locale in locales[1:]:
            command += ["--share-to", f"{locale}={self.locale_run(record, locale).name}"]
        command += ["--anchor", anchor, "--media", media,
                    "--window-start", str(inputs["windowStart"]) if native else "0", "--units", inputs["units"], "--title", title, "--form", "full",
                    "--margin-before", f"{min(1.0, float(units[0]['start'])):.2f}",
                    "--sync" if self.synced(record) else "--no-sync"]
        command.append("--publish" if kickoff["decisions"]["publish"] == "production_page" and not rehearsal else "--no-publish")
        package_model = (package.get("transcript") or {}).get("model")
        if native:
            command += ["--timeline-package", package_path, "--pad", "0.25"]
        elif not rehearsal:                                # a rehearsal package is not approved and would be refused, as it should be
            command += ["--english-package", package_path]
            if package_model != "whisperx":
                command += ["--allow-parent-timeline"]
        else:
            command += ["--allow-parent-timeline"]
        self.worker(record, T("建运行目录", "Setting up the run"), T(f"{count} 句 · {len(locales)} 种语言", f"{count} sentences · {len(locales)} languages"))
        self.script(record, "建运行目录", "sfa.py", *command)
        if not self.l2_setup_complete(record, locales, inputs):
            raise StageError("process", "建目录没有留下与本期输入相符的全语种预检通过收据", stageName="建运行目录")
        return "done"

    def stage_l2_brief(self, record: dict) -> str:
        folder, kickoff = self.store.production_dir(record["production"]), self.kickoff(record)
        # The translators are told the title and the series when they are known by now. A title filled in
        # later reaches the page only: the prompts fall back to the English title, or say there is none.
        known = self.resolved_title(record)
        review_gates.write_json(folder / "episode.json", {
            "speaker": self.speaker(record)["name"], "englishTitle": known["english"],
            "titles": {locale: text for locale, text in known["titles"].items() if text},
            "series": {locale: text for locale, text in known["series"].items() if text}})
        if not (folder / "episode-brief.json").is_file():
            self.worker(record, T("本篇用词约定", "Terminology for this sermon"), T("Opus 通读英文表", "Opus reads through the English transcript"))
            self.script(record, "本篇用词约定", "opus_tasks.py", "brief", "--run", self.locale_run(record, kickoff["decisions"]["locales"][0]),
                        "--episode", folder / "episode.json", "--out", folder / "episode-brief.json")
        return "done"

    def each_locale(self, record: dict, work, workers: int) -> None:
        """Run `work(locale)` for every language; the first failure is the stage's failure."""
        locales = self.kickoff(record)["decisions"]["locales"]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for future in [pool.submit(work, locale) for locale in locales]:
                future.result()

    def stage_l2_translate(self, record: dict) -> str:
        folder = self.store.production_dir(record["production"])

        def one(locale: str) -> None:
            run = self.locale_run(record, locale)
            if (run / "translations.jsonl").is_file():
                return
            if not list((run / "translate").glob("input-*.jsonl")):
                self.script(record, f"翻译分片 {locale}", "translate_parts.py", "split", "--run", run, "--parts", "4")
            self.script(record, f"翻译 {locale}", "opus_tasks.py", "translate", "--run", run, "--locale", locale,
                        "--episode", folder / "episode.json", "--brief", folder / "episode-brief.json", "--workers", "3")
            self.script(record, f"合并译文 {locale}", "translate_parts.py", "merge", "--run", run, "--locale", locale)

        self.worker(record, T("翻译", "Translation"), T("Opus 逐句翻译，每种语言 4 片", "Opus translates sentence by sentence, four parts per language"))
        with self.heartbeat(record, T("翻译", "Translation"), lambda: T("Opus 逐句翻译中", "Opus is translating sentence by sentence")):
            self.each_locale(record, one, workers=2)
        return "done"

    def stage_l2_audit(self, record: dict) -> str:
        folder, key = self.store.production_dir(record["production"]), self.speaker(record)["key"]

        def one(locale: str) -> None:
            run = self.locale_run(record, locale)
            if not (run / "review.json").is_file():
                review_gates.write_json(run / "review.json", {"locale": locale, "speaker": key, "revisions": {}, "notes": {}, "spokenForms": {}})
            if not (run / "audit" / f"audit-{locale}.applied.json").is_file():
                self.script(record, f"独立审计 {locale}", "opus_tasks.py", "audit", "--run", run, "--locale", locale,
                            "--episode", folder / "episode.json", "--brief", folder / "episode-brief.json", "--apply")

        self.worker(record, T("独立审计", "Independent audit"), T("另一个 Opus 逐句对照英文", "a second Opus checks each sentence against the English"))
        with self.heartbeat(record, T("独立审计", "Independent audit"), lambda: T("审计中", "auditing")):
            self.each_locale(record, one, workers=3)
        return "done"

    def stage_l2_scripture(self, record: dict) -> str:
        """Confirmed whole-verse readings take the locale's pinned edition (zh-Hans: CUV), before the speech rows."""
        layer1 = self.source_run(record) / "layer1"
        receipt = layer1 / "scripture-review.json"
        if not receipt.is_file() or record.get("rehearsal"):    # a rehearsal approves nothing, so nothing is replaced
            return "done"
        for locale in self.kickoff(record)["decisions"]["locales"]:
            run = self.locale_run(record, locale)
            out = run / f"scripture-{locale}.json"
            if out.is_file():
                continue
            self.script(record, f"经文替换 {locale}", "l2_scripture.py", "--alignment", layer1 / "scripture.json",
                        "--span-review", receipt, "--run", run, "--locale", locale, "--out", out,
                        "--review", run / "review.json", "--review-out", run / "review.json")
        return "done"

    def build_speech(self, record: dict, run: Path, locale: str) -> None:
        """Revisions into the translation, reading forms for numbers, then the speech rows (the order the runbook fixes)."""
        review = read_json(run / "review.json")
        review["spokenForms"] = l2_scripture.spoken_forms_for(run)   # rebuilt below; a form left from an earlier wording would be refused
        review_gates.write_json(run / "review.json", review)
        self.script(record, f"口播稿 {locale}", "build_speech.py", "--run", run, "--review", run / "review.json")
        self.script(record, f"口播读法 {locale}", "spoken_forms.py", "--run", run, "--locale", locale)
        self.script(record, f"口播稿 {locale}", "build_speech.py", "--run", run, "--review", run / "review.json")

    def rewrite(self, record: dict, run: Path, locale: str, mode: str, select: str, *extra) -> int:
        out = self.script(record, f"{'口语化' if mode == 'colloquial' else '精简'} {locale}", "opus_tasks.py", "rewrite", "--run", run,
                          "--locale", locale, "--mode", mode, "--select", select, *extra)
        return int(json.loads(out.strip().splitlines()[-1])["accepted"])

    def stage_l2_speech(self, record: dict) -> str:
        rehearsal = bool(record.get("rehearsal"))
        package = self.source_run(record) / "layer1" / "english-source.json"
        for locale in self.kickoff(record)["decisions"]["locales"]:
            run = self.locale_run(record, locale)
            if (run / "speech-ready.json").is_file():
                continue
            self.worker(record, T("口播稿", "Spoken script"), locale_name(locale))
            self.script(record, f"一致性检查 {locale}", "consistency_check.py", "--run", run, "--locale", locale)
            self.build_speech(record, run, locale)
            accepted = 0
            if self.synced(record):                         # before any rendering: sentences that will not fit, said the way one would say them
                # every sentence estimated not to fit, not only the worst ones: a sentence left out here would be
                # condensed later without ever having been said more simply first (the order the user fixed)
                accepted = self.rewrite(record, run, locale, "colloquial", "estimate", "--margin", "0.5", "--limit", "1000")
                if accepted:
                    self.build_speech(record, run, locale)
            self.script(record, f"预检 {locale}", "preflight.py", "--stage", "full", "--run", run, "--locale", locale,
                        *([] if rehearsal else ["--english-package", package]))
            review_gates.write_json(run / "speech-ready.json", {"at": review_gates.now_iso(), "colloquialBeforeRender": accepted})
        return "done"

    def clear_render(self, run: Path) -> None:
        """Everything a render and its merge produce, so a changed script is rendered and merged from nothing."""
        for name in ("tts", "tts-before-speed", "tts-raw-before-trim"):
            try:
                shutil.rmtree(run / name)
            except FileNotFoundError:
                pass
        for name in ("speed-fit.json", "tts-silence-trim.json", "track.wav", "schedule.json", "review.mp3", "dub.mp4", "dub-preview-640.mp4"):
            (run / name).unlink(missing_ok=True)

    def production_voice(self, record: dict) -> dict:
        """Migrate old runs from all selected tracks, including ones already merged or approved."""
        kickoff = self.kickoff(record)
        decisions = kickoff["decisions"]
        pins = [value for value in (record.get("ttsIdentity"), kickoff.get("ttsIdentity")) if value is not None]
        try:
            outputs = [self.locale_run(record, locale) / "tts" for locale in decisions["locales"]]
            backends = {tts_identity.detect_backend(out) for out in outputs}
            backends.discard(None)
            backends.update(pin["backend"] for pin in pins)
            if len(backends) > 1:
                raise ValueError("本期的开工记录或各语言配音混用了 MLX 和 Torch")
            # Only pre-migration kickoff receipts can lack both a pin and rendered audio.
            backend = next(iter(backends), "torch")
            if backend not in ("mlx", "torch"):
                raise ValueError(f"开工记录中的配音后端无效：{backend}")
            # Checking the frozen identity must also work while a dispatched host is offline.
            speaker = next((s for s in self.authorized_voices() if s["speakerId"] == decisions["speakerId"]), None)
            if not speaker:
                raise ValueError(f"{decisions['speakerId']} 没有已授权的配音身份")
            profile = voice_profile(speaker, backend)
            if not profile["modelSha256"]:
                raise ValueError(f"{decisions['speakerId']} 没有已登记的 MLX 转换权重")
            if any(pin != profile for pin in pins):
                raise ValueError("本期已绑定的讲员、权重或渲染参数与当前配置不一致")
            for out in outputs:
                if backend == "mlx":
                    check_weekly_mlx(out, profile)
                else:
                    torch_windows(out, profile)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise StageError("voice", f"无法确认本期配音身份：{exc}", stageName="配音") from exc
        if record.get("ttsIdentity") is None:
            record["ttsIdentity"] = profile
            self.save(record)
        return profile

    def tts_command(self, record: dict, locale: str, *, remote: bool | None = None,
                    profile: dict | None = None, checkpoint: Path | str | None = None) -> list:
        run = self.locale_run(record, locale)
        profile = profile or self.production_voice(record)
        checkpoint = checkpoint or self.checkpoint_dir(profile["sourceCheckpointSha256"], profile["backend"], remote=remote)
        if checkpoint is None:
            raise StageError("voice", f"{profile['speakerId']} 的声音文件还没有就位", stageName=f"{locale_name(locale)}配音")
        common = ["--speech", run / "speech.jsonl", "--checkpoint", checkpoint, "--out", run / "tts", "--seed", str(profile["seed"])]
        if profile["backend"] == "mlx":
            python = self.local.get("ttsMlxPython") or str(Path.home() / "tts-runtime" / "mlx" / "venv" / "bin" / "python")
            return [python, EXP / "tts_mlx.py", *common, "--expect-model-sha256", profile["modelSha256"],
                    "--temperature", str(profile["temperature"]), "--repetition-penalty", str(profile["repetitionPenalty"]),
                    "--max-tokens", str(profile["maxTokens"]), "--streaming-interval", str(profile["streamingIntervalSeconds"]),
                    "--min-available-gib", "8"]
        python = self.local.get("ttsPython") or str(Path.home() / "tts-runtime" / "venv" / "bin" / "python")
        return [python, EXP / "tts_sentences.py", *common, "--expect-checkpoint-sha256", profile["modelSha256"],
                "--device", profile["device"], "--dtype", profile["dtype"], "--batch-size", str(profile["batchSize"]),
                "--max-new-tokens", str(profile["maxTokens"]), "--min-available-gib", "15"]

    def memory_admitted(self, record: dict, locale: str, base: list, *, remote_probe=None) -> bool:
        """The renderer's own dry run says whether the model may be loaded. Too little memory is not a failure:
        a notice goes out and the timer tries again."""
        name = locale_name(locale)
        probe = remote_probe
        if probe is None:
            try:
                probe = self.run_command([str(part) for part in base] + ["--dry-run"], cwd=str(self.work_root), capture_output=True, text=True, check=False)
            except OSError as exc:
                raise StageError("process", f"无法启动配音预检：{exc}", stageName=f"{name}配音") from exc
        elif probe.returncode == 255:
            raise tts_remote.RemoteUnavailable("渲染机预检连接中断")
        try:
            admission = next((json.loads(line)["memoryAdmission"] for line in (probe.stdout or "").splitlines()
                              if line.startswith("{") and "memoryAdmission" in line), None)
        except (ValueError, KeyError) as exc:
            raise StageError("process", "无法解析配音内存预检结果", stageName=f"{name}配音") from exc
        if isinstance(admission, dict) and admission.get("pass") is False:
            if remote_probe is not None:
                raise tts_remote.RemoteUnavailable("渲染机可用内存不足")
            self.notice(record, "resource.blocked", once=f"memory:{locale}:{review_gates.now_iso()[:13]}",
                        available=f"{admission.get('availableGiB', 0):.1f}", required=f"{admission.get('requiredGiB', 15):g}")
            self.worker(record, T(f"{name}配音", f"{name.en} dubbing"), T("内存不够，等内存空出来再试", "not enough memory; it will try again when some is free"), state=T("等待", "Waiting"))
            return False
        if probe.returncode != 0 and "another TTS renderer is running" in (probe.stderr or ""):
            if remote_probe is not None:
                raise tts_remote.RemoteUnavailable("渲染机正在配另一条音轨")
            # one model copy at a time on this machine (render_lock.py): the other render ends by itself
            self.worker(record, T(f"{name}配音", f"{name.en} dubbing"), T("这台机器上另一条配音还在跑，等它结束再开始", "another dub is still running on this machine; this one starts when it ends"), state=T("等待", "Waiting"))
            return False
        if probe.returncode != 0:
            tail = (probe.stderr or probe.stdout or "").strip().splitlines()[-1:] or [f"退出码 {probe.returncode}"]
            raise StageError("process", f"配音预检没过：{tail[0][:160]}", stageName=f"{name}配音")
        if not isinstance(admission, dict) or admission.get("pass") is not True:
            raise StageError("process", "配音预检缺少可用内存读数", stageName=f"{name}配音")
        return True

    def local_fallback(self, record: dict, route: dict, job: dict, reason: str) -> None:
        route["host"] = job["host"] = "local"
        job["state"] = "local"
        job["fallbackReason"] = reason[:200]
        self.save(record)

    def repair_receipt(self, stdout: str, ids: list[str]) -> list[str]:
        try:
            repaired = json.loads(stdout.strip().splitlines()[-1])["repairedIds"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise StageError("process", f"{ids[0]} 没有有效的重配收据", stageName="重配") from exc
        if repaired != ids:
            raise StageError("identity", f"{ids[0]} 的重配收据与请求不一致", stageName="重配")
        return repaired

    def audio_command(self, base: list, run: Path, locale: str, profile: dict, ids: list[str], repair_round: str | None) -> list:
        if repair_round is None:
            return base
        checkpoint = base[base.index("--checkpoint") + 1]
        sha_flag = "--expect-model-sha256" if profile["backend"] == "mlx" else "--expect-checkpoint-sha256"
        return [base[0], EXP / "repair_sentence.py", "--run", run, "--id", ids[0], "--locale", locale,
                "--backend", profile["backend"], "--voice", f"{profile['speakerKey']}={checkpoint}", "--python", base[0],
                "--seed", str(profile["seed"]), "--repair-round", repair_round, sha_flag, profile["modelSha256"], "--apply"]

    def remote_audio(self, record: dict, locale: str, profile: dict, run: Path, ids: list[str],
                     repair_round: str | None, host: tts_remote.RemoteTts, job: dict, speech_sha: str) -> str | None:
        """Only a stopped worker with its verified partial output can hand a submitted job to this Mac."""
        jid = job["jobId"]
        if job.get("submitIntent"):
            status = host.poll_job(jid)
            if status["state"] == "absent":
                raise tts_remote.RemoteUnavailable("原渲染机尚未确认已派发任务的结果")
        else:
            checkpoint = host.find_checkpoint(profile["sourceCheckpointSha256"])
            if not checkpoint:
                raise tts_remote.RemoteUnavailable("渲染机缺少这位讲员的已登记权重")
            base = self.tts_command(record, locale, profile=profile, checkpoint=checkpoint)
            command = self.audio_command(base, run, locale, profile, ids, repair_round)
            if job.get("freshSelection"):
                status = host.prepare_job(jid, run, command, dry_command=base, speech_sha256=speech_sha, fresh_ids=ids)
            else:
                status = host.prepare_job(jid, run, command, dry_command=base, speech_sha256=speech_sha)
        if status.get("jobId") != jid:
            raise tts_remote.RemoteIdentityError("渲染机返回了其他任务的状态")
        if status["state"] != "prepared" and not job.get("submitIntent"):
            # A restored coordinator may predate submission of this same frozen job.
            job.update(submitIntent=True, state="observed", remoteState=status["state"])
            self.save_submit_intent(record)
        if status["state"] == "prepared":
            self.memory_admitted(record, locale, [], remote_probe=host.dry_job(jid))
            if sha256_file(run / "speech.jsonl") != speech_sha:
                raise tts_remote.RemoteIdentityError("渲染任务预检后口播稿发生变化")
            # A disconnect during submit can mean that the detached worker already started.
            job.update(submitIntent=True, state="submitting")
            self.save_submit_intent(record)
            status = host.submit_job(jid)
        while status["state"] == "running":
            job["state"] = "running"
            committed = status.get("committedCount")
            progress = (T(f"{committed} / {len(ids)} 句", f"{committed} / {len(ids)} sentences")
                        if not repair_round and type(committed) is int and 0 <= committed <= len(ids)
                        else T("渲染机正在配音", "the render Mac is dubbing"))
            self.worker(record, T(f"{locale_name(locale)}配音", "Dubbing"), progress)
            self.sleep(3)
            status = host.poll_job(jid)
        if status.get("jobId") != jid:
            raise tts_remote.RemoteIdentityError("渲染机返回了其他任务的结果")
        state = job["remoteState"] = status["state"]
        if state == "failed":
            job.update(state="failed", failureKind=status.get("failureKind"))
            self.save(record)
            kind = "identity" if status.get("failureKind") == "identity" else "process"
            raise StageError(kind, f"渲染任务失败：{(status.get('stderr') or status.get('error') or jid)[-180:]}",
                             stageName=f"{locale_name(locale)}配音")
        if state not in ("succeeded", "stopped"):
            raise tts_remote.RemoteUnavailable("原渲染机未确认任务已结束")
        job["state"] = "receiving"
        self.save(record)
        stdout = status.get("stdout") or ""
        repaired = self.repair_receipt(stdout, ids) if repair_round and state == "succeeded" else None
        with tempfile.TemporaryDirectory(prefix=".tts-receive-", dir=run) as folder:
            staged = Path(folder)
            host.pull_job(jid, staged)
            received = tts_receive.receive(staged, run, profile, ids, repair_round=repair_round,
                                           repaired_ids=repaired, partial=state == "stopped")
            log = staged / "tts-run.log"
            full_output = log.read_text(encoding="utf-8") if log.is_file() and not repair_round else stdout
        job["receivedIds"] = received
        if received != ids:
            if state != "stopped":
                raise tts_remote.RemoteIdentityError("渲染机回传的句子与请求不一致")
            return None
        if state == "stopped" and repair_round:
            job["receiptSource"] = "verified-manifest-after-stop"
            full_output = stdout = json.dumps({"repairedIds": ids, "receiptSource": job["receiptSource"]})
        job.update(state="succeeded", stdout=stdout)
        self.save(record)
        return full_output

    def retry_remote_job(self, record: dict, locale: str, profile: dict, run: Path, ids: list[str],
                         repair_round: str | None, host: tts_remote.RemoteTts, job: dict, speech_sha: str) -> None:
        """Reconcile a failed renderer, then register a new attempt under the same input identity."""
        identifier = job["jobId"]
        status = host.poll_job(identifier)
        if status["state"] != "failed" or status.get("failureKind") != "renderer":
            return
        if status.get("jobId") != identifier:
            raise tts_remote.RemoteIdentityError("渲染机返回了其他任务的失败状态")
        with tempfile.TemporaryDirectory(prefix=".tts-failed-receive-", dir=run) as folder:
            staged = Path(folder)
            host.pull_job(identifier, staged, failed_renderer=True)
            received = tts_receive.receive(staged, run, profile, ids, repair_round=repair_round, partial=True)
        history = [*job.get("history", []),
                   {"jobId": identifier, "host": job["host"], "state": "failed", "failureKind": "renderer",
                    "exitCode": status.get("exitCode"), "receivedIds": received}]
        attempt = len(history) + 1
        jid = tts_remote.job_id(record["production"], locale, repair_round, ids, speech_sha, profile, attempt=attempt)
        previous_host = job["host"]
        job.clear()
        job.update(jobId=jid, host=previous_host, state="selected", attempt=attempt, history=history)
        self.save_submit_intent(record)

    def render_units(self, record: dict, locale: str, profile: dict, ids: list[str],
                     *, repair_round: str | None = None, speech_sha: str, retry: bool = False) -> str | None:
        run = self.locale_run(record, locale)
        job = None
        if profile["backend"] == "mlx":
            tiers = (record.get("sync") or {}).get(locale, [])
            operation = f"repair:{repair_round}" if repair_round else ":".join(["render", *tiers])
            scope = f"{locale}:{operation}"
            routes = record.setdefault("ttsDispatch", {})
            if scope not in routes:
                remote = self.remote_config()
                routes[scope] = {"host": remote["host"] or "local", "remote": remote, "speechSha256": speech_sha,
                                 "profileSha256": json_sha(profile), "jobs": {}}
            route = routes[scope]
            if route["speechSha256"] != speech_sha or route["profileSha256"] != json_sha(profile):
                raise StageError("identity", "派发后口播稿或配音身份发生变化", stageName=f"{locale_name(locale)}配音")
            # A local worker may have yielded at a committed sentence. This selection stays
            # frozen across submission, reconciliation and retries, even after more WAVs arrive.
            if route.get("localIds"):
                local_ids = route["localIds"]
                try:
                    if repair_round or tts_receive.verified_ids(run, profile, local_ids) != local_ids:
                        raise tts_receive.ValidationError("missing committed local takes")
                except (tts_receive.ValidationError, OSError) as exc:
                    raise StageError("identity", f"配音交接前本机音频核验失败：{exc}", stageName="配音") from exc
                finished = set(local_ids)
                ids = [sid for sid in ids if sid not in finished]
                if not ids:
                    raise StageError("identity", "配音交接没有待配句子", stageName="配音")
            job_key = ids[0] if repair_round else "render"
            job = route["jobs"].get(job_key)
            attempt = job.get("attempt", 1) if job else 1
            jid = tts_remote.job_id(record["production"], locale, repair_round, ids, speech_sha, profile, attempt=attempt)
            if job is None:
                job = route["jobs"][job_key] = {"jobId": jid, "host": route["host"], "state": "selected"}
                if route.get("localIds"):
                    job["freshSelection"] = True
            if job["jobId"] != jid:
                raise StageError("identity", "本轮配音的句子与已派发任务不一致", stageName=f"{locale_name(locale)}配音")
            self.save(record)
            if job["state"] == "succeeded" and (run / "tts" / tts_remote.MANIFEST).is_file():
                try:
                    if tts_receive.verified_ids(run, profile, ids, repair_round=repair_round) == ids:
                        return job["stdout"]
                except (tts_receive.ValidationError, OSError) as exc:
                    raise StageError("identity", f"已收下的配音核验失败：{exc}", stageName=f"{locale_name(locale)}配音") from exc
            if job["host"] != "local":
                config = route["remote"]
                host = self.remote if config == self.remote_config() and self.tts_runtime() == "mlx" else self.render_mac(config)
                try:
                    if (retry and job.get("submitIntent") and job.get("remoteState") == "failed"
                            and job.get("failureKind", "renderer") == "renderer"):
                        job["retryRequested"] = True
                        self.save_submit_intent(record)
                    if job.get("retryRequested"):
                        self.retry_remote_job(record, locale, profile, run, ids, repair_round, host, job, speech_sha)
                        jid = job["jobId"]
                    result = self.remote_audio(record, locale, profile, run, ids, repair_round, host, job, speech_sha)
                    if result is not None:
                        return result
                    reason = "原渲染任务已停止，已核对回传的句子"
                except tts_remote.RemoteUnavailable as exc:
                    if job.get("submitIntent"):
                        if job["state"] != "waiting_remote":
                            self.notice(record, "tts.remote.waiting", locale=locale, host=host.host, jobId=jid,
                                        once=f"tts-wait:{jid}")
                        job.update(state="waiting_remote", reason=str(exc)[:200])
                        self.worker(record, T(f"{locale_name(locale)}配音", "Dubbing"),
                                    T("等待原渲染机确认任务并回传音频", "waiting for the original worker and its audio"),
                                    state=T("等待", "Waiting"))
                        return None
                    reason = str(exc)
                except (tts_remote.RemoteError, tts_receive.ValidationError) as exc:
                    raise StageError("identity", f"渲染任务核验失败：{exc}", stageName=f"{locale_name(locale)}配音") from exc
                except OSError as exc:
                    raise StageError("process", f"渲染任务文件读写失败：{exc}", stageName=f"{locale_name(locale)}配音") from exc
                self.local_fallback(record, route, job, reason)
        base = self.tts_command(record, locale, remote=False, profile=profile)
        if not self.memory_admitted(record, locale, base):
            if job and job.get("fallbackReason") and not any(j.get("localStarted") or j.get("submitIntent")
                                                            for j in route["jobs"].values()):
                # Both candidates were busy before anyone ran: try the preferred Mac again next tick.
                route["host"] = job["host"] = route["remote"]["host"]
                job["state"] = "waiting_resources"
                self.save(record)
            return None
        if sha256_file(run / "speech.jsonl") != speech_sha:
            raise StageError("identity", "配音预检后口播稿发生变化", stageName=f"{locale_name(locale)}配音")
        command = self.audio_command(base, run, locale, profile, ids, repair_round)
        label = f"重配 {locale} {ids[0]}" if repair_round else f"配音 {locale}"
        if job is not None:
            if job.get("fallbackReason") and not job.get("localStarted"):
                host = route["remote"]["host"]
                reason = job["fallbackReason"]
                self.log(record["production"], "tts.remote.fallback", host=host, jobId=job["jobId"], error=reason)
                self.notice(record, "tts.remote.fallback", locale=locale, host=host, reason=reason[:120],
                            once=f"tts-fallback:{scope}")
            job.update(localStarted=True, state="running")
            self.save(record)
        # Only a first local fallback before any remote submit can yield. Repairs and
        # recovery of a submitted job remain on their reconciled host.
        handoff = (job and not repair_round and job.get("fallbackReason") and not job.get("submitIntent")
                   and not route.get("localIds") and self.local.get("ttsResumeOnRemote") is True)
        with tempfile.TemporaryDirectory(prefix=".tts-yield-", dir=run) as scratch:
            request = Path(scratch) / "yield"
            if handoff:
                command = [*command, "--yield-request", request]

            def progress():
                count = sum((run / "tts" / f"{sid}.wav").is_file() for sid in ids)
                if handoff and count < len(ids) and not request.exists():
                    # Use a new SSH session, never the checkpoint cached at kickoff.
                    probe = self.render_mac(route["remote"])
                    try:
                        if probe.find_checkpoint(profile["sourceCheckpointSha256"]):
                            request.touch()
                    except tts_remote.RemoteUnavailable:
                        pass
                return T(f"{count} / {len(ids)} 句", f"{count} / {len(ids)} sentences")

            with self.heartbeat(record, T(f"{locale_name(locale)}配音", "Dubbing"), progress):
                stdout = self.step(record, label, command, cwd=self.work_root)
            if handoff and request.exists() and json.loads(stdout.strip().splitlines()[-1]).get("yielded") is True:
                try:
                    done = tts_receive.verified_ids(run, profile, ids)
                    if not 0 < len(done) < len(ids) or sha256_file(run / "speech.jsonl") != speech_sha:
                        raise tts_receive.ValidationError("unexpected local progress or changed speech")
                except (tts_receive.ValidationError, OSError) as exc:
                    raise StageError("identity", f"配音交接核验失败：{exc}", stageName=label) from exc
                # The subset gets its own job ID. A previously prepared full job cannot run.
                route.update(localIds=done, localJob=route["jobs"].pop(job_key), host=route["remote"]["host"])
                route["localJob"]["state"] = "yielded"
                self.save_submit_intent(record)
                self.log(record["production"], "tts.remote.handoff", locale=locale, completed=len(done), remaining=len(ids)-len(done))
                with (run / "tts-run.log").open("a", encoding="utf-8") as handle:
                    handle.write(stdout)
                return self.render_units(record, locale, profile, ids, speech_sha=speech_sha)
        if repair_round:
            self.repair_receipt(stdout, ids)
        if job is not None:
            job.update(state="succeeded", stdout=stdout.strip().splitlines()[-1] if stdout.strip() else "")
            self.save(record)
        return stdout

    def stage_l3_tts(self, record: dict, locale: str, *, retry: bool = False) -> str:
        run, name = self.locale_run(record, locale), locale_name(locale)
        speech = (run / "speech.jsonl").read_bytes()
        units = [json.loads(line)["id"] for line in speech.splitlines() if line.strip()]
        total = len(units)
        if not total or len(set(units)) != total:
            raise StageError("process", "口播稿为空或句子标识重复", stageName=f"{name}配音")
        profile = self.production_voice(record)
        self.worker(record, T(f"{name}配音", f"{name.en} dubbing"), T(f"共 {total} 句", f"{total} sentences"))
        out = self.render_units(record, locale, profile, units, speech_sha=hashlib.sha256(speech).hexdigest(), retry=retry)
        if out is None:
            return "waiting"
        with (run / "tts-run.log").open("a", encoding="utf-8") as handle:
            handle.write(out)
        missing = [unit for unit in units if not (run / "tts" / f"{unit}.wav").is_file()]
        if missing:
            raise StageError("process", f"配音缺少句子：{', '.join(missing[:5])}", stageName=f"{name}配音")
        return "done"

    def restore_raw(self, run: Path) -> None:
        tts_identity.restore_raw(run)

    def repair_windows(self, run: Path, profile: dict, changed: list[str]) -> list[list[str]]:
        if profile["backend"] == "mlx":
            return [[unit] for unit in dict.fromkeys(changed)]
        try:
            batches = torch_windows(run / "tts", profile)
            windows = []
            for unit in changed:
                window = next((ids for ids in batches if unit in ids), None)
                if not window:
                    raise ValueError(f"{unit} 不在配音批次记录里")
                if window not in windows:
                    windows.append(window)
            return windows
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StageError("process", f"无法确认原配音批次：{exc}", stageName="重配") from exc

    def stage_l3_repair(self, record: dict, locale: str, *, retry: bool = False) -> str:
        """Reword the marked sentences, then verify each new MLX take or original Torch batch."""
        todo = next((item for item in (record.get("repairs") or {}).get(locale) or [] if item["state"] != "done"), None)
        if todo is None:
            return "done"
        run, name = self.locale_run(record, locale), locale_name(locale)
        folder, tag = self.store.production_dir(record["production"]), todo["round"]
        if "worded" not in todo:
            self.worker(record, T(f"{name}改句", f"{name.en} fixes"), T(f"Opus 按听审意见改 {todo['issues']} 句", f"Opus rewords {todo['issues']} sentences from the review"))
            out = self.script(record, f"改句 {locale}", "opus_tasks.py", "repair", "--run", run, "--locale", locale,
                              "--issues", run / "repair" / f"issues-{tag}.json", "--episode", folder / "episode.json",
                              "--brief", folder / "episode-brief.json", "--apply")
            todo["worded"] = json.loads(out.strip().splitlines()[-1])
            self.save(record)
        worded = todo["worded"]
        if worded["retranslate"] and not todo.get("speech"):
            self.build_speech(record, run, locale)
            todo["speech"] = True
            self.save(record)
        changed = worded["retranslate"] + worded["rerender"]
        if changed:
            profile = self.production_voice(record)
            backend = profile["backend"]
            windows = self.repair_windows(run, profile, changed)
            speech_sha = sha256_file(run / "speech.jsonl")
            done = todo.setdefault("rendered", [])
            for index, window in enumerate(windows):
                first = window[0]
                if first in done and all((run / "tts" / f"{unit}.wav").is_file() for unit in window):
                    if backend == "torch":
                        continue
                    try:
                        if tts_receive.verified_ids(run, profile, window, repair_round=tag) == window:
                            continue
                    except (tts_receive.ValidationError, OSError) as exc:
                        raise StageError("identity", f"已完成的重配句核验失败：{exc}", stageName=f"{name}重配") from exc
                progress = (T(f"第 {index + 1} / {len(windows)} 句", f"sentence {index + 1} of {len(windows)}") if backend == "mlx"
                            else T(f"第 {index + 1} / {len(windows)} 批", f"batch {index + 1} of {len(windows)}"))
                self.worker(record, T(f"{name}重配", f"{name.en} re-dub"), progress)
                receipt = self.render_units(record, locale, profile, window, repair_round=tag, speech_sha=speech_sha, retry=retry)
                if receipt is None:
                    return "waiting"
                if not all((run / "tts" / f"{unit}.wav").is_file() for unit in window):
                    raise StageError("process", f"{first} 的重配收据或音频与请求不一致", stageName=f"{name}重配")
                if first not in done:
                    done.append(first)
                self.save(record)
            # Only committed takes have retired their backups. Leave every other raw copy in place
            # until the whole request has succeeded and the next merge can start from raw audio.
            self.restore_raw(run)
            todo["rerenderedIds"] = sorted({unit for window in windows for unit in window})
        todo["state"] = "done"
        self.save(record)
        return "done"

    def stage_l3_finish(self, record: dict, locale: str) -> str:
        run, name = self.locale_run(record, locale), locale_name(locale)
        for stale in ("dub.mp4", "dub-preview-640.mp4"):    # finish_run keeps an existing video even after a new render
            (run / stale).unlink(missing_ok=True)
        self.worker(record, T(f"{name}合轨", f"{name.en} track assembly"), T("去静音、逐句对齐、合并、出审听文件", "trimming silence, aligning each sentence, merging, writing the review files"))
        with self.heartbeat(record, T(f"{name}合轨", f"{name.en} track assembly"), lambda: T("合并与编码中", "merging and encoding")):
            self.script(record, f"合轨 {locale}", "finish_run.py", "--run", run, *(["--gap", "0.05"] if self.synced(record) else []))
        return "done"

    def resume_sync_render(self, record: dict, locale: str, run: Path, pending: dict) -> str:
        """Resume the same accepted rewrite before consulting the old schedule."""
        candidate = run / "sync" / f"{pending['candidateSha']}.candidate.json"
        review = run / "review.json"
        try:
            if sha256_file(candidate) != pending["candidateFileSha256"]:
                raise StageError("identity", "已接受的同步改写候选文件发生变化")
            staged_review = read_json(candidate)["review"]
            if "speechSha256" not in pending:
                current = read_json(review)
                # A previous build may already have changed the automatic pronunciations.
                if (sha256_file(review) != pending["oldReviewSha256"]
                        and {k: v for k, v in current.items() if k != "spokenForms"}
                        != {k: v for k, v in staged_review.items() if k != "spokenForms"}):
                    raise StageError("identity", "同步改写恢复时审核稿发生变化")
                review_gates.write_json(review, staged_review)
                self.build_speech(record, run, locale)
                speech = run / "speech.jsonl"
                pending["speechSha256"] = sha256_file(speech)
                sync_file_and_directory(speech)
                self.save_submit_intent(record)
            if sha256_file(run / "speech.jsonl") != pending["speechSha256"]:
                raise StageError("identity", "待重配的口播稿发生变化")
            self.clear_render(run)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StageError("process", f"同步重配无法恢复：{exc}", stageName=f"{locale_name(locale)}同步") from exc
        for prefix in ("l3.tts.", "l3.finish."):
            record["stages"].pop(prefix + locale, None)
        del record["syncRebuild"][locale]
        if not record["syncRebuild"]:
            del record["syncRebuild"]
        return "redo"

    def stage_l3_sync(self, record: dict, locale: str) -> str:
        """Silence trim and per-sentence speed-up are in finish_run. If the track still lags: Opus says it
        more colloquially, and only then Opus condenses. Each accepted rewrite means a full new render."""
        run, name = self.locale_run(record, locale), locale_name(locale)
        pending = (record.get("syncRebuild") or {}).get(locale)
        if pending:
            return self.resume_sync_render(record, locale, run, pending)
        schedule = run / "schedule.json"
        if not schedule.is_file():
            raise StageError("process", "缺少合轨时间表，先核对本期的合轨状态", stageName=f"{name}同步")
        summary = read_json(schedule)["summary"]
        gate = {"clean": summary["sentencesOverLag8s"] == 0 and summary["maxLagSeconds"] <= LAG_THRESHOLD,
                "maxLagSeconds": summary["maxLagSeconds"], "sentencesOverLag8s": summary["sentencesOverLag8s"]}
        tiers = record.setdefault("sync", {}).setdefault(locale, [])
        if not self.synced(record):
            return "done"
        if not tiers and (read_json(run / "speech-ready.json") or {}).get("colloquialBeforeRender"):
            tiers.append("colloquial")                      # already said colloquially before the first render
        if not gate["clean"] and (record.get("repairs") or {}).get(locale):
            # the reviewer has heard this track: rewriting other sentences and rendering all of it again is not ours to decide
            raise StageError("sync", f"按听审意见改句之后这条音轨跟不上视频：最大落后 {gate['maxLagSeconds']:.1f} 秒，"
                                     f"{gate['sentencesOverLag8s']} 句超过 {LAG_THRESHOLD:g} 秒", stageName=f"{name}同步")
        while not gate["clean"]:
            mode = next((m for m in ("colloquial", "condense") if m not in tiers), None)
            if mode is None:
                raise StageError("sync", f"口语化和精简之后配音仍然跟不上视频：最大落后 {gate['maxLagSeconds']:.1f} 秒，"
                                         f"{gate['sentencesOverLag8s']} 句超过 {LAG_THRESHOLD:g} 秒", stageName=f"{name}同步")
            self.worker(record, T(f"{name}同步", f"{name.en} sync"), T("Opus 口语化落后的句子", "Opus makes the lagging sentences more colloquial") if mode == "colloquial"
                        else T("Opus 精简仍然落后的句子", "Opus condenses the sentences that still lag"))
            review, speech = run / "review.json", run / "speech.jsonl"
            basis = [sha256_file(path) for path in (review, speech, schedule)]
            candidate_sha = json_sha([locale, mode, *basis])
            candidate = run / "sync" / f"{candidate_sha}.candidate.json"
            if not candidate.is_file():
                self.rewrite(record, run, locale, mode, "measured", "--stage-review", candidate)
            if not candidate.is_file():
                raise StageError("process", "同步改写没有留下候选文件", stageName=f"{name}同步")
            if [sha256_file(path) for path in (review, speech, schedule)] != basis:
                raise StageError("identity", "同步改写期间原审核稿、口播稿或合轨时间表发生变化", stageName=f"{name}同步")
            staged = read_json(candidate)
            if (staged.get("schemaVersion") != "sentence-first-sync-review-candidate-v1"
                    or staged.get("locale") != locale or staged.get("mode") != mode
                    or staged.get("baseReviewSha256") != basis[0]):
                raise StageError("identity", "同步改写的候选文件与当前输入不符", stageName=f"{name}同步")
            tiers.append(mode)
            if staged["accepted"]:
                pending = {"candidateSha": candidate_sha, "candidateFileSha256": sha256_file(candidate),
                           "oldReviewSha256": basis[0]}
                record.setdefault("syncRebuild", {})[locale] = pending
                sync_file_and_directory(candidate)
                self.save_submit_intent(record)
                return self.resume_sync_render(record, locale, run, pending)
        review_gates.write_json(run / "lag-loop-report.json", {
            "schemaVersion": "sentence-first-sync-ladder-v1", "threshold": LAG_THRESHOLD, "gate": gate,
            "method": "trim silence, per-sentence speed fit, then Opus colloquial rewrite, then Opus condensing", "rewriteTiers": tiers})
        return "done"

    def track_hashes(self, run: Path) -> dict:
        return {"trackWavSha256": sha256_file(run / "track.wav"), "reviewMp3Sha256": sha256_file(run / "review.mp3"),
                "sentencesJsonlSha256": sha256_file(run / "sentences.jsonl"), "translationsJsonlSha256": sha256_file(run / "translations.jsonl")}

    def stage_gate_track(self, record: dict, locale: str) -> str:
        if str(EXP) not in sys.path:
            sys.path.insert(0, str(EXP))
        import review_player
        run = self.locale_run(record, locale)
        speaker, summary = self.speaker(record), read_json(run / "schedule.json")["summary"]
        review = read_json(run / "review.json")
        spoken = {json.loads(line)["id"]: json.loads(line)["spokenText"] for line in (run / "speech.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()}
        last = next((item for item in reversed((record.get("repairs") or {}).get(locale) or []) if item["state"] == "done"), None)
        asked = {row["id"]: row for row in read_json(run / "repair" / f"repair-{last['round']}-report.json")["rows"]} if last else {}
        again = set(last.get("rerenderedIds") or []) if last else set()
        rows = []
        for row in review_player.build_rows(run, {speaker["id"]: speaker["name"]}):
            note = (review.get("revisions") or {}).get(row["id"], {}).get("note") or ""
            flags = [flag for flag in row["flags"] if flag in ("revised", "note", "speaker")]
            if "sync condense" in note:
                flags.insert(0, "condensed")
            if row["lag"] is not None and row["lag"] > 2.0:
                flags.append("lag")
            fix = asked.get(row["id"])
            if fix or row["id"] in again:                   # what the last request for changes did to this sentence, first
                flags.insert(0, {"retranslate": "fixed", "unclear": "unclear"}.get((fix or {}).get("action"), "rerendered"))
            rows.append({"id": row["id"], "speaker": row["speaker"] or speaker["name"], "start": row["start"], "dur": row["dur"], "src": row["src"],
                         "lag": row["lag"], "english": row["english"], "target": row["target"],
                         "spoken": spoken.get(row["id"]) if "sync " in note else None, "flags": flags,
                         "note": row["note"] or (note if note.startswith("audit") else ""), "dub": row["dubWav"], "source": row["srcWav"],
                         **({"fix": {"asked": fix["reviewerNote"], "tags": fix["tags"], "did": fix["note"], "action": fix["action"],
                                     "before": fix["before"] if fix["action"] == "retranslate" else None}} if fix else {})})
        data = {"locale": locale,
                "track": {"audio": "review.mp3", "seconds": summary["trackSeconds"], **{k: v for k, v in self.track_hashes(run).items() if k.startswith(("track", "review"))},
                          "video": "dub-preview-640.mp4" if (run / "dub-preview-640.mp4").is_file() else None,
                          "voice": T(f"{speaker['name']} 的授权声音，本机逐句合成", f"{speaker['name']}'s authorized voice, synthesized sentence by sentence on the production machine")},
                "sync": {"mode": "synced" if self.synced(record) else "independent", "maxLagSeconds": summary["maxLagSeconds"],
                         "over8s": summary["sentencesOverLag8s"]},
                "previous": ({"revision": int(last["round"][1:]), "issues": last["issues"],
                              "listeningMode": ((read_json(run / "repair" / f"issues-{last['round']}.json") or {}).get("listening") or {}).get("mode"),
                              **{key: [row["id"] for row in rows if row["flags"][:1] == [key]] for key in ("fixed", "rerendered", "unclear")}}
                             if last else None),
                "rows": rows}
        flagged = sum(1 for row in rows if row["flags"])
        gate_id = f"l3.review.{locale}"
        events, index = self.review_events_for("track"), None
        if events:
            # Content keys, computed here and nowhere else. A sentence's audio key is the hash of its own WAV, so
            # listening recorded on an earlier version of the track still counts for every sentence not dubbed again.
            index = review_events.track_table(
                data, {row["id"]: sha256_file(run / row["dub"]) for row in rows if row["dub"]}, data["track"]["reviewMp3Sha256"],
                review_events.EventStore(self.store).indexes(record["production"], gate_id))
        gate = self.store.open_gate(record["production"], gate_id=gate_id, kind="track", locale=locale, title=T("整轨听审", "Audio track review"),
                                    bindings=self.track_hashes(run), data=data, assets_root=run, events=events, index=index,
                                    summary=T(f"{clock_text(summary['trackSeconds'])} · {flagged} 句有标记 · 最大落后 {summary['maxLagSeconds']:.1f} 秒",
                                              f"{clock_text(summary['trackSeconds']).en} · {flagged} flagged · largest lag {summary['maxLagSeconds']:.1f} s"))
        self.notice(record, "gate.opened", kind="track", locale=locale, gate_id=gate_id, revision=gate["revision"],
                    trackMinutes=round(summary["trackSeconds"] / 60), flagged=flagged, maxLag=f"{summary['maxLagSeconds']:.1f}")
        return "done"

    def stage_wait_tracks(self, record: dict) -> str:
        return self.wait_for(record, [f"l3.review.{locale}" for locale in self.kickoff(record)["decisions"]["locales"]])

    def events_review(self, record: dict, item: dict) -> dict | None:
        """What a decision from a page that saves review events rested on: the state computed here from
        everyone's events, as `check_against_events` recorded it. None for a decision from a page without
        events, whose listening is what that one page measured."""
        decision = item["decision"]
        if (decision["payload"].get("approval") or {}).get("mode") != "events":
            return None
        folder = self.store.gate_dir(record["production"], decision["gateId"])
        path = folder / f"review-evidence-{item['decisionId']}.json"
        if path.is_file():
            kept = read_json(path)
            return {"listening": kept["listening"], "counts": kept["counts"], "marks": kept["marks"],
                    "evidence": {"file": path.name, "sha256": sha256_file(path), "eventCount": kept["eventCount"], "eventSetSha256": kept["eventSetSha256"]}}
        state = review_events.EventStore(self.store).state(record["production"], decision["gateId"])     # nobody had sent an event
        return {"listening": state["listening"], "counts": state["counts"], "marks": state["marks"], "evidence": None}

    def fields_review(self, record: dict, item: dict) -> dict | None:
        """For a step made of answers (kickoff, the check after publishing): who answered what, as
        `check_against_events` recorded it. None for a decision from a page without events."""
        decision = item["decision"]
        if (decision["payload"].get("approval") or {}).get("mode") != "events":
            return None
        path = self.store.gate_dir(record["production"], decision["gateId"]) / f"review-evidence-{item['decisionId']}.json"
        if not path.is_file():
            return {"fields": [], "answeredBy": {}, "evidence": None}      # nobody sent an event: every field took what the page offered
        kept = read_json(path)
        return {"fields": kept["fields"], "answeredBy": {field["id"]: field["by"] for field in kept["fields"] if field["by"]},
                "evidence": {"file": path.name, "sha256": sha256_file(path), "eventCount": kept["eventCount"], "eventSetSha256": kept["eventSetSha256"]}}

    def apply_track(self, record: dict, item: dict) -> tuple[str, str]:
        decision = item["decision"]
        locale = decision["locale"]
        run = self.locale_run(record, locale)
        if decision["bindings"] != self.track_hashes(run):
            raise StageError("stale", T("音轨或译文在提交后变了", "The track or its translation changed after the decision was submitted"))
        shared = self.events_review(record, item)
        # With review events the listening is everyone's, added up here; the page's own figure is not what is recorded.
        listening = shared["listening"] if shared else decision["payload"].get("listening") or {}
        rounds = [{"round": entry["round"], "decisionId": entry["decisionId"], "issues": entry["issues"], "rerenderedIds": entry.get("rerenderedIds") or [],
                   "listening": (read_json(run / "repair" / f"issues-{entry['round']}.json") or {}).get("listening") or {}}
                  for entry in (record.get("repairs") or {}).get(locale) or []]
        # Only problems are marked on the track page (2026-11-29): the receipt says how many sentences
        # passed without a mark, apart from the listening that was measured.
        scope = decision["payload"].get("approval") or {}
        counted = all(isinstance(scope.get(name), int) and not isinstance(scope.get(name), bool) for name in ("units", "issueUnits"))
        mode = listening.get("mode")
        if mode == "changed_only":
            # only what changed was heard this time: the track as a whole was reviewed the way the version before the repair was heard
            before = (rounds[-1]["listening"].get("mode") if rounds else None)
            mode = before if before in ("whole_track", "flagged_only") else "partial"
        path = self.store.production_dir(record["production"]) / "reviews" / f"{locale}.json"
        review_gates.write_json(path, {
            "schemaVersion": "weekly-auto-track-review-v1", "locale": locale, "humanApproval": not record.get("rehearsal"),
            "rehearsal": bool(record.get("rehearsal")), **self.track_hashes(run),
            "trackSeconds": read_json(run / "schedule.json")["summary"]["trackSeconds"],
            "reviewMode": mode, "reviewModeBasis": listening.get("basis"), "listening": listening,
            "reviewScope": ({"mode": "review_events", "units": shared["counts"]["rows"], "issueUnits": shared["counts"]["issues"],
                             "heardUnits": shared["counts"]["heard"],
                             "approvedByDefaultUnits": max(0, shared["counts"]["rows"] - shared["counts"]["issues"]),
                             # "combined": several reviewers' listening put together reached the whole track and none of them did alone
                             "listeningScope": listening["scope"], "listeners": [entry["actor"] for entry in listening["reviewers"]],
                             "evidence": shared["evidence"]} if shared else
                            {"mode": scope.get("mode") or "page_checks", "units": scope.get("units"), "issueUnits": scope.get("issueUnits"),
                             "heardUnits": scope.get("heardUnits"),
                             "approvedByDefaultUnits": max(0, scope["units"] - scope["issueUnits"])
                             if counted and scope.get("mode") == "default_approve_unmarked" else 0}),
            "perSentence": decision["payload"].get("rows") or {}, "decisionId": item["decisionId"],
            "earlierRounds": rounds,
            "reviewer": item["reviewer"], "approvedAt": item["receivedAt"],
            "authority": self.config["authorizations"]["pageDecisions"]})
        locales = self.kickoff(record)["decisions"]["locales"]
        left = [l for l in locales if l != locale and not (path.parent / f"{l}.json").is_file()]
        return sha256_file(path), (T("其余语言的整轨听审", "the track reviews for the other languages") if left
                                   else T("演练到此结束", "the rehearsal ends here") if record.get("rehearsal")
                                   else T("准备发布，之后需要授权", "preparing to publish; an authorization is needed after that") if self.publishes(record) else NEXT_AFTER_TRACKS)

    def queue_repair(self, record: dict, item: dict) -> None:
        """Keep the reviewer's marked sentences with the track they heard, and send this language back to the repair stage."""
        decision = item["decision"]
        locale = decision["locale"]
        run = self.locale_run(record, locale)
        if decision["bindings"] != self.track_hashes(run):
            raise StageError("stale", T("音轨或译文在提交后变了", "The track or its translation changed after the decision was submitted"))
        repairs = record.setdefault("repairs", {}).setdefault(locale, [])
        if any(entry["decisionId"] == item["decisionId"] for entry in repairs):
            return
        shared = self.events_review(record, item)
        # with review events the marks are everyone's, as computed here; the decision was checked against them
        marks, tag = (shared["marks"] if shared else decision["payload"].get("rows") or {}), f"r{decision['revision']}"
        rows = {unit: {"tags": (marks.get(unit) or {}).get("tags") or [], "note": (marks.get(unit) or {}).get("note") or ""}
                for unit in decision["payload"]["issueIds"]}
        (run / "repair").mkdir(exist_ok=True)
        review_gates.write_json(run / "repair" / f"issues-{tag}.json", {
            "schemaVersion": "weekly-auto-track-issues-v1", "locale": locale, "revision": decision["revision"], "decisionId": item["decisionId"],
            "receivedAt": item["receivedAt"], "reviewer": item["reviewer"], "trackHashes": decision["bindings"],
            "listening": shared["listening"] if shared else decision["payload"].get("listening") or {},
            **({"reviewEvents": shared["evidence"]} if shared else {}), "note": decision.get("note"), "rows": rows})
        repairs.append({"round": tag, "decisionId": item["decisionId"], "state": "queued", "issues": len(rows)})
        for stage in [prefix + locale for prefix in LOCALE_STAGES[1:]] + ["wait.tracks", "l3.verdict", "handoff"]:
            record["stages"].pop(stage, None)

    def stage_l3_verdict(self, record: dict) -> str:
        folder = self.store.production_dir(record["production"]) / "reviews"
        reviews = {locale: read_json(folder / f"{locale}.json") for locale in self.kickoff(record)["decisions"]["locales"]}
        modes = [review["reviewMode"] for review in reviews.values()]
        rehearsal = bool(record.get("rehearsal"))
        out = self.work_root / "artifacts" / "sentence-first-agent" / f"{record['production']}-review" / "human-review-verdict.json"
        first = next(iter(reviews.values()))
        scope_of = lambda review: (review.get("reviewScope") or {}).get("listeningScope")
        combined = [locale for locale, review in reviews.items() if scope_of(review) == "combined"]
        review_gates.write_json(out, {
            "schemaVersion": "sentence-first-human-review-verdict-v1", "pageId": None,
            "verdict": "rehearsal" if rehearsal else "approved",
            "reviewer": f"{first['reviewer'].get('name') or first['reviewer']['login']} ({first['reviewer']['source']}, review page)",
            "reviewedAt": max(review["approvedAt"] for review in reviews.values()),
            "note": ("演练，不是人工听审，不能用于发布。" if rehearsal else "每种语言的结论在审核页提交；听审方式按页面实测记录，见各语言。"
                     + ("其中 " + "、".join(combined) + " 的整轨是几位审核人听过的部分合计，没有一位审核人单独听完整轨。" if combined else "")),
            "reviewMode": "whole_track" if all(mode == "whole_track" for mode in modes) else "flagged_only" if all(mode in ("whole_track", "flagged_only") for mode in modes) else "partial",
            "locales": {locale: {**{key: review[key] for key in ("trackWavSha256", "trackSeconds", "reviewMp3Sha256", "reviewMode", "reviewModeBasis", "approvedAt", "decisionId")},
                                 **({"listeningScope": scope_of(review), "listeners": len(review["reviewScope"]["listeners"])}
                                    if (review.get("reviewScope") or {}).get("mode") == "review_events" else {})}
                        for locale, review in reviews.items()}})
        return "done"

    # ---- decisions
    def apply_decisions(self, record: dict, *, retry_failed: bool = False) -> None:
        for item in self.store.pending(record["production"], retry_failed=retry_failed):
            decision, gate_id = item["decision"], item["decision"]["gateId"]
            kind = decision["kind"]

            def done(outcome, **fields):
                if outcome == "applied":
                    # Downstream resets and repair reservations must survive before this decision leaves the queue.
                    self.save(record)
                self.store.record_outcome(record["production"], gate_id, item["decisionId"], outcome, **fields)

            try:
                if kind not in ("decisions", "english", "track", "publish", "confirm", "poster"):
                    raise StageError("unsupported", T("这一步还没有接到自动流程", "This step is not handled by the automatic flow yet"))
                self.check_against_events(record, item)
                if kind == "english" and uses_gemini(record) and self.gemini_edit_round(record, item):
                    done("applied", next_stage=T("英文分组或提示已改变，请核对新版", "Check the revised English grouping or flags"))
                    self.notice(record, "decision.changes_requested", kind=kind, gate_id=gate_id, locale=None,
                                once=f"regroup:{item['decisionId']}", count=1)
                    continue
                if decision["verdict"] == "changes_requested":
                    edits = (decision["payload"].get("edits") or {}) if kind == "english" else {}
                    count = sum(len(edits.get(name) or []) for name in ("replace", "splitBefore", "mergeWithPrevious", "drop"))
                    if count:
                        self.rebuild_english(record, item)        # the reviewer's own edits: apply them and show the next version
                    if kind == "track":
                        count = len(decision["payload"].get("issueIds") or [])
                        if count:
                            self.queue_repair(record, item)       # the marked sentences: reword, render again, show the next version
                    following = self.poster_next(record, item) if kind == "poster" else None
                    done("applied", next_stage=following or ((T("按提交的修改重出一版，届时再请批准", "a new version with the submitted edits, which then comes back for approval") if kind == "english"
                                                              else T("按标出的句子改字重配，届时再请听审", "the marked sentences are reworded and re-dubbed, and the track then comes back for review")) if count else None))
                    self.notice(record, "decision.changes_requested", kind=kind, gate_id=gate_id, locale=decision.get("locale"),
                                once=f"changes:{item['decisionId']}", count=count or 1)
                    continue
                if kind == "english" and self.realign_round(record, item):
                    # approved with text edits, and the aligned edit moved a sentence edge: only those come back
                    done("applied", next_stage=T("改字后重新对齐，边界移动较大的句子再请确认", "the edited text was aligned again; sentences whose edge moved come back for a look"))
                    self.notice(record, "decision.changes_requested", kind=kind, gate_id=gate_id, locale=None,
                                once=f"realign:{item['decisionId']}", count=len(read_json(self.source_run(record) / "layer1" / "candidate" / "english-realign.json")["movedUnits"]))
                    continue
                if kind == "english" and self.scripture_recut(record, item):
                    # confirmed readings whose verses are not one per sentence: cut the table at the verses, then ask again
                    done("applied", next_stage=T("按节重切之后，再请批准英文表", "the transcript is re-split at the verses and then comes back for approval"))
                    self.notice(record, "decision.changes_requested", kind=kind, gate_id=gate_id, locale=None,
                                once=f"recut:{item['decisionId']}", count=1)
                    continue
                receipt, following = {"decisions": self.apply_kickoff, "english": self.apply_english, "track": self.apply_track,
                                      "publish": self.apply_publish, "confirm": self.apply_confirm, "poster": self.apply_poster}[kind](record, item)
                done("applied", receipt_sha256=receipt, next_stage=following)
                self.notice(record, "decision.applied", kind=kind, gate_id=gate_id, locale=decision.get("locale"), once=f"applied:{item['decisionId']}", verdict="批准",
                            reviewer=item["reviewer"].get("name") or item["reviewer"]["login"], next=following)
            except (StageError, OSError) as exc:
                if isinstance(exc, OSError):
                    error = type(exc).__name__
                    exc = StageError("process", T(f"应用审核决定时文件读写失败（{error}）", f"A file operation failed while applying the decision ({error})"))
                if exc.error_class == "stale":
                    done("rejected_stale", message=exc.message)
                    if not (exc.event == "decision.reopened_by_review" and self.hold_reopened(record, gate_id)):
                        self.notice(record, exc.event if exc.event.startswith("decision.") else "decision.rejected_stale",
                                    kind=kind, gate_id=gate_id, locale=decision.get("locale"), once=f"stale:{item['decisionId']}")
                    # the notice says "open the new version": build that version from what the files are now
                    again = {"decisions": ["gate.decisions", "wait.review"], "english": ["l1.scripture", "l1.rows", "gate.english", "wait.review"],
                             "track": [f"gate.track.{decision.get('locale')}", "wait.tracks"],
                             "publish": ["gate.publish", "wait.publish"], "confirm": ["gate.confirm", "wait.confirm"],
                             "poster": ["gate.poster", "wait.poster"]}[kind]
                    for stage in again + ["l3.verdict", "handoff"]:
                        record["stages"].pop(stage, None)
                    self.save(record)
                else:
                    retryable = exc.error_class == "process"
                    done("failed", message=exc.message, retryable=retryable)
                    reason = (T(f"{exc.message}。故障恢复后可在生产机重试这份决定。",
                                f"{review_gates.en(exc.message)}. The production Mac can retry this decision after recovery.")
                              if retryable else exc.message)
                    self.notice(record, "decision.failed", kind=kind, gate_id=gate_id, locale=decision.get("locale"), once=f"failed:{item['decisionId']}", reason=reason)
            self.log(record["production"], "decision.handled", decisionId=item["decisionId"], gate=gate_id,
                     outcome=self.store.outcome(record["production"], gate_id, item["decisionId"])["outcome"])
        self.late_review_events(record)
        try:
            self.review_step_notices(record)
        except Exception as exc:  # noqa: BLE001 - telling people about a step never stops the production
            self.log(record["production"], "notice.failed", noticeEvent="review.step_notices", error=type(exc).__name__)

    def check_against_events(self, record: dict, item: dict) -> None:
        """Before acting on a decision of a step that saves review events: compute the shared state
        again and compare. A different opinion that arrived after the decision was accepted reopens
        the step at its current content; an approval never covers an objection its sender did not
        see. Then write what the decision rested on, once, next to the gate.

        The check only reads the page data of the decision's own revision. When the driver already
        moved on (a crash after the edits were applied) there is nothing left to compare with."""
        decision, production, gate_id = item["decision"], record["production"], item["decision"]["gateId"]
        events = review_events.EventStore(self.store)
        gate = self.store.gate(production, gate_id)
        if not events.enabled(gate) or gate["revision"] != decision["revision"]:
            return
        evidence_path = self.store.gate_dir(production, gate_id) / f"review-evidence-{item['decisionId']}.json"
        if evidence_path.is_file():
            return                                             # checked and recorded before an interruption
        state = events.state(production, gate_id)
        try:
            review_events.check_decision(state, decision, actor=None, recheck=True)
        except review_gates.GateError as error:
            self.log(production, "decision.events_differ", decisionId=item["decisionId"], gate=gate_id, code=error.code, details=error.details)
            raise StageError("stale", T("提交之后又有不同的审核意见，这一步按现在的内容重开", "A different review opinion arrived after the decision was sent, so the step reopens at its current content"),
                             event="decision.reopened_by_review") from error
        if state["eventCount"]:
            records, _ = events.records(production, gate_id)
            review_gates.write_once(evidence_path, review_events.evidence(
                state, records, gate=gate, decision_record=item, roster_sha=review_events.Roster.load(self.store).sha256()))

    def late_review_events(self, record: dict) -> None:
        """Opinions that arrived after a step was approved are kept and applied to nothing. When they
        would have changed the result, the publish authorization lists them at once and the owner is
        told: one notice per step for a burst, with the count as it is when the notice goes out."""
        events = review_events.EventStore(self.store)
        told, shown, fresh = record.setdefault("lateReviewEvents", {}), record.setdefault("lateOpinionsShown", {}), False
        for gate in self.store.gates(record["production"]):
            if not events.enabled(gate) or gate["state"] != "applied":
                continue
            late = events.late(record["production"], gate["gateId"])
            count = len(late["events"])
            if not late["changes"]:
                continue
            step = f"{gate['gateId']}#r{gate['revision']}"       # late() counts the current revision; so do these
            if count > shown.get(step, 0):
                shown[step], fresh = count, True
            if count <= told.get(step, 0):
                continue
            slot = self.notice_slot(record, gate["gateId"], "late")
            if self.told_recently(slot):
                continue                                       # more within a few minutes: the next pass tells it with the rest
            slot["at"], told[step] = review_gates.now_iso(), count
            self.log(record["production"], "decision.late_opinions", gate=gate["gateId"], count=count)
            self.notice(record, "decision.late_opinions", kind=gate["kind"], gate_id=gate["gateId"], locale=gate.get("locale"),
                        once=f"late:{gate['gateId']}:{gate['revision']}:{count}", count=count)
        if fresh:
            self.publish_sees_late_opinions(record)

    # ---- notices about several reviewers on one step: one per step for a burst
    def notice_slot(self, record: dict, gate_id: str, name: str) -> dict:
        return record.setdefault("reviewNotices", {}).setdefault(gate_id, {}).setdefault(name, {})

    def told_recently(self, slot: dict) -> bool:
        """Whether this step got this kind of notice within the last few minutes (config
        review.events.noticeGapMinutes). What is held back goes out with the driver's next pass
        after that; the driver's LaunchAgent runs every five minutes."""
        minutes = ((self.config.get("review") or {}).get("events") or {}).get("noticeGapMinutes", NOTICE_GAP_MINUTES)
        at = slot.get("at")
        return bool(at) and dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(at) < dt.timedelta(minutes=float(minutes))

    def hold_reopened(self, record: dict, gate_id: str) -> bool:
        """A step that was reopened by a new opinion a few minutes ago and is reopened again: the
        second notice waits (review_step_notices sends one for all of them if the step still waits)."""
        slot = self.notice_slot(record, gate_id, "reopened")
        if self.told_recently(slot):
            slot["held"] = slot.get("held", 0) + 1
            self.log(record["production"], "notice.held", noticeEvent="decision.reopened_by_review", gate=gate_id, held=slot["held"])
            return True
        slot.update(at=review_gates.now_iso(), held=0)
        return False

    def review_step_notices(self, record: dict) -> None:
        """What the people who are not on the page have to hear about a step that several reviewers
        work on: that two of them disagree and somebody has to settle it (once per new place, one
        notice per step for a burst), that the step was reopened again (held back by hold_reopened),
        and that somebody's saved actions are not counted because the roster does not list them."""
        events, production = review_events.EventStore(self.store), record["production"]
        for gate in self.store.gates(production):
            if not events.enabled(gate):
                continue
            gate_id, about = gate["gateId"], {"kind": gate["kind"], "gate_id": gate["gateId"], "locale": gate.get("locale")}
            records, _ = events.records(production, gate_id)
            for login, count in sorted(review_events.unlisted(records).items()):
                tag = hashlib.sha256(login.encode("utf-8")).hexdigest()[:12]         # the sign-in itself stays out of the log
                key = f"unlisted:{gate_id}:{tag}"
                if key in record.setdefault("notices", {}):
                    continue
                self.log(production, "review.unlisted_reviewer", gate=gate_id, signIn=tag, count=count)
                self.notice(record, "review.unlisted_reviewer", **about, once=key, who=review_events.masked_login(login), count=count)
            held = (record.get("reviewNotices") or {}).get(gate_id, {}).get("reopened") or {}
            if gate["state"] == "applied":
                held.pop("held", None)                         # it went through since: nothing left to say
            if gate["state"] != "open":
                continue
            now = review_gates.now_iso()
            if held.get("held") and not self.told_recently(held):
                held.update(at=now, held=0, told=held.get("told", 0) + 1)
                self.notice(record, "decision.reopened_by_review", **about, once=f"reopened:{gate_id}:{held['told']}")
            if not records:
                continue
            places = review_events.disagreements(events.state(production, gate_id))
            slot = (record.get("reviewNotices") or {}).get(gate_id, {}).get("disagreement") or {}
            if not places and not slot:
                continue
            slot = self.notice_slot(record, gate_id, "disagreement")
            # a place that was settled and is disputed again is news again; one that stays disputed is not
            known = [place for place in slot.get("places", []) if place in places] if slot.get("revision") == gate["revision"] else []
            slot.update(revision=gate["revision"], places=known)
            if set(places) - set(known) and not self.told_recently(slot):
                slot.update(places=places, at=now, told=slot.get("told", 0) + 1)
                self.log(production, "review.disagreement", gate=gate_id, revision=gate["revision"], count=len(places))
                self.notice(record, "review.disagreement", **about, once=f"disagreement:{gate_id}:{slot['told']}", count=len(places))

    def realigns(self, manifest: dict) -> bool:
        """A table built on the gpt-transcribe base is aligned again after its text is edited (DEV-L1-007)."""
        return bool((manifest.get("input") or {}).get("textBase"))

    def revise_english(self, record: dict, candidate_path: Path, edits_path: Path, out: Path) -> dict:
        """The reviewer's edits on the table they saw, written to `out`; replaced text is aligned again there.

        Returns english-realign.json (or None when nothing was re-timed): every unit is re-timed from one
        alignment pass over the edited text, and units whose edge moved more than the threshold are named."""
        layer1 = self.source_run(record) / "layer1"
        manifest = read_json(candidate_path)
        if uses_gemini(record):
            self.check_gemini(record, manifest)
        boundaries = candidate_path.parent / "english-boundaries.json"
        (out / "english-realign.json").unlink(missing_ok=True)
        command = [self.python, str(EXP / "l1_anchor.py"), "revise", "--candidate", str(candidate_path), "--edits", str(edits_path),
                   "--out", str(out), *self.crosscheck_args(layer1, manifest)]
        if boundaries.is_file():
            command += ["--boundaries", str(boundaries)]
        self.step(record, "应用修改", command)
        applied = read_json(out / "english-edits-applied.json")
        if uses_gemini(record) or not applied["replaced"] or not self.realigns(manifest):
            return None
        self.worker(record, T("改字后重新对齐", "Aligning the edited text again"),
                    T(f"{len(applied['replaced'])} 句改了字，整篇重新对齐", f"{len(applied['replaced'])} sentence(s) edited; the whole table is aligned again"))
        self.step(record, "重对齐输入", [self.python, str(EXP / "l1_anchor.py"), "realign-raw", "--manifest", str(out / "anchor-manifest.json"),
                                    "--out", str(out / "realign-raw.json")])
        self.align(record, out / "realign-raw.json", out / "realign-aligned.json", out / "realign-words.json", "realign")
        threshold = float(self.config["transcription"].get("realignReviewSeconds", 0.3))
        self.step(record, "重对齐", [self.python, str(EXP / "l1_anchor.py"), "realign-apply", "--manifest", str(out / "anchor-manifest.json"),
                                  "--aligned", str(out / "realign-aligned.json"), "--threshold", repr(threshold), "--out", str(out),
                                  *self.crosscheck_args(layer1, manifest)])
        return read_json(out / "english-realign.json")

    def english_table_of(self, record: dict, item: dict) -> Path:
        """The table an English decision is about: the candidate, or the copy an earlier run of this
        same decision kept in candidates/r<N> before it started to rebuild the candidate and stopped.

        Without the second case a rebuild that was interrupted left other hashes on disk than the
        decision's; the next run called the decision stale and the reviewers' edits looked lost. The
        copy is only ever made for a decision on that revision, and a decision is taken off the list
        once its outcome is recorded, so a pending decision bound to the copy is that same decision."""
        run, decision = self.source_run(record), item["decision"]
        candidate = run / "layer1" / "candidate" / "anchor-manifest.json"
        if decision["bindings"] == self.english_bindings(record, read_json(candidate)):
            return candidate
        kept = run / "layer1" / "candidates" / f"r{decision['revision']}" / "anchor-manifest.json"
        if kept.is_file() and decision["bindings"] == self.english_bindings(record, read_json(kept)):
            return kept
        raise StageError("stale", T("句表在提交后变了", "The transcript changed after the decision was submitted"))

    def rebuild_english(self, record: dict, item: dict, edits: dict | None = None, prepared: Path | None = None) -> None:
        """Apply the edits of a request for changes to the candidate it was about, and queue the next review round.

        `prepared` is a directory where these edits were already applied and aligned (an approval whose
        re-alignment moved a boundary): its files become the next candidate as they are."""
        run, decision = self.source_run(record), item["decision"]
        layer1, candidate = run / "layer1", run / "layer1" / "candidate"
        earlier = layer1 / "candidates" / f"r{decision['revision']}"
        resumed = self.english_table_of(record, item) != candidate / "anchor-manifest.json"
        folder = self.store.gate_dir(record["production"], decision["gateId"])
        edits_path = folder / f"edits-{item['decisionId']}.json"
        review_gates.write_json(edits_path, edits if edits is not None else (decision["payload"].get("edits") or {}))
        if not resumed:
            earlier.mkdir(parents=True, exist_ok=True)
            # the table last: its copy is what says "this decision's rebuild has started" (english_table_of)
            for name in ("scripture.json", "english-boundaries.json", "anchor-manifest.json"):
                if (candidate / name).is_file():
                    shutil.copyfile(candidate / name, earlier / name)
        try:
            # staged next to the candidate, so it keeps the decision's binding until the new table is complete
            with tempfile.TemporaryDirectory(prefix=".revised-english-", dir=layer1) as directory:
                staged = Path(directory)
                if prepared is None:
                    # from the kept copy, so a run that stopped half way is simply done again
                    self.revise_english(record, earlier / "anchor-manifest.json", edits_path, staged)
                else:
                    for name in CANDIDATE_FILES:
                        if (prepared / name).is_file():
                            shutil.copyfile(prepared / name, staged / name)
                self.sync_words(staged / "anchor-manifest.json", staged / "words.json")
                # Preserve the old binding while revising and aligning its replacement.
                for name in CANDIDATE_FILES[1:]:
                    if (staged / name).is_file():
                        (staged / name).replace(candidate / name)
                    else:
                        (candidate / name).unlink(missing_ok=True)
                (staged / "words.json").replace(layer1 / "words.json")
                (staged / "anchor-manifest.json").replace(candidate / "anchor-manifest.json")
        except StageError as exc:
            raise StageError("process", exc.message) from exc
        applied = read_json(candidate / "english-edits-applied.json")
        history = layer1 / "reviewer-edits-history.ndjson"
        recorded = history.is_file() and any(f'"decisionId": "{item["decisionId"]}"' in line for line in history.read_text(encoding="utf-8").splitlines())
        if not recorded:
            with history.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"decisionId": item["decisionId"], "receivedAt": item["receivedAt"], **applied}, ensure_ascii=False) + "\n")
        for stage in ("l1.scripture", "l1.rows", "gate.english", "wait.review", "handoff"):
            record["stages"].pop(stage, None)

    def gemini_edit_round(self, record: dict, item: dict) -> bool:
        """Reject unmappable edits. A new grouping or changed warnings need the revised page first."""
        from l1_anchor import revise_manifest
        from tongxing_production.source.gemini_layer1 import boundary_hints

        decision = item["decision"]
        edits = decision["payload"].get("edits") or {}
        if not any(edits.values()):
            return False
        table = read_json(self.english_table_of(record, item))
        self.check_gemini(record, table)
        try:
            revised, changes = revise_manifest(table, edits)
        except (ValueError, SystemExit) as exc:
            raise StageError("stale", T(
                "修改不能逐词对应原声，请只做一对一订正。增删词或不明确的修改需要人工定位。",
                "The edit cannot be mapped to the original words. Use one-for-one corrections. "
                "Insertions, deletions and ambiguous edits require manual timing.")) from exc
        if decision["verdict"] != "approved":
            return False
        if (changes["splits"] or changes["merges"]
                or boundary_hints(revised)["units"] != boundary_hints(table)["units"]
                or any(before["boundary"]["clauseComplete"] != after["boundary"]["clauseComplete"]
                       for before, after in zip(table["sourceUnits"], revised["sourceUnits"]))):
            self.rebuild_english(record, item)
            return True
        return False

    def realign_check_dir(self, record: dict, item: dict) -> Path:
        return self.source_run(record) / "layer1" / "realign-check" / item["decisionId"]

    def realign_round(self, record: dict, item: dict) -> bool:
        """An approval with text edits on a gpt-transcribe table: align the edited table first.

        If no sentence edge moved more than the threshold the approval goes ahead on the aligned table
        (apply_english takes the prepared files). Otherwise the aligned table is the next candidate and
        only the moved sentences are flagged for the reviewer (True); Scripture answers follow the verses."""
        run, decision = self.source_run(record), item["decision"]
        edits = decision["payload"].get("edits") or {}
        if uses_gemini(record) or not edits.get("replace"):
            return False
        table = self.english_table_of(record, item)                # stale unless it is this decision's table
        if not self.realigns(read_json(table)):
            return False
        check = self.realign_check_dir(record, item)
        shutil.rmtree(check, ignore_errors=True)
        check.mkdir(parents=True)
        edits_path = self.store.gate_dir(record["production"], decision["gateId"]) / f"edits-{item['decisionId']}.json"
        review_gates.write_json(edits_path, edits)
        try:
            report = self.revise_english(record, table, edits_path, check)
        except StageError as exc:
            raise StageError("process", exc.message) from exc
        if not report or not report["movedUnits"]:
            return False
        scripture = read_json(table.parent / "scripture.json")     # the spans the answers were given on, also when this run goes on from the kept copy
        answers = ((decision["payload"].get("scripture") or {}).get("spans")) or {}
        if scripture and answers:
            spans = {span["spanId"]: span for span in scripture["spans"]}
            review_gates.write_json(run / "layer1" / "scripture-carry.json",
                                    {spans[span_id]["canonicalRef"]: value for span_id, value in answers.items() if span_id in spans})
        self.rebuild_english(record, item, prepared=check)
        return True

    def scripture_recut(self, record: dict, item: dict) -> bool:
        """The reviewer's answer on each scripture span of an approved English table.

        A confirmed reading whose verses are not one per sentence is cut at the verses first (the
        reviewer's choice of 2026-11-29): the table is rebuilt with the cut, the confirmations follow
        the verses into the next round, and the approval is asked again (True). Otherwise the span
        review receipt is written for Layer 2 and the approval goes ahead (False)."""
        run, decision = self.source_run(record), item["decision"]
        layer1, candidate = run / "layer1", run / "layer1" / "candidate"
        scripture = read_json(candidate / "scripture.json")
        if scripture is None:
            return False
        if decision["bindings"].get("scriptureJsonSha256") != json_sha(scripture):
            raise StageError("stale", T("读经标记在提交后变了", "The Scripture marks changed after the decision was submitted"))
        answers = ((decision["payload"].get("scripture") or {}).get("spans")) or {}
        spans = {span["spanId"]: span for span in scripture["spans"]}
        if set(answers) - set(spans) or any(value not in ("confirmed", "as_spoken") for value in answers.values()):
            raise StageError("process", T("读经结论里有不认识的段落或取值", "The Scripture answers name a reading or a value that is not known"))
        undecided = [span_id for span_id, span in spans.items() if span["decision"]["status"] == "pending" and span_id not in answers]
        if undecided:
            raise StageError("process", T(f"还有 {len(undecided)} 段读经没有给结论：{'、'.join(undecided)}", f"{len(undecided)} Scripture reading(s) still have no answer: {', '.join(undecided)}"))
        confirmed = [spans[span_id] for span_id, value in answers.items() if value == "confirmed"]
        cuts = [span for span in confirmed if span["kind"] == "direct_quote" and span["recut"]["needed"]]
        reviewer = dict(decision["payload"].get("edits") or {})
        # Merges and drops renumber the table, so the spans would point at other units: mark and ask again.
        regrouped = any(reviewer.get(name) for name in ("splitBefore", "mergeWithPrevious", "drop"))
        if cuts or (confirmed and regrouped):
            edits = {"replace": reviewer.get("replace") or {}, "drop": reviewer.get("drop") or [],
                     "splitBefore": [cut for span in cuts for cut in span["recut"]["splitBefore"]],
                     "mergeWithPrevious": sorted({*reviewer.get("mergeWithPrevious", []),
                                                  *(unit for span in cuts for unit in span["recut"]["mergeWithPrevious"])})}
            review_gates.write_json(layer1 / "scripture-carry.json",
                                    {spans[span_id]["canonicalRef"]: value for span_id, value in answers.items()})
            self.rebuild_english(record, item, edits=edits)
            return True
        review_gates.write_json(layer1 / "scripture.json", scripture)
        review_gates.write_json(layer1 / "scripture-review.json", {
            "schemaVersion": "sermon-scripture-span-review-v1", "scriptureJsonSha256": json_sha(scripture),
            "humanApproval": not record.get("rehearsal"),
            "reviewedBy": item["reviewer"].get("name") or item["reviewer"]["login"], "reviewedAt": item["receivedAt"],
            "spans": [{"spanId": span_id, "decision": answers.get(span_id, "as_spoken")} for span_id in sorted(spans)]})
        return False

    def apply_kickoff(self, record: dict, item: dict) -> tuple[str, str]:
        decision, source = item["decision"], record["source"]
        # A submission made before the switch was about the Torch voices the old page offered.
        legacy = decision["bindings"] != self.kickoff_bindings(record)
        if legacy and decision["bindings"] != self.kickoff_bindings(record, legacy=True):
            raise StageError("stale", T("来源文件或页面给出的默认选项在提交后变了", "The source file, or the defaults the page offered, changed after the decision was submitted"))
        payload = decision["payload"]
        chosen, window = payload["decisions"], payload["window"]
        if chosen.get("form") != "full":
            raise StageError("unsupported", T("片段形态还不能自动处理，请在生产机上按 runbook 手工开工", "Clips can't be processed automatically yet; please start by hand on the production machine, following the runbook"))
        if abs(window["start"]) > 0.01 or abs(window["end"] - source["durationSeconds"]) > 0.01:
            raise StageError("unsupported", T("目前只能自动处理整段媒体；改了起止时间就要在生产机上手工处理", "Only the whole file can be processed automatically for now; a changed start or end has to be handled by hand on the production machine"))
        options, profiles = self.available_voices("torch" if legacy else self.tts_runtime())
        speaker = next((o for o in options if o["value"] == chosen.get("speakerId")), None)
        if not speaker or any(locale not in speaker["locales"] for locale in chosen["locales"]) or not speaker["checkpointReady"]:
            if self.remote is not None and self.remote_error:
                raise StageError("unsupported", T(
                    f"渲染机 {self.local.get('ttsHost')} 连不上，先把它叫醒再开工：{self.remote_error[:120]}",
                    f"The render Mac {self.local.get('ttsHost')} is unreachable; wake it and start again: {self.remote_error[:120]}"))
            raise StageError("unsupported", T("所选讲员的声音不支持某种语言，或声音文件还没有就位", "The chosen speaker's voice does not support one of the languages, or the voice file is not in place"))
        passages = self.kickoff_passages(record, payload)
        answered = self.fields_review(record, item)
        path = self.store.production_dir(record["production"]) / "kickoff.json"
        review_gates.write_json(path, {
            "schemaVersion": "weekly-auto-kickoff-v1", "production": record["production"], "humanApproval": not record.get("rehearsal"),
            "rehearsal": bool(record.get("rehearsal")), "decisions": chosen, "title": payload["title"], "window": window,
            "passages": passages, "ttsIdentity": profiles[speaker["value"]],
            "deliverables": payload["deliverables"], "changedFromDefaults": payload.get("changedFromDefaults", []),
            "sourceMediaSha256": source["sha256"], "decidedBy": item["reviewer"], "decidedAt": item["receivedAt"],
            "decisionId": item["decisionId"], "authority": self.config["authorizations"]["pageDecisions"],
            # who chose each value that is not the page's default; the approval is still the one decision above
            **({"reviewEvents": {"answeredBy": answered["answeredBy"], "evidence": answered["evidence"]}} if answered else {})})
        record["ttsIdentity"] = profiles[speaker["value"]]
        record["episode"].update(speaker=speaker["label"], title=payload["title"]["titles"].get("zh-Hans") or record["episode"].get("title"))
        lacking = self.resolved_title(record)["missing"] if chosen.get("publish") in weekly_auto_publish.ENVIRONMENT else []
        if lacking:
            self.notice(record, "title.pending", once="title.pending", missing="、".join(weekly_title.names(lacking)), sunday=record["sunday"])
        following = {"rerun": T("按填写的经文段重做读经标记，英文表出新一版后再请批准", "the Scripture marks are redone for the passages entered, and a new version of the English transcript then comes for approval"),
                     "not_applied_english_already_approved": T("英文表已经批准，读经标记没有按新填的经文段重做", "the English transcript was already approved, so the Scripture marks were not redone for the newly entered passages"),
                     }.get(passages["detection"], T("英文表批准", "English transcript approval"))
        if passages["unparsed"]:
            following = T(f"{following}；经文段「{'、'.join(passages['unparsed'])}」没有认出来，没有用它",
                          f"{following.en}; the passage “{', '.join(passages['unparsed'])}” could not be read and was not used")
        return sha256_file(path), following

    def kickoff_passages(self, record: dict, payload: dict) -> dict:
        """The reading declared on the kickoff page, and what it did to the scripture marks.

        A declared passage only widens where readings are looked for (its chapters become candidate
        chapters), so one that cannot be read never fails the kickoff: it is recorded as not understood.
        A changed list re-marks the candidate table right away, so an English decision made on the
        earlier marks no longer matches its hashes and is asked again. Once the English table is
        approved the marks are part of it and stay as they are; the record says so."""
        current, source = self.declared_passages(record), (record.get("scripture") or {}).get("source") or "none"
        if "passages" not in payload:                       # a page from before this field: the title table's reading stays
            return {"declared": current, "unparsed": [], "source": source, "detection": "unchanged"}
        texts = payload["passages"]
        if not isinstance(texts, list) or len(texts) > 12 or any(not isinstance(text, str) or len(text) > 200 for text in texts):
            raise StageError("process", T("开工决定里的经文段格式不对", "The passages in the kickoff decision are not in a readable form"))
        read = l1_scripture.read_passages(texts)
        result = {"declared": read["understood"], "unparsed": read["unparsed"], "source": "kickoff_page"}
        layer1 = self.source_run(record) / "layer1"
        marked = read_json(layer1 / "candidate" / "scripture.json")
        # what the marks on disk were made with, which is what a change is measured against
        used = list(dict.fromkeys(entry["declared"] for entry in marked["declaredPassages"])) if marked else current
        if not self.scripture_enabled() or read["understood"] == used:
            record["scripture"] = {"passages": read["understood"], "source": "kickoff_page"}
            return {**result, "detection": "unchanged" if self.scripture_enabled() else "disabled"}
        if (layer1 / "english-source.json").is_file():
            return {**result, "detection": "not_applied_english_already_approved", "detectionUsed": used}
        record["scripture"] = {"passages": read["understood"], "source": "kickoff_page"}
        if marked is None:
            return {**result, "detection": "pending"}        # the marks have not been made yet: they will use this list
        self.stage_l1_scripture(record)
        for stage in ("l1.rows", "gate.english", "wait.review", "handoff"):
            record["stages"].pop(stage, None)
        return {**result, "detection": "rerun"}

    def apply_english(self, record: dict, item: dict) -> tuple[str, str]:
        run, decision = self.source_run(record), item["decision"]
        layer1, candidate = run / "layer1", run / "layer1" / "candidate"
        manifest = read_json(candidate / "anchor-manifest.json")
        if decision["bindings"] != self.english_bindings(record, manifest):
            raise StageError("stale", T("句表在提交后变了", "The transcript changed after the decision was submitted"))
        folder = self.store.gate_dir(record["production"], decision["gateId"])
        edits_path = folder / f"edits-{item['decisionId']}.json"
        review_gates.write_json(edits_path, decision["payload"].get("edits") or {})
        record_path = folder / "decisions" / f"{item['decisionId']}.json"
        prepared = self.realign_check_dir(record, item)
        try:
            native = uses_gemini(record)
            if not native and (prepared / "english-realign.json").is_file():  # realign_round aligned these edits already
                for name in CANDIDATE_FILES:
                    (layer1 / name).unlink(missing_ok=True)
                    if (prepared / name).is_file():
                        shutil.copyfile(prepared / name, layer1 / name)
            else:
                self.revise_english(record, candidate / "anchor-manifest.json", edits_path, layer1)
            self.sync_words(layer1 / "anchor-manifest.json", layer1 / "words.json")
            if native:
                self.check_gemini(record, read_json(layer1 / "anchor-manifest.json"))
                timing_model = GEMINI_ROUTE
                text = {"text": layer1 / "raw-gemini.txt", "model": GEMINI_ROUTE}
            else:
                timing_model = {"whisperx": "whisperx", "cohere": "cohere"}.get(
                    self.timeline_backend(), self.config["transcription"]["timingModel"])
                text = self.text_pass(layer1)
            upload = run / "source" / ("source.wav" if native else "sermon-upload.mp3")
            command = [self.python, str(EXP / "l1_english_source.py"), "--anchor", str(layer1 / "anchor-manifest.json"),
                       "--words", str(layer1 / "words.json"), "--raw-text", str(text["text"]),
                       "--upload", str(upload), "--media", str(run / "source" / "episode.mp4"),
                       "--review-csv", str(layer1 / "english-review.csv"), "--decision", str(record_path),
                       "--authority", "config/weekly-sermon-auto.json#authorizations.pageDecisions",
                       "--root", str(self.work_root), "--out", str(layer1 / "english-source.json"),
                       "--timing-model", timing_model, "--timing-note", self.timeline_notes(layer1, manifest)["zh"],
                       "--text-model", text["model"]]
            evidence_path = folder / f"review-evidence-{item['decisionId']}.json"
            if evidence_path.is_file():
                command += ["--review-evidence", str(evidence_path)]
            summary = json.loads(self.step(record, "英文来源包", command + (["--rehearsal"] if record.get("rehearsal") else [])).strip().splitlines()[-1])
            if native:
                record["geminiEnglishPackageSha256"] = sha256_file(layer1 / "english-source.json")
        except StageError as exc:
            raise StageError("process", exc.message) from exc
        if self.to_tracks(record):
            return summary["receiptSha256"], T("翻译、配音，然后逐条请审核者听审", "translation and dubbing, then each track comes to its reviewer")
        return summary["receiptSha256"], NEXT_AFTER_ENGLISH if not record.get("rehearsal") else T("演练到此结束", "the rehearsal ends here")

    # ---- the loop
    def legacy_remote_unknown(self, record: dict, stage: str, state: dict) -> bool:
        """An interrupted pre-job-id SSH render needs to be reconciled on its original worktree."""
        if state.get("errorClass") == "legacy_remote":
            return True
        if (state.get("state") not in ("running", "failed") or not stage.startswith(("l3.tts.", "l3.repair."))
                or (record.get("ttsIdentity") or {}).get("backend") != "mlx"):
            return False
        _, operation, locale = stage.split(".", 2)
        prefix = f"{locale}:{'render' if operation == 'tts' else 'repair:'}"
        if any(key.startswith(prefix) for key in record.get("ttsDispatch", {})):
            return False
        message = state.get("message", "")
        if "渲染机回传" in message:
            return True
        path = self.store.production_dir(record["production"]) / "events.ndjson"
        if not path.is_file():
            return False
        name = f"配音 {locale}" if operation == "tts" else f"重配 {locale} "
        unresolved = False
        fallback = False
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("event") == "stage" and entry.get("stage") == stage and entry.get("result") == "done":
                unresolved = False
            event, step = entry.get("event"), str(entry.get("step", ""))
            if event == "tts.remote.fallback":
                fallback = entry.get("locale", locale) == locale
            if event == "step.started" and step.startswith(("配音 ", "重配 ")):
                if step.startswith(name):
                    unresolved = not fallback and entry.get("host") != "local"
                fallback = False
            if step.startswith(name):
                if event == "step.finished":
                    unresolved = entry.get("exit") == 255 or (unresolved and entry.get("exit") == 0 and state["state"] == "running")
        return unresolved

    def waiting_on(self, record: dict, stage: str) -> str:
        if stage == "l4.config":
            return "sermon title"
        if not stage.startswith(("l3.tts.", "l3.repair.")):
            return "human review on the review page"
        locale = stage.split(".", 2)[2]
        for key, route in record.get("ttsDispatch", {}).items():
            if key.startswith(locale + ":"):
                for job in route["jobs"].values():
                    if job["state"] == "waiting_remote":
                        return "remote audio transfer" if job.get("remoteState") in ("succeeded", "stopped") else "remote job reconciliation"
        return "memory"

    def advance(self, production: str, *, retry: bool = False) -> dict:
        folder = self.store.production_dir(production)
        with open(folder / "driver.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return self.store.production(production)          # another run of the driver has it
            record = self.store.production(production)
            self.flush_outbox(record)
            retry_decisions = retry
            while True:
                self.page_sees_title_change(record)
                self.apply_decisions(record, retry_failed=retry_decisions)
                retry_decisions = False                             # each failed decision gets one explicit attempt
                stage = next((name for name in self.stage_list(record) if record["stages"].get(name, {}).get("state") != "done"), None)
                if stage is None:
                    break
                state = record["stages"].get(stage, {})
                if state.get("state") == "failed" and not retry:
                    break
                retry_render = (retry and state.get("state") == "failed" and state.get("errorClass") == "process"
                                and stage.startswith(("l3.tts.", "l3.repair.")))
                retry = False                                       # a retry covers the one failed stage
                was_waiting = state.get("state") == "waiting"
                if not was_waiting:
                    self.journal(production, stage, "started")
                record["stages"][stage] = {"state": "running", "startedAt": review_gates.now_iso()}
                self.save(record)
                try:
                    if self.legacy_remote_unknown(record, stage, state):
                        raise StageError("legacy_remote", "旧版渲染任务缺少任务编号，先在原工作树核对并收尾，再继续本期",
                                         stageName=stage)
                    result = self.run_stage(record, stage, retry=True) if retry_render else self.run_stage(record, stage)
                except StageError as exc:
                    self.journal(production, stage, "failed")
                    record["stages"][stage] = {"state": "failed", "at": review_gates.now_iso(), "errorClass": exc.error_class, "message": exc.message}
                    record["state"] = "blocked"
                    self.worker(record, stage, exc.message, state=T("停下了", "Stopped"))
                    fields = {"stageName": stage, "errorClass": exc.error_class, "message": exc.message, **exc.fields}
                    fields = {name: value for name, value in fields.items() if "{" + name + "}" in "".join(filter(None, notices.EVENTS[exc.event][3:5]))}
                    self.notice(record, exc.event, once=f"{exc.event}:{stage}:{record['stages'][stage]['at']}", **fields)
                    break
                if result == "redo":                                # earlier stages were reset; this one runs again after them
                    self.journal(production, stage, "finished")
                    record["stages"].pop(stage, None)
                    self.save(record)
                    self.log(production, "stage", stage=stage, result=result)
                    continue
                record["stages"][stage] = {"state": "done" if result == "done" else "waiting", "at": review_gates.now_iso()}
                if result == "done":
                    self.journal(production, stage, "finished")
                else:
                    cause = self.waiting_on(record, stage)
                    record["stages"][stage]["waitingOn"] = cause
                    if not was_waiting or cause != state.get("waitingOn", cause):
                        self.journal(production, stage, "waiting", cause)
                if record.get("state") == "blocked":
                    record["state"] = "running"
                self.save(record)
                if result != "done":
                    break
                self.log(production, "stage", stage=stage, result=result)
            self.save(record)
            self.write_outcome(record)
            return record


    def archive(self, production: str, *, reason: str | None = None) -> dict:
        """Mark a stopped production failed and move it out of the active list (the operator's decision).

        The files stay under artifacts/weekly-auto/archive/<production> for audit; the driver, the review
        hub and the cloud sync no longer list it. A published production, a production with a review page
        still open, and one already archived are refused."""
        try:
            record = self.store.production(production)
        except review_gates.GateError as exc:
            raise SystemExit(getattr(exc, "message", str(exc))) from exc
        if record.get("state") == "published":
            raise SystemExit("已发布的生产不能归档")
        if record.get("archived"):
            raise SystemExit(f"{production} 已经归档")
        open_gates = [gate["gateId"] for gate in self.store.gates(production) if gate["state"] in ("open", "submitted")]
        if open_gates:
            raise SystemExit(f"还有审核任务在等人：{'、'.join(open_gates)}；先在页面上处理，别归档")
        failed = {name: state for name, state in record["stages"].items() if state.get("state") == "failed"}
        record["state"] = "failed"
        record["archived"] = {"at": review_gates.now_iso(), "by": "operator",
                              "reason": reason or "operator archived a stopped production"}
        self.save(record)
        self.write_outcome(record)
        self.log(production, "production.archived", reason=record["archived"]["reason"], failedStages=sorted(failed))
        target = self.store.root / "archive" / production
        if target.exists():
            raise SystemExit(f"归档目录已存在：{target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(self.store.production_dir(production)), str(target))
        return {"production": production, "state": "failed", "archived": str(target.relative_to(self.work_root)),
                "reason": record["archived"]["reason"],
                "failedStages": {name: state.get("message") or state.get("errorClass") for name, state in failed.items()}}


# ---------------------------------------------------------------- commands

def load_trigger(args) -> dict:
    if args.trigger:
        return json.loads(Path(args.trigger).read_text(encoding="utf-8"))
    raise SystemExit("start needs --trigger")


def status_of(record: dict) -> dict:
    return {"production": record["production"], "state": record.get("state"), "rehearsal": record.get("rehearsal"),
            "worker": record.get("worker"), "stages": {name: state.get("state") for name, state in record.get("stages", {}).items()},
            "failed": {name: state.get("message") for name, state in record.get("stages", {}).items() if state.get("state") == "failed"}}


def drive_trigger_file_id(record: dict) -> str | None:
    """The Drive file a weekly production was started from, or None for a record this driver did not make.

    The store is shared with the podcast flow, whose production records carry no `trigger`. `pending` has
    to leave those alone: keying every record by its trigger stopped the timer for three days once a
    podcast record appeared in the same folder."""
    trigger = record.get("trigger")
    file = trigger.get("file") if isinstance(trigger, dict) else None
    return file.get("id") if isinstance(file, dict) else None


def intake_triggers(driver: Driver, trigger_dir: Path, intake: Path) -> bool:
    deferred = False
    known = set()
    for name in driver.store.productions():
        record = driver.store.production(name)
        if record.get("rehearsal") and driver.grant_kind(record.get("saturday") or ""):
            continue  # a rehearsal cannot claim the formal production's trigger
        file_id = drive_trigger_file_id(record)
        if file_id:
            known.add(file_id)
    triggers = []
    for path in sorted(trigger_dir.glob("*.json")):
        try:
            trigger = read_json(path)
            if not isinstance(trigger, dict) or trigger.get("schemaVersion") != "sermon-drive-upload-trigger-v1":
                continue
            file = trigger["file"]
            if not isinstance(file["id"], str) or not file["id"] or not isinstance(file["name"], str):
                raise ValueError("invalid file")
            dt.date.fromisoformat(trigger["window"])
            dt.date.fromisoformat(trigger["sunday"])
            size = file.get("sizeBytes")
            if size is not None and (type(size) is not int or size < 0):
                raise ValueError("invalid size")
            triggers.append(trigger)
        except (OSError, ValueError, KeyError, TypeError):
            print(f"跳过无效的 Drive 触发器：{path.name}", file=sys.stderr)
    for trigger in sorted(triggers, key=lambda item: (item["window"], str(item.get("firstSeenPT") or ""), item["file"]["id"])):
        file_id = trigger["file"]["id"]
        path = intake / f"{json_sha(file_id)}.json"
        receipt = read_json(path)
        if receipt is not None:
            if receipt.get("outbox"):
                driver.flush_outbox(receipt)
                review_gates.write_json(path, receipt)
            continue
        if file_id in known:
            continue
        receipt = {"schemaVersion": "weekly-drive-intake-v1", "fileId": file_id, "sunday": trigger["sunday"]}
        try:
            driver.check_source(trigger)
            record = driver.start(trigger)
        except StageError as exc:
            if exc.error_class == "source":
                receipt.update(status="rejected", reason=exc.fields["reason"], production="drive-intake", notices={})
                driver.notice(receipt, "source.rejected", include_url=False, **exc.fields)
            elif exc.error_class == "source_conflict":
                receipt.update(status="week_claimed", **exc.fields)
            elif exc.error_class == "config":
                # Leave the trigger retryable. Continue applying other runs' decisions.
                print(f"{trigger['window']} 未建档：{exc.message}", file=sys.stderr)
                deferred = True
                continue
            else:
                raise
        else:
            receipt.update(status="accepted", production=record["production"])
            known.add(file_id)
        review_gates.write_json(path, receipt)
    return deferred


def cmd_pending(driver: Driver, args) -> int:
    intake = driver.store.root / "drive-intake"
    with file_lock(intake / "poll.lock"):
        deferred = intake_triggers(driver, Path(args.triggers), intake)
    for name in driver.store.productions():
        record = driver.store.production(name)
        if not drive_trigger_file_id(record):
            continue                                      # a podcast production: the podcast flow moves it on
        if record.get("state") in ("running", "blocked"):
            print(json.dumps(status_of(driver.advance(name)), ensure_ascii=False))
    return 1 if deferred else 0


def agent_plists(work_root: Path, port: int, python: str, allow_host: str | None = None) -> dict[str, dict]:
    common = {"RunAtLoad": True, "EnvironmentVariables": {"PATH": AGENT_PATH}, "WorkingDirectory": str(ROOT)}
    here = Path(__file__).resolve().parent
    return {
        LABEL_REVIEW: {**common, "Label": LABEL_REVIEW, "KeepAlive": True,
                       "ProgramArguments": [python, str(here / "review_gate_server.py"), "serve", "--work-root", str(work_root), "--port", str(port),
                                            *(["--allow-host", allow_host] if allow_host else [])],
                       "StandardOutPath": str(SUPPORT / "review.log"), "StandardErrorPath": str(SUPPORT / "review.log")},
        LABEL_DRIVER: {**common, "Label": LABEL_DRIVER, "WatchPaths": [str(TRIGGERS)], "StartInterval": 300,
                       "ProgramArguments": ["/usr/bin/caffeinate", "-i", python, str(here / "weekly_auto.py"), "--work-root", str(work_root), "pending"],
                       "StandardOutPath": str(SUPPORT / "driver.log"), "StandardErrorPath": str(SUPPORT / "driver.log")},
    }


def cmd_agents(driver: Driver, args) -> int:
    port = args.port or driver.local.get("port") or driver.config["review"]["port"]
    # The tailnet name is read here, by the person installing, and written into this Mac's own files:
    # a LaunchAgent cannot always ask Tailscale for it at start.
    host = tailnet_name() or driver.local.get("reviewHost")
    plists = agent_plists(driver.work_root, port, driver.python, host)
    domain = f"gui/{os.getuid()}"
    launch = lambda *a: subprocess.run(["/bin/launchctl", *a], capture_output=True, text=True, check=False)
    folder = Path.home() / "Library" / "LaunchAgents"
    if args.action == "print":
        print(json.dumps(plists, ensure_ascii=False, indent=1))
    elif args.action == "install":
        SUPPORT.mkdir(parents=True, exist_ok=True)
        TRIGGERS.mkdir(parents=True, exist_ok=True)
        driver.local = {**driver.local, "workRoot": str(driver.work_root), "port": port, "python": driver.python,
                        **({"reviewHost": host, "reviewBaseUrl": f"https://{host}:{port}"} if host else {})}
        review_gates.write_json(SUPPORT / "local.json", driver.local)
        for label, plist in plists.items():
            path = folder / f"{label}.plist"
            path.write_bytes(plistlib.dumps(plist))
            launch("bootout", f"{domain}/{label}")
            for _ in range(20):                                 # the old instance must be gone before the new one loads
                if launch("print", f"{domain}/{label}").returncode != 0:
                    break
                time.sleep(0.25)
            for attempt in range(3):
                result = launch("bootstrap", domain, str(path))
                if result.returncode == 0:
                    break
                time.sleep(1)
            if result.returncode != 0:
                print(f"{label}: {result.stderr.strip()}", file=sys.stderr)
                return 1
        print(json.dumps({"installed": sorted(plists), "port": port, "workRoot": str(driver.work_root), "reviewUrl": driver.review_base(),
                          "tailscaleServe": f"tailscale serve --bg --https={port} http://127.0.0.1:{port}"}, ensure_ascii=False, indent=1))
    elif args.action == "uninstall":
        for label in plists:
            launch("bootout", f"{domain}/{label}")
            (folder / f"{label}.plist").unlink(missing_ok=True)
        print(json.dumps({"removed": sorted(plists)}))
    else:
        out = {}
        for label in plists:
            text = launch("print", f"{domain}/{label}").stdout
            state = re.search(r"^\s*state = (.+)$", text, re.M)
            out[label] = {"loaded": bool(text), "state": state.group(1) if state else None}
        print(json.dumps({"agents": out, "local": driver.local, "reviewUrl": driver.review_base()}, ensure_ascii=False, indent=1))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--work-root", type=Path, help="the checkout whose artifacts/ holds the productions (default: local.json, else this checkout)")
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--no-push", action="store_true", help="print notices instead of sending them")
    commands = parser.add_subparsers(dest="command", required=True)
    pending = commands.add_parser("pending", help="start new triggers and move every unfinished production on")
    pending.add_argument("--triggers", type=Path, default=TRIGGERS)
    archive = commands.add_parser("archive", help="mark a stopped production failed and move it out of the active list")
    archive.add_argument("--production", required=True)
    archive.add_argument("--reason", help="why it is archived; kept in the record and its outcome")
    start = commands.add_parser("start", help="start a production from one trigger file")
    start.add_argument("--trigger", type=Path)
    start.add_argument("--rehearsal", action="store_true", help="write everything, approve nothing")
    start.add_argument("--production")
    start.add_argument("--through", choices=("layer1", "tracks", "publish"), help="how far this production runs by itself (default: the config)")
    start.add_argument("--limit-units", type=int, help="rehearsal only: translate and dub just the first N sentences")
    start.add_argument("--quiet", action="store_true", help="rehearsal only: record the notices but send none")
    start.add_argument("--no-run", action="store_true")
    run = commands.add_parser("run", help="move one production on")
    run.add_argument("--production", required=True)
    run.add_argument("--retry", action="store_true", help="retry a recoverable review decision or a failed stage once")
    apply = commands.add_parser("apply", help="apply stored decisions, then move on (what the review service calls)")
    apply.add_argument("--production", required=True)
    route = commands.add_parser("route", help="inspect this Saturday's formal Layer 1 route without starting a run")
    route.add_argument("--saturday", required=True, type=dt.date.fromisoformat, metavar="YYYY-MM-DD")
    status = commands.add_parser("status")
    status.add_argument("--production")
    reconcile = commands.add_parser("reconcile", help="settle a paid request whose result was unknown")
    reconcile.add_argument("--production", required=True)
    reconcile.add_argument("--outcome", choices=("charged", "not_charged"), required=True)
    reconcile.add_argument("--entry-id", help="identify one unresolved reservation when the production has more than one")
    reading_pdf = commands.add_parser("retry-reading-pdf", help="rebuild the local reading PDF and download manifest")
    reading_pdf.add_argument("--production", required=True)
    rebuild = commands.add_parser("rebuild-english", help="rebuild the sentence table (with machine fixes) and reopen its review")
    rebuild.add_argument("--production", required=True)
    rebuild.add_argument("--fixes", type=Path, help="machine fixes: global / text / merge / drop")
    rebuild.add_argument("--from-last-request", action="store_true",
                         help="apply the edits of the latest request for changes instead of rebuilding from the transcript")
    agents = commands.add_parser("agents", help="the two LaunchAgents: review service and driver")
    agents.add_argument("action", choices=("print", "install", "uninstall", "status"))
    agents.add_argument("--port", type=int)
    commands.add_parser("url", help="print the address of the review pages")
    title = commands.add_parser("title", help="this week's sermon title: show it, or fill it in at any time before the publish authorization")
    title.add_argument("action", choices=("show", "set"))
    week = title.add_mutually_exclusive_group(required=True)
    week.add_argument("--sunday", metavar="YYYY-MM-DD", help="the Sunday the sermon belongs to (works before the source has arrived)")
    week.add_argument("--production", help="a production; its Sunday is used")
    title.add_argument("--english", help="the original English title, as the church writes it")
    title.add_argument("--scripture", help="the passage in the title table's short form, e.g. 路 2:1–7")
    title.add_argument("--speaker", help="the speaker's name as the voice registry shows it")
    title.add_argument("--week", type=int, help="the week of the series")
    title.add_argument("--series-key", help="the series key, e.g. shocking-christmas")
    for locale, flag in (("zh-Hans", "zh"), ("ko", "ko"), ("es", "es")):
        title.add_argument(f"--{flag}", dest=f"title.{locale}", help=f"the sermon title in {locale}")
        title.add_argument(f"--series-{flag}", dest=f"series.{locale}", help=f"the series name in {locale}")
    title.add_argument("--clear", action="append", default=[], choices=weekly_title.FIELDS, help="remove one value (repeatable)")
    title.add_argument("--by", help="set: who is filling this in (a person or an agent's name)")
    title.add_argument("--source", help="set: where the values come from, e.g. the church's series page address")
    title.add_argument("--note")
    title.add_argument("--approved-by", help="set: the person who approved the values as they now stand. Only a person's own approval; "
                                             "leave it out for a proposal, which the publish authorization page then asks to confirm")
    return parser


def cmd_title(driver: Driver, args) -> int:
    try:
        sunday = args.sunday or driver.store.production(args.production)["sunday"]
        if args.action == "show":
            report = driver.title_report(sunday)
        else:
            values = {name: getattr(args, attribute) for name, attribute in (
                ("english", "english"), ("scripture", "scripture"), ("speaker", "speaker"), ("week", "week"), ("seriesKey", "series_key"),
                *((f"{kind}.{locale}", f"{kind}.{locale}") for kind in ("title", "series") for locale in weekly_title.LOCALES))
                if getattr(args, attribute) is not None}
            values.update({name: None for name in args.clear})
            if not values and args.approved_by is None:
                raise SystemExit("title set 没有要填的内容：给出至少一个值，或用 --approved-by 记录批准")
            if not args.by:
                raise SystemExit("title set 要写明是谁填的（--by）")
            report = driver.set_title(sunday, values, by=args.by, source=args.source, approved_by=args.approved_by, note=args.note)
    except (weekly_title.TitleError, StageError, review_gates.GateError) as exc:
        raise SystemExit(getattr(exc, "message", None) or str(exc)) from None
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    from weekly_runtime import installed_cli

    forwarded = installed_cli(__file__, args.work_root, argv, support=SUPPORT)
    if forwarded is not None:
        return forwarded
    local = read_json(SUPPORT / "local.json", {})
    driver = Driver(args.work_root or local.get("workRoot") or ROOT, config_path=args.config, push=not args.no_push)
    if args.command == "route":
        from tongxing_production.source.gemini_transport import GeminiError

        try:
            print(json.dumps(driver.route_info(args.saturday), ensure_ascii=False, indent=2))
        except (StageError, GeminiError, KeyError, TypeError, ValueError, OSError) as exc:
            raise SystemExit(f"周更路线检查失败：{exc}") from None
        return 0
    if args.command == "pending":
        return cmd_pending(driver, args)
    if args.command == "title":
        return cmd_title(driver, args)
    if args.command == "agents":
        return cmd_agents(driver, args)
    if args.command == "url":
        print(driver.review_base() or "")
        return 0 if driver.review_base() else 1
    if args.command == "status":
        names = [args.production] if args.production else driver.store.productions()
        print(json.dumps([status_of(driver.store.production(name)) for name in names], ensure_ascii=False, indent=1))
        return 0
    if args.command == "archive":
        print(json.dumps(driver.archive(args.production, reason=args.reason), ensure_ascii=False, indent=1))
        return 0
    if args.command == "retry-reading-pdf":
        folder = driver.store.production_dir(args.production)
        with (folder / "driver.lock").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SystemExit("该期驱动仍在运行，请待它退出后重做阅读版 PDF") from exc
            record = driver.store.production(args.production)
            if record.get("stages", {}).get("l4.stage2", {}).get("state") != "done":
                raise SystemExit("第二份快照尚未准备完成")
            result = driver.prepare_reading_pdf(record)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return int(result["status"] == "failed")
    if args.command == "start":
        record = driver.start(load_trigger(args), rehearsal=args.rehearsal, production=args.production,
                              through=args.through, limit_units=args.limit_units, quiet=args.quiet)
        if not args.no_run:
            record = driver.advance(record["production"])
    elif args.command in ("run", "apply"):
        record = driver.advance(args.production, retry=getattr(args, "retry", False))
    elif args.command == "reconcile":
        folder = driver.store.production_dir(args.production)
        if not (folder / "production.json").is_file():
            folder = driver.store.root / "archive" / args.production
        if not (folder / "production.json").is_file():
            raise SystemExit("活动或归档目录里都没有这一期生产")
        with (folder / "driver.lock").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SystemExit("该期驱动仍在运行，等驱动退出后再对账") from exc
            record = read_json(folder / "production.json")
            try:
                if uses_gemini(record):
                    count = driver.reconcile_gemini(record, charged=args.outcome == "charged", entry_id=args.entry_id)
                else:
                    count = driver.budget(record).reconcile(args.production, charged=args.outcome == "charged", entry_id=args.entry_id)
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
            driver.log(args.production, "budget.reconciled", event_directory=folder, outcome=args.outcome, entries=count,
                       entryId=args.entry_id)
    elif args.from_last_request:
        record = driver.store.production(args.production)
        if uses_gemini(record) and record.get("geminiEnglishPackageSha256"):
            raise SystemExit("已有批准的 Gemini 英文包，需建立新运行")
        folder = driver.store.gate_dir(args.production, "l1.english-review") / "decisions"
        requests = [read_json(path) for path in sorted(folder.glob("*.json"))]
        requests = [item for item in requests if item["decision"]["verdict"] == "changes_requested"]
        if not requests:
            raise SystemExit("no request for changes on the English table")
        driver.rebuild_english(record, requests[-1])
        driver.save(record)
        record = driver.advance(args.production)
    else:  # rebuild-english
        record = driver.store.production(args.production)
        layer1 = driver.source_run(record) / "layer1"
        if uses_gemini(record):
            if args.fixes or record.get("geminiEnglishPackageSha256"):
                raise SystemExit("Gemini 仅支持在英文包批准前通过审核页修改")
            driver.check_gemini(record, read_json(layer1 / "candidate" / "anchor-manifest.json"),
                                review_only=True)
        if args.fixes:
            shutil.copyfile(args.fixes, layer1 / "english-fixes.json")
        shutil.rmtree(layer1 / "candidate", ignore_errors=True)
        for stage in ("l1.anchor", "l1.scripture", "l1.rows", "gate.english", "wait.review", "handoff"):
            record["stages"].pop(stage, None)
        driver.save(record)
        record = driver.advance(args.production)
    print(json.dumps(status_of(record), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
