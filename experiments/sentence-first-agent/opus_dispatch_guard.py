"""Share a durable Opus admission fence across automatic weekly commands."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, suppress
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import uuid


WEEKLY_OPUS_UNRESOLVED = 75


class WeeklyOpusUnknown(RuntimeError):
    """A weekly Opus request needs reconciliation before another dispatch."""


def marker_path() -> Path | None:
    if os.environ.get("WEEKLY_OPUS_GUARDED") != "1":
        return None
    value = os.environ.get("WEEKLY_OPUS_UNKNOWN_PATH")
    if not value:
        raise ValueError("guarded weekly Opus requires WEEKLY_OPUS_UNKNOWN_PATH")
    return Path(value)


@contextmanager
def _lock(marker: Path):
    with marker.with_name(marker.name + ".lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _sync_dir(path: Path) -> None:
    directory = os.open(path, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_receipt(marker: Path, entries: list[tuple[dict, str]]) -> None:
    receipt = (json.loads(marker.read_text(encoding="utf-8")) if marker.is_file()
               else {"schemaVersion": "weekly-opus-unknown-v1", "state": "unknown", "requests": []})
    seen = {(item["requestSha256"], item["startedAt"]) for item in receipt["requests"]}
    for evidence, reason in entries:
        key = evidence["requestSha256"], evidence["startedAt"]
        if key not in seen:
            seen.add(key)
            receipt["requests"].append({"requestSha256": key[0], "startedAt": key[1], "at": _now(), "reason": reason})
    temporary = marker.with_name(marker.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(receipt, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, marker)
    _sync_dir(marker.parent)


def _intents(marker: Path) -> Path:
    return marker.with_name(marker.name + ".inflight")


def _reconcile_orphans(marker: Path) -> None:
    orphaned, paths = [], []
    with ExitStack() as held:
        for path in sorted(_intents(marker).glob("*.json")):
            owner = held.enter_context(path.open("r+", encoding="utf-8"))
            try:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            # A live request owns its file lock. Exit or crash releases it without a PID heuristic.
            orphaned.append((json.load(owner), "orphaned_intent"))
            paths.append(path)
        if paths:
            _write_receipt(marker, orphaned)
            for path in paths:
                path.unlink()
            _sync_dir(_intents(marker))


def sync_weekly_unknown(marker: Path) -> bool:
    """Reconcile abandoned dispatch intents and report whether the route is blocked."""
    try:
        with _lock(marker):
            _reconcile_orphans(marker)
            return marker.exists()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise WeeklyOpusUnknown("the weekly Opus dispatch state could not be verified") from exc


def _retire(intent: Path) -> None:
    intent.unlink()
    _sync_dir(intent.parent)


def _finish(marker: Path, intent: Path, evidence: dict, reason: str | None) -> None:
    try:
        with _lock(marker):
            if reason:
                _write_receipt(marker, [(evidence, reason)])
            _retire(intent)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise WeeklyOpusUnknown("the Opus request outcome could not be persisted") from exc


def run_guarded(argv: list[str], timeout: int, marker: Path, *, cwd: Path) -> tuple[int, str, str]:
    evidence = {"requestSha256": hashlib.sha256(json.dumps(argv[1:], ensure_ascii=False).encode()).hexdigest(),
                "startedAt": _now(), "ownerPid": os.getpid()}
    with ExitStack() as held:
        # Serialize the admission and launch only. Each running request owns a separate lock.
        with _lock(marker):
            try:
                _reconcile_orphans(marker)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise WeeklyOpusUnknown("the weekly Opus dispatch state could not be verified") from exc
            if marker.exists():
                raise WeeklyOpusUnknown("the previous Opus request has an unresolved outcome")
            directory = _intents(marker)
            directory.mkdir(exist_ok=True)
            _sync_dir(marker.parent)
            intent = directory / (uuid.uuid4().hex + ".json")
            draft = intent.with_suffix(".tmp")
            owner = held.enter_context(draft.open("x", encoding="utf-8"))
            fcntl.flock(owner, fcntl.LOCK_EX)
            json.dump(evidence, owner)
            owner.flush()
            os.fsync(owner.fileno())
            os.replace(draft, intent)
            _sync_dir(directory)
            try:
                process = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                           text=True, start_new_session=True)
            except OSError:
                _retire(intent)  # The executable never started.
                raise
        with process:
            try:
                out, err = process.communicate(timeout=timeout)
            except (subprocess.TimeoutExpired, OSError) as exc:
                reason = "timeout" if isinstance(exc, subprocess.TimeoutExpired) else "interrupted"
                try:
                    _finish(marker, intent, evidence, reason)
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                raise WeeklyOpusUnknown("the Opus process ended with an unresolved outcome") from None
        reason = "timeout" if process.returncode == 124 else "interrupted" if process.returncode < 0 else None
        _finish(marker, intent, evidence, reason)
        if reason:
            raise WeeklyOpusUnknown("Opus exited with an unresolved outcome")
        return process.returncode, out, err
