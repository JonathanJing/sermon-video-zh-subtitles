#!/usr/bin/env python3
"""Prepare the MLX 8-bit dubbing runtime and its pinned per-speaker weights on this Mac.

One command replaces the manual setup the first MLX render needed (copy the converted
weights, build a Python 3.11 environment, install the pinned packages):

    tools/ops/bootstrap_mlx_tts.py                 # create or repair ~/tts-runtime/mlx/venv + weights
    tools/ops/bootstrap_mlx_tts.py --check         # verify only; non-zero exit on any gap
    tools/ops/bootstrap_mlx_tts.py --from-host mbp16
                                                   # copy converted weights from another Mac
    tools/ops/bootstrap_mlx_tts.py --dry-run       # print the actions, touch nothing

The weights are the per-speaker conversions pinned by `tts_identity.MLX_8BIT_SHA256`.
An existing conversion is accepted under any registered directory prefix
(`checkpoint-*-mlx8bit`, prefix at least five characters) only when its full SHA-256 equals
the pin. Missing ones are converted locally from the registered source checkpoint with the
pinned quantization (affine, 8 bit, group size 64); the result is accepted only when its
hash matches, otherwise the command says to use `--from-host`.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXP = ROOT / "experiments" / "sentence-first-agent"
sys.path.insert(0, str(EXP))
import tts_identity  # noqa: E402

PYTHON_VERSION = "3.11.16"
PINS = {
    "mlx": "0.32.5",
    "mlx-audio": "0.6.10",
    "transformers": "5.27.0",
    "numpy": "2.4.6",
    "scipy": "1.17.1",
}
CONVERT = ("-m", "mlx_audio.convert", "-q", "--q-bits", "8", "--q-group-size", "64", "--q-mode", "affine",
           "--model-domain", "tts")
DEFAULT_ENV = Path.home() / "tts-runtime" / "mlx" / "venv"
DEFAULT_RUNTIME = Path.home() / "tts-runtime"
MODEL = "model.safetensors"


def prefix_of(name: str, source_sha: str) -> str | None:
    """The registered directory prefix, matching how `tts_identity.find_mlx_checkpoint` reads names."""
    if not (name.startswith("checkpoint-") and name.endswith("-mlx8bit")):
        return None
    prefix = name.removeprefix("checkpoint-").removesuffix("-mlx8bit")
    return prefix if len(prefix) >= 5 and source_sha.startswith(prefix) else None


def targets() -> list[dict]:
    """Every registered speaker with an MLX pin: source hash, canonical directory name, conversion hash."""
    registry = json.loads((ROOT / "config" / "speaker-voice-registry.json").read_text(encoding="utf-8"))
    out = []
    for speaker in registry["speakers"]:
        source = speaker["checkpoint"]["checkpointSha256"]
        converted = tts_identity.mlx_model_sha256(source)
        if converted:
            out.append({"speakerKey": speaker["speakerKey"], "speakerId": speaker["speakerId"],
                        "sourceSha256": source, "dirName": tts_identity.mlx_checkpoint_name(source),
                        "expectedSha256": converted})
    return out


def _python(env: Path) -> Path:
    return env / "bin" / "python"


def env_problems(env: Path, *, run=subprocess.run) -> list[str]:
    python = _python(env)
    if not python.is_file():
        return [f"{python} 不存在"]
    probe = ("import json,sys,importlib.metadata as m;out={'python':sys.version.split()[0]};"
             "[out.__setitem__(k,m.version(k)) for k in %r];print(json.dumps(out))" % (list(PINS),))
    try:
        done = run([str(python), "-c", probe], capture_output=True, text=True, check=False)
    except OSError as exc:
        return [f"无法运行 {python}：{exc}"]
    if done.returncode != 0:
        return [f"{python} 导入失败：{((done.stderr or '').splitlines() or [''])[-1][:160]}"]
    report = json.loads((done.stdout or "").strip().splitlines()[-1])
    problems = []
    if report.get("python") != PYTHON_VERSION:
        problems.append(f"Python {report.get('python')} != {PYTHON_VERSION}")
    for name, version in PINS.items():
        if report.get(name) != version:
            problems.append(f"{name} {report.get(name)} != {version}")
    return problems


def locate(runtime: Path, entry: dict, *, hasher=tts_identity.file_sha256) -> Path | None:
    """An existing conversion whose prefix matches the source hash and whose bytes equal the pin."""
    best: tuple[int, Path] | None = None
    for folder in sorted(Path(runtime).glob("checkpoint-*-mlx8bit")):
        prefix = prefix_of(folder.name, entry["sourceSha256"])
        if not prefix or not (folder / MODEL).is_file():
            continue
        try:
            tts_identity.mlx_talker_config(folder)
        except (OSError, ValueError, KeyError):
            continue
        if hasher(folder / MODEL) != entry["expectedSha256"]:
            continue
        if best is None or len(prefix) > best[0]:
            best = (len(prefix), folder)
    return best[1] if best else None


def weight_problems(runtime: Path, entries: list[dict], *, hasher=tts_identity.file_sha256) -> list[str]:
    return [f"{Path(runtime) / entry['dirName']}（或任何 checkpoint-*-mlx8bit 前缀）没有登记权重的转换"
            for entry in entries if locate(runtime, entry, hasher=hasher) is None]


def plan(env: Path, runtime: Path, entries: list[dict], *, hasher=tts_identity.file_sha256) -> list[dict]:
    """What create/repair would do, in order. No side effects."""
    actions: list[dict] = []
    if not _python(env).is_file():
        actions.append({"action": "python", "version": PYTHON_VERSION})
        actions.append({"action": "venv", "env": str(env), "python": PYTHON_VERSION})
    if not _python(env).is_file() or env_problems(env):
        actions.append({"action": "pip", "pins": PINS})
    for entry in entries:
        if locate(runtime, entry, hasher=hasher) is None:
            source = Path(runtime) / f"checkpoint-{entry['sourceSha256'][:8]}"
            actions.append({"action": "weights", "dir": str(Path(runtime) / entry["dirName"]),
                            "expectedSha256": entry["expectedSha256"],
                            "source": str(source) if source.is_dir() else None})
    return actions


def run_step(argv: list[str], *, run=subprocess.run) -> None:
    print("+ " + " ".join(argv), file=sys.stderr)
    done = run(argv, env={**os.environ}, check=False)
    if done.returncode != 0:
        raise SystemExit(f"命令失败（退出码 {done.returncode}）：{' '.join(argv[:4])}")


def create_env(env: Path, *, run=subprocess.run) -> None:
    if shutil.which("uv") is None:
        raise SystemExit("需要 uv（https://docs.astral.sh/uv/）：brew install uv")
    run_step(["uv", "python", "install", PYTHON_VERSION], run=run)
    run_step(["uv", "venv", "--python", PYTHON_VERSION, "--clear", str(env)], run=run)
    run_step(["uv", "pip", "install", "--python", str(_python(env)),
              *(f"{name}=={version}" for name, version in PINS.items())], run=run)


def remote_dirs(runtime: Path, host: str, *, run=subprocess.run) -> list[str]:
    done = run(["ssh", host, f"find {runtime} -maxdepth 1 -type d -name 'checkpoint-*-mlx8bit'"],
               capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(f"读不到 {host}:{runtime} 的权重目录：{(done.stderr or '').strip()[:160]}")
    return [Path(line.strip()).name for line in (done.stdout or "").splitlines() if line.strip()]


def ensure_weights(runtime: Path, entry: dict, *, python: Path, from_host: str | None = None,
                   allow_convert: bool = True, run=subprocess.run, hasher=tts_identity.file_sha256) -> dict:
    """Reach the pinned conversion for one speaker: keep it, copy it, or convert the source."""
    existing = locate(runtime, entry, hasher=hasher)
    if existing is not None:
        return {"dir": str(existing), "action": "kept"}
    if from_host:
        names = remote_dirs(runtime, from_host, run=run)
        matches = sorted((len(prefix_of(name, entry["sourceSha256"]) or ""), name) for name in names
                         if prefix_of(name, entry["sourceSha256"]))
        if not matches:
            raise SystemExit(f"{from_host}:{runtime} 没有登记权重 {entry['speakerKey']} 的转换")
        name = matches[-1][1]
        folder = runtime / name
        folder.mkdir(parents=True, exist_ok=True)
        run_step(["rsync", "-a", "--delete", "-e", "ssh", f"{from_host}:{runtime}/{name}/", f"{folder}/"], run=run)
        if weight_problems(runtime, [entry], hasher=hasher):
            raise SystemExit(f"从 {from_host} 拷贝的 {name} 仍与登记哈希不符")
        return {"dir": str(folder), "action": "copied", "from": from_host}
    if not allow_convert:
        raise SystemExit(f"{runtime / entry['dirName']} 缺权重，且 --no-convert")
    source = runtime / f"checkpoint-{entry['sourceSha256'][:8]}"
    if not source.is_dir():
        raise SystemExit(f"{runtime / entry['dirName']} 缺权重，也没有源权重 {source}；"
                         f"请把源权重放到那里，或用 --from-host 从别的 Mac 拷")
    folder = runtime / entry["dirName"]
    staging = folder.with_name(folder.name + ".converting")
    shutil.rmtree(staging, ignore_errors=True)
    run_step([str(python), *CONVERT, "--hf-path", str(source), "--mlx-path", str(staging)], run=run)
    if hasher(staging / MODEL) != entry["expectedSha256"]:
        shutil.rmtree(staging, ignore_errors=True)
        raise SystemExit(f"本地转换没有复现登记的哈希（{entry['expectedSha256'][:12]}…）；"
                         f"改用 --from-host 从已有转换权重的 Mac 拷")
    shutil.rmtree(folder, ignore_errors=True)
    staging.rename(folder)
    return {"dir": str(folder), "action": "converted", "from": str(source)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="verify only; non-zero exit on any gap")
    parser.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV, help=f"MLX venv (default {DEFAULT_ENV})")
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME, help=f"checkpoint root (default {DEFAULT_RUNTIME})")
    parser.add_argument("--from-host", help="copy the pinned conversions from another Mac instead of converting")
    parser.add_argument("--no-convert", action="store_true", help="never convert locally; copy or fail")
    args = parser.parse_args(argv)
    env, runtime = args.env.expanduser(), args.runtime.expanduser()
    entries = targets()
    if args.check:
        problems = [f"环境：{problem}" for problem in env_problems(env)] + \
                   [f"权重：{problem}" for problem in weight_problems(runtime, entries)]
        print(json.dumps({"ok": not problems, "env": str(env), "runtime": str(runtime), "pins": PINS,
                          "python": PYTHON_VERSION, "problems": problems}, ensure_ascii=False, indent=1))
        return 0 if not problems else 1
    actions = plan(env, runtime, entries)
    if args.dry_run:
        print(json.dumps({"ok": True, "dryRun": True, "env": str(env), "runtime": str(runtime), "actions": actions},
                         ensure_ascii=False, indent=1))
        return 0
    if not _python(env).is_file() or env_problems(env):
        create_env(env)
    done = [ensure_weights(runtime, entry, python=_python(env), from_host=args.from_host,
                           allow_convert=not args.no_convert) for entry in entries]
    problems = env_problems(env) + weight_problems(runtime, entries)
    print(json.dumps({"ok": not problems, "env": str(env), "runtime": str(runtime), "pins": PINS,
                      "python": PYTHON_VERSION, "weights": done, "problems": problems}, ensure_ascii=False, indent=1))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
