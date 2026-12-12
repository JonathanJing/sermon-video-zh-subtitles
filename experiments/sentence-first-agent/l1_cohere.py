#!/usr/bin/env python3
"""Local Cohere timing pass for the weekly pipeline.

This replaces the paid whisper-1 timing pass: it transcribes the source audio
with Cohere Transcribe 2 on the local machine and writes a whisper-1-shaped
``raw-cohere.json`` (``text``, ``words``, ``segments``). The English text comes
from the gpt-transcribe pass plus human review: ``l1_anchor.py base`` places that
text on these word times to build the alignment windows, and Cohere's own reading
is the per-sentence cross-check. ``l1_transcribe.py --reference-raw`` cuts the
paid text chunks at these segments.

The isolated Cohere runtime is passed explicitly; this script uses the standard
library only and shells out to ``tools/ops/cohere_asr_runtime.py``.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "production" / "src"))
from tongxing_production.source.legacy_timeline_guard import RESUME, gemini_audio, gemini_destination  # noqa: E402

SCHEMA = "sermon-cohere-timing-v1"
ROOT = Path(__file__).resolve().parents[2]
ASR_TOOL = ROOT / "tools" / "ops" / "cohere_asr_runtime.py"


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(path)


def group_segments(words: list[dict], *, max_seconds: float = 30.0,
                   gap_seconds: float = 1.2) -> list[dict]:
    """Bucket words into whisper-1-shaped segments (text is the words themselves)."""
    segments: list[dict] = []
    current: list[dict] = []
    for word in words:
        start, end = float(word["start"]), float(word["end"])
        if current:
            gap = start - float(current[-1]["end"])
            span = end - float(current[0]["start"])
            if gap > gap_seconds or span > max_seconds:
                segments.append(_segment(current))
                current = []
        current.append(word)
    if current:
        segments.append(_segment(current))
    return segments


def _segment(words: list[dict]) -> dict:
    return {"start": round(float(words[0]["start"]), 3),
            "end": round(float(words[-1]["end"]), 3),
            "text": " ".join(str(word["word"]).strip() for word in words if str(word["word"]).strip())}


def raw_from_tool(payload: dict, *, max_seconds: float, gap_seconds: float) -> dict:
    if payload.get("schemaVersion") != "sermon-cohere-asr-v1":
        raise SystemExit("unexpected Cohere ASR schema")
    words = [{"word": str(word["word"]).strip(), "start": float(word["start"]),
              "end": float(word["end"])}
             for word in payload.get("words", []) if str(word.get("word", "")).strip()]
    if not words:
        raise SystemExit("Cohere ASR returned no words")
    previous = 0.0
    for word in words:
        if not (math.isfinite(word["start"]) and math.isfinite(word["end"])
                and 0 <= word["start"] < word["end"]):
            raise SystemExit(f"invalid Cohere word time: {word}")
        if word["start"] < previous - 0.001:
            raise SystemExit(f"non-monotonic Cohere word time: {word}")
        previous = word["end"]
    return {
        "schemaVersion": SCHEMA,
        "text": str(payload.get("text", "")).strip(),
        "words": words,
        "segments": group_segments(words, max_seconds=max_seconds, gap_seconds=gap_seconds),
        "model": payload.get("model") or {},
        "source": payload.get("source") or {},
        "elapsedSeconds": payload.get("elapsedSeconds"),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--audio", type=Path, required=True, help="16 kHz mono source audio")
    parser.add_argument("--out", type=Path, required=True, help="raw-cohere.json")
    parser.add_argument("--words-out", type=Path, help="words.json (default: none)")
    parser.add_argument("--runtime-python", type=Path, required=True,
                        help="isolated Python with transformers + torch")
    parser.add_argument("--device", default="mps")
    parser.add_argument("--language", default="en")
    parser.add_argument("--segments-seconds", type=float, default=30.0)
    parser.add_argument("--gap-seconds", type=float, default=1.2)
    args = parser.parse_args(argv)
    if (gemini_destination(args.out.resolve().parent) or gemini_audio(args.audio)
            or (args.words_out and gemini_destination(args.words_out.resolve().parent))):
        raise SystemExit(RESUME)

    if not args.audio.is_file():
        raise SystemExit(f"audio not found: {args.audio}")
    if not ASR_TOOL.is_file():
        raise SystemExit(f"ASR tool not found: {ASR_TOOL}")
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.parent / "cohere-asr.json"
    command = [str(args.runtime_python), str(ASR_TOOL), "--audio", str(args.audio.resolve()),
               "--out", str(temporary), "--device", args.device, "--language", args.language]
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout).strip().splitlines()[-8:])
        raise SystemExit(f"Cohere ASR failed: {tail}")
    payload = json.loads(temporary.read_text(encoding="utf-8"))
    raw = raw_from_tool(payload, max_seconds=args.segments_seconds, gap_seconds=args.gap_seconds)
    write_json(out, raw)
    if args.words_out:
        write_json(args.words_out, [{"text": word["word"], "start": word["start"],
                                     "end": word["end"]} for word in raw["words"]])
    print(json.dumps({"out": str(out), "words": len(raw["words"]),
                      "segments": len(raw["segments"]),
                      "elapsedSeconds": raw.get("elapsedSeconds")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
