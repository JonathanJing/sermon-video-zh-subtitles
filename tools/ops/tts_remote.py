#!/usr/bin/env python3
"""Run the weekly MLX dubbing step on another Mac and pull the takes back.

The weekly driver keeps every run directory, review page and publication on the production
Mac. This module moves only the renderer: it syncs the exact script bytes from this
checkout (plus the speaker registry `tts_identity.py` resolves), the locale's
`speech.jsonl` and any finished takes, runs the pinned MLX renderer on the remote host,
pulls `tts/` back, and verifies the manifest against the driver's frozen TTS profile.

Configuration lives in the production `local.json`:

    ttsHost            ssh target of the render machine, e.g. jonathans-mbp-14
    ttsRemoteRoot      remote work root, default ~/sfa-l3
    ttsRemotePython    remote MLX venv python, default ~/tts-runtime/mlx/venv/bin/python
    ttsRemoteRuntime   remote checkpoint root, default ~/tts-runtime

Without `ttsHost` the driver renders locally, exactly as before. `tools/ops/bootstrap_mlx_tts.py`
prepares the remote runtime and the pinned 8-bit weights.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXP = ROOT / "experiments" / "sentence-first-agent"
REGISTRY = ROOT / "config" / "speaker-voice-registry.json"
SCRIPTS = ("tts_mlx.py", "tts_identity.py", "tts_sentences.py", "render_lock.py", "repair_sentence.py")
MANIFEST = "tts-mlx-manifest.json"
SETTINGS = {"temperature": float, "repetitionPenalty": float, "maxTokens": int, "streamingIntervalSeconds": float}
REMOTE_ENV = ("HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1")
CONTROL_TIMEOUT = 20
VERIFY_TIMEOUT = 300
TRANSFER_IDLE_TIMEOUT = 60
TRANSFER_TIMEOUT = 1800


class RemoteError(RuntimeError):
    """The remote render could not be prepared, finished, or verified."""


class RemoteUnavailable(RemoteError):
    """The transport did not confirm the outcome of the requested operation."""


class RemoteIdentityError(RemoteError):
    """The frozen inputs, payload or remote receipt cannot be trusted for this job."""


def _json_hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def job_id(production: str, locale: str, repair_round: str | None, units: list[str],
           speech_sha256: str, profile: dict, *, attempt: int = 1) -> str:
    """A retry on the same frozen production, speech and round addresses the same remote job."""
    identity = ["weekly-mlx-remote-job-v1", production, locale, repair_round, units, speech_sha256, profile]
    if attempt > 1:
        identity.append(attempt)
    return _json_hash(identity)


def _connection_error(done, message: str) -> None:
    if done.returncode == 255:
        reason = (done.stderr or done.stdout or "").strip()
        if any(item in reason.lower() for item in ("host key verification failed", "host identification has changed",
                                                   "permission denied", "authentication failed", "bad configuration option")):
            raise RemoteIdentityError(f"{message}: {reason[-240:]}")
        raise RemoteUnavailable(f"{message}: {reason[-240:]}")


def expand_home(home: str, value: str) -> str:
    if value == "~":
        return home
    if value.startswith("~/"):
        return home.rstrip("/") + value[1:]
    return value


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class RemoteTts:
    """The renderer half of one locale, executed on `host` and verified on this machine."""

    SSH_DEFAULTS = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4")

    def __init__(self, host: str, *, root: str = "~/sfa-l3", python: str = "~/tts-runtime/mlx/venv/bin/python",
                 runtime: str = "~/tts-runtime", ssh: tuple[str, ...] = SSH_DEFAULTS,
                 rsync: tuple[str, ...] = ("rsync", "-a"), run=subprocess.run, exp: Path = EXP,
                 registry: Path = REGISTRY):
        self.host = host
        self._root, self._python, self._runtime = root, python, runtime
        self._ssh, self._rsync_prefix, self.run_command = ssh, rsync, run
        self.exp = Path(exp)
        self.registry = Path(registry)
        self._home: str | None = None
        self._checkpoints: dict[str, bool] = {}
        self._by_source: dict[str, str | None] = {}
        self.code: dict[str, str] = {}

    # ---- ssh / rsync plumbing
    @property
    def home(self) -> str:
        if self._home is None:
            try:
                done = self.run_command([*self._ssh, self.host, 'printf %s "$HOME"'],
                                        capture_output=True, text=True, check=False, timeout=CONTROL_TIMEOUT)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RemoteUnavailable(f"无法连上渲染机 {self.host}: {exc}") from exc
            _connection_error(done, f"无法连上渲染机 {self.host}")
            if done.returncode != 0 or not (done.stdout or "").strip():
                raise RemoteError(f"无法连上渲染机 {self.host}: {(done.stderr or '').strip()[:160]}")
            self._home = done.stdout.strip()
        return self._home

    def remote(self, value: str | Path) -> str:
        return expand_home(self.home, str(value))

    @property
    def root(self) -> str:
        return self.remote(self._root)

    @property
    def python(self) -> str:
        return self.remote(self._python)

    @property
    def runtime(self) -> str:
        return self.remote(self._runtime)

    @property
    def scripts_dir(self) -> str:
        return f"{self.root}/experiments/sentence-first-agent"

    def run_dir(self, run: Path) -> str:
        return f"{self.root}/runs/{Path(run).name}"

    def ssh(self, argv: list, *, env: bool = True, timeout: int | None = CONTROL_TIMEOUT) -> subprocess.CompletedProcess:
        command = shlex.join([str(part) for part in argv])
        if env:
            command = "env " + " ".join(REMOTE_ENV) + " " + command
        try:
            done = self.run_command([*self._ssh, self.host, command], capture_output=True, text=True, check=False, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RemoteUnavailable(f"渲染机 {self.host} SSH 中断：{exc}") from exc
        _connection_error(done, f"渲染机 {self.host} SSH 中断")
        return done

    def mkdir(self, *paths: str) -> None:
        done = self.ssh(["mkdir", "-p", *paths], env=False)
        if done.returncode != 0:
            raise RemoteError(f"渲染机上建目录失败：{(done.stderr or '').strip()[:160]}")

    def rsync(self, source: str, target: str) -> None:
        try:
            done = self.run_command([*self._rsync_prefix, f"--timeout={TRANSFER_IDLE_TIMEOUT}",
                                     "-e", shlex.join(self._ssh), source, target],
                                    capture_output=True, text=True, check=False, timeout=TRANSFER_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RemoteUnavailable(f"渲染传输中断：{exc}") from exc
        _connection_error(done, "渲染传输失败")
        if done.returncode in (10, 12, 20, 30, 35):
            raise RemoteUnavailable(f"渲染传输中断：{(done.stderr or '').strip()[-240:]}")
        if done.returncode != 0:
            raise RemoteError(f"同步到渲染机失败：{(done.stderr or '').strip()[:160]}")

    # ---- preparation
    def ensure_scripts(self) -> dict[str, str]:
        """Put this checkout's renderer bytes on the remote host and confirm them by hash."""
        self.mkdir(f"{self.root}/artifacts", self.scripts_dir, f"{self.root}/config")
        local = {}
        for name in SCRIPTS:
            self.rsync(f"{self.exp}/{name}", f"{self.host}:{self.scripts_dir}/{name}")
            local[name] = sha256(self.exp / name)
        self.rsync(f"{self.registry}", f"{self.host}:{self.root}/config/{self.registry.name}")
        wanted = [f"{self.scripts_dir}/{name}" for name in SCRIPTS]
        done = self.ssh(["shasum", "-a", "256", *wanted], env=False)
        if done.returncode != 0:
            raise RemoteError(f"渲染机上找不到渲染器脚本：{(done.stderr or '').strip()[:160]}")
        remote = {}
        for line in (done.stdout or "").splitlines():
            digest, _, path = line.partition("  ")
            remote[Path(path.strip()).name] = digest.strip()
        differing = [name for name in SCRIPTS if local.get(name) != remote.get(name)]
        if differing:
            raise RemoteError(f"渲染机上的脚本和本机不一致：{', '.join(differing)}")
        self.code = local
        return dict(local)

    def checkpoint_name(self, checkpoint: str | Path) -> str:
        name = Path(checkpoint).name
        if not (name.startswith("checkpoint-") and name.endswith("-mlx8bit")):
            raise RemoteError(f"不是 MLX 8bit 权重目录：{checkpoint}")
        return name

    def has_checkpoint(self, name: str) -> bool:
        name = self.checkpoint_name(name)
        if not self._checkpoints.get(name):
            done = self.ssh(["test", "-f", f"{self.runtime}/{name}/model.safetensors"], env=False)
            if done.returncode not in (0, 1):
                raise RemoteIdentityError(f"无法确认渲染机上的权重：{name}")
            self._checkpoints[name] = done.returncode == 0
        return self._checkpoints[name]

    def find_checkpoint(self, source_sha: str) -> str | None:
        """The remote conversion registered for this source hash, under whatever prefix it was made.

        Names are `checkpoint-<prefix>-mlx8bit` with a prefix of at least five characters
        (`tts_identity.find_mlx_checkpoint`); the longest matching prefix wins. The renderer still
        checks the converted weights hash before the first take, so this only picks the directory.
        """
        if source_sha in self._by_source:
            return self._by_source[source_sha]
        done = self.ssh(["find", self.runtime, "-maxdepth", "1", "-type", "d", "-name", "checkpoint-*-mlx8bit"], env=False)
        if done.returncode != 0:
            raise RemoteIdentityError(f"渲染机 {self.host} 上读不到权重目录：{((done.stderr or done.stdout) or '').strip()[:160]}")
        best = None
        for line in (done.stdout or "").splitlines():
            name = Path(line.strip()).name
            if not (name.startswith("checkpoint-") and name.endswith("-mlx8bit")):
                continue
            prefix = name.removeprefix("checkpoint-").removesuffix("-mlx8bit")
            if len(prefix) < 5 or not source_sha.startswith(prefix):
                continue
            if not self.has_checkpoint(name):
                continue
            if best is None or len(prefix) > len(best.removeprefix("checkpoint-").removesuffix("-mlx8bit")):
                best = name
        # A returning worker may install a missing voice while this driver is still alive.
        if best:
            self._by_source[source_sha] = best
        return best

    def sync_in(self, run: Path) -> None:
        """Send the speech text and every take that already exists so a resume skips them."""
        run = Path(run)
        if not (run / "speech.jsonl").is_file():
            raise RemoteError(f"{run} 没有 speech.jsonl")
        remote_run = self.run_dir(run)
        self.mkdir(f"{remote_run}/tts")
        self.rsync(f"{run}/speech.jsonl", f"{self.host}:{remote_run}/speech.jsonl")
        for folder in ("tts", "tts-raw-before-trim", "tts-before-speed"):
            if (run / folder).is_dir():
                self.rsync(f"{run}/{folder}/", f"{self.host}:{remote_run}/{folder}/")

    def pull(self, run: Path) -> dict[str, int]:
        """Bring back the takes, the renderer log and the repair backups."""
        run, remote_run, pulled = Path(run), self.run_dir(run), {}
        for folder in ("tts", "tts-raw-before-trim", "tts-before-speed"):
            probe = self.ssh(["test", "-d", f"{remote_run}/{folder}"], env=False)
            if probe.returncode != 0:
                continue
            (run / folder).mkdir(parents=True, exist_ok=True)
            self.rsync(f"{self.host}:{remote_run}/{folder}/", f"{run}/{folder}/")
            pulled[folder] = len(list((run / folder).glob("*.wav")))
        return pulled

    # ---- command translation
    def argv(self, local_command: list, run: Path) -> list[str]:
        """Rewrite a local renderer/repair command to the same one on the remote host."""
        run = Path(run)
        mappings = [(str(run), self.run_dir(run)), (str(self.exp), self.scripts_dir),
                    (str(self.registry.parent), f"{self.root}/config")]
        return [self._map(str(part), mappings) for part in local_command]

    def command(self, local_command: list, run: Path) -> list[str]:
        """The ssh invocation the driver's step() runs."""
        return [*self._ssh, self.host, "env", *REMOTE_ENV, shlex.join(self.argv(local_command, run))]

    def _map(self, part: str, mappings: list[tuple[str, str]]) -> str:
        if _looks_like_mlx_python(part):
            return self.python
        if "=" in part and not part.startswith("-"):
            _, _, value = part.partition("=")
            mapped = self._map(value, mappings)
            if mapped != value:
                flag = part.partition("=")[0]
                return f"{flag}={mapped}"
        if Path(part).name.startswith("checkpoint-") and part.endswith("-mlx8bit"):
            return f"{self.runtime}/{self.checkpoint_name(part)}"
        for local, remote in sorted(mappings, key=lambda pair: -len(pair[0])):
            if part == local or part.startswith(local.rstrip("/") + "/"):
                suffix = part[len(local):].lstrip("/")
                return remote.rstrip("/") + (f"/{suffix}" if suffix else "")
        return part

    def dry(self, local_command: list, run: Path) -> subprocess.CompletedProcess:
        return self.ssh([*self.argv(local_command, run), "--dry-run"], timeout=VERIFY_TIMEOUT)

    def job_dir(self, identifier: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", identifier):
            raise RemoteIdentityError("invalid remote job id")
        return f"{self.root}/jobs/{identifier}"

    @staticmethod
    def _receipt(done, identifier: str) -> dict:
        if done.returncode:
            raise RemoteIdentityError((done.stderr or done.stdout or "remote job control failed").strip()[-400:])
        try:
            state = json.loads(done.stdout)
            valid = state["jobId"] == identifier and state["state"] in (
                "prepared", "running", "succeeded", "stopped", "failed")
        except (ValueError, TypeError, KeyError) as exc:
            raise RemoteIdentityError("invalid remote job receipt") from exc
        if not valid:
            raise RemoteIdentityError("remote job receipt belongs to a different job or state")
        return state

    def _job_action(self, identifier: str, action: str):
        folder = self.job_dir(identifier)
        return self.ssh(["python3", f"{folder}/worker.py", action, folder],
                        timeout=VERIFY_TIMEOUT if action in ("dry", "submit") else CONTROL_TIMEOUT)

    def poll_job(self, identifier: str) -> dict:
        """An unreachable host raises RemoteUnavailable; an absent job is a confirmed remote lookup."""
        folder = self.job_dir(identifier)
        exists = self.ssh(["test", "-d", folder], env=False)
        if exists.returncode == 1:
            return {"state": "absent", "jobId": identifier}
        if exists.returncode:
            raise RemoteError(f"cannot query remote job directory: {exists.stderr}")
        return self._receipt(self._job_action(identifier, "poll"), identifier)

    def _frozen_command(self, command, run: Path, folder: str, extra_files: dict) -> list[str]:
        mappings = [(str(run), f"{folder}/run"),
                    (str(self.exp), f"{folder}/experiments/sentence-first-agent"),
                    (str(self.registry.parent), f"{folder}/config")]
        parts = [str(value) for value in command]
        if len(parts) < 2 or Path(parts[1]).name not in ("tts_mlx.py", "repair_sentence.py"):
            raise RemoteIdentityError("remote jobs require the MLX renderer or repair helper")
        result = [self._map(value, mappings) for value in parts]
        result[0] = self.python
        script = Path(parts[1]).name
        result[1] = f"{folder}/experiments/sentence-first-agent/{script}"
        targets = {"--speech": "speech.jsonl", "--out": "tts"} if script == "tts_mlx.py" else {"--run": ""}
        for flag, target in targets.items():
            if flag not in parts or parts.index(flag) + 1 == len(parts):
                raise RemoteIdentityError(f"missing frozen job path: {flag}")
            index = parts.index(flag) + 1
            if Path(parts[index]).resolve() != (run / target).resolve():
                raise RemoteIdentityError(f"{flag} belongs to a different run")
            result[index] = f"{folder}/run" + (f"/{target}" if target else "")
        if "--python" in parts:
            result[parts.index("--python") + 1] = self.python
        if "--only-ids-file" in parts:
            index = parts.index("--only-ids-file") + 1
            selection = Path(parts[index])
            name = f"selection-{sha256(selection)}.json"
            extra_files[name] = selection
            result[index] = f"{folder}/{name}"
        return result

    def prepare_job(self, identifier: str, run: Path, command: list, *, dry_command: list | None = None,
                    speech_sha256: str | None = None, fresh_ids: list[str] | None = None) -> dict:
        """Upload to a fresh directory, verify the bytes and atomically install one frozen job."""
        run, folder = Path(run).resolve(), self.job_dir(identifier)
        inputs = {"worker.py": HERE / "tts_remote_worker.py",
                  f"config/{self.registry.name}": self.registry, "run/speech.jsonl": run / "speech.jsonl"}
        inputs.update({f"experiments/sentence-first-agent/{name}": self.exp / name for name in SCRIPTS})
        argv = self._frozen_command(command, run, folder, inputs)
        dry = self._frozen_command(dry_command or command, run, folder, inputs)
        if Path(dry[1]).name != "tts_mlx.py":
            raise RemoteIdentityError("a repair job requires the matching dry_command for admission")
        repair_id = None
        if fresh_ids is not None:
            if not fresh_ids or Path(argv[1]).name != "tts_mlx.py" or "--only-ids-file" in argv:
                raise RemoteIdentityError("expected a fresh selection of outstanding sentences")
            inputs["remaining.json"] = json.dumps(fresh_ids).encode()
            for args in (argv, dry):
                args += ["--only-ids-file", f"{folder}/remaining.json"]
        if Path(argv[1]).name == "repair_sentence.py":
            if "--id" not in argv or "--repair-round" not in argv:
                raise RemoteIdentityError("remote repair requires an explicit sentence and round")
            repair_id = argv[argv.index("--id") + 1]
            if not repair_id or Path(repair_id).name != repair_id or repair_id in (".", ".."):
                raise RemoteIdentityError("invalid repair sentence id")
            inputs["repair-ids.json"] = json.dumps([repair_id]).encode()
            for flag in ("--only-ids-file", "--repair-round"):
                if flag in dry:
                    index = dry.index(flag)
                    del dry[index:index + 2]
            dry += ["--only-ids-file", f"{folder}/repair-ids.json", "--repair-round", argv[argv.index("--repair-round") + 1]]
        checksums = {name: hashlib.sha256(source).hexdigest() if isinstance(source, bytes) else sha256(source)
                     for name, source in inputs.items()}
        if speech_sha256 is not None and checksums["run/speech.jsonl"] != speech_sha256:
            raise RemoteIdentityError("speech differs from the frozen dispatch identity")
        binding = _json_hash([argv, dry, checksums])
        old = self.poll_job(identifier)
        if old["state"] != "absent":
            if old["requestSha256"] != binding:
                raise RemoteIdentityError("a job with this id already binds different frozen inputs")
            return old
        with tempfile.TemporaryDirectory(prefix="tts-job-upload-") as temporary:
            bundle = Path(temporary)
            for name, source in inputs.items():
                target = bundle / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(source, bytes):
                    target.write_bytes(source)
                else:
                    shutil.copyfile(source, target)
            # Include the transaction journal and raw backups, even after a prior interrupted take.
            (bundle / "run/tts").mkdir()
            if fresh_ids is not None:
                # The completed local takes stay on the coordinator, even on a slow link.
                files = ()
            elif repair_id:
                manifest = run / "tts" / MANIFEST
                pending = json.loads(manifest.read_text()).get("pending", {}) if manifest.is_file() else {}
                if pending and pending.get("id") != repair_id:
                    raise RemoteIdentityError("reconcile the other sentence's pending take before starting this repair")
                files = [run / "tts" / name for name in (MANIFEST, "tts-log.jsonl", "tts-batches.jsonl",
                                                         f".mlx-staged/{repair_id}.wav")]
                files.extend(run / name / f"{repair_id}.wav" for name in ("tts", "tts-raw-before-trim", "tts-before-speed"))
            else:
                files = (path for name in ("tts", "tts-raw-before-trim", "tts-before-speed")
                         for path in (run / name).rglob("*"))
            for source in files:
                if source.is_file():
                    target = bundle / "run" / source.relative_to(run)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
                    checksums[str(target.relative_to(bundle))] = sha256(target)
            spec = {"schemaVersion": "frozen-remote-mlx-job-v1", "jobId": identifier, "requestSha256": binding,
                    "command": argv, "dryCommand": dry, "files": checksums}
            (bundle / "spec.json").write_text(json.dumps(spec, sort_keys=True, ensure_ascii=False), encoding="utf-8")
            staging = f"{self.root}/jobs/.upload-{uuid.uuid4().hex}"
            self.mkdir(staging)
            self.rsync(f"{bundle}/", f"{self.host}:{staging}/")
            done = self.ssh(["python3", f"{staging}/worker.py", "publish", folder, staging], timeout=VERIFY_TIMEOUT)
            return self._receipt(done, identifier)

    def dry_job(self, identifier: str):
        return self._job_action(identifier, "dry")

    def submit_job(self, identifier: str) -> dict:
        return self._receipt(self._job_action(identifier, "submit"), identifier)

    def pull_job(self, identifier: str, dest: Path, *, failed_renderer: bool = False) -> dict:
        """Pull only terminal jobs. A broken transfer leaves the destination untouched and may be retried."""
        state = self.poll_job(identifier)
        if state["state"] not in ("succeeded", "stopped") and not (
                failed_renderer and state["state"] == "failed" and state.get("failureKind") == "renderer"):
            raise RemoteIdentityError(f"cannot collect remote job in state {state['state']}")
        folder, dest = self.job_dir(identifier), Path(dest)
        marker = ".remote-tts-receipt.json"
        if (dest / marker).is_file() and json.loads((dest / marker).read_text()) == state:
            return state
        if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
            raise RemoteIdentityError("collect a remote job into an empty private directory")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".tts-job-pull-", dir=dest.parent) as tmp:
            received = Path(tmp) / "received"
            received.mkdir()
            self.rsync(f"{self.host}:{folder}/run/", f"{received}/")
            log = self.ssh(["test", "-f", f"{folder}/stdout.log"], env=False)
            if log.returncode == 0:
                self.rsync(f"{self.host}:{folder}/stdout.log", str(received / "tts-run.log"))
            elif log.returncode != 1:
                raise RemoteError("cannot read remote renderer log")
            if not (received / "speech.jsonl").is_file() or not (received / "tts").is_dir():
                raise RemoteIdentityError("remote result is missing its frozen speech or takes directory")
            (received / marker).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            received.replace(dest)
        return state

    # ---- verification
    def verify(self, run: Path, profile: dict, units: list[str]) -> dict:
        """The pulled manifest must carry the frozen profile and every take it claims."""
        run, out = Path(run), Path(run) / "tts"
        path = out / MANIFEST
        if not path.is_file():
            raise RemoteError("渲染机没有回传 tts-mlx-manifest.json")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("schemaVersion") != "sentence-first-tts-mlx-v2":
            raise RemoteError(f"回传的清单版本不认识：{manifest.get('schemaVersion')}")
        problems: list[str] = []
        if manifest.get("seed") != profile.get("seed"):
            problems.append(f"seed {manifest.get('seed')} != {profile.get('seed')}")
        for key, kind in SETTINGS.items():
            if manifest.get(key) is None or kind(manifest[key]) != kind(profile[key]):
                problems.append(f"{key} {manifest.get(key)} != {profile[key]}")
        speakers = manifest.get("speakers") or {}
        speaker = speakers.get(profile.get("speakerKey"))
        if not speaker:
            problems.append(f"清单没有讲员 {profile.get('speakerKey')}")
        elif speaker.get("modelSha256") != profile.get("modelSha256"):
            problems.append("权重哈希不符")
        entries = manifest.get("sentences") or {}
        missing = [unit for unit in units if unit not in entries]
        if missing:
            problems.append(f"清单缺 {len(missing)} 句：{', '.join(missing[:5])}")
        no_wav = [unit for unit in units if not (out / f"{unit}.wav").is_file()]
        if no_wav:
            problems.append(f"缺 WAV {no_wav[:5]}")
        if problems:
            raise RemoteError("；".join(problems))
        bad = [unit for unit in units if sha256(out / f"{unit}.wav") != entries[unit].get("wavSha256")]
        if bad:
            raise RemoteError(f"回传音频和清单哈希不符：{', '.join(bad[:5])}")
        return {"sentences": len(units), "modelSha256": profile.get("modelSha256"), "verification": "wav-hash"}

    def check(self) -> dict:
        """Remote runtime versions, for operators and the CLI."""
        done = self.ssh([self.python, "-c",
                         "import json,sys,mlx.core,mlx_audio;print(json.dumps({'python':sys.version.split()[0],"
                         "'mlx':mlx.core.__version__,'mlxAudio':getattr(mlx_audio,'__version__','?')}))"])
        if done.returncode != 0:
            raise RemoteError(f"渲染机运行时不可用：{((done.stderr or done.stdout) or '').strip()[:200]}")
        info = json.loads((done.stdout or "").strip().splitlines()[-1])
        info.update({"host": self.host, "root": self.root, "python": self.python, "runtime": self.runtime})
        return info


def _looks_like_mlx_python(part: str) -> bool:
    path = Path(part)
    return path.name in ("python", "python3") and "mlx" in str(path)


# ---- command line ------------------------------------------------------------

def remote_render_argv(remote: RemoteTts, args: argparse.Namespace, run: Path) -> list[str]:
    """Same arguments the driver's tts_command builds, already in remote paths."""
    return [remote.python, f"{remote.scripts_dir}/tts_mlx.py",
            "--speech", f"{remote.run_dir(run)}/speech.jsonl", "--checkpoint", f"{remote.runtime}/{args.checkpoint}",
            "--out", f"{remote.run_dir(run)}/tts", "--seed", str(args.seed),
            "--expect-model-sha256", args.expect_model_sha256,
            "--temperature", str(args.temperature), "--repetition-penalty", str(args.repetition_penalty),
            "--max-tokens", str(args.max_tokens), "--streaming-interval", str(args.streaming_interval),
            "--min-available-gib", str(args.min_available_gib)]


def cmd_check(args: argparse.Namespace) -> int:
    remote = _remote(args)
    try:
        info = remote.check()
        info["checkpoints"] = {name: remote.has_checkpoint(name) for name in (args.checkpoint or ["checkpoint-75d28-mlx8bit"])}
        info["code"] = remote.ensure_scripts()
    except RemoteError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps({"ok": True, **info}, ensure_ascii=False, indent=1))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    run = Path(args.run).resolve()
    remote = _remote(args)
    try:
        remote.ensure_scripts()
        remote.sync_in(run)
        done = remote.ssh(remote_render_argv(remote, args, run), timeout=None)
        if done.returncode != 0:
            print(json.dumps({"ok": False, "exit": done.returncode,
                              "stderr": (done.stderr or done.stdout or "").strip()[-400:]}, ensure_ascii=False, indent=1))
            return 1
        pulled = remote.pull(run)
        units = [json.loads(line)["id"] for line in (run / "speech.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        profile = {"speakerKey": args.speaker, "modelSha256": args.expect_model_sha256, "seed": args.seed,
                   "temperature": args.temperature, "repetitionPenalty": args.repetition_penalty,
                   "maxTokens": args.max_tokens, "streamingIntervalSeconds": args.streaming_interval}
        verified = remote.verify(run, profile, units)
    except RemoteError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps({"ok": True, "renderer": "tts_mlx.py", "host": remote.host, "pulled": pulled,
                      "code": remote.code, **verified}, ensure_ascii=False, indent=1))
    return 0


def _remote(args: argparse.Namespace) -> RemoteTts:
    return RemoteTts(args.host, root=args.root, python=args.remote_python, runtime=args.runtime)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("check", "remote runtime, scripts and one or more checkpoints"),
                            ("run", "render one run directory on the remote host")):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--host", required=True)
        sub.add_argument("--root", default="~/sfa-l3")
        sub.add_argument("--remote-python", default="~/tts-runtime/mlx/venv/bin/python")
        sub.add_argument("--runtime", default="~/tts-runtime")
        sub.add_argument("--checkpoint", action="append" if name == "check" else "store",
                         default=None if name == "check" else "checkpoint-75d28-mlx8bit")
        if name == "check":
            sub.set_defaults(func=cmd_check)
            continue
        sub.add_argument("--run", required=True, help="local run directory holding speech.jsonl")
        sub.add_argument("--expect-model-sha256", required=True)
        sub.add_argument("--speaker", default="eric_pilot")
        sub.add_argument("--seed", type=int, default=7)
        sub.add_argument("--temperature", type=float, default=0.7)
        sub.add_argument("--repetition-penalty", type=float, default=1.05)
        sub.add_argument("--max-tokens", type=int, default=768)
        sub.add_argument("--streaming-interval", type=float, default=1.0)
        sub.add_argument("--min-available-gib", type=float, default=8.0)
        sub.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
