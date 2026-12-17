#!/usr/bin/env python3
"""Deterministic post-processing rules for a Layer 1 word timeline.

The aligner only says where each word starts and ends. These rules are the
Layer 1 policy that turns that estimate into a publishable timeline:

1. Sentence-boundary snap - if a silence of at least snapMinSilenceSeconds lies
   within snapMaxDistanceSeconds of a unit edge, move that edge to the silence
   midpoint, never further than snapMaxShiftSeconds. Continuous speech keeps
   the aligned edge.
2. Word normalisation - starts never decrease, durations stay positive, no
   adjacent overlap, everything inside the approved window.
3. Structure report - the numbers that must stay at zero before a candidate may
   be written.

Everything here is pure and independent of the aligner, so the same rules apply
to WhisperX, Cohere or any future backend. The rules identify themselves with
RULES_VERSION, which is bound into the receipt and the manifest.
"""
from __future__ import annotations

import copy
import math
import re
import subprocess
from pathlib import Path

RULES_VERSION = "layer1-timeline-rules-v1"
SCHEMA = "sermon-timeline-rules-config-v1"

DEFAULT_CONFIG = {
    # Snapping moves the first/last word time, so it is opt-in: the measured
    # effect (2026-11-08, MFA reference) is a slightly worse word-mid match
    # (P95 0.070 vs 0.055 s) for silence-centred cut points that still need
    # human listening before it can become a default.
    "snap": False,
    "snapMaxShiftSeconds": 0.20,
    "snapMaxDistanceSeconds": 0.30,
    "snapMinSilenceSeconds": 0.15,
    "minWordSeconds": 0.01,
    "silenceThresholdDb": -40.0,
    "silenceMinSeconds": 0.15,
}

_SILENCE_START = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?[0-9.]+)")


def config_json(config: dict) -> dict:
    merged = {**DEFAULT_CONFIG, **config}
    return {"schemaVersion": SCHEMA, "rulesVersion": RULES_VERSION, **merged}


def parse_silencedetect(stderr: str) -> list[dict]:
    """Parse ffmpeg silencedetect output into start/end/seconds runs."""
    runs: list[dict] = []
    pending: float | None = None
    for line in stderr.splitlines():
        start = _SILENCE_START.search(line)
        end = _SILENCE_END.search(line)
        if start:
            pending = float(start.group(1))
        if end and pending is not None:
            finish = float(end.group(1))
            if finish > pending:
                runs.append({"start": round(pending, 6), "end": round(finish, 6),
                             "seconds": round(finish - pending, 6)})
            pending = None
    return runs


def detect_silence(media: Path, *, threshold_db: float = -40.0,
                   min_seconds: float = 0.15) -> list[dict]:
    """Silence runs from the audio itself, via ffmpeg (no numpy dependency)."""
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(media), "-af",
         f"silencedetect=noise={threshold_db}dB:d={min_seconds}", "-f", "null", "-"],
        capture_output=True, text=True)
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
        raise ValueError(f"silencedetect_failed: {tail}")
    return parse_silencedetect(proc.stderr)


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value))


def _nearest_silence(point: float, silences: list[dict], *, min_silence: float,
                     max_distance: float) -> dict | None:
    best = None
    for run in silences:
        if float(run["seconds"]) < min_silence:
            continue
        midpoint = (float(run["start"]) + float(run["end"])) / 2.0
        distance = abs(midpoint - point)
        if distance > max_distance:
            continue
        if best is None or distance < best["distance"]:
            best = {"distance": distance, "midpoint": midpoint, "seconds": float(run["seconds"])}
    return best


def snap_unit_edges(units: list[dict], silences: list[dict], *, config: dict) -> tuple[list[dict], dict]:
    """Move unit edges onto a nearby silence midpoint. Words are adjusted, never dropped."""
    settings = {**DEFAULT_CONFIG, **config}
    if not settings["snap"]:
        return units, {"applied": False, "starts": 0, "ends": 0, "shifts": []}
    max_shift = float(settings["snapMaxShiftSeconds"])
    max_distance = float(settings["snapMaxDistanceSeconds"])
    min_silence = float(settings["snapMinSilenceSeconds"])
    out = copy.deepcopy(units)
    starts = ends = 0
    shifts: list[float] = []
    for index, unit in enumerate(out):
        words = unit.get("words") or []
        if not words:
            continue
        first, last = words[0], words[-1]
        previous_end = out[index - 1]["words"][-1]["end"] if index else 0.0
        next_start = out[index + 1]["words"][0]["start"] if index + 1 < len(out) else last["end"]

        run = _nearest_silence(float(first["start"]), silences,
                               min_silence=min_silence, max_distance=max_distance)
        if run is not None:
            original = float(first["start"])
            target = min(max(run["midpoint"], original - max_shift), original + max_shift)
            target = max(target, float(previous_end))
            if target < float(first["end"]) - 1e-6 and abs(target - original) > 1e-6:
                first["start"] = round(target, 6)
                starts += 1
                shifts.append(abs(target - original))
                unit.setdefault("boundary", {})["snapStart"] = {
                    "applied": True, "silenceSeconds": round(run["seconds"], 4),
                    "shiftSeconds": round(target - original, 6),
                }

        run = _nearest_silence(float(last["end"]), silences,
                               min_silence=min_silence, max_distance=max_distance)
        if run is not None:
            original = float(last["end"])
            target = min(max(run["midpoint"], original - max_shift), original + max_shift)
            target = min(target, float(next_start))
            if target > float(last["start"]) + 1e-6 and abs(target - original) > 1e-6:
                last["end"] = round(target, 6)
                ends += 1
                shifts.append(abs(target - original))
                unit.setdefault("boundary", {})["snapEnd"] = {
                    "applied": True, "silenceSeconds": round(run["seconds"], 4),
                    "shiftSeconds": round(target - original, 6),
                }
        unit["start"] = round(float(words[0]["start"]), 6)
        unit["end"] = round(float(words[-1]["end"]), 6)
    return out, {"applied": bool(starts or ends), "starts": starts, "ends": ends,
                 "shifts": [round(value, 6) for value in shifts]}


def normalize_words(units: list[dict], *, window_start: float, duration: float,
                    config: dict) -> tuple[list[dict], dict]:
    """Enforce monotone starts, positive durations, no overlap, window bounds."""
    settings = {**DEFAULT_CONFIG, **config}
    min_word = float(settings["minWordSeconds"])
    window_end = window_start + duration
    out = copy.deepcopy(units)
    previous_end = window_start
    clamped = 0
    for unit in out:
        words = unit.get("words") or []
        for word in words:
            start = max(float(word["start"]), previous_end)
            end = max(float(word["end"]), start + min_word)
            if start > window_end - min_word:
                start = max(window_start, window_end - min_word)
            end = min(max(end, start + min_word), window_end)
            if abs(start - float(word["start"])) > 1e-9 or abs(end - float(word["end"])) > 1e-9:
                clamped += 1
            word["start"] = round(start, 6)
            word["end"] = round(end, 6)
            previous_end = end
        if words:
            unit["start"] = round(float(words[0]["start"]), 6)
            unit["end"] = round(float(words[-1]["end"]), 6)
    return out, {"clampedWords": clamped}


def structure(units: list[dict]) -> dict:
    rows = [(float(word["start"]), float(word["end"]))
            for unit in units for word in (unit.get("words") or [])]
    zero = sum(1 for start, end in rows if end - start <= 0)
    overlaps = sum(1 for (_, end), (start, _) in zip(rows, rows[1:]) if start < end - 1e-6)
    non_monotonic = sum(1 for (a, _), (b, _) in zip(rows, rows[1:]) if b < a - 1e-6)
    return {"zeroOrNegativeDuration": zero, "overlappingAdjacentPairs": overlaps,
            "nonMonotonicStarts": non_monotonic}


def apply(units: list[dict], *, silences: list[dict], window_start: float, duration: float,
          config: dict) -> tuple[list[dict], dict]:
    """Run snap then normalise and report what happened."""
    settings = {**DEFAULT_CONFIG, **config}
    snapped, snap_stats = snap_unit_edges(units, silences, config=settings)
    normalized, norm_stats = normalize_words(snapped, window_start=window_start,
                                             duration=duration, config=settings)
    return normalized, {
        "rulesVersion": RULES_VERSION,
        "config": config_json(settings),
        "silenceRuns": len(silences),
        "snappedStarts": snap_stats["starts"],
        "snappedEnds": snap_stats["ends"],
        "snapApplied": snap_stats["applied"],
        "snapShifts": snap_stats["shifts"][:200],
        "clampedWords": norm_stats["clampedWords"],
        "structure": structure(normalized),
    }
