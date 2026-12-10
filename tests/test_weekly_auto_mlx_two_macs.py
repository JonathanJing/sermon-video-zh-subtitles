"""Opt-in two-Mac MLX failover tests. Set MLX_TEST_SSH_HOST to an authorized renderer.

Run serially with pytest -s. Both Macs need the pinned Eric MLX weights in ~/tts-runtime.
Only the test SSH tunnel is interrupted. Each run has its own job directories on both Macs.
"""
import hashlib
import json
import os
from pathlib import Path
import select
import shlex
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import uuid
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import tts_remote
import weekly_auto

HOST = os.environ.get("MLX_TEST_SSH_HOST")
pytestmark = pytest.mark.skipif(not HOST or sys.platform != "darwin", reason="requires two configured MLX Macs")
LOCALE = "zh-Hans"
TEXT = [
    "这是第一句，用来检查声音。",
    "我们一起读出今天的第二句话。",
    "第三句话已经准备好了。",
    "最后一句用来确认这段配音已经完整。",
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wait_until(check, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {check.__name__}")


class Link:
    """Forward test SSH through a disposable tunnel. A second SSH path observes the worker."""

    def __init__(self, directory):
        config = subprocess.check_output(["ssh", "-G", HOST], text=True, stderr=subprocess.DEVNULL)
        remote = dict(line.split(" ", 1) for line in config.splitlines() if " " in line)
        address = (remote["hostname"], int(remote["port"]))
        self.online = threading.Event()
        self.local_renders = 0
        self.cut_download = False
        self.partial_bytes = 0
        self.cut_after = 0
        link = self

        class Forward(socketserver.BaseRequestHandler):
            def handle(self):
                if not link.online.is_set():
                    return
                received = 0
                try:
                    with socket.create_connection(address, timeout=10) as upstream:
                        upstream.settimeout(None)
                        while link.online.is_set():
                            readable, _, _ = select.select([self.request, upstream], [], [], 0.1)
                            for origin in readable:
                                data = origin.recv(16384)
                                if not data:
                                    return
                                target = self.request if origin is upstream else upstream
                                target.sendall(data)
                                if origin is upstream:
                                    received += len(data)
                                    if link.cut_after and received >= link.cut_after:
                                        link.partial_bytes = received
                                        link.cut_after = 0
                                        link.disconnect()
                                        return
                except OSError:
                    return

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Forward)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.config = directory / "ssh-config"
        self.config.write_text(f"Host *\n ProxyCommand /usr/bin/nc 127.0.0.1 {self.server.server_address[1]}\n"
                               " ControlPath none\n ControlMaster no\n Include ~/.ssh/config\n")

    def connect(self):
        self.online.set()

    def disconnect(self):
        self.online.clear()

    def close(self):
        self.disconnect()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def run(self, argv, **kwargs):
        args = list(map(str, argv))
        if Path(args[0]).name == "ssh":
            args[1:1] = ["-F", str(self.config)]
        elif Path(args[0]).name == "rsync":
            transport = args.index("-e") + 1
            args[transport] = args[transport].replace("ssh ", f"ssh -F {shlex.quote(str(self.config))} ", 1)
            if self.cut_download and args[-2].startswith(f"{HOST}:") and args[-2].endswith("/run/"):
                self.cut_download = False
                # The cutoff exceeds the SSH handshake. rsync is receiving real encrypted file data.
                self.cut_after = 48 * 1024
                result = subprocess.run(args, **kwargs)
                assert self.partial_bytes >= 48 * 1024 and result.returncode != 0
                return result
        elif any(Path(arg).name == "tts_mlx.py" for arg in args) and "--dry-run" not in args:
            self.local_renders += 1
        return subprocess.run(args, **kwargs)


class Rehearsal:
    def __init__(self, path, link, count):
        self.path, self.link = path, link
        self.name = f"mlx-link-{uuid.uuid4().hex[:12]}"
        self.remote_root = f"~/sfa-l3-verification/{self.name}"
        self.ids = [f"s{i + 1:04d}" for i in range(count)]
        self.local = {"ttsHost": HOST, "ttsBackend": "mlx", "ttsRemoteRoot": self.remote_root}
        self.driver = self.new_driver()
        self.record = {"production": self.name, "stages": {}, "quiet": True, "rehearsal": True}
        self.run = self.driver.locale_run(self.record, LOCALE)
        self.run.mkdir(parents=True)
        self.speech = self.run / "speech.jsonl"
        rows = [{"id": sid, "speaker": "eric_pilot", "language": LOCALE, "spokenText": text}
                for sid, text in zip(self.ids, TEXT)]
        self.speech.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        self.speech_sha = digest(self.speech)
        profile = self.driver.available_voices("mlx")[1]["eric_geiger"]
        self.record["ttsIdentity"] = profile
        weekly_auto.review_gates.write_json(self.driver.store.production_dir(self.name) / "kickoff.json", {
            "ttsIdentity": profile, "decisions": {"locales": [LOCALE], "speakerId": "eric_geiger", "form": "full"}})
        self.driver.save(self.record)
        self.jobs = []
        self.details = {}

    def new_driver(self):
        return weekly_auto.Driver(self.path, local=self.local, run=self.link.run, push=False)

    def restart(self):
        self.driver = self.new_driver()
        self.record = self.driver.store.production(self.name)

    def tick(self, stage="tts"):
        return self.driver.run_stage(self.record, f"l3.{stage}.{LOCALE}")

    def finish(self, stage="tts"):
        def complete():
            state = self.tick(stage)
            assert state in ("done", "waiting")
            return state == "done"
        wait_until(complete, timeout=210)
        assert digest(self.speech) == self.speech_sha

    def inspect_remote(self, script):
        return subprocess.check_output(["ssh", "-o", "BatchMode=yes", HOST,
                                        f"cd {self.remote_root} && {script}"], text=True).strip()

    def check_audio(self):
        out = self.run / "tts"
        manifest = json.loads((out / tts_remote.MANIFEST).read_text())
        assert manifest["speakers"]["eric_pilot"]["modelSha256"] == self.record["ttsIdentity"]["modelSha256"]
        assert set(manifest["sentences"]) == set(self.ids)
        results = {}
        for sid, entry in manifest["sentences"].items():
            wav = out / f"{sid}.wav"
            with wave.open(str(wav)) as audio:
                assert audio.getframerate() == 24000 and audio.getnchannels() == 1 and audio.getsampwidth() == 2
                assert audio.getnframes() > 0 and len(audio.readframes(audio.getnframes())) == audio.getnframes() * 2
            assert digest(wav) == entry["wavSha256"]
            results[sid] = entry["wavSha256"]
        self.details.update(wavSha256=results, modelSha256=self.record["ttsIdentity"]["modelSha256"],
                            speechSha256=self.speech_sha, localRenderCalls=self.link.local_renders)
        return results


@pytest.fixture
def rehearsal(tmp_path, request):
    link = Link(tmp_path)
    directory = Path(os.environ.get("MLX_TEST_ARTIFACTS", tmp_path)) / (request.node.name + "-" + uuid.uuid4().hex[:8])
    directory.mkdir(parents=True)
    link.connect()
    started = time.monotonic()
    try:
        test = Rehearsal(directory, link, getattr(request, "param", 2))
        yield test
    finally:
        link.close()
        if "test" in locals():
            test.details["elapsedSeconds"] = round(time.monotonic() - started, 2)
            (directory / "hardware-check.json").write_text(json.dumps(test.details, indent=2) + "\n")


@pytest.mark.parametrize("point", ["before_admission", "after_sync"])
def test_before_submit_really_renders_locally(rehearsal, monkeypatch, point):
    test = rehearsal
    if point == "before_admission":
        test.link.disconnect()
        test.restart()
    else:
        prepare = test.driver.remote.prepare_job

        def disconnect_after_sync(*args, **kwargs):
            result = prepare(*args, **kwargs)
            test.link.disconnect()
            test.details["inputsStaged"] = True
            return result

        monkeypatch.setattr(test.driver.remote, "prepare_job", disconnect_after_sync)
    test.finish()
    assert test.link.local_renders == 1
    if point == "after_sync":
        assert test.details["inputsStaged"]
    test.check_audio()
    events = (test.driver.store.production_dir(test.name) / "events.ndjson").read_text()
    assert "tts.remote.fallback" in events
    assert test.record["ttsDispatch"][f"{LOCALE}:render"]["host"] == "local"
    test.details["passed"] = True


@pytest.mark.parametrize("rehearsal", [4], indirect=True)
@pytest.mark.parametrize("stop_worker", [False, True])
def test_interrupted_render_reconciles_the_original_job(rehearsal, monkeypatch, stop_worker):
    test = rehearsal
    submit = test.driver.remote.submit_job
    before = {}

    def disconnect_during_render(job):
        status = submit(job)
        test.jobs.append(job)

        def first_take():
            # Wait for the committed manifest entry, which follows the WAV rename.
            manifest = f"jobs/{job}/run/tts/{tts_remote.MANIFEST}"
            data = test.inspect_remote(f"cat {manifest} 2>/dev/null || true")
            entries = json.loads(data)["sentences"] if data else {}
            assert "s0004" not in entries, "missed the mid-render interruption"
            return entries.get("s0001", {}).get("wavSha256")
        before["s0001"] = wait_until(first_take)
        if stop_worker:
            pid = test.driver.remote.poll_job(job)["workerPid"]
            assert int(pid) > 1
            script = ("import os, signal, sys; pid=int(sys.argv[1]); "
                      "assert os.getpgid(pid)==pid; os.killpg(pid, signal.SIGTERM)")
            test.inspect_remote(f"~/tts-runtime/mlx/venv/bin/python -c {shlex.quote(script)} {int(pid)}")
        test.link.disconnect()
        return status

    monkeypatch.setattr(test.driver.remote, "submit_job", disconnect_during_render)
    wait_until(lambda: test.tick() == "waiting" and test.jobs)
    test.restart()
    assert test.tick() == "waiting" and test.link.local_renders == 0
    test.link.connect()
    test.restart()
    test.finish()
    after = test.check_audio()
    assert after["s0001"] == before["s0001"]
    assert test.link.local_renders == int(stop_worker)
    assignment = test.record["ttsDispatch"][f"{LOCALE}:render"]
    assert assignment["jobs"]["render"]["jobId"] == test.jobs[0]
    assert assignment["host"] == ("local" if stop_worker else HOST)
    if stop_worker:
        received = assignment["jobs"]["render"]["receivedIds"]
        summary = json.loads((test.run / "tts-run.log").read_text().splitlines()[-1])
        assert 0 < len(received) < len(test.ids)
        assert summary["skipped"] == len(received) and summary["rendered"] == len(test.ids) - len(received)
        test.details.update(confirmedOnRemote=received, localSkipped=summary["skipped"],
                            localRendered=summary["rendered"])
    assert test.inspect_remote("ls -1 jobs | wc -l").strip() == "1"
    test.details.update(jobId=test.jobs[0], preservedFirstTake=before["s0001"], passed=True)


def test_interrupted_return_then_real_repair(rehearsal):
    test = rehearsal
    test.link.cut_download = True
    wait_until(lambda: test.tick() == "waiting" and test.link.partial_bytes > 0)
    assert not list((test.run / "tts").glob("*.wav"))
    test.restart()
    assert test.tick() == "waiting" and test.link.local_renders == 0
    test.link.connect()
    test.restart()
    test.finish()
    old = test.check_audio()
    assert test.inspect_remote("ls -1 jobs | wc -l").strip() == "1"
    for folder in ("tts-before-speed", "tts-raw-before-trim"):
        backup = test.run / folder
        backup.mkdir(exist_ok=True)
        for sid in test.ids:
            shutil.copyfile(test.run / "tts" / f"{sid}.wav", backup / f"{sid}.wav")
    test.record["repairs"] = {LOCALE: [{"state": "queued", "round": "r1",
                                       "worded": {"retranslate": [], "rerender": ["s0001"]}}]}
    test.driver.save(test.record)
    test.finish("repair")
    new = test.check_audio()
    assert new["s0001"] != old["s0001"] and new["s0002"] == old["s0002"]
    assert test.link.local_renders == 0
    out = test.run / "tts"
    repaired = json.loads((out / tts_remote.MANIFEST).read_text())["sentences"]["s0001"]
    assert repaired["repairRound"] == "r1"
    test.driver.restore_raw(test.run)
    assert digest(out / "s0001.wav") == new["s0001"]
    assert test.inspect_remote("ls -1 jobs | wc -l").strip() == "2"
    anchors = test.run / "anchors.jsonl"
    anchors.write_text("".join(json.dumps({"id": sid, "start": index * 8, "end": index * 8 + 4}) + "\n"
                               for index, sid in enumerate(test.ids)))
    track = test.run / "track.wav"
    subprocess.run([sys.executable, weekly_auto.EXP / "merge_track.py", "--sentences", anchors,
                    "--tts", out, "--out", track, "--schedule", test.run / "schedule.json"], check=True)
    with wave.open(str(track)) as merged, wave.open(str(out / "s0001.wav")) as replacement:
        count = replacement.getnframes()
        assert merged.readframes(count) == replacement.readframes(count)
    test.details.update(trackSha256=digest(track), receivedBytesBeforeCut=test.link.partial_bytes, beforeRepair=old,
                        afterRepair=new, passed=True)
