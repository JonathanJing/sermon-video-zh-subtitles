#!/usr/bin/env python3
"""Repair one sentence by re-rendering it on MLX.

2026-12-08: MLX has no batch identity. Every sentence is generated on its own with a
seed derived from its id, so a repair is simply: delete one take and render that id
again. The old batch-window rule (window_for, tts/tts-batches.jsonl) belonged to the
torch renderer that made batch members share an identity; it is gone from this path.

The renderer records per-sentence seeds, so the repaired take is reproducible.

Without --apply this only prints the plan. With --apply it deletes <run>/tts/<id>.wav
and runs tts_mlx.py --only-ids-file for that one id, then prints the commands that
rebuild the track and the review player.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_PYTHON = Path.home() / "tts-runtime" / "mlx" / "venv" / "bin" / "python"


def run_speech_rows(run: Path) -> list[dict]:
    return [json.loads(line) for line in (run / "speech.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--locale")
    parser.add_argument("--voice", action="append", default=[], metavar="SPEAKER_KEY=MLX_CHECKPOINT",
                        help="the converted MLX model for this row's speaker; repeat for several speakers")
    parser.add_argument("--checkpoint", type=Path, help="use this MLX model instead of --voice")
    parser.add_argument("--python", default=str(DEFAULT_PYTHON), help="the MLX runtime python")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--min-available-gib", type=float, default=8.0)
    parser.add_argument("--apply", action="store_true", help="delete the take and render it again")
    parser.add_argument("--local", action="store_true", help="accepted for old callers; MLX always renders locally")
    parser.add_argument("--single", action="store_true", help="accepted for old callers; every MLX render is single")
    args = parser.parse_args(argv)

    run = args.run.resolve()
    rows = run_speech_rows(run)
    row = next((item for item in rows if item["id"] == args.id), None)
    if row is None:
        raise SystemExit(f"{args.id} is not in {run / 'speech.jsonl'}")
    speaker = row["speaker"]
    voices = {}
    for value in args.voice:
        key, sep, path = value.partition("=")
        if not sep or not key or not path:
            raise SystemExit("--voice must be SPEAKER_KEY=MLX_CHECKPOINT")
        voices[key] = Path(path)
    checkpoint = args.checkpoint or voices.get(speaker)
    if checkpoint is None:
        raise SystemExit(f"missing --voice {speaker}=<mlx checkpoint> or --checkpoint")
    locale = args.locale or (run / "review.json").is_file() and json.loads((run / "review.json").read_text(encoding="utf-8")).get("locale")
    ids_file = run / f"repair-{args.id}.json"
    command = [str(args.python), str(HERE / "tts_mlx.py"), "--speech", str(run / "speech.jsonl"),
               "--checkpoint", str(checkpoint), "--out", str(run / "tts"), "--seed", str(args.seed),
               "--min-available-gib", str(args.min_available_gib), "--only-ids-file", str(ids_file)]
    target = run / "tts" / f"{args.id}.wav"
    plan = {"id": args.id, "speaker": speaker, "checkpoint": str(checkpoint), "locale": locale,
            "mode": "mlx", "seed": args.seed, "wavExists": target.exists(), "command": command}
    print(json.dumps(plan, ensure_ascii=False, indent=1))
    if not args.apply:
        print("\nplan only; rerun with --apply to delete this take and render it again.")
        return 0
    ids_file.write_text(json.dumps([args.id], ensure_ascii=False) + "\n", encoding="utf-8")
    target.unlink(missing_ok=True)
    for stale in ("tts-raw-before-trim", "tts-before-speed"):
        (run / stale / f"{args.id}.wav").unlink(missing_ok=True)
    print("running:", " ".join(command), file=sys.stderr)
    subprocess.run(command, check=True)
    print(json.dumps({"repaired": args.id, "mode": "mlx", "next": [
        f"python3 experiments/sentence-first-agent/finish_run.py --run {run}"
        + (f" --locale {locale}" if locale else ""),
        f"open {run.parent / 'review' / 'review-player.html'}"],
        "note": "the renderer wrote tts/tts-mlx-manifest.json and a tts-log.jsonl row for this id"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
