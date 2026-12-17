#!/usr/bin/env python3
"""Cohere Transcribe 2 ASR runtime: coarse word timeline for Layer 1.

This is the first pass of the podcast Layer 1 path. It transcribes the media
(optionally a window) and writes word-level times in the shape
build_anchor_manifest.py consumes, replacing the paid OpenAI whisper-1 pass.

The text it returns is NOT the approved English: the approved text still comes
from gpt-transcribe plus human review. Only the coarse timing and the word
boundaries are used; the final timeline is the forced-alignment pass
(source.whisperx_timeline --aligner cohere) on the approved text.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import tempfile
import time

MODEL = "CohereLabs/cohere-transcribe-2.0"
SCHEMA = "sermon-cohere-asr-v1"


def version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(path)


def extract_window(media: Path, start: float, end: float, target: Path) -> None:
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-y",
        "-ss", f"{start:.6f}", "-t", f"{max(0.001, end - start):.6f}",
        "-i", str(media), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(target),
    ], check=True)


def read_window(path: Path, start: float, end: float, rate: int = 16000):
    import soundfile as sf
    with sf.SoundFile(str(path)) as handle:
        handle.seek(int(round(start * rate)))
        frames = int(round((end - start) * rate))
        data = handle.read(max(0, frames), dtype="float32", always_2d=True)
    return data.mean(axis=1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", type=Path, help="source media (mp4/mp3/wav)")
    parser.add_argument("--audio", type=Path, help="already-extracted 16 kHz mono WAV")
    parser.add_argument("--window-start", type=float, default=0.0)
    parser.add_argument("--window-end", type=float, default=None)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--device", default="mps")
    parser.add_argument("--dtype", default="float32")
    parser.add_argument("--language", default="en")
    parser.add_argument("--segments", type=float, default=240.0, help="decode chunk seconds")
    parser.add_argument("--transcript-mode", default="verbatim", choices=("verbatim", "clean"))
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()

    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    if args.self_check:
        print(json.dumps({"ok": True, "model": MODEL, "transformersVersion": version("transformers"),
                          "torchVersion": version("torch")}, ensure_ascii=False))
        return 0

    if not args.out:
        raise SystemExit("--out is required")
    if not args.audio and not args.media:
        raise SystemExit("one of --media or --audio is required")
    temporary = None
    if args.audio:
        audio_path = args.audio.resolve()
        duration = __import__("soundfile").info(str(audio_path)).duration
    else:
        media = args.media.resolve()
        if not media.is_file():
            raise SystemExit(f"media not found: {media}")
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(media)], capture_output=True, text=True, check=True)
        duration = float(probe.stdout.strip())
        temporary = Path(tempfile.mkdtemp(prefix="cohere-asr-"))
        audio_path = temporary / "window.wav"
        extract_window(media, args.window_start, args.window_end or duration, audio_path)
        duration = args.window_end or duration
    origin = args.window_start if not args.audio else 0.0
    start = origin
    end = args.window_end or duration

    device = args.device
    if device == "mps" and not torch.backends.mps.is_available():
        device = "cpu"
    dtype = getattr(torch, args.dtype)
    processor = AutoProcessor.from_pretrained(MODEL)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(MODEL, dtype=dtype)
    model.to(device).eval()

    began = time.monotonic()
    spans = []
    cursor = start
    while cursor < end - 0.01:
        stop = min(cursor + args.segments, end)
        audio = read_window(audio_path, cursor - origin, stop - origin)
        inputs = processor.apply_transcription_request(
            audio, language=args.language, transcript_mode=args.transcript_mode)
        inputs = inputs.to(device, dtype=dtype)
        with torch.inference_mode():
            outputs = model.generate(**inputs, return_alignment_logits=True)
            transcripts = processor.decode(outputs.sequences, skip_special_tokens=True)
            timestamps = processor.align_word_timestamps(
                transcripts, outputs.alignment_logits, inputs["attention_mask"],
                language=args.language, audio_chunk_index=inputs["audio_chunk_index"])
        text = " ".join(transcripts) if isinstance(transcripts, (list, tuple)) else str(transcripts)
        payload = timestamps[0] if isinstance(timestamps, list) else timestamps
        words = [{"word": str(chunk["text"]).strip(),
                  "start": round(float(chunk["timestamp"][0]) + cursor, 6),
                  "end": round(float(chunk["timestamp"][1]) + cursor, 6)}
                 for chunk in payload.get("chunks", []) if str(chunk.get("text", "")).strip()]
        spans.append({"start": cursor, "end": stop, "text": text, "words": words})
        cursor = stop

    words = [word for span in spans for word in span["words"]]
    payload = {
        "schemaVersion": SCHEMA,
        "model": {"name": "cohere-transcribe-2.0", "modelId": MODEL,
                  "transformersVersion": version("transformers"),
                  "torchVersion": version("torch"), "dtype": args.dtype, "device": device},
        "source": {"audio": str(audio_path), "media": str(args.media) if args.media else None,
                   "mediaSha256": sha256_file(args.media) if args.media else None,
                   "windowStart": start, "windowEnd": end,
                   "transcriptMode": args.transcript_mode, "language": args.language},
        "elapsedSeconds": round(time.monotonic() - began, 3),
        "text": " ".join(span["text"] for span in spans),
        "spans": spans,
        "words": words,
    }
    write_json(args.out, payload)
    if temporary is not None:
        (temporary / "window.wav").unlink(missing_ok=True)
        temporary.rmdir()
    print(json.dumps({"out": str(args.out), "words": len(words), "spans": len(spans),
                      "elapsedSeconds": payload["elapsedSeconds"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
