"""Run the durable remote protocol against a private filesystem and an offline fake renderer."""
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tools.ops import tts_remote as remote
from tools.ops import tts_remote_worker as worker


FAKE_RENDERER = '''
import hashlib
import json
import os
from pathlib import Path
import sys
import time

if "--dry-run" in sys.argv:
    print(json.dumps({"memoryAdmission": {"pass": True}}))
    sys.exit(0)
home = Path(os.environ["TEST_TTS_CONTROL"])
out = Path(sys.argv[sys.argv.index("--out") + 1])
with (home / "starts").open("a") as log:
    print(os.getpid(), file=log)
if (home / "identity-error").exists():
    sys.exit("MLX: frozen MLX setting changed: seed")
for index in (1, 2):
    path = out / f"s{index:04d}.wav"
    path.write_bytes(f"take {index}".encode())
    manifest = out / "tts-mlx-manifest.json"
    data = json.loads(manifest.read_text()) if manifest.exists() else {"sentences": {}}
    data["sentences"][path.stem] = {"wavSha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    manifest.write_text(json.dumps(data))
    if index == 1:
        (home / "first-done").touch()
        while not (home / "continue").exists():
            time.sleep(.02)
print(json.dumps({"rendered": 2}))
'''


class Transport:
    """SSH and rsync replacements that can lose specific acknowledgements."""

    def __init__(self, home):
        self.home = home
        self.drop_after = None
        self.interrupt_transfer = False
        self.corrupt_upload = False

    def __call__(self, argv, **kwargs):
        if argv[0] == "ssh":
            command = argv[-1]
            result = subprocess.run(command, shell=True, env={**os.environ, "HOME": str(self.home),
                                    "TEST_TTS_CONTROL": str(self.home)}, **kwargs)
            if self.drop_after and self.drop_after in shlex.split(command):
                self.drop_after = None
                return subprocess.CompletedProcess(argv, 255, "", "connection lost after request")
            return result
        assert argv[0] == "rsync"
        raw_source, raw_target = argv[-2:]
        source, target = Path(raw_source.removeprefix("test:")), Path(raw_target.removeprefix("test:"))
        if self.interrupt_transfer:
            self.interrupt_transfer = False
            if target.is_dir():
                (target / ".incomplete").touch()
            return subprocess.CompletedProcess(argv, 12, "", "broken stream")
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
        else:
            shutil.copy2(source, target)
        if self.corrupt_upload and raw_target.startswith("test:"):
            (target / "run/speech.jsonl").write_text("corrupted")
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.fixture
def job(tmp_path):
    home = tmp_path / "remote"
    home.mkdir()
    box = Transport(home)
    exp = tmp_path / "exp"
    exp.mkdir()
    for name in remote.SCRIPTS:
        (exp / name).write_text(FAKE_RENDERER if name == "tts_mlx.py" else "# test\n")
    registry = tmp_path / "speaker-voice-registry.json"
    registry.write_text("{}")
    client = remote.RemoteTts("test", run=box, exp=exp, registry=registry, python=sys.executable)
    run = tmp_path / "production" / "es"
    run.mkdir(parents=True)
    (run / "speech.jsonl").write_text('{"id":"s0001"}\n{"id":"s0002"}\n')
    identifier = remote.job_id("production", "es", None, ["s0001", "s0002"], remote.sha256(run / "speech.jsonl"), {})
    command = [sys.executable, exp / "tts_mlx.py", "--speech", run / "speech.jsonl", "--out", run / "tts"]
    yield client, box, identifier, run, command
    (home / "continue").touch()


def until(check, timeout=9):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.03)
    raise AssertionError("timed out waiting for the test worker")


def terminal(client, identifier):
    return until(lambda: (s if (s := client.poll_job(identifier))["state"] in ("succeeded", "failed", "stopped") else None))


def test_detached_job_survives_lost_submit_ack_and_collects_once(job, tmp_path):
    client, box, identifier, run, command = job
    assert client.prepare_job(identifier, run, command)["state"] == "prepared"
    assert json.loads(client.dry_job(identifier).stdout)["memoryAdmission"]["pass"]
    box.drop_after = "submit"
    with pytest.raises(remote.RemoteUnavailable):
        client.submit_job(identifier)
    until((box.home / "first-done").exists)
    box.drop_after = "poll"
    with pytest.raises(remote.RemoteUnavailable):
        client.poll_job(identifier)
    state = client.poll_job(identifier)
    assert state["state"] == "running" and state["committedCount"] == 1
    assert "committedCount" not in json.loads((Path(client.job_dir(identifier)) / "state.json").read_text())
    with ThreadPoolExecutor(3) as executor:
        assert {v["workerPid"] for v in executor.map(client.submit_job, [identifier] * 3)} == {state["workerPid"]}
    assert len((box.home / "starts").read_text().splitlines()) == 1
    original = (run / "speech.jsonl").read_bytes()
    (run / "speech.jsonl").write_text("changed")
    with pytest.raises(remote.RemoteIdentityError, match="different frozen inputs"):
        client.prepare_job(identifier, run, command)
    assert (Path(client.job_dir(identifier)) / "run/speech.jsonl").read_bytes() == original
    with pytest.raises(remote.RemoteIdentityError, match="running"):
        client.pull_job(identifier, tmp_path / "too-soon")
    (box.home / "continue").touch()
    success = terminal(client, identifier)
    assert success["state"] == "succeeded" and json.loads(success["stdout"]) == {"rendered": 2}
    dest = tmp_path / "received"
    dest.mkdir()
    box.interrupt_transfer = True
    with pytest.raises(remote.RemoteUnavailable):
        client.pull_job(identifier, dest)
    assert not any(dest.iterdir())
    assert client.pull_job(identifier, dest) == client.pull_job(identifier, dest) == success
    assert (dest / "speech.jsonl").read_bytes() == original
    assert (dest / "tts/s0002.wav").read_bytes() == b"take 2"
    assert json.loads((dest / "tts-run.log").read_text()) == {"rendered": 2}


def test_failed_upload_or_lost_publish_ack_never_dispatches(job):
    client, box, identifier, run, command = job
    box.interrupt_transfer = True
    with pytest.raises(remote.RemoteUnavailable):
        client.prepare_job(identifier, run, command)
    assert client.poll_job(identifier)["state"] == "absent"
    box.corrupt_upload = True
    with pytest.raises(remote.RemoteIdentityError, match="frozen input differs"):
        client.prepare_job(identifier, run, command)
    assert client.poll_job(identifier)["state"] == "absent"
    box.corrupt_upload = False
    with pytest.raises(remote.RemoteIdentityError, match="frozen dispatch identity"):
        client.prepare_job(identifier, run, command, speech_sha256="0" * 64)
    box.drop_after = "publish"
    with pytest.raises(remote.RemoteUnavailable):
        client.prepare_job(identifier, run, command)
    assert client.prepare_job(identifier, run, command)["state"] == "prepared"
    assert not (box.home / "starts").exists()


def test_only_confirmed_stop_exposes_completed_prefix(job, tmp_path):
    client, box, identifier, run, command = job
    client.prepare_job(identifier, run, command)
    state = client.submit_job(identifier)
    until((box.home / "first-done").exists)
    # Killing only the supervisor leaves the renderer alive in this job's private group.
    os.kill(state["workerPid"], signal.SIGKILL)
    assert client.poll_job(identifier)["state"] == "running"
    os.killpg(state["workerPid"], signal.SIGTERM)
    state = terminal(client, identifier)
    assert state["state"] == "stopped" and state["failureKind"] == "infrastructure"
    assert client.submit_job(identifier) == state
    dest = tmp_path / "received"
    client.pull_job(identifier, dest)
    manifest = json.loads((dest / "tts/tts-mlx-manifest.json").read_text())
    assert set(manifest["sentences"]) == {"s0001"}
    assert remote.sha256(dest / "tts/s0001.wav") == manifest["sentences"]["s0001"]["wavSha256"]
    assert not (dest / "tts/s0002.wav").exists()


def test_identity_failure_and_modified_seed_inputs_cannot_be_recovered_as_infrastructure(job, tmp_path):
    client, box, identifier, run, command = job
    (run / "tts-raw-before-trim").mkdir()
    (run / "tts-raw-before-trim/s0001.wav").write_bytes(b"original")
    client.prepare_job(identifier, run, command)
    frozen_backup = Path(client.job_dir(identifier)) / "run/tts-raw-before-trim/s0001.wav"
    frozen_backup.write_bytes(b"different")
    with pytest.raises(remote.RemoteIdentityError, match="frozen input differs"):
        client.submit_job(identifier)
    assert not (box.home / "starts").exists()
    frozen_backup.write_bytes(b"original")
    (box.home / "identity-error").touch()
    client.submit_job(identifier)
    failure = terminal(client, identifier)
    assert failure["state"] == "failed" and failure["failureKind"] == "identity"
    with pytest.raises(remote.RemoteIdentityError, match="failed"):
        client.pull_job(identifier, tmp_path / "received")


def test_repair_transfers_only_requested_audio_and_checks_its_round(job, tmp_path):
    client, box, _, run, dry = job
    target, other = "s0001", "s0002"
    identifier = remote.job_id("production", "es", "r2", [target], remote.sha256(run / "speech.jsonl"), {})
    for name in ("tts", "tts-before-speed", "tts-raw-before-trim"):
        directory = run / name
        directory.mkdir()
        for sid in (target, other):
            (directory / f"{sid}.wav").write_bytes(sid.encode())
    manifest = run / "tts/tts-mlx-manifest.json"
    manifest.write_text(json.dumps({"sentences": {target: {}, other: {}}, "pending": {"id": other}}))
    (run / "tts/tts-log.jsonl").write_text(json.dumps({"id": target}) + "\n")
    arguments = [sys.executable, client.exp / "repair_sentence.py", "--run", run, "--id", target, "--repair-round", "r2"]
    with pytest.raises(remote.RemoteIdentityError, match="other sentence"):
        client.prepare_job(identifier, run, arguments, dry_command=dry)
    manifest.write_text(json.dumps({"sentences": {target: {}, other: {}}}))
    client.prepare_job(identifier, run, arguments, dry_command=dry)
    directory = Path(client.job_dir(identifier))
    spec = json.loads((directory / "spec.json").read_text())
    assert spec["dryCommand"][-4:] == ["--only-ids-file", str(directory / "repair-ids.json"), "--repair-round", "r2"]
    assert json.loads((directory / "repair-ids.json").read_text()) == [target]
    assert not list(directory.rglob(f"{other}.wav"))
    assert len(list(directory.rglob(f"{target}.wav"))) == 3
    assert client.dry_job(identifier).returncode == 0
    client.submit_job(identifier)
    assert terminal(client, identifier)["state"] == "succeeded"
    dest = tmp_path / "repair-result"
    client.pull_job(identifier, dest)
    assert not list(dest.rglob(f"{other}.wav"))
    assert len(list(dest.rglob(f"{target}.wav"))) == 3
    assert (dest / "tts/tts-log.jsonl").read_bytes() == (run / "tts/tts-log.jsonl").read_bytes()


def test_hung_hosts_and_stalled_transfers_have_bounded_timeouts(job):
    client, box, identifier, run, command = job
    client.prepare_job(identifier, run, command)
    observed = []

    def timeout(argv, **kwargs):
        observed.append((argv, kwargs["timeout"]))
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    client.run_command = timeout
    for action, expected in ((lambda: client.poll_job(identifier), remote.CONTROL_TIMEOUT),
                             (lambda: client.dry_job(identifier), remote.VERIFY_TIMEOUT),
                             (lambda: client.submit_job(identifier), remote.VERIFY_TIMEOUT),
                             (lambda: client.rsync("source", "target"), remote.TRANSFER_TIMEOUT)):
        with pytest.raises(remote.RemoteUnavailable):
            action()
        assert observed[-1][1] == expected
    assert f"--timeout={remote.TRANSFER_IDLE_TIMEOUT}" in observed[-1][0]
    # A host key refusal also exits 255. It requires identity review.
    client.run_command = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 255, "", "Host key verification failed.")
    with pytest.raises(remote.RemoteIdentityError, match="Host key"):
        client.poll_job(identifier)
    client.run_command = box
    assert client.poll_job(identifier)["state"] == "prepared"
    assert not (box.home / "starts").exists()


def test_only_direct_renderer_diagnostics_confirm_an_infrastructure_stop():
    memory = "memory admission failed: 4.0 GiB available, 8.0 GiB required"
    assert worker.terminal_receipt(1, "", memory)["state"] == "stopped"
    assert worker.terminal_receipt(1, "", f"ValueError: invalid speech '{memory}'")["state"] == "failed"
    assert worker.terminal_receipt(1, "", "CalledProcessError: 'host memory fell to 1'")["failureKind"] == "renderer"
    assert worker.terminal_receipt(143, "", "TTS_RENDERER_SIGNAL 15", repair_helper=True)["rendererSignal"] == 15
    assert worker.terminal_receipt(1, "", "TTS_RENDERER_SIGNAL 15", repair_helper=True)["state"] == "failed"
    assert worker.terminal_receipt(143, "", "TTS_RENDERER_SIGNAL 15")["state"] == "failed"
    assert worker.terminal_receipt(139, "", "TTS_RENDERER_SIGNAL 11", repair_helper=True)["state"] == "failed"


@pytest.mark.parametrize("cause", ["term", "identity"])
def test_failed_repair_helper_cannot_release_still_running_grandchild(job, tmp_path, cause):
    client, box, identifier, run, dry = job
    (client.exp / "repair_sentence.py").write_text(
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "p=Path(os.environ['TEST_TTS_CONTROL'])/'helper.pid'\n"
        "p.write_text(str(os.getpid()))\n"
        "folder=Path(sys.argv[sys.argv.index('--run')+1])\n"
        "child=subprocess.Popen([sys.executable, str(Path(__file__).with_name('tts_mlx.py')), '--out', str(folder/'tts')])\n"
        "while child.poll() is None:\n"
        "    if (p.parent/'fail-helper').exists(): sys.exit('MLX: frozen MLX setting changed: seed')\n"
        "    time.sleep(.02)\n"
    )
    command = [sys.executable, client.exp / "repair_sentence.py", "--run", run, "--id", "s0001", "--repair-round", "r1"]
    client.prepare_job(identifier, run, command, dry_command=dry)
    with ThreadPoolExecutor(3) as executor:
        states = list(executor.map(client.submit_job, [identifier] * 3))
    assert len({state["workerPid"] for state in states}) == 1
    until((box.home / "first-done").exists)
    if cause == "term":
        os.kill(int((box.home / "helper.pid").read_text()), signal.SIGTERM)
    else:
        (box.home / "fail-helper").touch()
    # Wait until the supervisor exits and the active flock is available. The
    # grandchild inherited no control FD and is now the only process in this group.
    def supervisor_has_exited():
        result = subprocess.run(["ps", "-o", "stat=", "-p", str(states[0]["workerPid"])], capture_output=True, text=True)
        return result.returncode != 0 or result.stdout.strip().startswith("Z")
    until(supervisor_has_exited)
    assert client.poll_job(identifier)["state"] == "running"
    with pytest.raises(remote.RemoteIdentityError, match="running"):
        client.pull_job(identifier, tmp_path / "too-soon")
    (box.home / "continue").touch()
    final = terminal(client, identifier)
    if cause == "term":
        assert (final["state"], final["exitCode"]) == ("stopped", -signal.SIGTERM)
    else:
        assert (final["state"], final["failureKind"], final["exitCode"]) == ("failed", "identity", 1)
    assert len((box.home / "starts").read_text().splitlines()) == 1
