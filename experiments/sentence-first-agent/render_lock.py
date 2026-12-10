#!/usr/bin/env python3
"""One TTS renderer at a time on the laptop (advisory file lock, stdlib only).

2026-11-21: a sentence repair ran while the Korean render was still going. The machine has
one 36 GiB unified-memory pool, so the second MPS consumer pushed the driver peak to 24.8 GB
and slowed the running language by about 15%. This lock makes that mistake fail loudly instead
of quietly sharing the GPU: every renderer (full render or a single repaired window) takes the
same lock and refuses to start while another one holds it. The override exists for deliberate
component tests, not for production.
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

# A detached SSH worker and a manual checkout under the same macOS account share the GPU.
DEFAULT_PATH = (Path.home() / "Library" / "Caches" / "org.sermonvideo.tts" / "render.lock"
                if sys.platform == "darwin"
                else Path(__file__).resolve().parents[2] / "artifacts" / ".tts-render.lock")
HEAVY_CPU_PERCENT = 25.0
BUSY_HINT = ("another TTS renderer is running (pid {pid}, out {out}); the laptop allows one model "
             "copy. Wait for it to exit (pgrep -f tts_sentences.py) or pass --allow-concurrent "
             "for a deliberate component test.")


def heavy_processes(threshold: float = HEAVY_CPU_PERCENT, limit: int = 4) -> list[tuple[str, float]]:
    """Processes currently above the threshold percent CPU, heaviest first.

    The renderer only gets a share of the machine: on 2026-12-08 a Dante virtual sound card,
    Spotlight indexing and the desktop UI held three cores, and one language rendered at
    0.85x realtime instead of the ~1.4x the same host showed when idle. Naming the consumers
    when the lock is taken lets the operator close them before paying for a slow render.
    """
    try:
        out = subprocess.run(["ps", "-Ao", "pcpu=,comm="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows: list[tuple[str, float]] = []
    for line in out.splitlines():
        cpu, _, comm = line.strip().partition(" ")
        try:
            value = float(cpu)
        except ValueError:
            continue
        if value < threshold:
            continue
        name = Path(comm.strip()).name or comm.strip()
        rows.append((name, value))
    rows.sort(key=lambda item: -item[1])
    return rows[:limit]


def load_warning(threshold: float = HEAVY_CPU_PERCENT) -> str | None:
    rows = heavy_processes(threshold)
    if not rows:
        return None
    shown = ", ".join(f"{name} {cpu:.0f}%" for name, cpu in rows)
    return ("host is busy: " + shown + ". The render shares this CPU; closing them is the cheapest "
            "speed-up (2026-12-08: three competitors took a render from ~1.4x to 0.85x realtime).")


def holder(path: Path | None = None) -> dict | None:
    path = Path(path or DEFAULT_PATH)
    try:
        return json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    except (FileNotFoundError, IndexError, json.JSONDecodeError):
        return None


def acquire(out: Path | str = "", *, path: Path | None = None, label: str = "",
            allow_concurrent: bool = False):
    """Take the lock and describe the holder; returns the open handle or None when skipped."""
    if allow_concurrent:
        return None
    path = Path(path or DEFAULT_PATH)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        if sys.platform == "darwin":
            raise
        # a read-only checkout (e.g. inside a Spark fallback container) still gets a lock
        import tempfile
        path = Path(tempfile.gettempdir()) / "tts-render.lock"
    handle = path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
            handle.close()
            raise
        current = holder(path) or {}
        handle.close()
        raise SystemExit(BUSY_HINT.format(pid=current.get("pid", "?"), out=current.get("out", "?")))
    handle.seek(0)
    handle.truncate(0)
    handle.write(json.dumps({"pid": os.getpid(), "out": str(out), "label": label}, ensure_ascii=False) + "\n")
    handle.flush()
    warning = load_warning()
    if warning:
        print(f"render_lock: {warning}", file=sys.stderr, flush=True)
    return handle


def release(handle) -> None:
    if handle is None:
        return
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


@contextmanager
def locked(out: Path | str = "", *, path: Path | None = None, label: str = "",
           allow_concurrent: bool = False):
    handle = acquire(out, path=path, label=label, allow_concurrent=allow_concurrent)
    try:
        yield handle
    finally:
        release(handle)
