#!/usr/bin/env python3
"""Cohere Transcribe 2 forced-alignment runtime adapter for the Layer 1 producer.

Executed by an isolated Python that has transformers (main branch) and torch.
It receives one JSON request, aligns each frozen text chunk against its audio
window, and writes one JSON result in the same schema the WhisperX adapter
emits, so the producer and its rules stay aligner-agnostic.

Request schema:  sermon-whisperx-alignment-request-v1
Result schema:   sermon-whisperx-alignment-result-v1

A chunk that carries ``context`` (the producer's context windows) already has its
window padded and its text widened with the neighbouring units: it is aligned over
exactly that window, every word of the text comes back, and the producer keeps the
core words. Such chunks overlap, so the cross-chunk monotonic pass below is only for
legacy chunks without context; for context chunks the producer resolves the seam
(midpoint for a few frames, otherwise it fails) and records it.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import re
import time

TOKEN_RE = re.compile("[a-z0-9]+(?:['" + "\u2019" + "][a-z0-9]+)?", re.I)
REQUEST_SCHEMA = "sermon-whisperx-alignment-request-v1"
RESULT_SCHEMA = "sermon-whisperx-alignment-result-v1"
DEFAULT_MODEL = "CohereLabs/cohere-transcribe-2.0"


def normalized_tokens(text: str) -> list[str]:
    return [token.lower().replace("\u2019", "'") for token in TOKEN_RE.findall(text or "")]


def version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(path)


def load_audio(path: Path, start: float, end: float):
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(str(path)) as handle:
        rate = handle.samplerate
        handle.seek(int(round(start * rate)))
        frames = int(round((end - start) * rate))
        data = handle.read(max(0, frames), dtype="float32", always_2d=True)
    return data.mean(axis=1), rate


def audio_window(chunk: dict, pad: float, audio_duration: float) -> tuple[float, float]:
    """The audio a chunk is aligned over: the producer's window as given for a context
    chunk, the chunk span plus ``pad`` for a legacy chunk."""
    start, end = float(chunk["start"]), float(chunk["end"])
    pad = 0.0 if chunk.get("context") is not None else pad
    return max(0.0, start - pad), min(audio_duration, end + pad)


def push_legacy_chunks_forward(chunks: list[dict], out_chunks: list[dict], audio_duration: float) -> None:
    """Make legacy (context-free) chunks one monotonic, positive stream inside the audio.

    Chunk-local clamping can leave a tail word with no room at a chunk edge; this pushes
    the stream forward, bounded by those edge cases. Context chunks overlap on purpose:
    they are left untouched and the producer resolves their seams and records them.
    """
    legacy = {str(chunk["id"]) for chunk in chunks if chunk.get("context") is None}
    cursor_time = 0.0
    for chunk in out_chunks:
        if chunk["id"] not in legacy:
            continue
        for word in chunk["words"]:
            start = max(float(word["start"]), cursor_time)
            end = max(float(word["end"]), start + 0.001)
            end = min(end, audio_duration)
            if end <= start:
                start = max(0.0, end - 0.001)
            word["start"] = round(start, 6)
            word["end"] = round(end, 6)
            cursor_time = end


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--language", default="en")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--dtype", default="float32")
    parser.add_argument("--pad", type=float, default=0.35)
    parser.add_argument("--weights-sha256", default="",
                        help="pre-computed sha256 of the weight file (skips the hash pass)")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()

    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    if args.self_check:
        print(json.dumps({"ok": True, "model": {
            "name": "cohere-transcribe-2.0", "modelId": args.model,
            "transformersVersion": version("transformers"),
            "torchVersion": version("torch"),
        }}, ensure_ascii=False))
        return 0

    request = json.loads(args.request.read_text(encoding="utf-8"))
    if request.get("schemaVersion") != REQUEST_SCHEMA:
        raise SystemExit(f"unexpected request schema: {request.get('schemaVersion')}")
    chunks = request.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        raise SystemExit("request has no chunks")
    audio_path = Path(request["audio"])
    if not audio_path.is_file():
        raise SystemExit(f"audio not found: {audio_path}")

    device = args.device
    if device == "mps" and not torch.backends.mps.is_available():
        device = "cpu"
    dtype = getattr(torch, args.dtype)
    processor = AutoProcessor.from_pretrained(args.model)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(args.model, dtype=dtype)
    model.to(device).eval()

    weights_path = None
    weights_sha = args.weights_sha256
    if not weights_sha:
        candidates = list((Path.home() / ".cache" / "huggingface" / "hub").glob(
            "models--CohereLabs--cohere-transcribe-2.0/snapshots/*/model.safetensors"))
        if candidates:
            target = candidates[0].resolve()
            weights_sha = sha256_file(target)
            weights_path = target

    audio_info = __import__("soundfile").info(str(audio_path))
    audio_duration = float(audio_info.duration)
    started = time.monotonic()
    out_chunks = []
    attempts: dict[str, int] = {}
    edge_squeezed = 0
    for position, chunk in enumerate(chunks):
        chunk_id = str(chunk["id"])
        start, end = float(chunk["start"]), float(chunk["end"])
        following = chunks[position + 1]["start"] if position + 1 < len(chunks) else audio_duration
        limit_end = max(end, min(float(following), audio_duration))
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            raise SystemExit(f"{chunk_id}: invalid chunk span {start}-{end}")
        text = str(chunk.get("text", ""))
        expected = normalized_tokens(text)
        if not expected:
            raise SystemExit(f"{chunk_id}: empty text")
        window_start, window_end = audio_window(chunk, args.pad, audio_duration)
        audio, rate = load_audio(audio_path, window_start, window_end)
        inputs = processor.apply_transcription_request(audio, language=args.language)
        inputs = inputs.to(device, dtype=dtype)
        with torch.inference_mode():
            encoder_outputs = model.model.encoder(
                inputs["input_features"],
                attention_mask=inputs["attention_mask"],
                output_hidden_states=True,
            )
            alignment_logits = model.get_alignment_logits(
                encoder_outputs, inputs["input_features"], inputs["attention_mask"]
            )
            aligned = processor.align_word_timestamps(
                text, alignment_logits, inputs["attention_mask"],
                language=args.language, audio_chunk_index=inputs["audio_chunk_index"],
            )
        payload = aligned[0] if isinstance(aligned, list) else aligned
        flat = []
        for piece in payload.get("chunks", []):
            tokens = normalized_tokens(str(piece.get("text", "")))
            if not tokens:
                continue
            piece_start = float(piece["timestamp"][0]) + window_start
            piece_end = float(piece["timestamp"][1]) + window_start
            for token in tokens:
                flat.append((token, piece_start, piece_end))
        got = [token for token, _, _ in flat]
        if got != expected:
            first = next(({"position": index, "expected": a, "aligned": b}
                          for index, (a, b) in enumerate(zip(expected, got)) if a != b), None)
            raise SystemExit(json.dumps({
                "error": "token_sequence_mismatch", "chunkId": chunk_id,
                "expectedTokens": len(expected), "alignedTokens": len(got),
                "firstDifference": first,
            }, ensure_ascii=False))
        # regroup the aligned tokens back onto the chunk's whitespace words, which is
        # the granularity the producer counts and validates
        words = []
        cursor = 0
        for word_text in text.split():
            size = len(normalized_tokens(word_text))
            if size == 0:
                raise SystemExit(f"{chunk_id}: word without tokens: {word_text!r}")
            piece = flat[cursor:cursor + size]
            cursor += size
            words.append({"text": word_text, "start": piece[0][1], "end": piece[-1][2]})
        clamped = []
        minimum = 0.02
        cursor_time = start
        for word in words:
            word_start = max(float(word["start"]), cursor_time, start)
            word_end = max(float(word["end"]), word_start + minimum)
            word_end = min(word_end, limit_end)
            if word_end <= word_start:
                edge_squeezed += 1
                word_end = limit_end
                word_start = max(start, limit_end - minimum)
            clamped.append({"text": word["text"], "start": round(word_start, 6),
                            "end": round(word_end, 6)})
            cursor_time = word_end
        out_chunks.append({"id": chunk_id, "start": start, "end": end, "words": clamped})
        attempts["chunk_exact"] = attempts.get("chunk_exact", 0) + 1
    if edge_squeezed:
        attempts["word_squeezed_at_chunk_edge"] = edge_squeezed

    push_legacy_chunks_forward(chunks, out_chunks, audio_duration)

    payload = {
        "schemaVersion": RESULT_SCHEMA,
        "model": {
            "name": "cohere-transcribe-2.0",
            "modelId": args.model,
            "weightsSha256": weights_sha,
            "weightsFile": str(weights_path) if weights_path else None,
            "transformersVersion": version("transformers"),
            "torchVersion": version("torch"),
            "dtype": args.dtype,
            "device": device,
            "padSeconds": args.pad,
            "padAppliesTo": "chunks without context; context chunks use the producer window as given",
        },
        "audio": str(audio_path),
        "elapsedSeconds": round(time.monotonic() - started, 3),
        "attemptCounts": attempts,
        "chunks": out_chunks,
    }
    write_json(args.out, payload)
    print(json.dumps({"out": str(args.out), "chunks": len(out_chunks),
                      "words": sum(len(chunk["words"]) for chunk in out_chunks),
                      "elapsedSeconds": payload["elapsedSeconds"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
