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
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXP = ROOT / "experiments" / "sentence-first-agent"
REGISTRY = ROOT / "config" / "speaker-voice-registry.json"
SCRIPTS = ("tts_mlx.py", "tts_identity.py", "tts_sentences.py", "render_lock.py", "repair_sentence.py")
MANIFEST = "tts-mlx-manifest.json"
SETTINGS = {"temperature": float, "repetitionPenalty": float, "maxTokens": int, "streamingIntervalSeconds": float}
REMOTE_ENV = ("HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1")


class RemoteError(RuntimeError):
    """The remote render could not be prepared, finished, or verified."""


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

    SSH_DEFAULTS = ("ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4")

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
            done = self.run_command([*self._ssh, self.host, 'printf %s "$HOME"'],
                                    capture_output=True, text=True, check=False)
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

    def ssh(self, argv: list, *, env: bool = True) -> subprocess.CompletedProcess:
        command = shlex.join([str(part) for part in argv])
        if env:
            command = "env " + " ".join(REMOTE_ENV) + " " + command
        return self.run_command([*self._ssh, self.host, command], capture_output=True, text=True, check=False)

    def mkdir(self, *paths: str) -> None:
        done = self.ssh(["mkdir", "-p", *paths], env=False)
        if done.returncode != 0:
            raise RemoteError(f"渲染机上建目录失败：{(done.stderr or '').strip()[:160]}")

    def rsync(self, source: str, target: str) -> None:
        done = self.run_command([*self._rsync_prefix, "-e", " ".join(self._ssh), source, target],
                                capture_output=True, text=True, check=False)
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
        if name not in self._checkpoints:
            done = self.ssh(["test", "-f", f"{self.runtime}/{name}/model.safetensors"], env=False)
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
            raise RemoteError(f"渲染机 {self.host} 上读不到权重目录：{((done.stderr or done.stdout) or '').strip()[:160]}")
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
        return self.ssh([*self.argv(local_command, run), "--dry-run"])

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
        done = remote.ssh(remote_render_argv(remote, args, run))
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
