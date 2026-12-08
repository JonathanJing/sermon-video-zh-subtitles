#!/usr/bin/env python3
"""Forced-align the approved English units with Cohere Transcribe 2.

Each unit is aligned in its own padded window, mirroring the WhisperX
chunk-exact procedure, so both arms see the same audio windows.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--model", default="CohereLabs/cohere-transcribe-2.0")
    parser.add_argument("--device", default="mps")
    parser.add_argument("--dtype", default="float32")
    parser.add_argument("--pad", type=float, default=0.35)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    device = torch.device("mps") if args.device == "mps" and torch.backends.mps.is_available() else torch.device("cpu")
    dtype = getattr(torch, args.dtype)
    processor = AutoProcessor.from_pretrained(args.model)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(args.model, dtype=dtype)
    model.to(device).eval()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    units = manifest["sourceUnits"]
    if args.limit:
        units = units[: args.limit]

    info = sf.info(str(args.audio))
    sr, duration = info.samplerate, info.duration
    handle = sf.SoundFile(str(args.audio))

    out_units = []
    started = time.monotonic()
    unaligned_total = 0
    for index, unit in enumerate(units):
        start = max(0.0, float(unit["start"]) - args.pad)
        end = min(duration, float(unit["end"]) + args.pad)
        handle.seek(int(round(start * sr)))
        audio = handle.read(int(round((end - start) * sr)), dtype="float32", always_2d=True).mean(axis=1)

        inputs = processor.apply_transcription_request(audio, language="en")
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
                unit["english"],
                alignment_logits,
                inputs["attention_mask"],
                language="en",
                audio_chunk_index=inputs["audio_chunk_index"],
            )
        payload = aligned[0] if isinstance(aligned, list) else aligned
        words = []
        for chunk in payload.get("chunks", []):
            words.append({
                "text": chunk["text"],
                "start": round(float(chunk["timestamp"][0]) + start, 4),
                "end": round(float(chunk["timestamp"][1]) + start, 4),
            })
        unaligned = payload.get("unaligned_words", []) or []
        unaligned_total += len(unaligned)
        out_units.append({
            "sourceUnitId": unit["sourceUnitId"],
            "window": [round(start, 3), round(end, 3)],
            "english": unit["english"],
            "words": words,
            "unalignedWords": [str(item) for item in unaligned][:8],
            "unalignedCount": len(unaligned),
        })
        if index % 50 == 0:
            print(json.dumps({"unit": unit["sourceUnitId"], "index": index,
                              "elapsed": round(time.monotonic() - started, 1)}), flush=True)

    payload_out = {
        "model": args.model,
        "device": str(device),
        "dtype": args.dtype,
        "pad": args.pad,
        "audio": str(args.audio.resolve()),
        "manifest": str(args.manifest.resolve()),
        "units": len(out_units),
        "words": sum(len(u["words"]) for u in out_units),
        "unalignedWords": unaligned_total,
        "elapsedSeconds": round(time.monotonic() - started, 3),
        "results": out_units,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload_out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: payload_out[k] for k in ("units", "words", "unalignedWords", "elapsedSeconds")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
