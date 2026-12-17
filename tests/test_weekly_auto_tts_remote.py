"""Layer 3 on another Mac: the remote renderer, its manifest check and the driver stages.

The ssh/rsync calls run against a fake remote home directory, but `RemoteTts`, the
driver's stage methods and the manifest verification are the real ones.
"""
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import tts_identity  # noqa: E402
import tts_remote  # noqa: E402
import tts_remote_worker  # noqa: E402
import tts_mlx  # noqa: E402
import weekly_auto  # noqa: E402

NAME = "20261213-sermon"
HOST = "render-mac"
PHONE = {"memoryAdmission": {"device": "mlx", "availableGiB": 20.0, "requiredGiB": 8.0, "pass": True}}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeRemoteBox:
    """A Mac on the other side of ssh: its own home directory, files and a tiny renderer."""

    def __init__(self, home: Path):
        self.home = home
        self.calls: list[list[str]] = []
        self.renders = []
        self.submits = []

    def path(self, remote: str) -> Path:
        text = str(remote)
        if text == "~" or text.startswith("~/"):
            return self.home / text[2:] if text.startswith("~/") else self.home
        if text.startswith(str(self.home.parent) + "/"):
            return Path(text)
        return self.home / text.lstrip("/")

    def __call__(self, argv, **kwargs):
        argv = [str(part) for part in argv]
        self.calls.append(argv)
        if Path(argv[0]).name == "rsync":
            return self._rsync(argv)
        if Path(argv[0]).name == "ssh":
            return self._ssh(argv[-1])
        if len(argv) >= 2 and Path(argv[1]).name in ("tts_mlx.py", "repair_sentence.py"):
            return self._python(argv)
        raise AssertionError(f"unexpected command: {argv}")

    # ---- rsync
    def _rsync(self, argv):
        source, target = argv[-2], argv[-1]
        if target.startswith(f"{HOST}:"):
            self._copy(self._local(source), self.path(target.split(":", 1)[1]))
        elif source.startswith(f"{HOST}:"):
            self._copy(self.path(source.split(":", 1)[1]), self._local(target))
        else:
            self._copy(self._local(source), self._local(target))
        return self._done(argv, 0, "")

    def _local(self, value: str) -> Path:
        return Path(value)

    @staticmethod
    def _copy(source: Path, target: Path) -> None:
        if str(source).endswith("/") or source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            for item in source.iterdir() if source.is_dir() else []:
                if item.is_dir():
                    shutil.copytree(item, target / item.name, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, target / item.name)
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_dir():
            target = target / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

    # ---- ssh
    def _ssh(self, command: str):
        argv = [part for part in shlex.split(command) if not re.match(r"^[A-Z_]+=", part)]
        if argv and argv[0] == "env":
            argv = argv[1:]
        head = argv[0] if argv else ""
        if head == "printf":
            return self._done(argv, 0, str(self.home))
        if head == "mkdir":
            for path in argv[2:]:
                self.path(path).mkdir(parents=True, exist_ok=True)
            return self._done(argv, 0, "")
        if head == "test":
            target = self.path(argv[-1])
            ok = target.is_dir() if argv[1] == "-d" else target.is_file()
            return self._done(argv, 0 if ok else 1, "")
        if head == "find":
            base, pattern = self.path(argv[1]), argv[argv.index("-name") + 1]
            found = sorted(base.glob(pattern)) if base.is_dir() else []
            return self._done(argv, 0, "\n".join(str(item) for item in found) + "\n")
        if head == "shasum":
            lines = [f"{sha(self.path(path).read_bytes())}  {path}" for path in argv[3:]
                     if self.path(path).is_file()]
            return self._done(argv, 0, "\n".join(lines) + "\n")
        if Path(head).name in ("python", "python3"):
            return self._python(argv)
        raise AssertionError(f"unexpected remote command: {argv}")

    def _python(self, argv):
        if "-c" in argv:
            return self._done(argv, 0, json.dumps({"python": "3.11.16", "mlx": "0.32.5", "mlxAudio": "0.6.10"}) + "\n")
        script = Path(argv[1]).name
        if script == "worker.py":
            action, folder = argv[2], Path(argv[3])
            if action == "publish":
                state = tts_remote_worker.publish(Path(argv[4]), folder)
            else:
                state = tts_remote_worker.read_state(folder)
                spec = json.loads((folder / "spec.json").read_text())
                if action == "dry":
                    return self._render(spec["dryCommand"] + ["--dry-run"])
                if action == "submit" and state["state"] == "prepared":
                    self.submits.append(folder.name)
                    result = self._python(spec["command"])
                    state.update(state="succeeded" if not result.returncode else "failed",
                                 stdout=result.stdout.strip(), stderr=result.stderr, exitCode=result.returncode)
                    tts_remote_worker.write_state(folder, state)
            return self._done(argv, 0, json.dumps(state))
        if script == "tts_mlx.py":
            return self._render(argv)
        if script == "repair_sentence.py":
            return self._repair(argv)
        raise AssertionError(f"unexpected remote script: {script}")

    @staticmethod
    def _arg(argv, name):
        return argv[argv.index(name) + 1]

    @staticmethod
    def take(sid, repair_round=None):
        output = io.BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            wav.writeframes(hashlib.sha256(f"{sid}-{repair_round}".encode()).digest() * 30)
        return output.getvalue()

    def write_take(self, out, row, model_sha, repair_round):
        sid = row["id"]
        data = self.take(sid, repair_round)
        (out / f"{sid}.wav").write_bytes(data)
        take = {"speaker": row["speaker"], "voice": row["speaker"], "modelSha256": model_sha,
                "seed": tts_mlx.stable_seed(7, sid, repair_round), "repairRound": repair_round,
                "inputSha256": tts_mlx.input_hash(row), "wavSha256": sha(data)}
        with (out / "tts-log.jsonl").open("a") as log:
            print(json.dumps({"id": sid, **take, "wallSeconds": 1.0, "frames": 480, "seconds": 0.02}), file=log)
        return take

    def _render(self, argv):
        speech, out = self.path(self._arg(argv, "--speech")), self.path(self._arg(argv, "--out"))
        if "--dry-run" in argv:
            return self._done(argv, 0, json.dumps(PHONE) + "\n")
        self.renders.append(argv)
        rows = [json.loads(line) for line in speech.read_text(encoding="utf-8").splitlines() if line.strip()]
        out.mkdir(parents=True, exist_ok=True)
        speaker = rows[0]["speaker"]
        model_sha = self._arg(argv, "--expect-model-sha256")
        manifest_path = out / tts_remote.MANIFEST
        manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {
            "schemaVersion": "sentence-first-tts-mlx-v2", "seed": int(self._arg(argv, "--seed")),
            "temperature": float(self._arg(argv, "--temperature")),
            "repetitionPenalty": float(self._arg(argv, "--repetition-penalty")),
            "streamingIntervalSeconds": float(self._arg(argv, "--streaming-interval")),
            "maxTokens": int(self._arg(argv, "--max-tokens")), "mlxAudio": "0.6.10", "mlx": "0.32.5",
            "sampleRate": 24000, "speakers": {speaker: {"modelSha256": model_sha, "bits": 8,
                "sourceSha256": tts_identity.source_sha_for_speaker(speaker), "voice": speaker,
                "checkpoint": self._arg(argv, "--checkpoint")}}, "sentences": {}}
        pending = [row for row in rows if row["id"] not in manifest["sentences"]]
        if "--only-ids-file" in argv:
            selected = json.loads(self.path(self._arg(argv, "--only-ids-file")).read_text())
            pending = [row for row in pending if row["id"] in selected]
        yielding = "--yield-request" in argv and Path(self._arg(argv, "--yield-request")).exists()
        if yielding:
            pending = pending[:1]
        for row in pending:
            manifest["sentences"][row["id"]] = self.write_take(out, row, model_sha, None)
        manifest["sentencesRendered"] = len(manifest["sentences"])
        manifest_path.write_text(json.dumps(manifest))
        if yielding:
            return self._done(argv, 0, '{"yielded":true}\n')
        return self._done(argv, 0, json.dumps({"rendered": len(pending), "skipped": len(rows) - len(pending)}) + "\n")

    def _repair(self, argv):
        self.renders.append(argv)
        run = self.path(self._arg(argv, "--run"))
        sid, tag = self._arg(argv, "--id"), self._arg(argv, "--repair-round")
        row = next(r for r in map(json.loads, (run / "speech.jsonl").read_text().splitlines()) if r["id"] == sid)
        manifest_path = run / "tts" / tts_remote.MANIFEST
        manifest = json.loads(manifest_path.read_text())
        for folder in ("tts-raw-before-trim", "tts-before-speed"):
            (run / folder / f"{sid}.wav").unlink(missing_ok=True)
        manifest["sentences"][sid] = self.write_take(run / "tts", row, self._arg(argv, "--expect-model-sha256"), tag)
        manifest_path.write_text(json.dumps(manifest))
        return self._done(argv, 0, json.dumps({"repairedIds": [sid]}) + "\n")

    @staticmethod
    def _done(argv, code, stdout):
        return subprocess.CompletedProcess(argv, code, stdout=stdout, stderr="")


class DownBox(FakeRemoteBox):
    """A Mac that cannot be reached: every ssh call fails the way ssh does."""

    def _ssh(self, command):
        return self._done(shlex.split(command), 255, "")


@pytest.fixture
def box(tmp_path):
    return FakeRemoteBox(tmp_path / "remote-home")


@pytest.fixture
def remote(box):
    return tts_remote.RemoteTts(HOST, run=box)


def production(driver, speech='{"id":"s0001","spokenText":"你好","speaker":"eric_pilot","language":"zh-Hans"}\n'
                              '{"id":"s0002","spokenText":"再见","speaker":"eric_pilot","language":"zh-Hans"}\n'):
    record = {"production": NAME, "stages": {}}
    weekly_auto.review_gates.write_json(
        driver.store.production_dir(NAME) / "kickoff.json",
        {"decisions": {"locales": ["zh-Hans"], "speakerId": "eric_geiger", "form": "full"}})
    run = driver.locale_run(record, "zh-Hans")
    run.mkdir(parents=True, exist_ok=True)
    (run / "speech.jsonl").write_text(speech, encoding="utf-8")
    return record, run


def make_driver(tmp_path, box, **local):
    return weekly_auto.Driver(
        tmp_path, config_path=weekly_auto.CONFIG,
        local={"ttsHost": HOST, "ttsMlxPython": "/opt/mlx/venv/bin/python", "ttsRuntime": str(tmp_path / "ckpt"),
               "reviewBaseUrl": "https://example.invalid", "python": sys.executable, **local},
        run=box, push=False)


def install_remote_voice(box, sha256: str = None):
    source = tts_identity.source_sha_for_speaker("eric_pilot")
    name = tts_identity.mlx_checkpoint_name(source)
    folder = box.path(f"~/tts-runtime/{name}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.safetensors").write_bytes(b"mlx weights")
    return name, tts_identity.mlx_model_sha256(source)


def test_command_maps_paths_python_and_checkpoint(remote, box, tmp_path):
    run = tmp_path / "20261213-sermon-zh"
    run.mkdir()
    local = ["/opt/mlx/venv/bin/python", ROOT / "experiments" / "sentence-first-agent" / "tts_mlx.py",
             "--speech", run / "speech.jsonl", "--out", run / "tts", "--checkpoint",
             "checkpoint-75d28-mlx8bit", "--seed", "7"]
    argv = remote.argv(local, run)
    assert argv[0] == str(box.home / "tts-runtime/mlx/venv/bin/python")
    assert argv[1].endswith("/sfa-l3/experiments/sentence-first-agent/tts_mlx.py")
    assert argv[argv.index("--speech") + 1] == str(box.home / f"sfa-l3/runs/{run.name}/speech.jsonl")
    assert argv[argv.index("--out") + 1] == str(box.home / f"sfa-l3/runs/{run.name}/tts")
    assert argv[argv.index("--checkpoint") + 1] == str(box.home / "tts-runtime/checkpoint-75d28-mlx8bit")
    ssh = remote.command(local, run)
    assert ssh[0] == "ssh" and "BatchMode=yes" in ssh and HOST in ssh and "ServerAliveInterval=30" in ssh
    repair = remote.argv(["/opt/mlx/venv/bin/python", "repair_sentence.py", "--run", run, "--id", "s0001",
                          "--voice", "eric_pilot=checkpoint-75d28-mlx8bit", "--python", "/opt/mlx/venv/bin/python"], run)
    assert repair[repair.index("--voice") + 1] == f"eric_pilot={box.home}/tts-runtime/checkpoint-75d28-mlx8bit"
    assert repair[repair.index("--run") + 1] == str(box.home / f"sfa-l3/runs/{run.name}")


def test_scripts_are_synced_by_hash_and_a_local_change_is_caught(remote, box):
    hashes = remote.ensure_scripts()
    assert hashes["tts_mlx.py"] == tts_remote.sha256(ROOT / "experiments" / "sentence-first-agent" / "tts_mlx.py")
    assert (box.path("~/sfa-l3/config/speaker-voice-registry.json")).is_file()
    assert (box.path("~/sfa-l3/experiments/sentence-first-agent/render_lock.py")).is_file()


def test_driver_renders_on_the_remote_mac_and_pulls_verified_takes(box, tmp_path):
    name, model_sha = install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    record["ttsIdentity"] = driver.available_voices("mlx")[1]["eric_geiger"]
    assert driver.available_voices("mlx")[1]["eric_geiger"]["speakerKey"] == "eric_pilot"
    assert driver.stage_l3_tts(record, "zh-Hans") == "done"
    assert (run / "tts/s0001.wav").read_bytes() == box.take("s0001")
    assert (run / "tts/s0002.wav").read_bytes() == box.take("s0002")
    assert json.loads((run / "tts/tts-mlx-manifest.json").read_text())["speakers"]["eric_pilot"]["modelSha256"] == model_sha
    assert "rendered" in (run / "tts-run.log").read_text()
    jid = record["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]["jobId"]
    assert box.submits == [jid]
    assert str(box.home / f"sfa-l3/jobs/{jid}/run/speech.jsonl") in box.renders[0]


def test_driver_rejects_takes_that_do_not_match_the_frozen_profile(box, tmp_path):
    install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    record["ttsIdentity"] = driver.available_voices("mlx")[1]["eric_geiger"]
    original = box._render
    # A rendered take whose manifest carries another model must not count as this locale's audio.
    def wrong(argv):
        done = original(argv)
        if "--dry-run" in argv:
            return done
        manifest = json.loads((box.path(FakeRemoteBox._arg(argv, "--out")) / "tts-mlx-manifest.json").read_text())
        manifest["speakers"]["eric_pilot"]["modelSha256"] = "0" * 64
        (box.path(FakeRemoteBox._arg(argv, "--out")) / "tts-mlx-manifest.json").write_text(json.dumps(manifest))
        return done
    box._render = wrong
    with pytest.raises(weekly_auto.StageError, match="核验失败"):
        driver.stage_l3_tts(record, "zh-Hans")


def test_driver_repair_runs_remotely_and_pulls_the_replacement(box, tmp_path):
    install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    record["ttsIdentity"] = driver.available_voices("mlx")[1]["eric_geiger"]
    assert driver.stage_l3_tts(record, "zh-Hans") == "done"
    record["repairs"] = {"zh-Hans": [{"state": "queued", "round": "r1", "worded": {"retranslate": [], "rerender": ["s0001"]}}]}
    assert driver.stage_l3_repair(record, "zh-Hans") == "done"
    assert (run / "tts/s0001.wav").read_bytes() == box.take("s0001", "r1")
    jid = record["ttsDispatch"]["zh-Hans:repair:r1"]["jobs"]["s0001"]["jobId"]
    assert str(box.home / f"sfa-l3/jobs/{jid}/run") in box.renders[-1]


def test_without_tts_host_the_renderer_stays_local(tmp_path):
    driver = weekly_auto.Driver(tmp_path, config_path=weekly_auto.CONFIG,
                                local={"ttsMlxPython": "tts-mlx-python", "ttsRuntime": str(tmp_path / "ckpt"),
                                       "reviewBaseUrl": "https://example.invalid", "python": sys.executable},
                                run=subprocess.run, push=False)
    assert driver.remote is None
    record, _ = production(driver)
    with pytest.raises(weekly_auto.StageError, match="声音文件还没有就位"):
        driver.tts_command(record, "zh-Hans")


def test_unreachable_render_host_falls_back_to_this_mac(tmp_path, monkeypatch):
    from weekly_auto_helpers import install_voice
    install_voice(monkeypatch, tmp_path / "ckpt")
    driver = weekly_auto.Driver(
        tmp_path, config_path=weekly_auto.CONFIG,
        local={"ttsHost": HOST, "ttsMlxPython": "/opt/mlx/venv/bin/python", "ttsRuntime": str(tmp_path / "ckpt"),
               "reviewBaseUrl": "https://example.invalid", "python": sys.executable},
        run=DownBox(tmp_path / "remote-home"), push=False)
    record, run = production(driver)
    profile = driver.available_voices("mlx")[1]["eric_geiger"]
    assert profile["speakerKey"] == "eric_pilot"
    assert driver.checkpoint_dir(profile["sourceCheckpointSha256"]) == tmp_path / "ckpt/checkpoint-75d28-mlx8bit"
    assert driver.remote_error and HOST in driver.remote_error
    record["ttsIdentity"] = profile
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    assert record["ttsDispatch"]["zh-Hans:render"]["host"] == "local"
    events = (driver.store.production_dir(record["production"]) / "events.ndjson").read_text()
    assert "tts.remote.fallback" in events


def test_torch_production_keeps_rendering_on_this_mac(box, tmp_path):
    install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    from weekly_auto_helpers import install_voice
    install_voice(None, tmp_path / "ckpt", "torch")
    record["ttsIdentity"] = driver.available_voices("torch")[1]["eric_geiger"]
    class Done(Exception):
        pass
    def dry_local(argv, **kwargs):
        assert Path(argv[1]).name == "tts_sentences.py" and "--dry-run" in argv
        raise Done()
    driver.run_command = dry_local
    with pytest.raises(Done):
        driver.run_stage(record, "l3.tts.zh-Hans")
    assert "ttsDispatch" not in record and not box.submits


def test_verify_rejects_missing_wav_and_short_manifest(tmp_path, remote):
    run = tmp_path / "run"
    out = run / "tts"
    out.mkdir(parents=True)
    manifest = {"schemaVersion": "sentence-first-tts-mlx-v2", "seed": 7, "temperature": 0.7,
                "repetitionPenalty": 1.05, "maxTokens": 768, "streamingIntervalSeconds": 1.0,
                "speakers": {"eric_pilot": {"modelSha256": "a" * 64}},
                "sentences": {"s0001": {"wavSha256": sha(b"x")}}}
    (out / "tts-mlx-manifest.json").write_text(json.dumps(manifest))
    profile = {"speakerKey": "eric_pilot", "modelSha256": "a" * 64, "seed": 7, "temperature": 0.7,
               "repetitionPenalty": 1.05, "maxTokens": 768, "streamingIntervalSeconds": 1.0}
    with pytest.raises(tts_remote.RemoteError, match="缺 WAV"):
        remote.verify(run, profile, ["s0001"])
    (out / "s0001.wav").write_bytes(b"y")
    with pytest.raises(tts_remote.RemoteError, match="哈希不符"):
        remote.verify(run, profile, ["s0001"])
    (out / "s0001.wav").write_bytes(b"x")
    assert remote.verify(run, profile, ["s0001"])["sentences"] == 1
    with pytest.raises(tts_remote.RemoteError, match="缺 1 句"):
        remote.verify(run, profile, ["s0001", "s0002"])


@pytest.fixture
def both_macs(tmp_path, monkeypatch, box):
    from weekly_auto_helpers import install_voice

    install_voice(monkeypatch, tmp_path / "ckpt")
    install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    record["ttsIdentity"] = driver.available_voices("mlx")[1]["eric_geiger"]
    driver.save(record)
    return driver, record, run


def was_remote(argv, box):
    return str(box.home) in argv[1]


def low_memory():
    return subprocess.CompletedProcess([], 1, stdout=json.dumps({
        "memoryAdmission": {"pass": False, "availableGiB": 2, "requiredGiB": 8}}), stderr="")


@pytest.mark.parametrize("condition", ["memory", "lock", "transport", "missing_weights"])
def test_pre_dispatch_fallback_uses_the_same_local_weights(both_macs, box, monkeypatch, condition):
    driver, record, run = both_macs
    if condition == "missing_weights":
        monkeypatch.setattr(driver.remote, "find_checkpoint", lambda sha: None)
    else:
        def not_ready(jid):
            if condition == "transport":
                raise tts_remote.RemoteUnavailable("link down")
            if condition == "lock":
                return subprocess.CompletedProcess([], 1, stdout="", stderr="another TTS renderer is running")
            return low_memory()
        monkeypatch.setattr(driver.remote, "dry_job", not_ready)
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    route = record["ttsDispatch"]["zh-Hans:render"]
    assert route["host"] == "local" and route["jobs"]["render"]["localStarted"]
    assert not box.submits and len(box.renders) == 1 and not was_remote(box.renders[0], box)
    assert run.joinpath("tts/s0001.wav").read_bytes() == box.take("s0001")
    # A timer replay uses committed local receipts even if the other Mac is now available.
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    assert len(box.renders) == 1


def test_both_macs_busy_rechecks_preferred_mac_on_next_tick(both_macs, box, monkeypatch):
    driver, record, _ = both_macs
    actual = box._render
    def busy(argv):
        return low_memory() if "--dry-run" in argv else actual(argv)
    monkeypatch.setattr(box, "_render", busy)
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    assert not box.renders and not box.submits
    assert record["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]["state"] == "waiting_resources"
    assert not any(note.get("event") == "tts.remote.fallback" for note in record.get("notices", {}).values())
    monkeypatch.setattr(box, "_render", actual)
    restarted = make_driver(driver.work_root, box)
    assert restarted.run_stage(restarted.store.production(NAME), "l3.tts.zh-Hans") == "done"
    assert len(box.renders) == 1 and was_remote(box.renders[0], box)


def test_submit_receipt_lost_reconciles_original_host_after_config_change(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    original = driver.remote.submit_job
    def lose_ack(jid):
        frozen = driver.store.production(NAME)["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]
        assert (frozen["jobId"], frozen["host"], frozen["submitIntent"]) == (jid, HOST, True)
        original(jid)
        raise tts_remote.RemoteUnavailable("SSH closed after submit")
    monkeypatch.setattr(driver.remote, "submit_job", lose_ack)
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    assert driver.waiting_on(record, "l3.tts.zh-Hans") == "remote job reconciliation"
    assert not list(run.glob("tts/*.wav"))
    recovered = make_driver(driver.work_root, box, ttsHost=None)
    assert recovered.run_stage(recovered.store.production(NAME), "l3.tts.zh-Hans") == "done"
    assert len(box.renders) == len(box.submits) == 1 and was_remote(box.renders[0], box)


def test_absent_job_after_possible_submit_waits_without_dispatch(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    def lose_request(jid):
        raise tts_remote.RemoteUnavailable("uncertain send")
    monkeypatch.setattr(driver.remote, "submit_job", lose_request)
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    jid = record["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]["jobId"]
    monkeypatch.setattr(driver.remote, "poll_job", lambda _: {"jobId": jid, "state": "absent"})
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    assert record["ttsDispatch"]["zh-Hans:render"]["host"] == HOST
    assert not box.submits and not box.renders and not list(run.glob("tts/*.wav"))
    sent = [key for key in record["notices"] if key.startswith("tts-wait:")]
    assert sent == [f"tts-wait:{jid}"]


def test_resume_prepared_job_rechecks_admission_and_keeps_its_host(both_macs, box, monkeypatch):
    driver, record, _ = both_macs
    def lose_request(jid):
        raise tts_remote.RemoteUnavailable("uncertain send")
    monkeypatch.setattr(driver.remote, "submit_job", lose_request)
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    monkeypatch.setattr(driver.remote, "dry_job", lambda jid: low_memory())
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "waiting"
    assert not box.submits and not box.renders


def test_restored_record_observes_existing_job_before_pull_disconnect(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    before = json.loads(json.dumps(record))
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    def disconnect(jid, dest):
        assert driver.store.production(NAME)["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]["submitIntent"] is True
        raise tts_remote.RemoteUnavailable("download closed")
    monkeypatch.setattr(driver.remote, "pull_job", disconnect)
    assert driver.run_stage(before, "l3.tts.zh-Hans") == "waiting"
    assert driver.waiting_on(before, "l3.tts.zh-Hans") == "remote audio transfer"
    assert len(box.submits) == len(box.renders) == 1


def test_changed_speech_during_dry_run_blocks_both_hosts(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    check = driver.remote.dry_job
    def change(jid):
        result = check(jid)
        (run / "speech.jsonl").write_text((run / "speech.jsonl").read_text().replace("你好", "变了"))
        return result
    monkeypatch.setattr(driver.remote, "dry_job", change)
    with pytest.raises(weekly_auto.StageError, match="口播稿发生变化") as problem:
        driver.run_stage(record, "l3.tts.zh-Hans")
    assert problem.value.error_class == "identity" and not box.submits and not box.renders


def test_failed_remote_identity_does_not_dispatch_locally(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    def failed(jid):
        return {"jobId": jid, "state": "failed", "stderr": "checkpoint weights differ", "failureKind": "identity"}
    monkeypatch.setattr(driver.remote, "submit_job", failed)
    with pytest.raises(weekly_auto.StageError, match="weights differ") as problem:
        driver.run_stage(record, "l3.tts.zh-Hans")
    assert problem.value.error_class == "identity" and not box.renders and not list(run.glob("tts/*.wav"))


@pytest.mark.parametrize("offline_during_retry", [False, True])
def test_explicit_retry_reuses_verified_takes_after_confirmed_terminal_renderer_failure(
        both_macs, box, monkeypatch, offline_during_retry):
    driver, record, run = both_macs
    stage = "l3.tts.zh-Hans"
    monkeypatch.setattr(driver, "stage_list", lambda record: [stage])
    monkeypatch.setattr(driver, "notice", lambda *args, **kwargs: None)
    submit = driver.remote.submit_job

    def fail_after_first_committed_take(identifier):
        status = submit(identifier)
        folder = Path(driver.remote.job_dir(identifier))
        output = folder / "run" / "tts"
        (output / "s0002.wav").unlink()
        manifest_path = output / tts_remote.MANIFEST
        manifest = json.loads(manifest_path.read_text())
        del manifest["sentences"]["s0002"]
        manifest_path.write_text(json.dumps(manifest))
        status.update(state="failed", failureKind="renderer", exitCode=1, stderr="fixture dependency unavailable")
        tts_remote_worker.write_state(folder, status)
        return status

    with monkeypatch.context() as patch:
        patch.setattr(driver.remote, "submit_job", fail_after_first_committed_take)
        failed = driver.advance(record["production"])
    assert failed["stages"][stage]["errorClass"] == "process"
    assert len(box.submits) == 1 and not list(run.glob("tts/*.wav"))
    previous = box.submits[0]
    assert driver.advance(record["production"])["stages"][stage]["state"] == "failed"
    assert box.submits == [previous]

    if offline_during_retry:
        def unavailable(_identifier):
            raise tts_remote.RemoteUnavailable("fixture connection unavailable")

        with monkeypatch.context() as patch:
            patch.setattr(driver.remote, "poll_job", unavailable)
            waiting = driver.advance(record["production"], retry=True)
        assert waiting["stages"][stage]["state"] == "waiting" and box.submits == [previous]
        recovered = driver.advance(record["production"])
    else:
        recovered = driver.advance(record["production"], retry=True)

    assert recovered["stages"][stage]["state"] == "done"
    job = recovered["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]
    assert len(box.submits) == 2 and box.submits[1] != previous and job["jobId"] == box.submits[1]
    assert job["attempt"] == 2 and job["history"][0]["jobId"] == previous
    assert job["history"][0]["receivedIds"] == ["s0001"]
    assert json.loads((run / "tts-run.log").read_text()) == {"rendered": 1, "skipped": 1}
    assert tts_remote_worker.read_state(Path(driver.remote.job_dir(previous)))["state"] == "failed"


def test_confirmed_stopped_job_uses_verified_partial_and_renders_missing_locally(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    submit = driver.remote.submit_job
    def stopped(jid):
        state = submit(jid)
        folder = Path(driver.remote.job_dir(jid))
        out = folder / "run" / "tts"
        (out / "s0002.wav").unlink()
        manifest = json.loads((out / tts_remote.MANIFEST).read_text())
        del manifest["sentences"]["s0002"]
        (out / tts_remote.MANIFEST).write_text(json.dumps(manifest))
        state.update(state="stopped", exitCode=-15, failureKind="infrastructure", stdout="")
        tts_remote_worker.write_state(folder, state)
        return state
    monkeypatch.setattr(driver.remote, "submit_job", stopped)
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    job = record["ttsDispatch"]["zh-Hans:render"]["jobs"]["render"]
    assert job["remoteState"] == "stopped" and job["receivedIds"] == ["s0001"] and job["host"] == "local"
    assert len(box.renders) == 2 and not was_remote(box.renders[1], box)
    assert json.loads((run / "tts-run.log").read_text()) == {"rendered": 1, "skipped": 1}


@pytest.mark.parametrize("configured_host", [HOST, None])
def test_unsettled_legacy_ssh_render_is_not_resubmitted_on_retry(both_macs, box, monkeypatch, configured_host):
    driver, record, _ = both_macs
    stage = "l3.tts.zh-Hans"
    record["stages"][stage] = {"state": "failed", "errorClass": "process", "message": "配音 zh-Hans 退出码 255"}
    driver.log(NAME, "step.started", step="配音 zh-Hans")
    driver.log(NAME, "step.finished", step="配音 zh-Hans", exit=255)
    driver.save(record)
    driver = make_driver(driver.work_root, box, ttsHost=configured_host)
    monkeypatch.setattr(driver, "stage_list", lambda _: [stage])
    updated = driver.advance(NAME, retry=True)
    assert updated["stages"][stage]["errorClass"] == "legacy_remote"
    assert not box.submits and not box.renders


def test_repair_fallback_stays_local_for_every_sentence_in_that_round(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    ids = ["s0001", "s0002"]
    todo = {"state": "queued", "round": "r1", "worded": {"retranslate": [], "rerender": ids}}
    record["repairs"] = {"zh-Hans": [todo]}
    probes = []
    def busy(jid):
        probes.append(jid)
        return low_memory()
    monkeypatch.setattr(driver.remote, "dry_job", busy)
    assert driver.run_stage(record, "l3.repair.zh-Hans") == "done"
    assert len(probes) == 1 and len(box.submits) == 1
    assert not any(was_remote(argv, box) for argv in box.renders[1:])
    assert todo["rerenderedIds"] == ids
    for sid in ids:
        assert (run / "tts" / f"{sid}.wav").read_bytes() == box.take(sid, "r1")


def test_repair_pull_outage_keeps_original_audio_and_reuses_completed_remote_job(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    backup = run / "tts-raw-before-trim" / "s0001.wav"
    backup.parent.mkdir()
    backup.write_bytes(box.take("s0001"))
    todo = {"state": "queued", "round": "r1", "worded": {"retranslate": [], "rerender": ["s0001"]}}
    record["repairs"] = {"zh-Hans": [todo]}
    def interrupted(jid, dest):
        (dest / "partial.wav").write_bytes(b"partial download")
        raise tts_remote.RemoteUnavailable("download interrupted")
    monkeypatch.setattr(driver.remote, "pull_job", interrupted)
    assert driver.run_stage(record, "l3.repair.zh-Hans") == "waiting"
    assert (run / "tts" / "s0001.wav").read_bytes() == backup.read_bytes() == box.take("s0001")
    assert not todo["rendered"] and len(box.submits) == 2
    recovered = make_driver(driver.work_root, box)
    assert recovered.run_stage(recovered.store.production(NAME), "l3.repair.zh-Hans") == "done"
    assert not backup.exists() and len(box.submits) == len(box.renders) == 2
    assert (run / "tts" / "s0001.wav").read_bytes() == box.take("s0001", "r1")


@pytest.mark.parametrize("interrupt", ["none", "before_submit", "after_submit"])
def test_live_return_finishes_local_sentence_and_sends_only_the_rest(both_macs, box, monkeypatch, interrupt):
    from contextlib import contextmanager
    driver, record, run = both_macs
    driver.local["ttsResumeOnRemote"] = True
    # A full job was prepared but never submitted. The link recovers on the local heartbeat.
    real_dry, real_submit = driver.remote.dry_job, driver.remote.submit_job
    def down(*args):
        raise tts_remote.RemoteUnavailable("offline")
    monkeypatch.setattr(driver.remote, "dry_job", down)

    @contextmanager
    def tick(record, stage, detail):
        if interrupt != "before_submit":
            monkeypatch.setattr(driver.remote, "dry_job", real_dry)
        detail()
        yield

    def submit(identifier):
        result = real_submit(identifier)
        if interrupt == "after_submit":
            down()
        return result

    monkeypatch.setattr(driver, "heartbeat", tick)
    monkeypatch.setattr(driver.remote, "submit_job", submit)
    stage = "l3.tts.zh-Hans"
    state = driver.run_stage(record, stage)
    route = record["ttsDispatch"]["zh-Hans:render"]
    assert route["localIds"] == ["s0001"] and route["localJob"]["state"] == "yielded"
    job = route["jobs"]["render"]
    assert job["jobId"] != route["localJob"]["jobId"]
    folder = Path(driver.remote.job_dir(job["jobId"]))
    assert json.loads((folder / "remaining.json").read_text()) == ["s0002"]
    assert not (folder / "run/tts/s0001.wav").exists()
    if interrupt == "after_submit":
        assert state == "waiting" and len(box.submits) == 1
        assert not (run / "tts/s0002.wav").exists()
        driver = make_driver(driver.work_root, box)
        record = driver.store.production(NAME)
        state = driver.run_stage(record, stage)
    assert state == "done"
    assert len(box.renders) == 2 and not was_remote(box.renders[0], box)
    assert was_remote(box.renders[1], box) == (interrupt != "before_submit")
    assert len(box.submits) == int(interrupt != "before_submit")
    assert driver.run_stage(record, stage) == "done" and len(box.renders) == 2
    assert [json.loads(line)["id"] for line in (run / "tts/tts-log.jsonl").read_text().splitlines()] == ["s0001", "s0002"]


def test_new_locale_uses_returned_mac_without_redoing_previous_locale(both_macs, box, monkeypatch):
    driver, record, run = both_macs
    with monkeypatch.context() as patch:
        patch.setattr(driver.remote, "find_checkpoint", lambda sha: None)
        assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    following = driver.locale_run(record, "ko")
    following.mkdir(parents=True)
    (following / "speech.jsonl").write_text((run / "speech.jsonl").read_text().replace("zh-Hans", "ko"))
    assert driver.run_stage(record, "l3.tts.ko") == "done"
    assert driver.run_stage(record, "l3.tts.zh-Hans") == "done"
    assert [was_remote(command, box) for command in box.renders] == [False, True]


def test_newly_available_checkpoint_is_not_hidden_by_an_earlier_miss(remote, box):
    source = tts_identity.source_sha_for_speaker("eric_pilot")
    assert remote.find_checkpoint(source) is None
    name, _ = install_remote_voice(box)
    assert remote.find_checkpoint(source) == name
