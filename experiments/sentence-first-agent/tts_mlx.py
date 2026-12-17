#!/usr/bin/env python3
"""Stream one Qwen3-TTS sentence at a time with the pinned MLX 8-bit checkpoint.

The model, runtime and generation settings are bound before the first take.
Technical retries reuse the same seed. An explicit review round gets its own
reproducible seed, and may replace the previous take only after validation.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version as package_version
import json
import math
from pathlib import Path
import time
import wave

import render_lock
import tts_identity
from tts_identity import file_sha256, raw_wav
from tts_sentences import admission, checkpoint_weights_sha256, filter_by_speaker, gib, mem_available_bytes


DEFAULT_MIN_AVAILABLE_GIB = 8.0
DEFAULT_ABORT_BELOW_GIB = 3.0
MANIFEST = "tts-mlx-manifest.json"
SCHEMA = "sentence-first-tts-mlx-v2"
LANGUAGE_CODES = {
    "zh-hans": "chinese", "zh": "chinese", "ko": "korean", "es": "spanish",
    "en": "english", "vi": "vietnamese", "ja": "japanese", "de": "german",
    "it": "italian", "pt": "portuguese", "fr": "french", "ru": "russian",
}


def journal_render(run: Path, event: str, **fields) -> None:
    """A status sidecar failure must not stop audio generation."""
    try:
        import run_status
        run_status.mark_event(run, "l3.tts.mlx", event, source="tts_mlx", **fields)
    except Exception:  # noqa: BLE001
        pass


def stable_seed(seed: int, sentence_id: str, repair_round: str | None = None) -> int:
    """Keep the original seed for first takes, independent of rendering order."""
    key = sentence_id if repair_round is None else f"{sentence_id}\0{repair_round}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return (int(seed) * 1_000_003 + int(digest[:8], 16)) % (2**31 - 1)


def lang_code(language: str) -> str:
    name = language.strip().lower()
    return LANGUAGE_CODES.get(name, name)


def find_checkpoint(start: Path) -> Path | None:
    for candidate in (start, start / "converted-8bit", start / "mlx"):
        if (candidate / "model.safetensors").is_file():
            return candidate
    return None


def _import_mlx():
    import mlx.core as mx
    return mx


def load_model(checkpoint: Path):
    from mlx_audio.tts.utils import load_model as mlx_load_model
    return mlx_load_model(str(checkpoint))


def iter_chunks(model, row: dict, args, voice: str):
    return model.generate(text=row["spokenText"], voice=voice, lang_code=lang_code(row["language"]),
                          instruct=row.get("hint") or None,
                          temperature=args.temperature, repetition_penalty=args.repetition_penalty,
                          max_tokens=args.max_tokens, stream=True,
                          streaming_interval=args.streaming_interval)


def write_stream(path: Path, chunks, sample_rate: int, *, max_tokens: int | None = None) -> tuple[float, int, float]:
    """Only commit a complete stream. A whole final chunk need not have is_final_chunk set."""
    import numpy as np

    partial = path.with_suffix(".partial.wav")
    frames = tokens = 0
    peak = 0.0
    try:
        with wave.open(str(partial), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            for result in chunks:
                if result.sample_rate != sample_rate:
                    raise ValueError(f"streaming chunk sample rate {result.sample_rate} != {sample_rate}")
                if max_tokens is not None:
                    tokens += result.token_count
                audio = np.asarray(result.audio, dtype="float32").reshape(-1)
                if not audio.size:
                    continue
                if not np.isfinite(audio).all():
                    raise ValueError("non-finite audio samples")
                frames += int(audio.size)
                peak = max(peak, float(np.max(np.abs(audio))))
                pcm = np.clip(audio, -1.0, 1.0)
                handle.writeframes((pcm * 32767).astype("<i2").tobytes())
        if not frames or peak < 1 / 32767:
            raise ValueError("empty or silent stream")
        # mlx-audio 0.6.10 yields only non-EOS tokens. At the cap it returns
        # normally even when the sentence has been cut off.
        if max_tokens is not None and tokens >= max_tokens:
            raise ValueError(f"stream exhausted max_tokens={max_tokens} without EOS")
        partial.replace(path)
        return frames / sample_rate, frames, peak
    finally:
        partial.unlink(missing_ok=True)


def memory_fields(mx) -> dict:
    fields = {"memAvailableBytes": mem_available_bytes()}
    try:
        fields["activeBytes"] = int(mx.get_active_memory())
        fields["peakBytes"] = int(mx.get_peak_memory())
        fields["cacheBytes"] = int(mx.get_cache_memory())
    except Exception:  # noqa: BLE001 - an optional allocator metric
        pass
    return fields


def render_one(model, row: dict, args, voice: str, sample_rate: int, out: Path) -> dict:
    """Retry a failed stream once, with the same seed and an empty partial WAV."""
    mx = _import_mlx()
    sid = row["id"]
    target = out / (sid + ".wav")
    repair_round = getattr(args, "repair_round", None)
    seed = stable_seed(args.seed, sid, repair_round)
    for attempt in (1, 2):
        try:
            mx.random.seed(seed)
            started = time.monotonic()
            seconds, frames, peak = write_stream(target, iter_chunks(model, row, args, voice),
                                                 sample_rate, max_tokens=args.max_tokens)
            wall = time.monotonic() - started
            try:
                mx.clear_cache()
            except Exception:  # noqa: BLE001 - cache release is an optimisation
                pass
            return {"id": sid, "seconds": round(seconds, 3), "frames": frames,
                    "wallSeconds": round(wall, 3), "rtf": round(seconds / wall, 3) if wall else None,
                    "seed": seed, "attempt": attempt, "voice": voice, "peakSample": round(peak, 4),
                    "repairRound": repair_round}
        except Exception as error:  # noqa: BLE001 - surface the last failure with the sentence id
            if attempt == 2:
                raise SystemExit(f"{sid}: MLX render failed twice: {type(error).__name__}: {error}") from error


def input_hash(row: dict) -> str:
    spoken = [row["spokenText"], lang_code(row["language"]), row.get("hint") or ""]
    return hashlib.sha256(json.dumps(spoken, ensure_ascii=False).encode("utf-8")).hexdigest()


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def selected_rows(args, speech: list[dict]) -> list[dict]:
    ids = [row["id"] for row in speech]
    if not ids or len(ids) != len(set(ids)) or any(not sid or Path(sid).name != sid for sid in ids):
        raise ValueError("speech needs unique, non-empty sentence ids without path components")
    rows = filter_by_speaker(speech, args.only_speaker)
    if args.only_ids_file:
        wanted = json.loads(args.only_ids_file.read_text(encoding="utf-8"))
        if not isinstance(wanted, list) or not all(isinstance(item, str) for item in wanted):
            raise ValueError("--only-ids-file must be a JSON list of ids")
        wanted = set(wanted)
        unknown = sorted(wanted - {row["id"] for row in rows})
        if unknown:
            raise ValueError(f"unknown ids in --only-ids-file: {unknown[:10]}")
        rows = [row for row in rows if row["id"] in wanted]
        if not rows:
            raise ValueError("--only-ids-file selected no rows")
    return rows


def checked_model(args, rows: list[dict]) -> dict:
    checkpoint = find_checkpoint(args.checkpoint)
    if checkpoint is None:
        raise ValueError(f"no model.safetensors under {args.checkpoint}")
    speakers = {row["speaker"] for row in rows}
    voices = {args.voice or row.get("voice") or row["speaker"] for row in rows}
    if len(speakers) != 1 or len(voices) != 1:
        raise ValueError("one checkpoint per speaker required, select --only-speaker")
    speaker, voice = speakers.pop(), voices.pop()
    source_sha = tts_identity.source_sha_for_speaker(speaker)
    expected = tts_identity.mlx_model_sha256(source_sha)
    if not expected or (args.expect_model_sha256 and expected != args.expect_model_sha256):
        raise ValueError(f"{speaker}: missing or conflicting MLX 8-bit weight pin")
    model_sha = checkpoint_weights_sha256(checkpoint)
    if model_sha != expected:
        raise ValueError(f"checkpoint weights differ: {model_sha} != {expected}")
    talker = tts_identity.mlx_talker_config(checkpoint)
    if voice.lower() not in talker["spk_id"]:
        raise ValueError(f"{voice}: voice missing from checkpoint")
    unsupported = {lang_code(row["language"]) for row in rows} - set(talker["codec_language_id"]) - {"auto"}
    if unsupported:
        raise ValueError(f"unsupported checkpoint languages: {sorted(unsupported)}")
    return {"checkpoint": str(checkpoint.resolve()), "modelSha256": model_sha,
            "sourceSha256": source_sha, "voice": voice, "bits": 8}


def save_manifest(out: Path, manifest: dict) -> None:
    draft = out / (MANIFEST + ".tmp")
    draft.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    draft.replace(out / MANIFEST)


def migrate_v1(out: Path, old: dict, speech: list[dict], settings: dict) -> dict:
    """Recover speaker coverage from the append-only log, including interrupted v1 runs."""
    for key, value in settings.items():
        if old.get(key, value) != value:
            raise ValueError(f"legacy MLX setting changed: {key}")
    if settings["maxTokens"] != 768:
        raise ValueError("legacy MLX did not record maxTokens, expected the v1 default")
    log = out / "tts-log.jsonl"
    if not log.exists():
        raise ValueError("legacy MLX manifest needs its per-sentence log")
    manifest = {"schemaVersion": SCHEMA, **settings, "speakers": {}, "sentences": {},
                "migratedFrom": old.get("schemaVersion", "interrupted-v1-log")}
    by_id = {row["id"]: row for row in speech}
    latest = {entry["id"]: entry for entry in read_rows(log)}
    for sid, entry in latest.items():
        if sid not in by_id or not (out / f"{sid}.wav").is_file():
            continue
        row = by_id[sid]
        key = row["speaker"]
        source = tts_identity.source_sha_for_speaker(key)
        sha = tts_identity.mlx_model_sha256(source)
        if not sha or entry.get("modelSha256") != sha or entry["seed"] != stable_seed(settings["seed"], sid):
            raise ValueError(f"{sid}: legacy model or seed mismatch")
        voice = entry["voice"]
        metadata = {"modelSha256": sha, "voice": voice, "sourceSha256": source, "bits": 8}
        if old.get("modelSha256") == sha:
            metadata["checkpoint"] = old.get("checkpoint")
        if manifest["speakers"].setdefault(key, metadata) != metadata:
            raise ValueError(f"{key}: mixed legacy checkpoints")
        wav = raw_wav(out, sid)
        with wave.open(str(wav), "rb") as handle:
            if (not handle.getnframes() or handle.getnframes() != entry["frames"]
                    or handle.getframerate() != settings["sampleRate"]):
                raise ValueError(f"{sid}: legacy WAV does not match its log")
        # v1 did not store a text hash. Preserve this limitation explicitly.
        manifest["sentences"][sid] = {"modelSha256": sha, "speaker": key, "voice": voice,
                                      "seed": entry["seed"], "wavSha256": file_sha256(wav),
                                      "inputSha256": None, "repairRound": None}
    if old and old.get("modelSha256") not in {s["modelSha256"] for s in manifest["speakers"].values()}:
        raise ValueError("legacy manifest does not match the recorded models")
    return manifest


def load_manifest(args, speech: list[dict], speaker: str, model: dict) -> dict:
    out = args.out
    backend = tts_identity.detect_backend(out)
    if backend == "torch":
        raise ValueError("cannot resume a Torch render with MLX")
    settings = {"seed": args.seed, "temperature": args.temperature, "repetitionPenalty": args.repetition_penalty,
                "streamingIntervalSeconds": args.streaming_interval, "maxTokens": args.max_tokens,
                "mlxAudio": package_version("mlx-audio"), "mlx": package_version("mlx"), "sampleRate": 24000}
    path = out / MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if backend is None:
        manifest = {"schemaVersion": SCHEMA, **settings, "speakers": {}, "sentences": {}}
    elif manifest.get("schemaVersion") == "sentence-first-tts-mlx-v1" or not path.exists():
        manifest = migrate_v1(out, manifest, speech, settings)
    elif manifest.get("schemaVersion") != SCHEMA:
        raise ValueError("unknown MLX manifest version")
    for key, value in settings.items():
        if manifest.get(key) != value:
            raise ValueError(f"frozen MLX setting changed: {key}")
    previous = manifest["speakers"].get(speaker)
    if previous and any(previous.get(k) != model[k] for k in ("modelSha256", "sourceSha256", "voice", "bits")):
        raise ValueError(f"{speaker}: frozen MLX speaker or checkpoint changed")
    manifest["speakers"][speaker] = model
    return manifest


def finish_pending(out: Path, manifest: dict, *, recovering: bool = False) -> None:
    """Complete an interrupted swap exactly once, including the log and backup invalidation."""
    entry = manifest["pending"]
    sid = entry["id"]
    if not sid or Path(sid).name != sid:
        raise ValueError("unsafe pending sentence id")
    staged = out / ".mlx-staged" / f"{sid}.wav"
    target = out / f"{sid}.wav"
    if file_sha256(staged if staged.exists() else target) != entry["wavSha256"]:
        raise ValueError(f"{sid}: interrupted MLX take has changed")
    if staged.exists():
        staged.replace(target)
    if entry["repairRound"]:
        for folder in ("tts-raw-before-trim", "tts-before-speed"):
            (out.parent / folder / target.name).unlink(missing_ok=True)
    log = out / "tts-log.jsonl"
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    if not (recovering and log.is_file() and log.read_text(encoding="utf-8").endswith(line)):
        with log.open("a", encoding="utf-8") as handle:
            handle.write(line)
    manifest["sentences"][sid] = {key: entry[key] for key in (
        "speaker", "voice", "modelSha256", "seed", "repairRound", "inputSha256", "wavSha256")}
    manifest["sentencesRendered"] = len(manifest["sentences"])
    del manifest["pending"]
    save_manifest(out, manifest)


def needs_render(args, row: dict, manifest: dict) -> bool:
    sid = row["id"]
    if args.dry_run and manifest.get("pending", {}).get("id") == sid:
        # A dry run must let the locked renderer reconcile either side of a
        # previous atomic replace, without changing any files itself.
        return True
    old = manifest["sentences"].get(sid)
    target = args.out / f"{sid}.wav"
    if not target.exists():
        if old or args.repair_round:
            raise ValueError(f"{sid}: missing previously rendered WAV")
        return True
    if not old or old["speaker"] != row["speaker"]:
        raise ValueError(f"{sid}: existing take has no matching speaker identity")
    speaker = manifest["speakers"][row["speaker"]]
    if old["modelSha256"] != speaker["modelSha256"] or old["voice"] != speaker["voice"]:
        raise ValueError(f"{sid}: existing take has a different model or voice")
    if old["seed"] != stable_seed(args.seed, sid, old["repairRound"]):
        raise ValueError(f"{sid}: existing take has a different seed")
    if file_sha256(raw_wav(args.out, sid)) != old["wavSha256"]:
        raise ValueError(f"{sid}: WAV differs from the recorded take")
    if args.repair_round and args.repair_round != old["repairRound"]:
        return True
    if not args.dry_run and old["inputSha256"] and input_hash(row) != old["inputSha256"]:
        raise ValueError(f"{sid}: spoken input changed, use a new repair round")
    return False


def run_locked(args) -> int:
    speech = read_rows(args.speech)
    rows = selected_rows(args, speech)
    model_info = checked_model(args, rows)
    manifest = load_manifest(args, speech, rows[0]["speaker"], model_info)
    if "pending" in manifest and not args.dry_run:
        finish_pending(args.out, manifest, recovering=True)
    pending = [row for row in rows if needs_render(args, row, manifest)]
    gate = admission("mlx", args.min_available_gib)
    plan = {"sentences": len(rows), "pending": len(pending), "seed": args.seed, "device": "mlx",
            "streaming": True, "streamingIntervalSeconds": args.streaming_interval,
            **model_info, "out": str(args.out), "abortBelowGiB": args.abort_below_gib}
    print(json.dumps({"memoryAdmission": gate}), flush=True)
    if args.dry_run:
        print(json.dumps({"plan": plan, "admission": gate}, ensure_ascii=False), flush=True)
    if gate["pass"] is False and (pending or args.dry_run):
        raise SystemExit(f"memory admission failed: {gate['availableGiB']} GiB available, "
                         f"{args.min_available_gib} GiB required")
    if args.dry_run:
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    manifest["voiceNames"] = sorted({s["voice"] for s in manifest["speakers"].values()})
    if pending:
        manifest.pop("finishedAt", None)
        save_manifest(args.out, manifest)
        rendered = render_pending(args, pending, manifest, model_info)
        if rendered < len(pending):
            # No finishedAt until every selected take is committed.
            print(json.dumps({"yielded": True, "rendered": rendered, "remaining": len(pending) - rendered}), flush=True)
            return 0
    manifest["sentencesRendered"] = len(manifest["sentences"])
    manifest.setdefault("finishedAt", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    save_manifest(args.out, manifest)
    summary = {"rendered": len(pending), "skipped": len(rows) - len(pending), "failed": []}
    if args.repair_round:
        summary["repairedIds"] = [row["id"] for row in rows]
    print(json.dumps(summary), flush=True)
    return 0


def render_pending(args, pending: list[dict], manifest: dict, model_info: dict) -> int:
    mx = _import_mlx()
    model = load_model(Path(model_info["checkpoint"]))
    if int(model.sample_rate) != manifest["sampleRate"]:
        raise ValueError("unexpected model sample rate")
    run_dir = args.speech.resolve().parent
    label = args.only_speaker or "all"
    journal_render(run_dir, "started", unit=label, message=f"MLX streaming render for {label}, {len(pending)} sentences")
    staged = args.out / ".mlx-staged"
    staged.mkdir(exist_ok=True)
    for index, row in enumerate(pending, start=1):
        sid = row["id"]
        if args.abort_below_gib > 0:
            now = mem_available_bytes()
            if now is not None and now < int(args.abort_below_gib * 2**30):
                raise SystemExit(f"host memory fell to {gib(now)} GiB (< {args.abort_below_gib}) before "
                                 f"{sid}; rerun to resume, finished files are kept")
        entry = render_one(model, row, args, model_info["voice"], manifest["sampleRate"], staged)
        candidate = staged / f"{sid}.wav"
        digest = file_sha256(candidate)
        if args.repair_round:
            previous = manifest["sentences"][sid]["wavSha256"]
            if digest == previous:
                candidate.unlink()
                raise ValueError(f"{sid}: review round reproduced the previous take")
            # The receiving coordinator verifies this predecessor even when a migrated
            # v1 render log predates per-sentence WAV hashes.
            entry["previousWavSha256"] = previous
        entry.update({"speaker": row["speaker"], "sentenceIndex": index, "total": len(pending),
                      "modelSha256": model_info["modelSha256"], "inputSha256": input_hash(row),
                      "wavSha256": digest, **memory_fields(mx)})
        manifest["pending"] = entry
        save_manifest(args.out, manifest)
        finish_pending(args.out, manifest)
        print(json.dumps(entry), flush=True)
        if index < len(pending) and args.yield_request and args.yield_request.is_file():
            journal_render(run_dir, "finished", message=f"yielded after {index} sentences for {label} on MLX")
            return index
    journal_render(run_dir, "finished", message=f"{len(pending)} sentences for {label} on MLX")
    return len(pending)


def main(argv=None) -> int:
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
    parser.add_argument("--yield-request", type=Path, help="weekly coordinator: yield after a committed sentence when this file appears")
    parser.add_argument("--only-ids-file", type=Path, help="JSON list of ids to render")
    parser.add_argument("--repair-round", help="review round to replace the selected takes, e.g. r1")
    parser.add_argument("--min-available-gib", type=float, default=DEFAULT_MIN_AVAILABLE_GIB)
    parser.add_argument("--abort-below-gib", type=float, default=DEFAULT_ABORT_BELOW_GIB)
    parser.add_argument("--dry-run", action="store_true", help="check pins, identity and memory without loading the model")
    parser.add_argument("--expect-model-sha256", help="required model.safetensors hash in addition to registry pin")
    parser.add_argument("--allow-concurrent", action="store_true", help="skip the single-renderer lock (tests only)")
    args = parser.parse_args(argv)
    if args.yield_request and (args.repair_round or args.only_ids_file or args.only_speaker):
        parser.error("--yield-request is only for a full first render")
    if args.repair_round is not None and (not args.repair_round.strip() or not args.only_ids_file):
        parser.error("a non-empty --repair-round requires --only-ids-file")
    if args.max_tokens <= 0 or not math.isfinite(args.streaming_interval) or args.streaming_interval <= 0:
        parser.error("--max-tokens and --streaming-interval must be positive")
    with render_lock.locked(args.out, label="tts:mlx", allow_concurrent=args.allow_concurrent):
        try:
            return run_locked(args)
        except (ValueError, OSError, KeyError, wave.Error, EOFError) as error:
            raise SystemExit(f"MLX: {error}") from error


if __name__ == "__main__":
    raise SystemExit(main())
