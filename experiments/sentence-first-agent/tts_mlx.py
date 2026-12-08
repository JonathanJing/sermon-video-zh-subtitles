#!/usr/bin/env python3
"""Render one WAV per sentence with Qwen3-TTS on MLX (sentence-first, streaming).

2026-12-08: the sentence-first line renders with MLX instead of torch. This file is
a new pipeline, not a flag on the old one, because MLX changes the shape of the
work:

- **No batching.** mlx-audio generates one utterance per call, so every sentence is
  synthesized on its own and streamed to disk as the audio arrives. A crash loses
  at most the sentence in flight, never a batch window.
- **Deterministic per-sentence seed.** The seed is derived from (--seed, sentence
  id), not from the loop position, so re-rendering one sentence later reproduces
  the same take. This replaces the old "repair the whole batch window" rule.
- **Streaming write.** Chunks go into <id>.partial.wav and are renamed to
  <id>.wav only when the sentence finishes, so a resumable directory never holds a
  half-written take under the final name.
- **One renderer per host.** render_lock is held for the whole run; the MLX process
  is the only consumer of the GPU on this machine.
- **Identity.** tts-mlx-manifest.json records the checkpoint hash, voice names,
  mlx-audio and mlx versions, streaming interval and the seed rule; every log row
  carries the same identity plus per-sentence wall time, audio seconds and memory.

Measured 2026-12-08 on an M1 Max (8 sentences, converted 8bit checkpoint): 39.04 s
of audio in 15.52 s (2.52x), load 2.07 s, peak 6.59 GB; the torch batch-8 renderer
spent 21.06 s and peaked at 12.25 GB on the same sentences.

The helpers shared with the legacy torch renderer (memory probe, admission, speaker
filter, journal) come from tts_sentences.py, which imports torch only when it runs.
"""
from __future__ import annotations

import argparse
from importlib.metadata import version as package_version
import hashlib
import json
from pathlib import Path
import time
import wave

import render_lock
from tts_sentences import (admission, checkpoint_weights_sha256, filter_by_speaker,
                           gib, journal_render as _journal_torch, mem_available_bytes)

DEFAULT_MIN_AVAILABLE_GIB = 8.0
DEFAULT_ABORT_BELOW_GIB = 3.0

LANGUAGE_CODES = {"zh-Hans": "zh", "zh": "zh", "ko": "ko", "es": "es", "en": "en", "vi": "vi"}


def journal_render(run: Path | None, stage: str, event: str, **fields) -> None:
    """Same journal shape as the torch renderer, but tagged as tts_mlx."""
    if run is None:
        return
    try:
        import run_status
        run_status.mark_event(Path(run), stage, event, source="tts_mlx", **fields)
    except Exception:  # noqa: BLE001 - status is a sidecar, never a gate
        pass


def stable_seed(seed: int, sentence_id: str) -> int:
    """A per-sentence seed that does not depend on render order or batch membership."""
    digest = hashlib.sha256(sentence_id.encode("utf-8")).hexdigest()
    return (int(seed) * 1_000_003 + int(digest[:8], 16)) % (2**31 - 1)


def lang_code(language: str) -> str:
    return LANGUAGE_CODES.get(language, language)


def find_checkpoint(start: Path) -> Path | None:
    """Accept the MLX model directory itself or a folder that holds it."""
    if (start / "model.safetensors").is_file():
        return start
    for candidate in (start / "mlx", start / "converted-8bit", start / "converted-bf16"):
        if (candidate / "model.safetensors").is_file():
            return candidate
    return None


def _import_mlx():
    """One seam for tests: the MLX runtime is not installed in the repository venv."""
    import mlx.core as mx
    return mx


def load_model(checkpoint: Path):
    """Import mlx-audio here, not at module import, so tests never need the runtime."""
    from mlx_audio.tts.utils import load_model as mlx_load_model
    return mlx_load_model(str(checkpoint))


def iter_chunks(model, row: dict, args, voice: str):
    return model.generate(text=row["spokenText"], voice=voice, lang_code=lang_code(row["language"]),
                          temperature=args.temperature, repetition_penalty=args.repetition_penalty,
                          max_tokens=args.max_tokens, stream=True,
                          streaming_interval=args.streaming_interval)


def write_stream(path: Path, chunks, sample_rate: int) -> tuple[float, int, float]:
    """Write streamed chunks to a partial WAV and swap it in only when complete."""
    import numpy as np
    partial = path.with_suffix(".partial.wav")
    frames = 0
    peak = 0.0
    with wave.open(str(partial), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        for result in chunks:
            if getattr(result, "sample_rate", sample_rate) != sample_rate:
                raise SystemExit(f"streaming chunk sample rate {result.sample_rate} != {sample_rate}")
            audio = np.asarray(result.audio, dtype="float32").reshape(-1)
            if audio.size == 0:
                continue
            frames += int(audio.size)
            peak = max(peak, float(np.max(np.abs(audio))))
            pcm = np.clip(audio, -1.0, 1.0)
            handle.writeframes((pcm * 32767).astype("<i2").tobytes())
    partial.replace(path)
    return frames / sample_rate, frames, peak


def memory_fields(mx) -> dict:
    fields = {"memAvailableBytes": mem_available_bytes()}
    try:
        fields["activeBytes"] = int(mx.get_active_memory())
        fields["peakBytes"] = int(mx.get_peak_memory())
        fields["cacheBytes"] = int(mx.get_cache_memory())
    except Exception:  # noqa: BLE001 - a missing counter must not fail a render
        pass
    return fields


def render_one(model, row: dict, args, voice: str, sample_rate: int, out: Path) -> dict:
    """One sentence, one stream, one file. Retried once with the same per-sentence seed."""
    mx = _import_mlx()
    sid = row["id"]
    target = out / (sid + ".wav")
    seed = stable_seed(args.seed, sid)
    last_error: Exception | None = None
    for attempt in (1, 2):
        try:
            mx.random.seed(seed)
            started = time.monotonic()
            seconds, frames, peak = write_stream(target, iter_chunks(model, row, args, voice), sample_rate)
            wall = time.monotonic() - started
            try:
                mx.clear_cache()
            except Exception:  # noqa: BLE001 - cache release is an optimisation
                pass
            return {"id": sid, "seconds": round(seconds, 3), "frames": frames,
                    "wallSeconds": round(wall, 3), "rtf": round(seconds / wall, 3) if wall else None,
                    "seed": seed, "attempt": attempt, "voice": voice, "peakSample": round(peak, 4)}
        except Exception as error:  # noqa: BLE001 - retried once, then surfaced with the id
            last_error = error
            target.with_suffix(".partial.wav").unlink(missing_ok=True)
    raise SystemExit(f"{sid}: MLX render failed twice: {type(last_error).__name__}: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--speech", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True, help="converted MLX model directory")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--voice", help="speaker name inside the checkpoint; defaults to each row speaker key")
    parser.add_argument("--seed", type=int, default=7, help="base seed; each sentence mixes its id in")
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--repetition-penalty", type=float, default=1.05)
    parser.add_argument("--max-tokens", type=int, default=768)
    parser.add_argument("--streaming-interval", type=float, default=1.0, help="seconds of audio per streamed chunk")
    parser.add_argument("--only-speaker", help="render only rows of this speaker (Registry speakerId or speech key)")
    parser.add_argument("--only-ids-file", type=Path, help="JSON list of ids to render (repair one sentence)")
    parser.add_argument("--min-available-gib", type=float, default=None, help=f"default {DEFAULT_MIN_AVAILABLE_GIB:g}")
    parser.add_argument("--abort-below-gib", type=float, default=None, help=f"default {DEFAULT_ABORT_BELOW_GIB:g}")
    parser.add_argument("--dry-run", action="store_true", help="print plan and memory admission, load nothing")
    parser.add_argument("--expect-model-sha256", help="refuse to start unless model.safetensors matches")
    parser.add_argument("--allow-concurrent", action="store_true", help="skip the single-renderer lock (tests only)")
    args = parser.parse_args()

    checkpoint = find_checkpoint(args.checkpoint)
    if checkpoint is None and not args.dry_run:
        raise SystemExit(f"no model.safetensors under {args.checkpoint}")
    lock = render_lock.acquire(args.out, label="tts:mlx", allow_concurrent=args.allow_concurrent)
    rows = [json.loads(line) for line in args.speech.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = filter_by_speaker(rows, args.only_speaker)
    if args.only_ids_file:
        wanted = json.loads(args.only_ids_file.read_text(encoding="utf-8"))
        if not isinstance(wanted, list) or not all(isinstance(item, str) for item in wanted):
            raise SystemExit("--only-ids-file must be a JSON list of ids")
        unknown = sorted(set(wanted) - {row["id"] for row in rows})
        if unknown:
            raise SystemExit(f"unknown ids in --only-ids-file: {unknown[:10]}")
        rows = [row for row in rows if row["id"] in set(wanted)]
        if not rows:
            raise SystemExit("--only-ids-file selected no rows")
    args.out.mkdir(parents=True, exist_ok=True)
    pending = [row for row in rows if not (args.out / (row["id"] + ".wav")).exists()]
    min_available = args.min_available_gib if args.min_available_gib is not None else DEFAULT_MIN_AVAILABLE_GIB
    abort_below = args.abort_below_gib if args.abort_below_gib is not None else DEFAULT_ABORT_BELOW_GIB
    gate = admission("mlx", min_available)
    print(json.dumps({"sentences": len(rows), "pending": len(pending)}), flush=True)
    print(json.dumps({"memoryAdmission": gate}, ensure_ascii=False), flush=True)
    plan = {"sentences": len(rows), "pending": len(pending), "seed": args.seed, "device": "mlx",
            "streaming": True, "streamingIntervalSeconds": args.streaming_interval,
            "checkpoint": str(checkpoint), "out": str(args.out), "abortBelowGiB": abort_below,
            "seedRule": "sha256(sentence id) mixed into --seed; order independent"}
    if args.dry_run:
        print(json.dumps({"plan": plan, "admission": gate}, ensure_ascii=False), flush=True)
        if gate["pass"] is False:
            raise SystemExit(f"memory admission failed: {gate['availableGiB']} GiB available, "
                             f"{min_available} GiB required")
        return 0
    if not pending:
        render_lock.release(lock)
        return 0
    if gate["pass"] is False:
        raise SystemExit(f"memory admission failed: {gate['availableGiB']} GiB available, "
                         f"{min_available} GiB required")

    model_sha = checkpoint_weights_sha256(checkpoint)
    if args.expect_model_sha256:
        if model_sha is None:
            raise SystemExit(f"no model.safetensors under {checkpoint}")
        if model_sha != args.expect_model_sha256:
            raise SystemExit(f"checkpoint weights differ: {model_sha} != {args.expect_model_sha256}")
    mx = _import_mlx()
    print(json.dumps({"modelSha256": model_sha, "mlxAudio": package_version("mlx-audio"),
                      "mlx": package_version("mlx")}), flush=True)
    model = load_model(checkpoint)
    sample_rate = int(getattr(model, "sample_rate", 24000) or 24000)
    run_dir = args.speech.resolve().parent
    stage = "l3.tts.mlx"
    label = args.only_speaker or "all"
    journal_render(run_dir, stage, "started", unit=label,
                   message=f"MLX streaming render for {label}, {len(pending)} sentences")
    log_path = args.out / "tts-log.jsonl"
    manifest_path = args.out / "tts-mlx-manifest.json"
    rendered = 0
    failed: list[str] = []
    with log_path.open("a", encoding="utf-8") as log:
        for index, row in enumerate(pending, start=1):
            if abort_below > 0:
                now = mem_available_bytes()
                if now is not None and now < int(abort_below * 2**30):
                    raise SystemExit(f"host memory fell to {gib(now)} GiB (< {abort_below}) before "
                                     f"{row['id']}; rerun to resume, finished files are kept")
            voice = args.voice or row.get("voice") or row.get("speaker")
            if not voice:
                raise SystemExit(f"{row['id']}: no voice for this row; pass --voice")
            try:
                entry = render_one(model, row, args, voice, sample_rate, args.out)
            except SystemExit as error:
                failed.append(row["id"])
                print(json.dumps({"failed": row["id"], "error": str(error)}), flush=True)
                raise
            entry.update({"sentenceIndex": index, "total": len(pending),
                          "modelSha256": model_sha, **memory_fields(mx)})
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            rendered += 1
            print(json.dumps(entry), flush=True)

    manifest = {"schemaVersion": "sentence-first-tts-mlx-v1",
                "checkpoint": str(checkpoint), "modelSha256": model_sha,
                "mlxAudio": package_version("mlx-audio"), "mlx": package_version("mlx"),
                "sampleRate": sample_rate,
                "voiceNames": sorted({row.get("speaker") for row in pending if row.get("speaker")}),
                "seed": args.seed, "seedRule": plan["seedRule"],
                "temperature": args.temperature, "repetitionPenalty": args.repetition_penalty,
                "streamingIntervalSeconds": args.streaming_interval,
                "sentencesRendered": rendered, "sentencesSkipped": len(rows) - len(pending),
                "finishedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    journal_render(run_dir, stage, "finished", message=f"{rendered} sentences for {label} on MLX")
    render_lock.release(lock)
    print(json.dumps({"rendered": rendered, "skipped": len(rows) - len(pending), "failed": failed}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
