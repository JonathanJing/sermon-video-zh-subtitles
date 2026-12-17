#!/usr/bin/env python3
"""Force-align the text of a whisper-shaped raw file before the English review.

The input's segments give the text and the rough windows; this script aligns those exact
segments with an aligner adapter and writes the same raw shape whose ``words`` are the aligned
times. ``l1_anchor.py build`` then builds the sentence table the reviewer sees; the
English-table approval therefore covers the aligned timing as well. Three inputs use it:

  raw-text-base.json  the gpt-transcribe text (l1_anchor.py base), the weekly default
  realign-raw.json    a revised table's own text after the reviewer edited it (l1_anchor.py realign-raw)
  raw-whisper.json    the whisper-1 timing pass (the older WhisperX timeline backend)

--aligner names the adapter: ``cohere`` (tools/ops/cohere_align_runtime.py) or ``whisperx``
(tools/ops/whisperx_align_runtime.py); both read and write the same request/result schema.

Text is never rewritten. The segment text is the alignment reference; a chunk whose aligned
token sequence differs from it stops the run. Each chunk is aligned together with the segment
before and after it (context) and only its own words are kept, so a word at a chunk edge is not
pinned to the input's rough segment boundary. The isolated runtime is passed explicitly; this
script only uses the standard library.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "production" / "src"))
from tongxing_production.source.legacy_timeline_guard import RESUME, gemini_audio, gemini_destination  # noqa: E402

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)?", re.I)
TIMING_QUALITY = {"whisperx": "whisperx_wav2vec2_forced_alignment", "cohere": "cohere_transcribe2_forced_alignment"}
REQUEST_SCHEMA = "sermon-whisperx-alignment-request-v1"
RESULT_SCHEMA = "sermon-whisperx-alignment-result-v1"


class AlignmentError(RuntimeError):
    pass


def normalized_tokens(text: str) -> list[str]:
    return [token.lower().replace("’", "'") for token in TOKEN_RE.findall(text or "")]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def usable_segments(segments: list[dict]) -> list[dict]:
    return [segment for segment in segments
            if str(segment.get("text", "")).strip()
            and normalized_tokens(str(segment.get("text", "")))
            and math.isfinite(float(segment.get("start", -1)))
            and math.isfinite(float(segment.get("end", -1)))
            and float(segment["end"]) > float(segment["start"])]


def _text(segment: dict) -> str:
    return " ".join(str(segment["text"]).split())


def build_chunks(segments: list[dict], *, target_seconds: float = 18.0,
                 max_seconds: float = 24.0, gap_seconds: float = 1.0) -> list[dict]:
    """Group consecutive usable segments into chunks (the core each alignment pass keeps)."""
    usable = usable_segments(segments)
    if not usable:
        raise AlignmentError("no usable segments to align")
    chunks: list[dict] = []
    current: list[int] = []

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = " ".join(_text(usable[index]) for index in current)
        chunks.append({
            "id": f"c{len(chunks):04d}",
            "start": round(float(usable[current[0]]["start"]), 6),
            "end": round(float(usable[current[-1]]["end"]), 6),
            "text": text,
            "tokenCount": len(normalized_tokens(text)),
            "segments": list(current),
        })
        current = []

    for index, segment in enumerate(usable):
        if current:
            gap = float(segment["start"]) - float(usable[current[-1]]["end"])
            if gap >= gap_seconds:
                flush()
        current.append(index)
        span = float(usable[current[-1]]["end"]) - float(usable[current[0]]["start"])
        if span >= target_seconds or span >= max_seconds or len(current) >= 12:
            flush()
    flush()
    if not chunks:
        raise AlignmentError("no alignment chunks")
    return chunks


def _gap(segments: list[dict], index: int, neighbour: int) -> float:
    if neighbour < index:
        return float(segments[index]["start"]) - float(segments[neighbour]["end"])
    return float(segments[neighbour]["start"]) - float(segments[index]["end"])


def _side(segments: list[dict], edge: int, step: int, count: int, max_gap: float) -> list[int]:
    picked, current = [], edge
    while len(picked) < count:
        neighbour = current + step
        if not 0 <= neighbour < len(segments) or _gap(segments, current, neighbour) > max_gap:
            break
        picked.append(neighbour)
        current = neighbour
    return sorted(picked)


def _pad(segments: list[dict], index: int, step: int, pad: float) -> float:
    neighbour = index + step
    if 0 <= neighbour < len(segments):
        return min(pad, max(0.0, _gap(segments, index, neighbour)) / 2)
    return pad


def add_context(chunks: list[dict], segments: list[dict], *, duration: float, context_segments: int = 1,
                pad_seconds: float = 1.0, max_gap_seconds: float = 3.0) -> list[dict]:
    """Widen each chunk's window with its neighbouring segments so no kept word is pinned to the input's times.

    Same rule as the production timeline producer (source.whisperx_timeline.add_context): up to
    ``context_segments`` neighbours on each side unless whisper-1 puts more than
    ``max_gap_seconds`` between them, then ``pad_seconds`` beyond the outermost segment, never
    past half the gap to the next one. Only the core words' times are kept.
    """
    usable = usable_segments(segments)
    widened = []
    for chunk in chunks:
        first, last = chunk["segments"][0], chunk["segments"][-1]
        before = _side(usable, first, -1, context_segments, max_gap_seconds)
        after = _side(usable, last, 1, context_segments, max_gap_seconds)
        outer_first = before[0] if before else first
        outer_last = after[-1] if after else last
        start = max(0.0, float(usable[outer_first]["start"]) - _pad(usable, outer_first, -1, pad_seconds))
        end = min(duration, float(usable[outer_last]["end"]) + _pad(usable, outer_last, 1, pad_seconds))
        if end <= start:
            raise AlignmentError(f"{chunk['id']}: empty alignment window")
        text_before = " ".join(_text(usable[index]) for index in before)
        text_after = " ".join(_text(usable[index]) for index in after)
        widened.append({
            **chunk,
            "window": {"start": round(start, 6), "end": round(end, 6)},
            "alignText": " ".join(part for part in (text_before, chunk["text"], text_after) if part),
            "tokensBefore": len(normalized_tokens(text_before)),
            "tokensAfter": len(normalized_tokens(text_after)),
        })
    return widened


def run_adapter(runtime_python: Path, adapter: Path, request: Path, result: Path,
                *, device: str, language: str) -> dict:
    command = [str(runtime_python), str(adapter), "--request", str(request), "--out", str(result),
               "--device", device, "--language", language]
    started = time.monotonic()
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout).strip().splitlines()[-8:])
        raise AlignmentError(f"alignment adapter failed: {tail}")
    payload = json.loads(result.read_text(encoding="utf-8"))
    if payload.get("schemaVersion") != RESULT_SCHEMA:
        raise AlignmentError("unexpected alignment result schema")
    payload["producerElapsedSeconds"] = round(time.monotonic() - started, 3)
    return payload


def _core_words(chunk: dict, aligned: list[dict]) -> list[dict]:
    """The aligned words of the chunk's own segments, by normalized-token position."""
    lo, hi = chunk["tokensBefore"], chunk["tokensBefore"] + chunk["tokenCount"]
    core, seen = [], 0
    for word in aligned:
        count = len(normalized_tokens(str(word.get("text", ""))))
        if lo <= seen and seen + count <= hi and (count or lo <= seen < hi):
            core.append(word)
        elif seen < lo < seen + count or seen < hi < seen + count:
            raise AlignmentError(f"{chunk['id']}: an aligned word straddles the context edge")
        seen += count
    return core


def validate(chunks: list[dict], result: dict, duration: float,
             *, seam_tolerance: float = 0.12) -> tuple[list[dict], list[dict]]:
    by_id = {str(chunk.get("id")): chunk for chunk in result.get("chunks", [])}
    if set(by_id) != {chunk["id"] for chunk in chunks}:
        raise AlignmentError("aligned chunk coverage differs from the request")
    words: list[dict] = []
    seams: list[dict] = []
    for position, chunk in enumerate(chunks):
        payload = by_id[chunk["id"]]
        aligned = payload.get("words")
        if not isinstance(aligned, list) or not aligned:
            raise AlignmentError(f"{chunk['id']}: no aligned words")
        expected = normalized_tokens(chunk.get("alignText", chunk["text"]))
        got = [token for word in aligned for token in normalized_tokens(str(word.get("text", "")))]
        if got != expected:
            first = next(({"position": i, "expected": a, "aligned": b}
                          for i, (a, b) in enumerate(zip(expected, got)) if a != b), None)
            raise AlignmentError(json.dumps({"error": "token_sequence_mismatch", "chunkId": chunk["id"],
                                             "expectedTokens": len(expected), "alignedTokens": len(got),
                                             "firstDifference": first}, ensure_ascii=False))
        core = _core_words(chunk, aligned) if "tokensBefore" in chunk else aligned
        for index, word in enumerate(core):
            text = str(word.get("text", "")).strip()
            start, end = word.get("start"), word.get("end")
            if (not text or isinstance(start, bool) or isinstance(end, bool)
                    or not isinstance(start, (int, float)) or not isinstance(end, (int, float))):
                raise AlignmentError(f"{chunk['id']}: invalid aligned word: {text!r}")
            start, end = float(start), float(end)
            if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= duration + 0.05):
                raise AlignmentError(f"{chunk['id']}: aligned time out of bounds: {text} {start}-{end}")
            if words and start < words[-1]["end"] - 0.001:
                overlap = words[-1]["end"] - start
                middle = round((words[-1]["end"] + start) / 2, 6)
                if index > 0 or position == 0:
                    raise AlignmentError(f"{chunk['id']}: non-monotonic aligned word: {text}")
                if overlap > seam_tolerance or not words[-1]["start"] < middle < end:
                    raise AlignmentError(f"{chunk['id']}: chunks overlap by {overlap:.3f}s at {text!r}")
                words[-1]["end"] = middle
                start = middle
                seams.append({"chunkId": chunk["id"], "word": text, "overlapSeconds": round(overlap, 4),
                              "boundary": middle})
            item = {"text": text, "start": round(start, 6), "end": round(end, 6)}
            score = word.get("score")
            if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score):
                item["score"] = round(float(score), 4)
            words.append(item)
    return words, seams


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raw-whisper", type=Path, required=True,
                        help="whisper-shaped input: raw-text-base.json, realign-raw.json or raw-whisper.json")
    parser.add_argument("--audio", type=Path, required=True, help="16 kHz mono source audio")
    parser.add_argument("--out", type=Path, required=True, help="the aligned raw file (raw-aligned.json, raw-whisperx.json)")
    parser.add_argument("--aligner", choices=sorted(TIMING_QUALITY), default="whisperx",
                        help="which adapter --adapter is; recorded as the timing quality")
    parser.add_argument("--evidence-prefix", default="whisperx",
                        help="names the request/result files written next to --out (<prefix>-request.json)")
    parser.add_argument("--words-out", type=Path, help="words.json (default: next to --out)")
    parser.add_argument("--runtime-python", type=Path, required=True)
    parser.add_argument("--adapter", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--language", default="en")
    parser.add_argument("--target-seconds", type=float, default=18.0)
    parser.add_argument("--max-seconds", type=float, default=24.0)
    parser.add_argument("--gap-seconds", type=float, default=1.0)
    parser.add_argument("--context-segments", type=int, default=1,
                        help="neighbouring segments aligned with each chunk on each side and then discarded")
    parser.add_argument("--context-pad-seconds", type=float, default=1.0)
    parser.add_argument("--context-max-gap-seconds", type=float, default=3.0)
    parser.add_argument("--seam-tolerance-seconds", type=float, default=0.12)
    args = parser.parse_args(argv)
    if (gemini_destination(args.out.resolve().parent) or gemini_audio(args.audio)
            or (args.words_out and gemini_destination(args.words_out.resolve().parent))):
        raise SystemExit(RESUME)

    raw = json.loads(args.raw_whisper.read_text(encoding="utf-8"))
    duration = float(raw.get("duration") or 0.0)
    if duration <= 0:
        raise SystemExit("raw-whisper has no positive duration")
    chunks = build_chunks(raw.get("segments", []), target_seconds=args.target_seconds,
                          max_seconds=args.max_seconds, gap_seconds=args.gap_seconds)
    window_policy = {"contextSegments": args.context_segments, "contextPadSeconds": args.context_pad_seconds,
                     "contextMaxGapSeconds": args.context_max_gap_seconds,
                     "seamToleranceSeconds": args.seam_tolerance_seconds}
    chunks = add_context(chunks, raw.get("segments", []), duration=duration,
                         context_segments=args.context_segments, pad_seconds=args.context_pad_seconds,
                         max_gap_seconds=args.context_max_gap_seconds)
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    request = {
        "schemaVersion": REQUEST_SCHEMA,
        "audio": str(args.audio.resolve()),
        "language": args.language,
        "device": args.device,
        "chunks": [{"id": chunk["id"], "start": chunk["window"]["start"], "end": chunk["window"]["end"],
                    "text": chunk["alignText"], "tokenCount": len(normalized_tokens(chunk["alignText"])),
                    "core": {"start": chunk["start"], "end": chunk["end"], "tokenCount": chunk["tokenCount"]},
                    "context": {"tokensBefore": chunk["tokensBefore"], "tokensAfter": chunk["tokensAfter"]}}
                   for chunk in chunks],
        "alignmentWindow": window_policy,
    }
    request_path = out.parent / f"{args.evidence_prefix}-request.json"
    result_path = out.parent / f"{args.evidence_prefix}-result.json"
    write_json(request_path, request)
    # Do not resolve the runtime symlink: resolving a venv's bin/python escapes
    # the venv and loses its site-packages (WhisperX/torch/numpy).
    result = run_adapter(Path(args.runtime_python), args.adapter.resolve(), request_path, result_path,
                         device=args.device, language=args.language)
    words, seams = validate(chunks, result, duration, seam_tolerance=args.seam_tolerance_seconds)
    alignment = {
        **(result.get("model") or {}),
        "aligner": args.aligner,
        "adapterSha256": sha256_file(args.adapter.resolve()),
        "requestSha256": sha256_file(request_path),
        "resultSha256": sha256_file(result_path),
        "audioSha256": sha256_file(args.audio.resolve()),
        "runtimePython": str(args.runtime_python),
        "device": args.device,
        "language": args.language,
        "chunkCount": len(chunks),
        "alignmentWindow": window_policy,
        "seamsResolved": seams,
        "elapsedSeconds": result.get("elapsedSeconds"),
        "producerElapsedSeconds": result.get("producerElapsedSeconds"),
    }
    aligned = {
        **raw,
        "words": [{"word": word["text"], "start": word["start"], "end": word["end"],
                   **({"score": word["score"]} if "score" in word else {})} for word in words],
        "timingQuality": TIMING_QUALITY[args.aligner],
        "alignment": alignment,
        # raw-whisperx.json readers find the WhisperX identity under its old key
        **({"whisperx": alignment} if args.aligner == "whisperx" else {}),
    }
    write_json(out, aligned)
    words_path = args.words_out or (out.parent / "words.json")
    write_json(words_path, [{"text": word["text"], "start": word["start"], "end": word["end"]} for word in words])
    print(json.dumps({"out": str(out), "words": str(words_path), "chunks": len(chunks),
                      "wordCount": len(words), "seamsResolved": len(seams),
                      "elapsedSeconds": result.get("elapsedSeconds")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
