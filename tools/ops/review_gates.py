#!/usr/bin/env python3
"""Where the steps that wait for a person live on disk, and what happens to a decision.

    artifacts/weekly-auto/<production>/
      production.json                       the production record (written by weekly_auto.py)
      gates/<gateId>/gate.json              the current revision: kind, bindings, state
      gates/<gateId>/data.json              what the page shows for this revision
      gates/<gateId>/decisions/<id>.json    every accepted decision, never rewritten
      gates/<gateId>/outcomes/<id>.json     what the driver did with it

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

import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path

ROOT_NAME = Path("artifacts") / "weekly-auto"
PRODUCTION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")
GATE_ID = re.compile(r"l[0-9]\.[A-Za-z0-9.-]{1,60}")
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

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _order(gate_id: str) -> tuple[int, str]:
    for index, prefix in enumerate(ORDER):
        if gate_id == prefix or (prefix.endswith(".") and gate_id.startswith(prefix)):
            return index, gate_id
    return len(ORDER), gate_id


def reviewer_identity(viewer: dict) -> tuple[str | None, str | None]:
    source, login = viewer.get("source"), viewer.get("login")
    return source, login.lower() if source in ("google", "tailscale") and isinstance(login, str) else login


def validate_viewer(decision: dict, reviewer: dict) -> None:
    """The page names the reviewer it showed; the decision is recorded for whoever is signed in now.
    When the two differ (another account signed in on the same browser), nothing is recorded."""
    client = decision.get("client")
    expected = client.get("viewer") if isinstance(client, dict) else None
    if expected is None:
        return
    if not isinstance(expected, dict) or not all(isinstance(expected.get(k), str) and expected[k] for k in ("login", "source")):
        raise GateError(409, "reviewer_required", "请重新打开审核页，核对当前审核人")
    if reviewer_identity(expected) != reviewer_identity(reviewer):
        raise GateError(409, "reviewer_changed", "登录账号已变化，请用当前账号重新打开审核页")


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
        self._held = threading.local()

    @contextmanager
    def _gate_lock(self, folder: Path):
        """One writer at a time for a step's gate.json and decisions, across threads and processes.

        The HTTP service's threads, the cloud bridge and the driver all write the same step; without
        this, two decisions sent at the same moment both find the step open and are both recorded."""
        held = getattr(self._held, "folders", None)
        if held is None:
            held = self._held.folders = set()
        key = str(folder)
        if key in held:                                   # a write inside a write touches the same step
            yield
            return
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / ".gate.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
                fcntl.flock(lock, fcntl.LOCK_UN)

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

    def gate(self, production: str, gate_id: str) -> dict:
        path = self.gate_dir(production, gate_id) / "gate.json"
        if not path.is_file():
            raise GateError(404, "unknown_gate", "没有这个审核任务")
        return read_json(path)

    def gates(self, production: str) -> list[dict]:
        folder = self.production_dir(production) / "gates"
        found = [read_json(path / "gate.json") for path in (folder.iterdir() if folder.is_dir() else [])
                 if (path / "gate.json").is_file()]
        return sorted(found, key=lambda gate: _order(gate["gateId"]))

    def open_gate(self, production: str, *, gate_id: str, kind: str, title: str, bindings: dict, data: dict,
                  assets_root: Path | None = None, locale: str | None = None, summary: str | None = None,
                  state: str = "open") -> dict:
        """Open a step for review. Different bindings make a new revision; the same ones change nothing."""
        if kind not in KINDS:
            raise ValueError(f"unknown gate kind {kind}")
        if not bindings or any(not isinstance(value, str) or not value for value in bindings.values()):
            raise ValueError("a gate needs the hashes its decision binds to")
        folder = self.gate_dir(production, gate_id)
        path = folder / "gate.json"
        record = self.production(production)
        with self._gate_lock(folder):
            previous = read_json(path) if path.is_file() else None
            if previous and previous["bindings"] == bindings and previous["state"] not in ("stale", "changes_requested"):
                return previous
            gate = with_english({"schemaVersion": "sermon-review-gate-record-v1", "gateId": gate_id, "kind": kind, "production": production,
                    "locale": locale, "title": title, "state": state, "revision": (previous["revision"] + 1) if previous else 1,
                    "openedAt": now_iso() if state == "open" else None, "bindings": bindings, "summary": summary,
                    "episode": record.get("episode") or {},
                    "assetsRoot": str(Path(assets_root).resolve()) if assets_root else None})
            write_json(folder / "data.json", with_english(data))
            write_json(path, gate)
            return gate

    def set_state(self, production: str, gate_id: str, state: str, **fields) -> dict:
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            gate = self.gate(production, gate_id)
            gate.update(state=state, **fields)
            write_json(folder / "gate.json", gate)
            return gate

    # ---- decisions
    def _decisions(self, production: str, gate_id: str) -> list[dict]:
        folder = self.gate_dir(production, gate_id) / "decisions"
        return [read_json(path) for path in sorted(folder.glob("*.json"))] if folder.is_dir() else []

    def outcome(self, production: str, gate_id: str, decision_id: str) -> dict | None:
        path = self.gate_dir(production, gate_id) / "outcomes" / f"{decision_id}.json"
        return read_json(path) if path.is_file() else None

    def record_decision(self, decision: dict, reviewer: dict) -> dict:
        """Accept one decision for the open revision. The same idempotency key returns the first record.

        Two decisions sent at the same moment are taken one after the other under the step's lock,
        so the second finds the step no longer open instead of being recorded beside the first."""
        if not isinstance(decision, dict):
            raise GateError(400, "invalid_decision", "决定必须是一个 JSON 对象")
        production, gate_id = decision.get("production"), decision.get("gateId")
        folder = self.gate_dir(production, gate_id)
        if not folder.is_dir():
            raise GateError(404, "unknown_gate", "没有这个审核任务")
        validate_viewer(decision, reviewer)
        with self._gate_lock(folder):
            gate = self.gate(production, gate_id)
            for earlier in self._decisions(production, gate_id):
                if earlier["decision"].get("idempotencyKey") == decision.get("idempotencyKey"):
                    return earlier
            validate_decision(gate, decision)
            received = now_iso()
            digest = hashlib.sha256(decision["idempotencyKey"].encode()).hexdigest()[:8]
            decision_id = f"d-{received[:19].replace('-', '').replace(':', '')}-{digest}"
            record = {"schemaVersion": "sermon-review-decision-record-v1", "decisionId": decision_id, "receivedAt": received,
                      "reviewer": reviewer, "decision": decision}
            path = folder / "decisions" / f"{decision_id}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "x", encoding="utf-8") as handle:      # never overwrite an accepted decision
                handle.write(json.dumps(record, ensure_ascii=False, indent=1) + "\n")
            self.set_state(production, gate_id, "submitted")
            return record

    def pending(self, production: str) -> list[dict]:
        """Accepted decisions the driver has not dealt with yet, oldest first."""
        waiting = []
        for gate in self.gates(production):
            for record in self._decisions(production, gate["gateId"]):
                if self.outcome(production, gate["gateId"], record["decisionId"]) is None:
                    waiting.append(record)
        return sorted(waiting, key=lambda record: record["receivedAt"])

    def record_outcome(self, production: str, gate_id: str, decision_id: str, outcome: str, *, message: str | None = None,
                       receipt_sha256: str | None = None, next_stage: str | None = None) -> dict:
        if outcome not in ("applied", "rejected_stale", "failed"):
            raise ValueError(outcome)
        folder = self.gate_dir(production, gate_id)
        with self._gate_lock(folder):
            record = next(r for r in self._decisions(production, gate_id) if r["decisionId"] == decision_id)
            result = with_english({"decisionId": decision_id, "outcome": outcome, "at": now_iso(), "message": message,
                                   "receiptSha256": receipt_sha256, "nextStage": next_stage})
            write_json(folder / "outcomes" / f"{decision_id}.json", result)
            verdict = record["decision"]["verdict"]
            if record["decision"]["revision"] != self.gate(production, gate_id)["revision"]:
                return result                                      # about an earlier revision: the current one is untouched
            if outcome == "applied":
                self.set_state(production, gate_id, "applied" if verdict == "approved" else "changes_requested", decidedAt=result["at"])
            elif outcome == "rejected_stale":
                self.set_state(production, gate_id, "stale")
            return result

    def last_decision(self, production: str, gate_id: str) -> dict | None:
        revision = self.gate(production, gate_id)["revision"]
        records = [r for r in self._decisions(production, gate_id) if r["decision"]["revision"] == revision]
        if not records:
            return None
        record = records[-1]
        outcome = self.outcome(production, gate_id, record["decisionId"]) or {}
        return {"decisionId": record["decisionId"], "verdict": record["decision"]["verdict"], "submittedAt": record["receivedAt"],
                "reviewer": record["reviewer"].get("name") or record["reviewer"].get("login"),
                "outcome": outcome.get("outcome", "queued"), "message": outcome.get("message"),
                "receiptSha256": outcome.get("receiptSha256"), "nextStage": outcome.get("nextStage"),
                **{key: outcome[key] for key in ("messageEn", "nextStageEn") if outcome.get(key)}}

    # ---- what the pages load
    def descriptor(self, production: str, gate_id: str, viewer: dict) -> dict:
        gate = self.gate(production, gate_id)
        return {"schemaVersion": "sermon-review-gate-v1", "gateId": gate["gateId"], "kind": gate["kind"],
                "production": production, "locale": gate["locale"], "title": gate["title"],
                **({"titleEn": gate["titleEn"]} if gate.get("titleEn") else {}), "state": gate["state"],
                "revision": gate["revision"], "openedAt": gate.get("openedAt"), "bindings": gate["bindings"],
                "labels": {"machineGenerated": True, "humanApproval": False,
                           "rehearsal": bool(self.production(production).get("rehearsal"))},
                "episode": gate.get("episode") or {},
                "viewer": viewer, "assetsBase": f"files/{production}/{gate_id}/",
                "data": read_json(self.gate_dir(production, gate_id) / "data.json"),
                "lastDecision": self.last_decision(production, gate_id)}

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
            for item in self._decisions(production, gate["gateId"]):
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
