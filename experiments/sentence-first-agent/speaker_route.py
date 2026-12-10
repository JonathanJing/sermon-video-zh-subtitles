#!/usr/bin/env python3
"""Turn anonymous diarization labels into named speakers, with the evidence written down.

The sentence-first route always had @@assign_speakers.py@@: it maps labels to speakers once the
mapping exists. What it did not have was the step that *decides* the mapping. On 2026-12-08 the
third speaker had no reference audio, so the labels were identified by hand: median pitch per
label, then a human looked at two or three samples. That worked, but nothing recorded how, and the
next run would have had to improvise again.

This producer does that step:

  1. measures each label's median fundamental frequency over its longest clean segments;
  2. matches labels to known speakers by pitch (anchors from @@--known NAME=HZ@@ or from
     @@--reference NAME=WAV@@), with @@--label-id@@ as the explicit override that always wins;
  3. refuses to continue while any label is unassigned, unless told to leave them out;
  4. attributes every sentence through @@assign_speakers.attribute_rows@@ (the same code path), and
     writes @@speaker-route.json@@ with the mapping, the pitch evidence, the per-sentence counts,
     the check queue and the input hashes.

Pitch is only used to propose; a human confirmation is what makes a route usable, which is why the
receipt carries @@confirmedBy@@ / @@confirmedAt@@ and stays @@status=proposed@@ without them.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import statistics
import subprocess
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path

import assign_speakers

SAMPLE_RATE = 16000
FRAME_SECONDS = 0.04
HOP_SECONDS = 0.02
MIN_HZ, MAX_HZ = 60.0, 400.0
VOICING = 0.30


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_samples(media: Path, start: float, end: float) -> list[float]:
    """Mono 16 kHz samples for one span, decoded through ffmpeg so any container works."""
    if media.suffix.lower() == ".wav":
        try:
            with wave.open(str(media), "rb") as handle:
                if handle.getframerate() == SAMPLE_RATE and handle.getnchannels() == 1:
                    handle.setpos(int(start * SAMPLE_RATE))
                    frames = handle.readframes(int((end - start) * SAMPLE_RATE))
                    import array
                    data = array.array("h")
                    data.frombytes(frames)
                    return [value / 32768.0 for value in data]
        except (wave.Error, EOFError):
            pass
    command = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
               "-i", str(media), "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"]
    raw = subprocess.run(command, capture_output=True, check=True).stdout
    import array
    data = array.array("h")
    data.frombytes(raw[: len(raw) - len(raw) % 2])
    return [value / 32768.0 for value in data]


def median_pitch(samples: list[float], rate: int = SAMPLE_RATE) -> float | None:
    """Median voiced F0 by normalised autocorrelation; numpy is optional, plain Python works.

    The estimator is deliberately simple: this number only sorts labels into a proposed mapping,
    and a human confirms the result. Callers that have numpy get the fast path.
    """
    frame = int(FRAME_SECONDS * rate)
    hop = int(HOP_SECONDS * rate)
    if len(samples) < frame * 2:
        return None
    try:
        import numpy as np
    except ImportError:
        np = None
    values: list[float] = []
    if np is not None:
        signal = np.asarray(samples, dtype=np.float32)
        for offset in range(0, len(signal) - frame, hop):
            block = signal[offset:offset + frame]
            block = block - block.mean()
            energy = float(np.dot(block, block))
            if energy < 1e-6:
                continue
            correlation = np.correlate(block, block, mode="full")[frame - 1:]
            if correlation[0] <= 0:
                continue
            correlation = correlation / correlation[0]
            low = max(1, int(rate / MAX_HZ))
            high = min(len(correlation) - 1, int(rate / MIN_HZ))
            if high <= low:
                continue
            window = correlation[low:high]
            index = int(np.argmax(window)) + low
            if correlation[index] >= VOICING:
                values.append(rate / index)
    else:
        for offset in range(0, len(samples) - frame, hop):
            block = samples[offset:offset + frame]
            mean = sum(block) / len(block)
            block = [value - mean for value in block]
            energy = sum(value * value for value in block)
            if energy < 1e-6:
                continue
            low, high = int(rate / MAX_HZ), min(frame - 1, int(rate / MIN_HZ))
            best, best_lag = 0.0, 0
            for lag in range(low, high):
                total = 0.0
                for index in range(frame - lag):
                    total += block[index] * block[index + lag]
                score = total / energy
                if score > best:
                    best, best_lag = score, lag
            if best >= VOICING and best_lag:
                values.append(rate / best_lag)
    if len(values) < 3:
        return None
    return round(statistics.median(values), 1)


def label_spans(segments: list[dict], samples: int, max_seconds: float, min_seconds: float) -> dict:
    spans: dict[str, list[dict]] = collections.defaultdict(list)
    for segment in segments:
        label = str(segment["speaker_id"])
        spans[label].append(segment)
    picked = {}
    for label, items in spans.items():
        usable = [s for s in items if float(s["end_time"]) - float(s["start_time"]) >= min_seconds]
        usable.sort(key=lambda s: -(float(s["end_time"]) - float(s["start_time"])))
        picked[label] = {"segments": len(items),
                         "seconds": round(sum(float(s["end_time"]) - float(s["start_time"]) for s in items), 1),
                         "spans": usable[:samples], "maxSeconds": max_seconds}
    return picked


def measure_labels(media: Path, picked: dict) -> dict[str, dict]:
    measured = {}
    for label, info in picked.items():
        pitches = []
        for segment in info["spans"]:
            start, end = float(segment["start_time"]), float(segment["end_time"])
            stop = min(end, start + info["maxSeconds"])
            try:
                samples = load_samples(media, start, stop)
            except (subprocess.CalledProcessError, OSError) as exc:
                raise SystemExit(f"cannot decode {media} at {start:.2f}s: {exc}") from exc
            value = median_pitch(samples)
            if value is not None:
                pitches.append(value)
        measured[label] = {"medianHz": round(statistics.median(pitches), 1) if pitches else None,
                           "samples": pitches, "segments": info["segments"], "seconds": info["seconds"]}
    return measured


def parse_pairs(values: list[str] | None, flag: str) -> dict[str, str]:
    out = {}
    for item in values or []:
        name, sep, value = item.partition("=")
        if not sep or not name or not value:
            raise SystemExit(f"{flag} wants NAME=VALUE, got {item!r}")
        out[name] = value
    return out


def assign_labels(measured: dict[str, dict], anchors: dict[str, float], explicit: dict[str, str],
                  tolerance: float, allow_unassigned: bool) -> tuple[dict[str, str], list[str]]:
    mapping, unassigned = {}, []
    for label, info in measured.items():
        if label in explicit:
            mapping[label] = explicit[label]
            continue
        pitch = info["medianHz"]
        if pitch is None or not anchors:
            unassigned.append(label)
            continue
        nearest = min(anchors.items(), key=lambda item: abs(item[1] - pitch))
        if abs(nearest[1] - pitch) <= tolerance:
            mapping[label] = nearest[0]
        else:
            unassigned.append(label)
    if unassigned and not allow_unassigned:
        detail = ", ".join(f"{label} ({measured[label]['medianHz']} Hz)" for label in unassigned)
        raise SystemExit(f"labels not matched to a known speaker: {detail}. "
                         f"Pass --label-id LABEL=SPEAKERID to decide them, or widen --tolerance.")
    return mapping, unassigned


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--media", type=Path, required=True, help="audio or video the spans are cut from")
    parser.add_argument("--out", type=Path, help="directory for speaker-route.json (default: the run)")
    parser.add_argument("--known", action="append", metavar="NAME=HZ", help="anchor pitch of a known speaker")
    parser.add_argument("--reference", action="append", metavar="NAME=WAV",
                        help="anchor audio of a known speaker (pitch measured from it)")
    parser.add_argument("--label-id", action="append", metavar="LABEL=SPEAKERID",
                        help="explicit decision for one label; always wins over pitch")
    parser.add_argument("--tolerance", type=float, default=25.0, help="Hz a label may sit from an anchor")
    parser.add_argument("--samples", type=int, default=8, help="longest segments measured per label")
    parser.add_argument("--max-seconds", type=float, default=6.0)
    parser.add_argument("--min-seconds", type=float, default=1.5)
    parser.add_argument("--min-share", type=float, default=0.8)
    parser.add_argument("--use-text", action="store_true")
    parser.add_argument("--allow-unassigned", action="store_true",
                        help="leave unmatched labels out of the route instead of failing")
    parser.add_argument("--confirmed-by", help="who confirmed this mapping")
    parser.add_argument("--confirmed-at", help="ISO-8601 with timezone")
    args = parser.parse_args()

    raw = json.loads(args.segments.read_text(encoding="utf-8"))
    segments = [s for s in (raw if isinstance(raw, list) else raw["segments"]) if s.get("speaker_id") is not None]
    if not segments:
        raise SystemExit("no diarization segments with a speaker_id")

    picked = label_spans(segments, args.samples, args.max_seconds, args.min_seconds)
    measured = measure_labels(args.media, picked)

    anchors = {}
    for name, value in parse_pairs(args.known, "--known").items():
        anchors[name] = float(value)
    for name, path in parse_pairs(args.reference, "--reference").items():
        reference_pitch = median_pitch(load_samples(Path(path), 0.0, 1e6))
        if reference_pitch is None:
            raise SystemExit(f"cannot measure a pitch from {path}")
        anchors[name] = reference_pitch
    explicit = parse_pairs(args.label_id, "--label-id")

    mapping, unassigned = assign_labels(measured, anchors, explicit, args.tolerance, args.allow_unassigned)
    owners = {label: speaker for label, speaker in mapping.items()}

    clip = json.loads((args.run / "clip.json").read_text(encoding="utf-8"))
    media_start = float(clip.get("mediaStart", 0.0))
    path = args.run / "sentences.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows, counts, review = assign_speakers.attribute_rows(rows, segments, owners, media_start,
                                                          args.min_share, args.use_text)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    seconds = collections.Counter()
    for row in rows:
        seconds[row["speakerId"]] += row["end"] - row["start"]
    summary = {"sentences": len(rows), "bySpeaker": dict(counts),
               "secondsBySpeaker": {key: round(value, 1) for key, value in seconds.items()},
               "minShare": args.min_share, "toCheck": review, "segments": str(args.segments),
               "route": str((args.out or args.run) / "speaker-route.json")}
    (args.run / "speakers.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n",
                                            encoding="utf-8")

    confirmed = bool(args.confirmed_by and args.confirmed_at)
    route = {
        "schemaVersion": "sentence-first-speaker-route-v1",
        "status": "confirmed" if confirmed else "proposed",
        "confirmedBy": args.confirmed_by,
        "confirmedAt": args.confirmed_at,
        "run": str(args.run),
        "method": {"labelIdentity": "median pitch per label matched to anchor pitches" if anchors
                   else "explicit --label-id only",
                   "sentenceAttribution": "text votes when --use-text, else time overlap; "
                                          "assign_speakers.attribute_rows",
                   "toleranceHz": args.tolerance, "samplesPerLabel": args.samples,
                   "minShare": args.min_share},
        "anchors": {name: round(value, 1) for name, value in anchors.items()},
        "labels": [{"label": label, **measured[label], "speakerId": mapping.get(label),
                    "source": "explicit" if label in explicit else ("pitch" if label in mapping else "unassigned")}
                   for label in sorted(measured)],
        "unassigned": unassigned,
        "mapping": mapping,
        "speakers": summary["bySpeaker"],
        "checkUnits": len(review),
        "inputs": {"segments": str(args.segments), "segmentsSha256": sha256(args.segments),
                   "media": str(args.media), "sentencesSha256": sha256(args.run / "sentences.jsonl"),
                   "clipJsonSha256": sha256(args.run / "clip.json")},
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }
    out = args.out or args.run
    out.mkdir(parents=True, exist_ok=True)
    (out / "speaker-route.json").write_text(json.dumps(route, ensure_ascii=False, indent=1) + "\n",
                                            encoding="utf-8")
    print(json.dumps({"speakers": summary["bySpeaker"], "labels": len(measured),
                      "unassigned": unassigned, "checkUnits": len(review),
                      "status": route["status"],
                      "route": str(out / "speaker-route.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
