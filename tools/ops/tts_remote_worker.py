"""Durable, single-submission MLX worker. Copied into each frozen job on the render Mac."""
from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_state(folder, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as stream:
        json.dump(state, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, folder / "state.json")
    sync_directory(folder)


@contextmanager
def control(folder):
    with (folder / "control.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read_state(folder):
    state = json.loads((folder / "state.json").read_text())
    if state["jobId"] != folder.name or state["specSha256"] != digest(folder / "spec.json"):
        raise ValueError("job identity or frozen specification changed")
    return state


def verify_inputs(folder, spec):
    for name, expected in spec["files"].items():
        if Path(name).is_absolute() or ".." in Path(name).parts or digest(folder / name) != expected:
            raise ValueError(f"frozen input differs: {name}")


def boot_id():
    try:
        if sys.platform == "darwin":
            done = subprocess.run(["sysctl", "-n", "kern.bootsessionuuid"], capture_output=True, text=True)
            return done.stdout.strip() if done.returncode == 0 else None
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return None


def publish(staging, folder):
    spec = json.loads((staging / "spec.json").read_text())
    if spec["jobId"] != folder.name or staging.parent != folder.parent or not staging.name.startswith(".upload-"):
        raise ValueError("invalid job staging directory")
    verify_inputs(staging, spec)
    state = {"jobId": folder.name, "state": "prepared", "requestSha256": spec["requestSha256"],
             "specSha256": digest(staging / "spec.json")}
    write_state(staging, state)
    try:
        staging.rename(folder)
        sync_directory(folder.parent)
    except OSError as error:
        if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
            raise
        shutil.rmtree(staging)
        existing = poll(folder)
        if existing["specSha256"] != state["specSha256"]:
            raise ValueError("existing job was prepared with different inputs")
        return existing
    return state


def group_alive(group, *, excluding=None):
    if not group:
        return False
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    # A group can contain only zombie processes after a worker is killed.
    # Keep the job tied to this host if the process table itself is unavailable.
    try:
        done = subprocess.run(["ps", "-axo", "pid=,pgid=,stat="], capture_output=True, text=True,
                              start_new_session=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return True
    if done.returncode:
        return True
    return any(parts[1] == str(group) and parts[0] != str(excluding) and not parts[2].startswith("Z")
               for line in done.stdout.splitlines() if len(parts := line.split()) >= 3)


def inspect_locked(folder):
    state = read_state(folder)
    if state["state"] == "running":
        with (folder / "active.lock").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return state
            current_boot = boot_id() if state.get("bootId") else None
            rebooted = current_boot and current_boot != state["bootId"]
            if rebooted or not group_alive(state.get("workerPid")):
                terminal = state.pop("pendingTerminal", None)
                if terminal:
                    state.update(terminal)
                else:
                    state.update(state="stopped", failureKind="infrastructure", exitCode=None, stdout="",
                                 stderr="", error="worker and renderer stopped without a terminal receipt")
                write_state(folder, state)
    return state


def poll(folder):
    with control(folder):
        state = inspect_locked(folder)
    if state["state"] == "running":
        # Progress is advisory. The renderer atomically publishes the manifest;
        # sampling it never writes job state or establishes a terminal receipt.
        try:
            manifest = json.loads((folder / "run/tts/tts-mlx-manifest.json").read_text())
            entries, pending = manifest["sentences"], (manifest.get("pending") or {}).get("id")
            command = json.loads((folder / "spec.json").read_text())["command"]
            if Path(command[1]).name == "repair_sentence.py":
                sid, round_ = command[command.index("--id") + 1], command[command.index("--repair-round") + 1]
                count = int(sid != pending and sid in entries and entries[sid]["repairRound"] == round_)
            else:
                count = sum(sid != pending for sid in entries)
            state["committedCount"] = count
        except (FileNotFoundError, KeyError, ValueError, TypeError):
            state["committedCount"] = 0
    return state


def submit(folder):
    with control(folder):
        state = inspect_locked(folder)
        if state["state"] != "prepared":
            return state
        spec = json.loads((folder / "spec.json").read_text())
        verify_inputs(folder, spec)
        with (folder / "active.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Persist the intent first; the open file description survives both
            # the SSH process and exec. A second submit can only query this job.
            state.update(state="running", workerPid=None, bootId=boot_id())
            write_state(folder, state)
            with (folder / "worker.log").open("ab") as log:
                child = subprocess.Popen([sys.executable, __file__, "execute", str(folder), str(lock.fileno())],
                                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                                         pass_fds=(lock.fileno(),), cwd=folder)
            state["workerPid"] = child.pid
            write_state(folder, state)
        return state


def last_line(path):
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 16384))
        lines = stream.read().decode("utf-8", errors="replace").rstrip().splitlines()
    return lines[-1] if lines else ""


def terminal_receipt(code, stdout, stderr, *, repair_helper=False):
    stop_signals = (signal.SIGTERM, signal.SIGKILL, signal.SIGHUP)
    # The repair helper retains normal Python cleanup and reports the genuine
    # child's signal as a dedicated line paired with its conventional exit code.
    repair_signal = (code - 128 if repair_helper and code - 128 in stop_signals
                     and stderr == f"TTS_RENDERER_SIGNAL {code - 128}" else None)
    if code == 0:
        state, kind = "succeeded", None
    elif -code in stop_signals or repair_signal or stderr.startswith(
            ("host memory fell to ", "memory admission failed: ", "another TTS renderer is running (pid ")):
        state, kind = "stopped", "infrastructure"
    else:
        state, kind = "failed", "renderer"
        if stderr.startswith("MLX: ") and any(marker in stderr for marker in (
                "weight pin", "weights differ", "frozen MLX", "recorded take", "no model.safetensors",
                "speaker identity", "different model or voice", "spoken input changed", "manifest version",
                "has a different seed", "checkpoint changed", "voice missing from checkpoint",
                "cannot resume a Torch", "expected an affine 8-bit", "unsupported checkpoint languages")):
            kind = "identity"
    receipt = {"state": state, "failureKind": kind, "exitCode": code, "stdout": stdout, "stderr": stderr[-1024:],
               "error": stderr[-1024:] if code else ""}
    if repair_signal:
        receipt["rendererSignal"] = repair_signal
    return receipt


def execute(folder, descriptor):
    spec = json.loads((folder / "spec.json").read_text())
    with control(folder):
        state = read_state(folder)
        state["workerPid"] = os.getpid()
        write_state(folder, state)
    try:
        with (folder / "stdout.log").open("wb") as out, (folder / "stderr.log").open("wb") as err:
            done = subprocess.run(spec["command"], cwd=folder / "run", stdin=subprocess.DEVNULL, stdout=out,
                                  stderr=err, pass_fds=(descriptor,))
        code, stdout, stderr = done.returncode, last_line(folder / "stdout.log"), last_line(folder / "stderr.log")
    except OSError as exc:
        code, stdout, stderr = 1, "", str(exc)
    terminal = terminal_receipt(code, stdout, stderr, repair_helper=Path(spec["command"][1]).name == "repair_sentence.py")
    with control(folder):
        state = read_state(folder)
        if code and group_alive(os.getpgrp(), excluding=os.getpid()):
            # An orphaned renderer can outlive a failed repair helper. Keep its
            # actual exit category for polling to publish after the group stops.
            state["pendingTerminal"] = terminal
        else:
            state.update(terminal)
        write_state(folder, state)


def main(argv):
    action, folder = argv[0], Path(argv[1])
    if action == "execute":
        execute(folder, int(argv[2]))
        return 0
    if action == "publish":
        result = publish(Path(argv[2]), folder)
    elif action == "submit":
        result = submit(folder)
    elif action == "poll":
        result = poll(folder)
    elif action == "dry":
        if poll(folder)["state"] != "prepared":
            raise ValueError("admission requires a prepared, unsubmitted job")
        spec = json.loads((folder / "spec.json").read_text())
        return subprocess.run([*spec["dryCommand"], "--dry-run"], cwd=folder / "run").returncode
    else:
        raise ValueError("unknown worker operation")
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyError, ValueError, OSError) as exc:
        print(f"TTS remote job: {exc}", file=sys.stderr)
        sys.exit(2)
