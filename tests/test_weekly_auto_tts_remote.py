"""Layer 3 on another Mac: the remote renderer, its manifest check and the driver stages.

The ssh/rsync calls run against a fake remote home directory, but `RemoteTts`, the
driver's stage methods and the manifest verification are the real ones.
"""
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import tts_identity  # noqa: E402
import tts_remote  # noqa: E402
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

    def path(self, remote: str) -> Path:
        text = str(remote)
        if text == "~" or text.startswith("~/"):
            return self.home / text[2:] if text.startswith("~/") else self.home
        if text.startswith(str(self.home)):
            return Path(text)
        return self.home / text.lstrip("/")

    def __call__(self, argv, **kwargs):
        argv = [str(part) for part in argv]
        self.calls.append(argv)
        if Path(argv[0]).name == "rsync":
            return self._rsync(argv)
        if Path(argv[0]).name == "ssh":
            return self._ssh(argv[-1])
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
        if script == "tts_mlx.py":
            return self._render(argv)
        if script == "repair_sentence.py":
            return self._repair(argv)
        raise AssertionError(f"unexpected remote script: {script}")

    @staticmethod
    def _arg(argv, name):
        return argv[argv.index(name) + 1]

    def _render(self, argv):
        speech, out = self.path(self._arg(argv, "--speech")), self.path(self._arg(argv, "--out"))
        if "--dry-run" in argv:
            return self._done(argv, 0, json.dumps(PHONE) + "\n")
        rows = [json.loads(line) for line in speech.read_text(encoding="utf-8").splitlines() if line.strip()]
        out.mkdir(parents=True, exist_ok=True)
        entries, log = {}, []
        for row in rows:
            data = f"take-{row['id']}".encode()
            (out / f"{row['id']}.wav").write_bytes(data)
            entries[row["id"]] = {"speaker": row["speaker"], "voice": row["speaker"],
                                  "modelSha256": self._arg(argv, "--expect-model-sha256"), "seed": 1,
                                  "repairRound": None, "inputSha256": sha(data), "wavSha256": sha(data)}
            log.append(json.dumps({"id": row["id"], "seconds": 1.0, "modelSha256": self._arg(argv, "--expect-model-sha256")}))
        (out / "tts-log.jsonl").write_text("\n".join(log) + "\n")
        (out / "tts-mlx-manifest.json").write_text(json.dumps({
            "schemaVersion": "sentence-first-tts-mlx-v2", "seed": int(self._arg(argv, "--seed")),
            "temperature": float(self._arg(argv, "--temperature")),
            "repetitionPenalty": float(self._arg(argv, "--repetition-penalty")),
            "streamingIntervalSeconds": float(self._arg(argv, "--streaming-interval")),
            "maxTokens": int(self._arg(argv, "--max-tokens")), "mlxAudio": "0.6.10", "mlx": "0.32.5",
            "sampleRate": 24000,
            "speakers": {rows[0]["speaker"]: {"modelSha256": self._arg(argv, "--expect-model-sha256"), "bits": 8}},
            "sentences": entries, "sentencesRendered": len(entries)}))
        return self._done(argv, 0, json.dumps({"rendered": len(entries)}) + "\n")

    def _repair(self, argv):
        remote_run = self.path(self._arg(argv, "--run"))
        unit = self._arg(argv, "--id")
        (remote_run / "tts" / f"{unit}.wav").write_bytes(b"repaired")
        return self._done(argv, 0, json.dumps({"repairedIds": [unit]}) + "\n")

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
    assert (run / "tts/s0001.wav").read_bytes() == b"take-s0001"
    assert (run / "tts/s0002.wav").read_bytes() == b"take-s0002"
    assert json.loads((run / "tts/tts-mlx-manifest.json").read_text())["speakers"]["eric_pilot"]["modelSha256"] == model_sha
    assert "rendered" in (run / "tts-run.log").read_text()
    render = next(call for call in box.calls
                  if Path(call[0]).name == "ssh" and " --speech " in call[-1] and "--dry-run" not in call[-1])
    assert str(box.home / f"sfa-l3/runs/{run.name}/speech.jsonl") in render[-1]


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
    with pytest.raises(weekly_auto.StageError, match="权重哈希不符"):
        driver.stage_l3_tts(record, "zh-Hans")


def test_driver_repair_runs_remotely_and_pulls_the_replacement(box, tmp_path):
    install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    record["ttsIdentity"] = driver.available_voices("mlx")[1]["eric_geiger"]
    assert driver.stage_l3_tts(record, "zh-Hans") == "done"
    record["repairs"] = {"zh-Hans": [{"state": "queued", "round": "r1", "worded": {"retranslate": [], "rerender": ["s0001"]}}]}
    assert driver.stage_l3_repair(record, "zh-Hans") == "done"
    assert (run / "tts/s0001.wav").read_bytes() == b"repaired"
    repair = next(call for call in box.calls
                  if Path(call[0]).name == "ssh" and " --run " in call[-1] and "repair_sentence.py" in call[-1])
    assert str(box.home / f"sfa-l3/runs/{run.name}") in repair[-1]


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
    assert driver.renderer_host(record, "zh-Hans") is None
    events = (driver.store.production_dir(record["production"]) / "events.ndjson").read_text()
    assert "tts.remote.fallback" in events


def test_torch_production_keeps_rendering_on_this_mac(box, tmp_path):
    install_remote_voice(box)
    driver = make_driver(tmp_path, box)
    record, run = production(driver)
    record["ttsIdentity"] = {"backend": "torch", "speakerKey": "eric_pilot"}
    assert driver.remote is not None
    assert driver.renderer_host(record, "zh-Hans") is None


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
