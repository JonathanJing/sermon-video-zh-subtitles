#!/usr/bin/env python3
"""Where the steps that wait for a person live on disk, and what happens to a decision.

    artifacts/weekly-auto/<production>/
      production.json                       the production record (written by weekly_auto.py)
      gates/<gateId>/gate.json              the current revision: kind, bindings, state
      gates/<gateId>/data-<revision>.json   what the page shows for a revision
      gates/<gateId>/decisions/<id>.json    every accepted decision, never rewritten
      gates/<gateId>/outcomes/<id>.json     what the driver did with it
      gates/<gateId>/revisions/r<N>.json    what revision N showed, with its content keys (review_events.py)
      gates/<gateId>/events.ndjson          what each reviewer did, as it happened (review_events.py)

The review server (review_gate_server.py) writes decisions; the driver (weekly_auto.py) opens
gates and writes outcomes. A decision is accepted only for the open revision and only when it
echoes that revision's bindings; the driver checks the bindings against the files again before
it writes any receipt. Nothing here is a receipt, and nothing here sets humanApproval.

The shapes the pages see are schemas/sermon-review-gate-v1, -decision-v1 and -index-v1.
Standard library only.

Text for the reviewer is written in Chinese and carries its English: T("下载", "Downloading").
A T is an ordinary str everywhere else (logs, notices, comparisons). When the store writes
what a page reads, each T leaves `<key>En` beside its key, and the page shows that in English.
"""
from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path

ROOT_NAME = Path("artifacts") / "weekly-auto"
PRODUCTION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")
GATE_ID = re.compile(r"l[0-9]\.[A-Za-z0-9.-]{1,60}")
DECISION_ID = re.compile(r"d-[0-9]{8}T[0-9]{6}-[0-9a-f]{8,24}")
KINDS = ("decisions", "english", "speakers", "track", "publish", "confirm", "poster")
ORDER = ("l0.decisions", "l1.english-review", "l1.speakers", "l3.review.", "l4.publish.authorization", "l4.device-confirm", "l4.poster")
VERDICTS = ("approved", "changes_requested")
MAX_NOTE = 4000
# Which layer of the four-layer contract a stage belongs to, and when that layer is finished.
# Display only: the driver alone decides what to run next; the hub just has to say where it is.
LAYER_ORDER = ("l0", "l1", "l2", "l3", "l4")
FINISHED_STATES = ("published", "rehearsal_complete", "layer1_ready", "tracks_ready")
LAYER_STAGES = {"l0": ("source.accept", "source.download", "source.derive", "gate.decisions"),
                "l1": ("l1.prompt", "l1.transcribe", "l1.whisperx", "l1.anchor", "l1.rows", "gate.english", "wait.review"),
                "l2": ("l2.start", "l2.brief", "l2.translate", "l2.audit", "l2.speech"),
                "l3": ("wait.tracks", "l3.verdict"), "l4": ("handoff",)}
GEMINI_L1_STAGES = ("l1.transcribe", "l1.anchor", "l1.scripture", "l1.rows", "gate.english", "wait.review")
LOCALE_RUN_SUFFIX = {"zh-Hans": "zh", "ko": "ko", "es": "es"}


def layer_of(stage: str | None) -> str | None:
    """The layer a stage belongs to; None when nothing has run yet."""
    if not stage:
        return None
    if stage.startswith("source.") or stage == "gate.decisions":
        return "l0"
    if stage.startswith("l1.") or stage in ("gate.english", "wait.review"):
        return "l1"
    if stage.startswith("l2."):
        return "l2"
    if stage.startswith("l3.") or stage.startswith("gate.track.") or stage == "wait.tracks":
        return "l3"
    return "l4"


def _seconds(start: str | None, end: str | None) -> int | None:
    if not start or not end:
        return None
    try:
        return max(0, round((dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).total_seconds()))
    except ValueError:
        return None


def _line_count(path: Path) -> int:
    if not path.is_file():
        return 0
    with path.open("rb") as handle:
        return sum(1 for line in handle if line.strip())


LOCALE_NAMES_EN = {"zh-Hans": "Chinese", "ko": "Korean", "es": "Spanish", "en": "English"}


class T(str):
    """Chinese text for a reviewer, with its English. Joining or formatting it gives a plain str,
    so a composed sentence is written as a new T with both halves."""

    def __new__(cls, zh: str, en: str):
        text = super().__new__(cls, zh)
        text.en = en
        return text


def en(value):
    """The English of a text if it has one; a plain str (a name, a number, machine notes) reads the same in both."""
    return value.en if isinstance(value, T) else value


def with_english(value):
    """A copy of what a page will read, where every T leaves `<key>En` beside its key.
    A list of texts leaves a `<key>En` list of the same length."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            out[key] = with_english(item)
            if isinstance(item, T):
                out[f"{key}En"] = item.en
            elif isinstance(item, (list, tuple)) and any(isinstance(x, T) for x in item) and all(isinstance(x, str) for x in item):
                out[f"{key}En"] = [en(x) for x in item]
        return out
    if isinstance(value, (list, tuple)):
        return [with_english(item) for item in value]
    return value


class GateError(Exception):
    """A request the store refuses. `status` is the HTTP status the server answers with."""

    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
    # One unique name per write: the server is threaded and the driver is another process, so two
    # writers of the same file must not share a temporary file (the loser's rename used to fail).
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def write_once(path: Path, value) -> bool:
    """Write a file that is never rewritten. False when it is already there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as handle:
            handle.write(json.dumps(value, ensure_ascii=False, indent=1) + "\n")
    except FileExistsError:
        return False
    return True


def _order(gate_id: str) -> tuple[int, str]:
    for index, prefix in enumerate(ORDER):
        if gate_id == prefix or (prefix.endswith(".") and gate_id.startswith(prefix)):
            return index, gate_id
    return len(ORDER), gate_id


def reviewer_identity(viewer: dict) -> tuple[str | None, str | None]:
    source, login = viewer.get("source"), viewer.get("login")
    return source, login.lower() if source in ("google", "tailscale") and isinstance(login, str) else login


def validate_viewer(decision: dict, reviewer: dict, *, required: bool = False) -> None:
    client = decision.get("client")
    expected = client.get("viewer") if isinstance(client, dict) else None
    if expected is None and not required:
        return
    if not isinstance(expected, dict) or not all(isinstance(expected.get(k), str) and expected[k] for k in ("login", "source")):
        raise GateError(409, "reviewer_required", "请重新打开审核页，核对当前审核人")
    if reviewer_identity(expected) != reviewer_identity(reviewer):
        raise GateError(409, "reviewer_changed", "登录账号已变化，请用当前账号重新打开审核页")


def decision_content(decision: dict) -> str:
    """Keep the decision and its review evidence separate from the client's transport metadata."""
    client = decision.get("client")
    content = {**decision, "client": {key: value for key, value in client.items()
                                     if key not in ("submittedAt", "userAgent", "viewer")}}
    return json.dumps(content, ensure_ascii=False, sort_keys=True)


def validate_decision(gate: dict, decision) -> None:
    """Shape, and that the decision is about the revision and the hashes the gate has now."""
    def bad(message: str, status: int = 400, code: str = "invalid_decision"):
        raise GateError(status, code, message)

    if not isinstance(decision, dict):
        bad("决定必须是一个 JSON 对象")
    if decision.get("schemaVersion") != "sermon-review-decision-v1":
        bad("不认识的决定版本")
    for name in ("gateId", "kind", "production", "locale"):
        if decision.get(name) != gate.get(name):
            bad(f"决定里的 {name} 与这个审核任务不符")
    if decision.get("verdict") not in VERDICTS:
        bad("结论只能是批准或要求修改")
    checks = decision.get("checks")
    if not isinstance(checks, dict) or any(not isinstance(value, bool) for value in checks.values()):
        bad("确认项必须是布尔值")
    if decision["verdict"] == "approved" and not all(checks.values()):
        bad("还有确认项没有勾，不能批准")
    if not isinstance(decision.get("payload"), dict):
        bad("决定缺少内容")
    note = decision.get("note")
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        bad("备注太长或格式不对")
    key = decision.get("idempotencyKey")
    if not isinstance(key, str) or not 16 <= len(key) <= 64:
        bad("缺少幂等键")
    client = decision.get("client")
    if not isinstance(client, dict) or not isinstance(client.get("submittedAt"), str) or not isinstance(client.get("userAgent"), str):
        bad("缺少提交设备信息")
    if gate.get("state") != "open":
        bad("这个审核任务现在不能提交", 409, "not_open")
    if decision.get("revision") != gate.get("revision") or decision.get("bindings") != gate.get("bindings"):
        bad("页面展示的版本已经过期，请刷新后重新审", 409, "stale")


class Store:
    def __init__(self, work_root: Path):
        self.work_root = Path(work_root).resolve()
        self.root = self.work_root / ROOT_NAME
        self._held = threading.local()                   # folders this thread already locks

    # ---- productions
    def production_dir(self, production: str) -> Path:
        if not isinstance(production, str) or not PRODUCTION.fullmatch(production):
            raise GateError(404, "unknown_production", "没有这个生产")
        return self.root / production

    def productions(self) -> list[str]:
        if not self.root.is_dir():
            return []
        names = [path.name for path in self.root.iterdir()
                 if PRODUCTION.fullmatch(path.name) and (path / "production.json").is_file()]
        return sorted(names, key=lambda name: (self.root / name / "production.json").stat().st_mtime, reverse=True)

    def production(self, production: str) -> dict:
        path = self.production_dir(production) / "production.json"
        if not path.is_file():
            raise GateError(404, "unknown_production", "没有这个生产")
        return read_json(path)

    def write_production(self, record: dict) -> None:
        write_json(self.production_dir(record["production"]) / "production.json", record)

    # ---- gates
    def gate_dir(self, production: str, gate_id: str) -> Path:
        if not isinstance(gate_id, str) or not GATE_ID.fullmatch(gate_id):
            raise GateError(404, "unknown_gate", "没有这个审核任务")
        return self.production_dir(production) / "gates" / gate_id

    @contextmanager
    def _gate_lock(self, folder: Path):
        if not folder.is_dir():
            raise GateError(404, "unknown_gate", "没有这个审核任务")
        held = getattr(self._held, "folders", None)
        if held is None:
            held = self._held.folders = set()
        key = str(folder)
        if key in held:                                   # a check inside a write reads the same step
            yield
            return
        # HTTP, the cloud bridge and the driver are separate processes on the same work root.
        with (folder / ".gate.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
                fcntl.flock(lock, fcntl.LOCK_UN)

    @staticmethod
    def _gate_file(folder: Path) -> dict:
        path = folder / "gate.json"
        if not path.is_file():
            raise GateError(404, "unknown_gate", "没有这个审核任务")
        return read_json(path)

    @contextmanager
    def locked(self, production: str, gate_id: str):
        """One writer at a time for a step's decisions and events, across threads and processes.

        With it, an event is either stored before a decision (and the decision is checked against
        it) or after (and it is marked as having arrived after)."""
        folder = self.gate_dir(production, gate_id)
        folder.mkdir(parents=True, exist_ok=True)
        with self._gate_lock(folder):
            yield

    @staticmethod
    def _records(folder: Path) -> list[dict]:
        paths = sorted((folder / "decisions").glob("*.json"), key=lambda path: (path.stat().st_mtime_ns, path.name))
        return [read_json(path) for path in paths]

    @staticmethod
    def _result(folder: Path, decision_id: str) -> dict | None:
        path = folder / "outcomes" / f"{decision_id}.json"
        return read_json(path) if path.is_file() else None

    def _current(self, folder: Path, gate: dict, records: list[dict]) -> dict | None:
        current = [record for record in records if record["decision"]["revision"] == gate["revision"]
                   and record["decision"]["bindings"] == gate["bindings"]]
        if len(current) < 2:
            return next(iter(current), None)
        for record in current:
            if record["decisionId"] == gate.get("decisionId"):
                return record
        # Older stores could persist conflicting decisions. Preserve an already applied decision,
        # otherwise the first durable record owns that revision.
        applied = [record for record in current
                   if (self._result(folder, record["decisionId"]) or {}).get("outcome") == "applied"]
        verdict = {"applied": "approved", "changes_requested": "changes_requested"}.get(gate["state"])
        return next((record for record in applied if record["decision"]["verdict"] == verdict), (applied or current)[0])

    def _snapshot(self, folder: Path, *, records: list[dict] | None = None) -> tuple[dict, dict | None]:
        gate = self._gate_file(folder)
        current = self._current(folder, gate, self._records(folder) if records is None else records)
        if current and gate["state"] in ("open", "submitted"):
            # The accepted decision and result are authoritative if the process died before
            # updating gate.json. Always reconcile them before allowing a new writer.
            gate["state"] = "submitted"
            result = self._result(folder, current["decisionId"]) or {}
            if result.get("outcome") == "applied":
                gate.update(state="applied" if current["decision"]["verdict"] == "approved" else "changes_requested",
                            decidedAt=result["at"])
            elif result.get("outcome") == "rejected_stale":
                gate["state"] = "stale"
        return gate, current

    def gate(self, production: str, gate_id: str) -> dict:
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            return self._snapshot(folder)[0]

    def gate_data(self, production: str, gate_id: str) -> dict:
        """What the page shows for the step's current revision (the v2 record keeps one file per revision)."""
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            gate = self._snapshot(folder)[0]
            data_file = f"data-{gate['revision']}.json" if gate.get("schemaVersion") == "sermon-review-gate-record-v2" else "data.json"
            return read_json(folder / data_file)

    def _gate_folders(self, production: str) -> list[Path]:
        folder = self.production_dir(production) / "gates"
        gates = (path for path in folder.iterdir() if (path / "gate.json").is_file()) if folder.is_dir() else ()
        return sorted(gates, key=lambda path: _order(path.name))

    def gates(self, production: str) -> list[dict]:
        return [self.gate(production, folder.name) for folder in self._gate_folders(production)]

    def open_gate(self, production: str, *, gate_id: str, kind: str, title: str, bindings: dict, data: dict,
                  assets_root: Path | None = None, locale: str | None = None, summary: str | None = None,
                  state: str = "open", events: dict | None = None, index: dict | None = None) -> dict:
        """Open a step for review. Different bindings make a new revision; the same ones change nothing.

        `events` turns on step-by-step saving for this step ({"enabled": True, "policy": {...}});
        `index` is what this revision shows with its content keys, kept per revision and never rewritten."""
        if kind not in KINDS:
            raise ValueError(f"unknown gate kind {kind}")
        if not bindings or any(not isinstance(value, str) or not value for value in bindings.values()):
            raise ValueError("a gate needs the hashes its decision binds to")
        record = self.production(production)
        folder = self.gate_dir(production, gate_id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "gate.json"
        with self._gate_lock(folder):
            previous = self._snapshot(folder)[0] if path.is_file() else None
            if previous and previous["bindings"] == bindings and previous["state"] not in ("stale", "changes_requested"):
                return previous
            revision = (previous["revision"] + 1) if previous else 1
            gate = with_english({"schemaVersion": "sermon-review-gate-record-v2", "gateId": gate_id, "kind": kind,
                                 "production": production, "locale": locale, "title": title, "state": state,
                                 "revision": revision, "openedAt": now_iso() if state == "open" else None,
                                 "bindings": bindings, "summary": summary, "episode": record.get("episode") or {},
                                 "assetsRoot": str(Path(assets_root).resolve()) if assets_root else None})
            if events:
                gate["events"] = events
            page_data = with_english(data)
            if index is not None:
                write_once(folder / "revisions" / f"r{revision}.json",
                           {**index, "production": production, "gateId": gate_id, "revision": revision,
                            "bindings": bindings, "writtenAt": now_iso()})
            write_json(folder / f"data-{revision}.json", page_data)
            write_json(path, gate)                           # the commit point for the new revision
            write_json(folder / "data.json", page_data)      # compatibility for checkouts reading the old path
            return gate

    def set_state(self, production: str, gate_id: str, state: str, **fields) -> dict:
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            gate, _ = self._snapshot(folder)
            gate.update(state=state, **fields)
            write_json(folder / "gate.json", gate)
            return gate

    # ---- decisions
    def outcome(self, production: str, gate_id: str, decision_id: str) -> dict | None:
        folder = self.gate_dir(production, gate_id)
        if not isinstance(decision_id, str) or not DECISION_ID.fullmatch(decision_id) or not folder.is_dir():
            return None
        with self._gate_lock(folder):
            return self._result(folder, decision_id)

    def record_decision(self, decision: dict, reviewer: dict, check=None) -> dict:
        """Accept one decision for the open revision or return a genuine replay of that decision.

        `check(gate, decision)` may refuse it (a GateError) after the shape and the bindings passed:
        the server uses it to compare the decision with the shared review state. Two decisions sent
        at the same moment are taken one after the other, so the second finds the step no longer open."""
        if not isinstance(decision, dict):
            raise GateError(400, "invalid_decision", "决定必须是一个 JSON 对象")
        validate_viewer(decision, reviewer)
        folder = self.gate_dir(decision.get("production"), decision.get("gateId"))
        with self._gate_lock(folder):
            records = self._records(folder)
            gate, _ = self._snapshot(folder, records=records)
            for earlier in records:
                if earlier["decision"]["idempotencyKey"] == decision.get("idempotencyKey"):
                    if (not isinstance(decision.get("client"), dict)
                            or decision_content(earlier["decision"]) != decision_content(decision)
                            or reviewer_identity(earlier["reviewer"]) != reviewer_identity(reviewer)):
                        raise GateError(409, "idempotency_conflict", "这个提交编号已绑定到另一份决定")
                    return earlier
            validate_decision(gate, decision)
            if check is not None:
                check(gate, decision)
            received = now_iso()
            digest = hashlib.sha256(decision["idempotencyKey"].encode()).hexdigest()[:24]
            decision_id = f"d-{received[:19].replace('-', '').replace(':', '')}-{digest}"
            record = {"schemaVersion": "sermon-review-decision-record-v1", "decisionId": decision_id, "receivedAt": received,
                      "reviewer": reviewer, "decision": decision}
            write_json(folder / "decisions" / f"{decision_id}.json", record)
            gate.update(state="submitted", decisionId=decision_id)
            write_json(folder / "gate.json", gate)
            return record

    def pending(self, production: str, *, retry_failed: bool = False) -> list[dict]:
        """Return only the decision owning each current, submitted revision."""
        waiting = []
        for folder in self._gate_folders(production):
            with self._gate_lock(folder):
                gate, current = self._snapshot(folder)
                if gate["state"] != "submitted" or not current:
                    continue
                outcome = self._result(folder, current["decisionId"])
                if outcome is None or (retry_failed and outcome["outcome"] == "failed" and outcome.get("retryable", True)):
                    waiting.append(current)
        return sorted(waiting, key=lambda record: record["receivedAt"])

    def record_outcome(self, production: str, gate_id: str, decision_id: str, outcome: str, *, message: str | None = None,
                       receipt_sha256: str | None = None, next_stage: str | None = None, retryable: bool | None = None) -> dict:
        if outcome not in ("applied", "rejected_stale", "failed"):
            raise ValueError(outcome)
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            records = self._records(folder)
            record = next((r for r in records if r["decisionId"] == decision_id), None)
            if not record:
                raise GateError(404, "unknown_decision", "没有这个决定")
            previous = self._result(folder, decision_id)
            if previous and previous["outcome"] in ("applied", "rejected_stale"):
                return previous
            gate, current = self._snapshot(folder, records=records)
            result = with_english({"decisionId": decision_id, "outcome": outcome, "at": now_iso(), "message": message,
                                   "receiptSha256": receipt_sha256, "nextStage": next_stage})
            if outcome == "failed" and retryable is not None:
                result["retryable"] = retryable
            write_json(folder / "outcomes" / f"{decision_id}.json", result)
            if not current or decision_id != current["decisionId"]:
                return result                               # an earlier decision cannot change the current step
            if outcome == "applied":
                gate.update(state="applied" if record["decision"]["verdict"] == "approved" else "changes_requested",
                            decidedAt=result["at"], decisionId=decision_id)
            elif outcome == "rejected_stale":
                gate.update(state="stale", decisionId=decision_id)
            if outcome != "failed":
                write_json(folder / "gate.json", gate)
            return result

    def _receipt(self, folder: Path, record: dict, current_id: str | None) -> dict:
        decision_id, decision = record["decisionId"], record["decision"]
        outcome = self._result(folder, decision_id) or {}
        if not outcome and decision_id != current_id:
            outcome = {"outcome": "rejected_stale", "message": "这个决定已不是本期当前审核决定",
                       "messageEn": "This is no longer the current decision for this step"}
        return {"schemaVersion": "sermon-review-decision-status-v1",
                "decisionId": decision_id, "revision": decision["revision"], "verdict": decision["verdict"],
                "submittedAt": record["receivedAt"], "reviewer": record["reviewer"].get("name") or record["reviewer"].get("login"),
                "outcome": outcome.get("outcome", "queued"), "message": outcome.get("message"),
                "receiptSha256": outcome.get("receiptSha256"), "nextStage": outcome.get("nextStage"),
                **{key: outcome[key] for key in ("messageEn", "nextStageEn", "retryable") if key in outcome}}

    def decision_receipts(self, production: str, gate_id: str) -> list[dict]:
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            records = self._records(folder)
            _, current = self._snapshot(folder, records=records)
            current_id = current["decisionId"] if current else None
            return [self._receipt(folder, record, current_id) for record in records]

    def decision_receipt(self, production: str, gate_id: str, decision_id: str) -> dict:
        if not isinstance(decision_id, str) or not DECISION_ID.fullmatch(decision_id):
            raise GateError(404, "unknown_decision", "没有这个决定")
        for receipt in self.decision_receipts(production, gate_id):
            if receipt["decisionId"] == decision_id:
                return receipt
        raise GateError(404, "unknown_decision", "没有这个决定")

    def last_decision(self, production: str, gate_id: str) -> dict | None:
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            _, current = self._snapshot(folder)
            return self._gate_summary(folder, current)

    def _gate_summary(self, folder: Path, current: dict | None) -> dict | None:
        if current is None:
            return None
        receipt = self._receipt(folder, current, current["decisionId"])
        return {key: value for key, value in receipt.items() if key not in ("schemaVersion", "revision", "retryable")}

    # ---- what the pages load
    def descriptor(self, production: str, gate_id: str, viewer: dict, events: dict | None = None, *,
                   status_only: bool = False) -> dict:
        """`events` is what review_events.EventStore.describe says about this step for this viewer.
        `status_only` leaves out the page data, for a page checking whether the step changed."""
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            gate, current = self._snapshot(folder)
            snapshot = {"schemaVersion": "sermon-review-gate-status-v1" if status_only else "sermon-review-gate-v1",
                        "gateId": gate["gateId"], "kind": gate["kind"],
                        "production": production, "locale": gate["locale"], "title": gate["title"],
                        **({"titleEn": gate["titleEn"]} if gate.get("titleEn") else {}), "state": gate["state"],
                        "revision": gate["revision"], "openedAt": gate.get("openedAt"), "bindings": gate["bindings"],
                        "labels": {"machineGenerated": True, "humanApproval": False,
                                   "rehearsal": bool(self.production(production).get("rehearsal"))},
                        "episode": gate.get("episode") or {},
                        "viewer": viewer, "assetsBase": f"files/{production}/{gate_id}/",
                        "lastDecision": self._gate_summary(folder, current)}
            if events:
                snapshot["events"] = events
            if not status_only:
                data_file = f"data-{gate['revision']}.json" if gate["schemaVersion"] == "sermon-review-gate-record-v2" else "data.json"
                snapshot["data"] = read_json(folder / data_file)
            return snapshot

    def index(self, production: str) -> dict:
        record = self.production(production)
        gates = []
        for gate in self.gates(production):
            gates.append({"gateId": gate["gateId"], "kind": gate["kind"], "locale": gate["locale"], "title": gate["title"],
                          "state": gate["state"], "summary": gate.get("summary"), "openedAt": gate.get("openedAt"),
                          "decidedAt": gate.get("decidedAt"),
                          **{key: gate[key] for key in ("titleEn", "summaryEn") if gate.get(key)}})
        stages = record.get("stages") or {}
        current = (next((name for name, state in stages.items() if state.get("state") == "running"), None)
                   or next((name for name, state in stages.items() if state.get("state") == "waiting"), None)
                   or next((name for name, state in reversed(list(stages.items()))
                            if state.get("state") == "done" and name != "handoff"), None))
        return {"schemaVersion": "sermon-review-index-v1", "production": production, "rehearsal": bool(record.get("rehearsal")),
                "state": record.get("state"),
                "episode": record.get("episode") or {},
                "worker": record.get("worker") or {}, "gates": gates,
                "stages": {name: {"state": state.get("state"), "startedAt": state.get("startedAt"), "at": state.get("at")}
                           for name, state in stages.items()},
                "progress": {"current": {"layer": layer_of(current), "stage": current,
                                         "startedAt": (stages.get(current) or {}).get("startedAt") or (stages.get(current) or {}).get("at")},
                             "layers": [{"id": layer, "state": "done" if self._layer_done(layer, stages, record)
                                         else ("running" if layer_of(current) == layer and record.get("state") not in FINISHED_STATES
                                               else "pending")}
                                        for layer in LAYER_ORDER],
                             "locales": self._locale_progress(record)},
                "timeline": self._timeline(production),
                "reviews": self._reviews(production),
                "eta": self._eta(record, stages)}

    # ---- what already happened, and how long the rest will take (display only)
    def _journal(self, production: str) -> list:
        path = self.production_dir(production) / "journal.ndjson"
        if not path.is_file():
            return []
        events = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        return events

    def _timeline(self, production: str) -> list:
        """Every attempt at every stage, in journal order. A stage that ran twice (a sync repair
        re-renders a language) appears twice, which is how a re-review becomes visible."""
        attempts, opened = [], {}
        for event in self._journal(production):
            stage, kind, at = event.get("stage"), event.get("event"), event.get("at")
            if not stage or not at:
                continue
            if kind == "started":
                attempt = {"stage": stage, "startedAt": at, "finishedAt": None, "state": "running"}
                opened.setdefault(stage, []).append(attempt)
                attempts.append(attempt)
            elif kind in ("finished", "failed", "waiting"):
                stack = opened.setdefault(stage, [])
                attempt = stack[-1] if stack and stack[-1].get("finishedAt") is None else None
                if attempt is None:
                    attempt = {"stage": stage, "startedAt": at, "finishedAt": None, "state": "running"}
                    stack.append(attempt)
                    attempts.append(attempt)
                attempt["finishedAt"] = at
                attempt["state"] = {"finished": "done", "failed": "failed", "waiting": "waiting"}[kind]
        counters = {}
        for attempt in attempts:
            counters[attempt["stage"]] = counters.get(attempt["stage"], 0) + 1
            attempt["attempt"] = counters[attempt["stage"]]
            attempt["seconds"] = _seconds(attempt["startedAt"], attempt["finishedAt"])
        return attempts

    def _reviews(self, production: str) -> list:
        """The rounds one gate went through: opened, decided, reopened after a change request."""
        record = self.production(production)
        opened = {}
        for key, info in (record.get("notices") or {}).items():
            parts = key.split(":")
            if len(parts) == 4 and parts[0] == "gate.opened" and parts[1] == production:
                try:
                    opened.setdefault(parts[2], {})[int(parts[3])] = info.get("at")
                except ValueError:
                    continue
        rounds = []
        for gate in self.gates(production):
            by_revision = {}
            for item in self._records(self.gate_dir(production, gate["gateId"])):
                decision = item.get("decision") or {}
                reviewer = item.get("reviewer") or {}
                by_revision.setdefault(decision.get("revision") or 1, []).append({
                    "verdict": decision.get("verdict"), "at": item.get("receivedAt"),
                    "reviewer": reviewer.get("name") or reviewer.get("login"),
                    "issueCount": len((decision.get("payload") or {}).get("issueIds") or []),
                    "note": decision.get("note") or ""})
            revisions = sorted(set(by_revision) | set(opened.get(gate["gateId"], {})) | {gate.get("revision") or 1})
            rounds.append({"gateId": gate["gateId"], "title": gate["title"], "locale": gate.get("locale"),
                           "current": {"revision": gate.get("revision"), "state": gate.get("state")},
                           "rounds": [{"revision": revision, "openedAt": opened.get(gate["gateId"], {}).get(revision),
                                       "decisions": by_revision.get(revision, [])} for revision in revisions]})
        return rounds

    def _eta(self, record: dict, stages: dict) -> dict:
        """A measured estimate for the running stage and the next review. Empty when there is no sample:
        no number is better than an invented one, and human review time is never included."""
        running = next(((name, value) for name, value in stages.items() if value.get("state") == "running"), None)
        if running is None:
            return {}
        stage, value = running
        elapsed = _seconds(value.get("startedAt"), now_iso()) or 0
        samples = {}
        for attempt in self._timeline(record["production"]):
            if attempt.get("state") == "done" and attempt.get("seconds") and attempt["stage"] != stage:
                samples.setdefault(attempt["stage"].rsplit(".", 1)[0], []).append(attempt["seconds"])
        median = lambda values: sorted(values)[len(values) // 2] if values else None
        eta = {"stage": None, "nextGate": None}
        remaining = None
        if stage.startswith("l3.tts."):
            locale = stage.split(".", 2)[2]
            run = self.work_root / "artifacts" / "sentence-first-agent" / f"{record['production']}-{LOCALE_RUN_SUFFIX.get(locale, locale)}"
            total, done = _line_count(run / "speech.jsonl"), len(list((run / "tts").glob("*.wav"))) if (run / "tts").is_dir() else 0
            if total and done and elapsed:
                per = elapsed / done
                remaining = max(0, round((total - done) * per))
                eta["stage"] = {"seconds": remaining, "basis": f"本次 {done}/{total} 句实测，约 {per:.1f} 秒/句"}
                parts, unknown = [remaining], []
                for prefix in ("l3.repair.", "l3.finish.", "l3.sync."):
                    name = prefix + locale
                    if (stages.get(name) or {}).get("state") == "done":
                        continue
                    sample = median(samples.get(prefix.rstrip("."), []))
                    if sample is None:
                        unknown.append(prefix.rstrip("."))
                    else:
                        parts.append(sample)
                if unknown:
                    eta["nextGate"] = {"unknown": ", ".join(unknown)}
                else:
                    at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=sum(parts))
                    eta["nextGate"] = {"gateId": f"l3.review.{locale}", "at": at.isoformat(timespec="seconds"),
                                       "basis": "本步剩余 + 本次实测的合轨/对齐时长，不含人工听审"}
        else:
            sample = median(samples.get(stage.rsplit(".", 1)[0], []))
            if sample is not None:
                remaining = max(0, round(sample - elapsed))
                eta["stage"] = {"seconds": remaining, "basis": f"同类步骤本次实测约 {round(sample)} 秒"}
        return eta

    def _layer_done(self, layer: str, stages: dict, record: dict) -> bool:
        """All the stages that layer has in this run are done. A layer that has not started is not done.

        Layer 4 is the release package: a run that ended at Layer 1 or after the track reviews has
        handed off but published nothing, so it is not done (2026-11-30 fix)."""
        if record.get("kind") == "podcast":
            # A podcast production declares only the stages this route actually has (l1.speakers
            # instead of the weekly prompt/transcribe/anchor set), so done means: everything this
            # layer put in the record is done. An empty layer is not done.
            present = [name for name in stages if layer_of(name) == layer]
            return bool(present) and all((stages.get(name) or {}).get("state") in ("done", "skipped") for name in present)
        if layer == "l4":
            return record.get("state") == "published"
        if layer == "l3":
            per_locale = [name for name in stages if name.startswith(("l3.", "gate.track."))]
            return bool(per_locale) and all((stages.get(name) or {}).get("state") == "done" for name in per_locale) and all(
                (stages.get(name) or {}).get("state") == "done" for name in LAYER_STAGES["l3"])
        required = LAYER_STAGES[layer]
        # Only a frozen Gemini run omits the prompt and separate word alignment.
        # A partial stage list alone can also be an interrupted legacy production.
        if layer == "l1" and record.get("transcriptionRoute") == "gemini-transcribe-1":
            if not record.get("geminiSettingsSha256"):
                return False
            required = GEMINI_L1_STAGES
        return all((stages.get(name) or {}).get("state") == "done" for name in required)

    def _locale_progress(self, record: dict) -> list:
        """Per-language counts from the run folders: translated sentences, audit, speech rows and WAVs."""
        folder, runs = self.production_dir(record["production"]), self.work_root / "artifacts" / "sentence-first-agent"
        kickoff_path = folder / "kickoff.json"
        kickoff = read_json(kickoff_path) if kickoff_path.is_file() else {}
        locales = (kickoff.get("decisions") or {}).get("locales") or []
        rows = []
        for locale in locales:
            run = runs / f"{record['production']}-{LOCALE_RUN_SUFFIX.get(locale, locale)}"
            rows.append({"locale": locale, "sentences": _line_count(run / "sentences.jsonl"),
                         "translated": _line_count(run / "translations.jsonl"),
                         "audited": (run / "audit" / f"audit-{locale}.applied.json").is_file(),
                         "speechReady": (run / "speech-ready.json").is_file(),
                         "speechRows": _line_count(run / "speech.jsonl"),
                         "ttsDone": len(list((run / "tts").glob("*.wav"))) if (run / "tts").is_dir() else 0})
        return rows

    def asset(self, production: str, gate_id: str, relative: str) -> Path:
        """A media file under the gate's declared directory, and nothing outside it.

        The weekly original video is one file in the source run (``source/episode.mp4``), not a
        copy per page. A ``source/`` reference therefore also resolves against the production's
        source run, so the kickoff and English pages name the same file; the cloud mirror uploads
        it once and both pages share the object."""
        gate = self.gate(production, gate_id)
        path = Path(relative)
        candidates = []
        root = gate.get("assetsRoot")
        if root:
            base = Path(root).resolve()
            candidates.append((base, None))
        if str(path).startswith("source/"):
            source_run = self.production(production).get("sourceRun")
            if source_run:
                base = (self.work_root / str(source_run)).resolve()
                candidates.append((base, (base / "source").resolve()))
        if not candidates:
            raise GateError(404, "no_assets", "这个任务没有媒体文件")
        for base, source_only in candidates:
            candidate = (base / path).resolve()
            if not candidate.is_relative_to(base) or (source_only is not None and not candidate.is_relative_to(source_only)):
                continue
            if candidate.is_file():
                return candidate
        raise GateError(404, "unknown_asset", "没有这个文件")
