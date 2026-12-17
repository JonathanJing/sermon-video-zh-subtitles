#!/usr/bin/env python3
"""Run Cohere Transcribe 2 on the episode audio.

Modes:
  smoke  -- one short slice, prints text + first words + real-time factor
  asr    -- segment loop over the whole episode, writes text + word timestamps
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np


def load_audio(path: Path, start: float, end: float, sr: int = 16000) -> np.ndarray:
    import soundfile as sf
    with sf.SoundFile(str(path)) as handle:
        handle.seek(int(round(start * sr)))
        frames = int(round((end - start) * sr))
        data = handle.read(frames, dtype="float32", always_2d=True)
    return data.mean(axis=1)


def pick_device(name: str):
    import torch
    if name == "cpu":
        return torch.device("cpu")
    if name == "mps" and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--model", default="CohereLabs/cohere-transcribe-2.0")
    parser.add_argument("--mode", choices=("smoke", "asr", "fa"), default="smoke")
    parser.add_argument("--device", default="mps")
    parser.add_argument("--dtype", default="float32")
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--end", type=float, default=60.0)
    parser.add_argument("--segments", type=float, default=240.0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--transcript-mode", default="verbatim")
    args = parser.parse_args()

    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    device = pick_device(args.device)
    dtype = getattr(torch, args.dtype)
    started = time.monotonic()
    processor = AutoProcessor.from_pretrained(args.model)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(args.model, dtype=dtype)
    model.to(device)
    model.eval()
    load_seconds = time.monotonic() - started

    duration = float(os.path.getsize(args.audio))  # placeholder, replaced below
    import soundfile as sf
    duration = sf.info(str(args.audio)).duration

    if args.mode == "smoke":
        spans = [(args.start, min(args.end, duration))]
    else:
        spans = []
        cursor = 0.0
        while cursor < duration - 0.01:
            spans.append((cursor, min(cursor + args.segments, duration)))
            cursor += args.segments

    results = []
    audio_seconds = 0.0
    compute_seconds = 0.0
    for span_start, span_end in spans:
        audio = load_audio(args.audio, span_start, span_end)
        audio_seconds += span_end - span_start
        tick = time.monotonic()
        inputs = processor.apply_transcription_request(
            audio, language="en", transcript_mode=args.transcript_mode
        )
        inputs = inputs.to(device, dtype=dtype)
        with torch.inference_mode():
            outputs = model.generate(**inputs, return_alignment_logits=True)
        transcripts = processor.decode(outputs.sequences, skip_special_tokens=True)
        if isinstance(transcripts, (list, tuple)):
            transcripts = " ".join(str(item) for item in transcripts)
        timestamps = processor.align_word_timestamps(
            transcripts,
            outputs.alignment_logits,
            inputs["attention_mask"],
            language="en",
            audio_chunk_index=inputs["audio_chunk_index"],
        )
        elapsed = time.monotonic() - tick
        compute_seconds += elapsed
        entry = {"start": span_start, "end": span_end, "elapsedSeconds": round(elapsed, 3)}
        if args.mode == "smoke":
            entry["text"] = transcripts if isinstance(transcripts, str) else transcripts[0]
            rows = []
            first = timestamps[0] if isinstance(timestamps, list) else timestamps
            for chunk in first.get("chunks", [])[:12]:
                rows.append({"text": chunk["text"],
                             "start": round(float(chunk["timestamp"][0]), 3),
                             "end": round(float(chunk["timestamp"][1]), 3)})
            entry["words"] = rows
            entry["wordCount"] = len(first.get("chunks", []))
        else:
            first = timestamps[0] if isinstance(timestamps, list) else timestamps
            text = transcripts if isinstance(transcripts, str) else transcripts[0]
            words = [{"text": chunk["text"],
                      "start": round(float(chunk["timestamp"][0]) + span_start, 4),
                      "end": round(float(chunk["timestamp"][1]) + span_start, 4)}
                     for chunk in first.get("chunks", [])]
            entry["text"] = text
            entry["words"] = words
            entry["unaligned"] = len(first.get("unaligned_words", []) or [])
        results.append(entry)
        print(json.dumps({k: entry[k] for k in entry if k not in ("words", "text")}),
              flush=True)

    payload = {
        "model": args.model,
        "device": str(device),
        "dtype": args.dtype,
        "transcriptMode": args.transcript_mode,
        "audio": str(args.audio.resolve()),
        "audioSeconds": round(audio_seconds, 3),
        "computeSeconds": round(compute_seconds, 3),
        "rtfx": round(audio_seconds / compute_seconds, 3) if compute_seconds else None,
        "loadSeconds": round(load_seconds, 3),
        "spans": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"rtfx": payload["rtfx"], "audioSeconds": payload["audioSeconds"],
                      "computeSeconds": payload["computeSeconds"], "out": str(args.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
