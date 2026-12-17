#!/usr/bin/env python3
"""Plan or apply a repair using the run's renderer.

MLX replaces a single take. Pass the same --repair-round to resume a request.
Torch reproduces the recorded batch window, staging every take before commit.
Without --apply this command only prints the plan.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import wave

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render_lock  # noqa: E402
import tts_identity  # noqa: E402

DEFAULT_PYTHON = Path.home() / "tts-runtime" / "mlx" / "venv" / "bin" / "python"


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def window_for(batches: list[dict], sid: str) -> dict:
    for batch in batches:
        if sid in batch.get("ids", []):
            return batch
    raise SystemExit(f"{sid} is not in tts/tts-batches.jsonl")


def mlx_manifest(out: Path) -> dict:
    path = out / "tts-mlx-manifest.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def render_mlx(command: list[str], out: Path, sid: str, repair_round: str) -> None:
    result = subprocess.run(command, check=False, stdout=subprocess.PIPE, text=True)
    print(result.stdout, end="", flush=True)
    if result.returncode < 0:
        signum = -result.returncode
        print(f"TTS_RENDERER_SIGNAL {signum}", file=sys.stderr, flush=True)
        raise SystemExit(128 + signum)
    if result.returncode:
        # stderr was inherited. Preserve the renderer's diagnostic as its last line.
        raise SystemExit(result.returncode)
    summary = json.loads(result.stdout.strip().splitlines()[-1]) if result.stdout.strip() else {}
    take = mlx_manifest(out).get("sentences", {}).get(sid, {})
    wav = tts_identity.raw_wav(out, sid)
    if (summary.get("repairedIds") != [sid] or take.get("repairRound") != repair_round
            or not wav.is_file() or take.get("wavSha256") != tts_identity.file_sha256(wav)):
        raise SystemExit(f"MLX did not confirm a complete repair for {sid} ({repair_round})")


def window_paths(run: Path, ids: list[str]) -> tuple[list[Path], list[Path]]:
    if not ids or any(not sid or Path(sid).name != sid for sid in ids):
        raise SystemExit("invalid sentence id in Torch window")
    wavs = [f"{sid}.wav" for sid in ids]
    targets = [run / "tts" / name for name in [*wavs, "tts-log.jsonl", "tts-batches.jsonl"]]
    stale = [run / folder / name for folder in ("tts-raw-before-trim", "tts-before-speed") for name in wavs]
    return targets, stale


def rollback_window(run: Path, staged: Path) -> None:
    """A killed process may have replaced only part of a window. Rollback itself can resume."""
    ids = json.loads((staged / "ids.json").read_text(encoding="utf-8"))
    targets, stale = window_paths(run, ids)
    for path in targets + stale:
        saved = staged / "previous" / path.relative_to(run)
        if saved.exists():
            # Keep all original links until the transaction marker has been removed.
            restoring = staged / "restoring"
            restoring.unlink(missing_ok=True)
            restoring.hardlink_to(saved)
            restoring.replace(path)
        else:
            path.unlink(missing_ok=True)
    (staged / "committing").unlink()


def commit_window(run: Path, staged: Path, ids: list[str]) -> None:
    """Validate the complete Torch window and roll back WAVs, logs and backups together on error."""
    out = run / "tts"
    wavs = [f"{sid}.wav" for sid in ids]
    for name in wavs:
        with wave.open(str(staged / name), "rb") as wav:
            frames = wav.getnframes()
            if (wav.getnchannels() != 1 or wav.getsampwidth() != 2 or not frames
                    or len(wav.readframes(frames)) != frames * 2):
                raise SystemExit(f"invalid or incomplete Torch WAV: {name}")

    logs = ["tts-log.jsonl", "tts-batches.jsonl"]
    rows = read_rows(staged / logs[0])
    batches = read_rows(staged / logs[1])
    if [row["id"] for row in rows] != ids or [batch["ids"] for batch in batches] != [ids]:
        raise SystemExit("Torch repair logs do not match the requested window")
    for name in logs:
        previous = out / name
        if previous.is_file():
            data = previous.read_bytes().rstrip(b"\n")
            (staged / name).write_bytes(data + b"\n" + (staged / name).read_bytes())

    targets, stale = window_paths(run, ids)
    # Hard links keep the old bytes accessible even after each same-volume replace.
    old = staged / "previous"
    for path in targets + stale:
        if path.is_file():
            saved = old / path.relative_to(run)
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.hardlink_to(path)
    marker = staged / "committing"
    marker.touch()
    try:
        for path in targets:
            (staged / path.name).replace(path)
        for path in stale:
            path.unlink(missing_ok=True)
        marker.unlink()
    except BaseException:
        rollback_window(run, staged)
        raise


def next_steps(run: Path) -> list[str]:
    finish = ["python3", str(HERE / "finish_run.py"), "--run", str(run), "--restore-raw", "--no-video"]
    decisions = run / "decisions.json"
    if decisions.is_file() and json.loads(decisions.read_text(encoding="utf-8")).get("sync"):
        finish += ["--gap", "0.05"]
    return [shlex.join(finish), shlex.join(["open", str(run / "review-player.html")])]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--locale")
    parser.add_argument("--backend", choices=("mlx", "torch"), help="defaults to the existing run's backend")
    parser.add_argument("--voice", action="append", default=[], metavar="SPEAKER_KEY=CHECKPOINT")
    parser.add_argument("--checkpoint", type=Path, help="use this model instead of --voice")
    parser.add_argument("--python", help="interpreter for the selected renderer")
    parser.add_argument("--seed", type=int, help="must match the original seed, defaults to the recorded value")
    parser.add_argument("--min-available-gib", type=float)
    parser.add_argument("--repair-round", help="stable request id, e.g. r1; defaults to a new manual take")
    parser.add_argument("--expect-model-sha256", help="converted MLX weights")
    parser.add_argument("--expect-checkpoint-sha256", help="original Torch weights")
    parser.add_argument("--device", default="mps", help="Torch device")
    parser.add_argument("--dtype", choices=("float32", "bfloat16"), default="float32", help="Torch dtype")
    parser.add_argument("--apply", action="store_true", help="render and verify the repair")
    parser.add_argument("--local", action="store_true", help="accepted for legacy local callers")
    parser.add_argument("--single", action="store_true", help="explicit one-sentence exception for Torch")
    args = parser.parse_args(argv)

    run = args.run.resolve()
    out = run / "tts"
    rows = read_rows(run / "speech.jsonl")
    row = next((item for item in rows if item["id"] == args.id), None)
    if row is None:
        raise SystemExit(f"{args.id} is not in {run / 'speech.jsonl'}")
    speaker = row["speaker"]
    voices = {}
    for value in args.voice:
        key, sep, path = value.partition("=")
        if not sep or not key or not path:
            raise SystemExit("--voice must be SPEAKER_KEY=CHECKPOINT")
        voices[key] = Path(path)
    checkpoint = args.checkpoint or voices.get(speaker)
    if checkpoint is None:
        raise SystemExit(f"missing --voice {speaker}=<checkpoint> or --checkpoint")
    try:
        existing = tts_identity.detect_backend(out)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    backend = args.backend or existing or "mlx"
    if existing and backend != existing:
        raise SystemExit(f"cannot repair a {existing} run with {backend}")

    ids = [args.id]
    repair_round = args.repair_round
    source_sha = tts_identity.source_sha_for_speaker(speaker)
    recorded_seed = None
    if backend == "mlx":
        if args.expect_checkpoint_sha256:
            raise SystemExit("MLX requires --expect-model-sha256 for the converted weights")
        manifest = mlx_manifest(out)
        recorded_seed = manifest.get("seed")
        take = manifest.get("sentences", {}).get(args.id, {})
        if not repair_round:
            # The last successful take advances this value. A failed attempt keeps the same id.
            previous = take.get("repairRound") or ""
            repair_round = "manual-" + hashlib.sha256(previous.encode()).hexdigest()[:12]
        options = ["--repair-round", repair_round, *tts_identity.mlx_generation_args(manifest, speaker)]
        expected = (args.expect_model_sha256 or take.get("modelSha256")
                    or tts_identity.mlx_model_sha256(source_sha))
        if not expected:
            raise SystemExit(f"missing --expect-model-sha256 for {speaker}")
        options += ["--expect-model-sha256", expected]
        python = args.python or str(DEFAULT_PYTHON)
        script = "tts_mlx.py"
    else:
        if args.expect_model_sha256:
            raise SystemExit("Torch requires --expect-checkpoint-sha256 for the original weights")
        if not args.single:
            batch = window_for(read_rows(out / "tts-batches.jsonl"), args.id)
            ids = batch["ids"]
            recorded_seed = batch.get("seed")
        selected = [item for item in rows if item["id"] in ids]
        if [item["id"] for item in selected] != ids or any(item["speaker"] != speaker for item in selected):
            raise SystemExit("Torch batch order or speaker no longer matches speech.jsonl")
        options = ["--device", args.device, "--dtype", args.dtype, "--batch-size", str(len(ids))]
        expected = args.expect_checkpoint_sha256 or source_sha
        if not expected:
            raise SystemExit(f"missing --expect-checkpoint-sha256 for {speaker}")
        options += ["--expect-checkpoint-sha256", expected]
        python = args.python or sys.executable
        script = "tts_sentences.py"
    if args.seed is not None and recorded_seed is not None and args.seed != recorded_seed:
        raise SystemExit("--seed differs from the original render")
    if args.seed is None:
        args.seed = recorded_seed if recorded_seed is not None else 7
    if args.min_available_gib is not None:
        options += ["--min-available-gib", str(args.min_available_gib)]
    if any(not sid or Path(sid).name != sid for sid in ids):
        raise SystemExit("invalid sentence id")

    locale = args.locale
    if not locale and (run / "review.json").is_file():
        locale = json.loads((run / "review.json").read_text(encoding="utf-8")).get("locale")
    follow_up = next_steps(run)
    parent = out if backend == "torch" else run
    if args.apply:
        parent.mkdir(exist_ok=True)
    temporary = tempfile.TemporaryDirectory(dir=parent, prefix=".tts-repair-") if args.apply else nullcontext(parent / "<temporary>")
    with temporary as directory:
        staged = Path(directory)
        ids_file = staged / "ids.json"
        command = [python, str(HERE / script), "--speech", str(run / "speech.jsonl"),
                   "--checkpoint", str(checkpoint), "--out", str(out if backend == "mlx" else staged),
                   "--seed", str(args.seed), "--only-ids-file", str(ids_file), *options]
        plan = {"id": args.id, "ids": ids, "speaker": speaker, "checkpoint": str(checkpoint),
                "locale": locale, "mode": backend, "repairRound": repair_round,
                "seed": args.seed, "wavExists": (out / f"{args.id}.wav").exists(), "command": command}
        print(json.dumps(plan, ensure_ascii=False), flush=True)
        if not args.apply:
            print("plan only; rerun with --apply to render the repair.")
            return 0
        ids_file.write_text(json.dumps(ids) + "\n", encoding="utf-8")
        if backend == "mlx":
            render_mlx(command, out, args.id, repair_round)
        else:
            # The parent owns the lock through validation and commit. Inherit its descriptor so an
            # interrupted parent cannot leave a running child unprotected by the one-renderer lock.
            with render_lock.locked(out, label="tts:torch-repair") as lock:
                if tts_identity.detect_backend(out) not in (None, "torch"):
                    raise SystemExit("TTS backend changed before the repair started")
                for marker in out.glob(".tts-repair-*/committing"):
                    rollback_window(run, marker.parent)
                    shutil.rmtree(marker.parent)
                subprocess.run([*command, "--allow-concurrent"], check=True, pass_fds=(lock.fileno(),))
                commit_window(run, staged, ids)
    print(json.dumps({"repaired": args.id, "repairedIds": ids, "mode": backend,
                      "repairRound": repair_round, "next": follow_up}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
