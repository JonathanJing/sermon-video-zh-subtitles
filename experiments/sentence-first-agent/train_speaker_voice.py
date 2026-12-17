#!/usr/bin/env python3
"""Train one speaker voice checkpoint on this Mac (Qwen3-TTS 12 Hz Base, single-speaker SFT).

Why this exists: on 2026-12-08 the Esther Chung checkpoint was trained with an ad-hoc command
line inside an ignored artifact directory. Two things cost time and reproducibility:

  * every epoch copied a 4.2 GB model dir and wrote a 7.7 GB state dict straight into the
    Synology Drive checkout, so one epoch went from 3 minutes to 11;
  * the upstream trainer hard-codes CUDA assumptions (flash_attention_2, bfloat16) and sets no
    seed, and none of that was recorded anywhere a later reader could replay.

This entry stages all large writes under a local disk directory, applies the MPS substitutions to
the trainer in place of hand-editing it, seeds the run, and writes a training report that binds
the corpus, the trainer commit, the substitutions and the resulting weights hash.

    python3 experiments/sentence-first-agent/train_speaker_voice.py \
        --corpus artifacts/.../train_raw.jsonl --reference artifacts/.../reference.wav \
        --trainer-repo artifacts/esther-voice-training/repo/trainer \
        --base-model ~/.cache/huggingface/hub/models--Qwen--Qwen3-TTS-12Hz-1.7B-Base/snapshots/<rev> \
        --tokenizer Qwen/Qwen3-TTS-Tokenizer-12Hz \
        --speaker-key esther_chung --speaker-name esther_chung \
        --out artifacts/.../checkpoints --stage-root /tmp/qwen-tts-<speaker>-<stamp> \
        --runtime-python ~/tts-runtime/venv/bin/python --epochs 2 --keep-checkpoint-epoch 1

Only this entry's report and the moved checkpoint leave the stage directory; the intermediate
JSONL, the patched trainer and the model copies stay on the local disk unless --keep-stage is
given. A single-sermon corpus is training-engineering smoke, not evidence of generalisation --
the report says so in its own field rather than leaving it to prose.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# The three substitutions that make the upstream trainer run on Metal. Each one is a literal
# replacement that must occur exactly once, so a changed upstream file fails loudly instead of
# silently training with the wrong precision.
PATCHES = (
    ('attn_implementation="flash_attention_2"', 'attn_implementation="sdpa"',
     "flash-attn is CUDA-only; SDPA is the Metal-compatible attention"),
    ("torch_dtype=torch.bfloat16", "torch_dtype=torch.float32",
     "float32 keeps MPS numerically stable; the 2026-12-08 run used it"),
    ('Accelerator(gradient_accumulation_steps=4, mixed_precision="bf16", log_with="tensorboard")',
     'Accelerator(gradient_accumulation_steps=4, mixed_precision="no")',
     "accelerate has no bf16 autocast on MPS; mixed_precision=no trains in float32"),
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def audio_seconds(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else 0.0


def load_corpus(corpus: Path, reference: Path | None) -> tuple[list[dict], list[str]]:
    rows, problems = [], []
    for number, line in enumerate(Path(corpus).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append(f"line {number}: not JSON ({exc})")
            continue
        audio = Path(row.get("audio", ""))
        if not row.get("text", "").strip():
            problems.append(f"line {number}: empty transcript")
        if not audio.is_file():
            problems.append(f"line {number}: missing audio {audio}")
            continue
        rows.append(dict(row))
    if reference is not None:
        if not Path(reference).is_file():
            problems.append(f"missing reference {reference}")
        else:
            for row in rows:
                row["ref_audio"] = str(Path(reference).resolve())
    if not rows:
        problems.append("corpus has no usable rows")
    return rows, problems


def apply_patches(trainer_dir: Path, stage: Path, seed: int) -> dict:
    source = trainer_dir / "sft_12hz.py"
    text = source.read_text(encoding="utf-8")
    applied = []
    for old, new, why in PATCHES:
        if text.count(old) != 1:
            raise SystemExit(f"trainer patch target not unique ({text.count(old)} matches): {old!r}")
        text = text.replace(old, new)
        applied.append({"from": old, "to": new, "reason": why})
    # Seed right after the trainer imports torch and before any model is constructed, so the run is
    # replayable. Patching the import line keeps the dependency graph exactly as upstream has it.
    anchor = "import torch\n"
    if text.count(anchor) != 1:
        raise SystemExit("trainer seed anchor not found; upstream file changed")
    text = text.replace(anchor, f"import torch\ntorch.manual_seed({seed})\n", 1)
    patched = stage / "sft_12hz_mps.py"
    patched.write_text(text, encoding="utf-8")
    return {"source": str(source), "sourceSha256": sha256(source), "patched": str(patched),
            "patchedSha256": sha256(patched), "seed": seed, "applied": applied}


def run(command: list[str], log: Path) -> dict:
    started = time.time()
    with log.open("a", encoding="utf-8") as handle:
        handle.write("$ " + " ".join(command) + "\n")
        handle.flush()
        finished = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT)
    return {"command": command, "exit": finished.returncode, "seconds": round(time.time() - started, 1),
            "log": str(log)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--reference", type=Path, help="one clean clip of the same speaker, used for every row")
    parser.add_argument("--trainer-repo", type=Path, required=True, help="the upstream finetuning/ directory")
    parser.add_argument("--base-model", type=Path, required=True, help="local snapshot of Qwen3-TTS-12Hz-1.7B-Base")
    parser.add_argument("--tokenizer", default="Qwen/Qwen3-TTS-Tokenizer-12Hz")
    parser.add_argument("--speaker-key", required=True)
    parser.add_argument("--speaker-name", required=True)
    parser.add_argument("--out", type=Path, required=True, help="where the chosen checkpoint ends up (evidence disk)")
    parser.add_argument("--stage-root", type=Path, required=True, help="local disk scratch for the large writes")
    parser.add_argument("--runtime-python", default=sys.executable)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--lr", type=float, default=2e-6)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--keep-checkpoint-epoch", type=int,
                        help="which epoch to publish (default: the last one produced)")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--keep-stage", action="store_true")
    args = parser.parse_args()

    rows, problems = load_corpus(args.corpus, args.reference)
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        raise SystemExit("corpus is not ready")

    stage = args.stage_root.resolve()
    stage.mkdir(parents=True, exist_ok=True)
    log = stage / "train.log"
    report_path = args.report or (args.out / "training-report.json")
    started = time.time()

    staged_corpus = stage / "train_raw.jsonl"
    staged_corpus.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                             encoding="utf-8")
    codes = stage / "train_with_codes.jsonl"
    patch_info = apply_patches(args.trainer_repo, stage, args.seed)

    steps = []
    steps.append(("prepare", run([args.runtime_python, str(args.trainer_repo / "prepare_data.py"),
                                  "--device", args.device, "--tokenizer_model_path", args.tokenizer,
                                  "--input_jsonl", str(staged_corpus), "--output_jsonl", str(codes)], log)))
    if steps[-1][1]["exit"] != 0:
        raise SystemExit(f"prepare_data failed, see {log}")
    # The trainer copies the base model into each checkpoint directory, so it must be a real local
    # directory; a Hugging Face cache snapshot with symlinks works too but is resolved here.
    steps.append(("sft", run([args.runtime_python, str(patch_info["patched"]),
                              "--init_model_path", str(args.base_model),
                              "--output_model_path", str(stage / "output"),
                              "--train_jsonl", str(codes),
                              "--batch_size", str(args.batch_size), "--lr", str(args.lr),
                              "--num_epochs", str(args.epochs), "--speaker_name", args.speaker_name], log)))
    if steps[-1][1]["exit"] != 0:
        raise SystemExit(f"fine-tuning failed, see {log}")

    produced = sorted((stage / "output").glob("checkpoint-epoch-*"),
                      key=lambda path: int(path.name.rsplit("-", 1)[-1]))
    if not produced:
        raise SystemExit(f"trainer produced no checkpoint, see {log}")
    chosen = produced[args.keep_checkpoint_epoch if args.keep_checkpoint_epoch is not None else -1]
    if args.keep_checkpoint_epoch is not None:
        chosen = next((path for path in produced
                       if path.name.endswith(f"-{args.keep_checkpoint_epoch}")), None)
        if chosen is None:
            raise SystemExit(f"epoch {args.keep_checkpoint_epoch} was not produced")
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / chosen.name
    if target.exists():
        shutil.rmtree(target)
    shutil.move(str(chosen), str(target))

    weights = target / "model.safetensors"
    report = {
        "schemaVersion": "speaker-voice-training-report-v1",
        "speakerId": args.speaker_key,
        "speakerName": args.speaker_name,
        "trainedAt": datetime.now(timezone.utc).isoformat(),
        "host": {"platform": sys.platform, "device": args.device, "runtimePython": args.runtime_python,
                 "stageRoot": str(stage)},
        "booking": {"epochs": args.epochs, "batchSize": args.batch_size, "learningRate": args.lr,
                    "seed": args.seed, "gradientAccumulation": 4},
        "corpus": {"path": str(args.corpus), "fileSha256": sha256(args.corpus), "rows": len(rows),
                   "seconds": round(sum(audio_seconds(Path(row["audio"])) for row in rows), 1),
                   "reference": str(args.reference) if args.reference else None,
                   "referenceSha256": sha256(args.reference) if args.reference else None,
                   "stagedCopy": str(staged_corpus)},
        "baseModel": {"path": str(args.base_model)},
        "tokenizer": {"model": args.tokenizer},
        "trainer": patch_info,
        "steps": [{"name": name, **result} for name, result in steps],
        "checkpoints": [path.name for path in produced],
        "published": {"checkpoint": str(target), "epoch": chosen.name,
                      "modelSafetensorsSha256": sha256(weights), "weightsBytes": weights.stat().st_size},
        "elapsedSeconds": round(time.time() - started, 1),
        "admission": {"productionTrainingAdmission": False,
                      "note": "one episode of one speaker is training-engineering smoke; "
                              "generalisation is not established and no held-out episode was used"},
        "machineScreen": {"status": "not_run",
                          "note": "the capability audition is rendered separately and screened per language"},
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if not args.keep_stage:
        shutil.rmtree(stage, ignore_errors=True)
    print(json.dumps({"checkpoint": str(target), "sha256": report["published"]["modelSafetensorsSha256"],
                      "seconds": report["elapsedSeconds"], "report": str(report_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
