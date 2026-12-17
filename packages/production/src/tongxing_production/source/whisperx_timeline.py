#!/usr/bin/env python3
"""Production timeline revision: WhisperX forced alignment of an approved English source.

Gemini Transcribe 1 packages already contain native word times. Resume these productions
through tools/ops/weekly_auto.py.

The parent English Source Package already binds the human-approved text, source
media and window. This producer changes **only the word/unit timing**: it aligns
the parent unit text with WhisperX wav2vec2, validates the token sequence and
timeline, and writes a new candidate anchor manifest + English Source Package.
The text and unit IDs are never rewritten; a changed Layer 1 identity invalidates
downstream locales, so a new run is required.

Alignment windows: units are grouped into chunks, and each chunk is aligned
together with the neighbouring unit on each side (``add_context``); only the
chunk's own units keep their times, so a unit at a chunk edge is no longer pinned
to the parent timeline. At the ends of the window and next to a long gap there is
no neighbour to take, and the window only reaches ``--context-pad-seconds`` past
the parent edge. Two chunks are separate passes: a few frames of overlap where
they meet is split at the midpoint and the two units must be heard.

Approval is a separate operator action. A candidate package is always
``translationEligible=false`` and ``review.humanApproval=false``. The listening
page ``timeline-review.html`` has every unit, each clip cut at exactly the
candidate start and end, ordered by what to listen to first; it records the
reviewer's decision and how much of each clip played, and exports
``timeline-listening.json``. ``--approve --review-file <that file>`` refuses a
unit marked wrong, a required unit not heard, or fewer heard units than the
candidate asked for, and writes an approved package next to the candidate that
names exactly the units heard.

Run through the package CLI::

    .venv/bin/python tools/ops/run.py source.whisperx_timeline \
      --english-source <layer1>/english-source.json \
      --out <layer1>/whisperx-timeline \
      --runtime-python artifacts/whisperx-timeline-ab/runtime/bin/python
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any

from . import timeline_rules
from .legacy_timeline_guard import RESUME, gemini_destination, is_gemini

SCHEMA = "sermon-whisperx-timeline-receipt-v1"
PACKAGE_SCHEMA = "sermon-english-source-package-v1"
ANCHOR_SCHEMA = "sermon-sentence-anchor-manifest-v2"
REQUEST_SCHEMA = "sermon-whisperx-alignment-request-v1"
RESULT_SCHEMA = "sermon-whisperx-alignment-result-v1"
LISTENING_SCHEMA = "sermon-whisperx-timeline-listening-v1"
LISTENING_DECISIONS = ("ok", "start_early", "start_late", "end_early", "end_late", "other")
HEARD_FRACTION = 0.8
TOKEN_RE = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)?", re.I)


class TimelineError(ValueError):
    """A fail-closed producer error with a stable machine code."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_json(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def read_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TimelineError("json_unreadable", f"{label}: {path}: {exc}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def normalized_tokens(text: str) -> list[str]:
    return [token.lower().replace("’", "'") for token in TOKEN_RE.findall(text or "")]


def _finite(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _require(condition: bool, code: str, detail: str = "") -> None:
    if not condition:
        raise TimelineError(code, detail)


def resolve_path(value: str | Path, root: Path | None = None) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path.resolve()
    return ((Path(root) if root is not None else Path.cwd()) / path).resolve()


def _evidence(path: Path, value: Any | None = None) -> dict:
    path = path.resolve()
    _require(path.is_file(), "artifact_missing", str(path))
    try:
        display = path.relative_to(Path.cwd()).as_posix()
    except ValueError:
        display = str(path)
    item = {"path": display, "sha256": sha256_file(path)}
    if value is not None:
        item["jsonSha256"] = sha256_json(value)
    return item


def _package_ref(path: Path, value: dict) -> dict:
    ref = _evidence(path, value)
    return ref


def _manifest_ref(path: Path, value: dict) -> dict:
    return _evidence(path, value)


def _unit_tokens(unit: dict) -> list[str]:
    text = " ".join(str(unit.get("english", "")).split())
    tokens = text.split()
    _require(bool(tokens), "unit_text_empty", str(unit.get("sourceUnitId")))
    return tokens


def _unit_word_tokens(unit: dict) -> list[str]:
    words = unit.get("words")
    _require(isinstance(words, list) and bool(words), "unit_words_missing", str(unit.get("sourceUnitId")))
    return [str(word.get("text", "")) for word in words]


def _normalized_sequence(tokens: list[str]) -> list[str]:
    result = []
    for token in tokens:
        parts = normalized_tokens(token)
        _require(len(parts) == 1, "word_not_single_token", token)
        result.append(parts[0])
    return result


def build_chunks(units: list[dict], *, target_seconds: float = 18.0,
                 max_seconds: float = 24.0, gap_seconds: float = 1.0) -> list[dict]:
    _require(units, "parent_has_no_units")
    chunks: list[dict] = []
    current: list[int] = []

    def flush() -> None:
        nonlocal current
        if not current:
            return
        first, last = current[0], current[-1]
        text = " ".join(" ".join(str(units[index]["english"]).split()) for index in current)
        token_count = sum(len(_unit_tokens(units[index])) for index in current)
        chunks.append({
            "id": f"c{len(chunks):04d}",
            "start": round(float(units[first]["start"]), 6),
            "end": round(float(units[last]["end"]), 6),
            "text": text,
            "tokenCount": token_count,
            "units": [{"unitIndex": index, "sourceUnitId": units[index]["sourceUnitId"],
                       "tokenStart": sum(len(_unit_tokens(units[j])) for j in current[:position]),
                       "tokenCount": len(_unit_tokens(units[index]))}
                      for position, index in enumerate(current)],
        })
        current = []

    for index, unit in enumerate(units):
        if current:
            gap = float(unit["start"]) - float(units[current[-1]]["end"])
            if gap >= gap_seconds:
                flush()
        current.append(index)
        span = float(units[current[-1]]["end"]) - float(units[current[0]]["start"])
        if span >= target_seconds or len(current) >= 8 or span >= max_seconds:
            flush()
    flush()
    for chunk in chunks:
        _require(float(chunk["end"]) > float(chunk["start"]), "chunk_empty", chunk["id"])
    return chunks


def _gap(units: list[dict], index: int, neighbour: int) -> float:
    """Seconds of the parent timeline between a unit and its neighbour (either side)."""
    if neighbour < index:
        return float(units[index]["start"]) - float(units[neighbour]["end"])
    return float(units[neighbour]["start"]) - float(units[index]["end"])


def _context_side(units: list[dict], edge: int, step: int, count: int, max_gap: float) -> list[int]:
    picked: list[int] = []
    current = edge
    while len(picked) < count:
        neighbour = current + step
        if not 0 <= neighbour < len(units) or _gap(units, current, neighbour) > max_gap:
            break
        picked.append(neighbour)
        current = neighbour
    return sorted(picked)


def _pad(units: list[dict], index: int, step: int, pad: float) -> float:
    """Pad beyond the outermost unit, never past half the gap to the unit after it."""
    neighbour = index + step
    if 0 <= neighbour < len(units):
        return min(pad, max(0.0, _gap(units, index, neighbour)) / 2)
    return pad


def add_context(chunks: list[dict], units: list[dict], *, duration: float, context_units: int = 1,
                pad_seconds: float = 1.0, max_gap_seconds: float = 3.0) -> list[dict]:
    """Widen each chunk's alignment window so a unit at a chunk edge is not pinned to the parent timeline.

    The window takes up to ``context_units`` neighbouring units on each side (text and audio),
    unless the parent timeline puts more than ``max_gap_seconds`` between them, then pads
    ``pad_seconds`` beyond the outermost unit, never past half the gap to the next unit.
    Only the core units' times are kept; the context words just give the aligner the real
    speech on both sides, so a core unit's first or last word can move earlier or later
    than the parent timeline said.
    """
    widened = []
    for chunk in chunks:
        first, last = chunk["units"][0]["unitIndex"], chunk["units"][-1]["unitIndex"]
        before = _context_side(units, first, -1, context_units, max_gap_seconds)
        after = _context_side(units, last, 1, context_units, max_gap_seconds)
        outer_first = before[0] if before else first
        outer_last = after[-1] if after else last
        start = max(0.0, float(units[outer_first]["start"]) - _pad(units, outer_first, -1, pad_seconds))
        end = min(duration, float(units[outer_last]["end"]) + _pad(units, outer_last, 1, pad_seconds))
        _require(end > start, "chunk_window_empty", chunk["id"])
        tokens_before = sum(len(_unit_tokens(units[index])) for index in before)
        tokens_after = sum(len(_unit_tokens(units[index])) for index in after)
        text = " ".join([" ".join(str(units[index]["english"]).split()) for index in before]
                        + [chunk["text"]]
                        + [" ".join(str(units[index]["english"]).split()) for index in after])
        widened.append({
            **chunk,
            "window": {"start": round(start, 6), "end": round(end, 6)},
            "alignText": text,
            "alignTokenCount": tokens_before + chunk["tokenCount"] + tokens_after,
            "context": {"beforeUnitIds": [units[index]["sourceUnitId"] for index in before],
                        "afterUnitIds": [units[index]["sourceUnitId"] for index in after],
                        "tokensBefore": tokens_before, "tokensAfter": tokens_after},
        })
    return widened


def _clip_audio(media: Path, out: Path, start: float, duration: float) -> None:
    _require(duration > 0, "window_empty")
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{start:.6f}", "-t", f"{duration:.6f}",
        "-i", str(media), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out),
    ], check=True)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        check=True, capture_output=True, text=True).stdout.strip()
    actual = float(probe)
    _require(abs(actual - duration) <= 0.08, "clip_duration_mismatch",
             f"{actual:.3f}s for {duration:.3f}s")


def _run_adapter(runtime_python: str, adapter: Path, request: Path, result: Path,
                 *, device: str, language: str) -> dict:
    _require(Path(runtime_python).is_file(), "runtime_python_missing", runtime_python)
    _require(adapter.is_file(), "runtime_adapter_missing", str(adapter))
    command = [runtime_python, str(adapter), "--request", str(request), "--out", str(result),
               "--device", device, "--language", language]
    started = time.monotonic()
    proc = subprocess.run(command, capture_output=True, text=True)
    elapsed = round(time.monotonic() - started, 3)
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout).strip().splitlines()[-8:])
        raise TimelineError("alignment_runtime_failed", f"exit {proc.returncode}: {tail}")
    payload = read_json(result, "alignment result")
    _require(payload.get("schemaVersion") == RESULT_SCHEMA, "alignment_result_schema")
    payload["producerElapsedSeconds"] = elapsed
    return payload


def _validate_alignment(units: list[dict], chunks: list[dict], result: dict,
                        duration: float, *, max_word_seconds: float,
                        flag_word_seconds: float,
                        seam_tolerance_seconds: float = 0.12) -> tuple[list[dict], list[dict]]:
    """Check every chunk and keep only its core units' word times.

    Each chunk was aligned with its context; the context words are checked for the token
    sequence only and then dropped. Consecutive chunks are separate alignment passes, so the
    first core word of a chunk may start a few frames before the previous chunk's last core
    word ends: an overlap up to ``seam_tolerance_seconds`` is split at its midpoint and
    recorded (the two units are flagged for listening); a larger one fails closed.
    """
    by_chunk = {str(chunk.get("id")): chunk for chunk in result.get("chunks", [])
                if isinstance(chunk, dict)}
    _require(set(by_chunk) == {chunk["id"] for chunk in chunks}, "alignment_chunk_coverage")
    aligned_units: list[dict] = []
    issues: list[dict] = []
    previous: dict | None = None
    previous_unit: str | None = None
    for position, chunk in enumerate(chunks):
        payload = by_chunk[chunk["id"]]
        words = payload.get("words")
        _require(isinstance(words, list) and words, "alignment_chunk_empty", chunk["id"])
        align_text = chunk.get("alignText", chunk["text"])
        align_count = chunk.get("alignTokenCount", chunk["tokenCount"])
        _require(len(words) == align_count, "alignment_token_count_mismatch",
                 f"{chunk['id']}: {len(words)} != {align_count}")
        expected = normalized_tokens(align_text)
        got = [token for word in words for token in normalized_tokens(str(word.get("text", "")))]
        _require(got == expected, "alignment_token_sequence_mismatch", chunk["id"])
        skip = int((chunk.get("context") or {}).get("tokensBefore", 0))
        core = words[skip:skip + chunk["tokenCount"]]
        kept: list[dict] = []
        scores: list[float | None] = []
        for index, word in enumerate(core):
            text = str(word.get("text", "")).strip()
            _require(bool(text), "alignment_word_empty", chunk["id"])
            start, end = word.get("start"), word.get("end")
            _require(_finite(start) and _finite(end), "alignment_time_nonfinite", text)
            start, end = float(start), float(end)
            _require(0 <= start < end <= duration + 0.05, "alignment_time_out_of_bounds", text)
            if previous is not None and start < previous["end"] - 0.001:
                overlap = previous["end"] - start
                middle = round((previous["end"] + start) / 2, 6)
                if index > 0 or position == 0:
                    raise TimelineError("alignment_non_monotonic", text)
                if overlap > seam_tolerance_seconds or not previous["start"] < middle < end:
                    raise TimelineError("alignment_seam_overlap",
                                        f"{previous_unit}/{chunk['units'][0]['sourceUnitId']}: {overlap:.3f}s")
                previous["end"] = middle
                start = middle
                issues.append({"type": "seam_overlap_resolved",
                               "sourceUnitIds": [previous_unit, chunk["units"][0]["sourceUnitId"]],
                               "overlapSeconds": round(overlap, 4), "boundary": middle})
            if end - start > max_word_seconds:
                raise TimelineError("alignment_word_too_long", f"{text}: {end - start:.3f}s")
            if end - start > flag_word_seconds:
                issues.append({"type": "word_duration_outlier", "text": text,
                               "start": round(start, 4), "end": round(end, 4),
                               "durationSeconds": round(end - start, 4)})
            item = {"text": text, "start": round(start, 6), "end": round(end, 6)}
            kept.append(item)
            score = word.get("score")
            scores.append(round(float(score), 4) if _finite(score) else None)
            previous = item
        cursor = 0
        for place, unit_index in enumerate(chunk["units"]):
            unit = units[unit_index["unitIndex"]]
            count = unit_index["tokenCount"]
            unit_words = kept[cursor:cursor + count]
            unit_scores = scores[cursor:cursor + count]
            cursor += count
            _require(bool(unit_words), "alignment_unit_empty", unit["sourceUnitId"])
            aligned_units.append({
                "unitIndex": unit_index["unitIndex"],
                "sourceUnitId": unit["sourceUnitId"],
                "english": " ".join(str(unit["english"]).split()),
                "words": unit_words,
                "scores": unit_scores,
                "chunkId": chunk["id"],
                "seamBefore": place == 0 and position > 0,
                "seamAfter": place == len(chunk["units"]) - 1 and position < len(chunks) - 1,
            })
            previous_unit = unit["sourceUnitId"]
    _require(len(aligned_units) == len(units), "alignment_unit_coverage")
    for aligned in aligned_units:
        previous_aligned = aligned_units[aligned["unitIndex"] - 1] if aligned["unitIndex"] else None
        if previous_aligned and aligned["words"][0]["start"] < previous_aligned["words"][-1]["end"] - 0.001:
            raise TimelineError("alignment_unit_overlap", aligned["sourceUnitId"])
    return aligned_units, issues


def _build_manifest(parent: dict, aligned_units: list[dict], *, parent_anchor: Path,
                    parent_anchor_sha: str, words_sha: str, text_sha: str,
                    source: dict, runtime: dict, window: dict,
                    aligner: str = "whisperx", rules: dict | None = None) -> dict:
    manifest = copy.deepcopy(parent)
    units = manifest.get("sourceUnits")
    _require(isinstance(units, list) and len(units) == len(aligned_units), "parent_unit_count_changed")
    updated = []
    for unit, aligned in zip(units, aligned_units):
        _require(unit.get("sourceUnitId") == aligned["sourceUnitId"], "unit_identity_reordered")
        new = copy.deepcopy(unit)
        words = aligned["words"]
        new["start"] = round(words[0]["start"], 6)
        new["end"] = round(words[-1]["end"], 6)
        new["words"] = words
        boundary = copy.deepcopy(new.get("boundary") or {})
        boundary["pauseAfterSeconds"] = 0.0
        new["boundary"] = boundary
        updated.append(new)
    for index, unit in enumerate(updated):
        next_start = updated[index + 1]["start"] if index + 1 < len(updated) else unit["end"]
        unit["boundary"]["pauseAfterSeconds"] = round(max(0.0, next_start - unit["end"]), 6)
    manifest["sourceUnits"] = updated
    manifest["status"] = "machine_anchor_candidate_requires_review"
    manifest["releaseEligible"] = False
    policy = copy.deepcopy(manifest.get("policy") or {})
    policy["timingBasis"] = f"{aligner}_forced_alignment"
    policy["timelineProducer"] = f"{aligner}-timeline-v3"
    if rules:
        policy["timelineRules"] = rules.get("rulesVersion")
        policy["timelineRulesConfig"] = rules.get("config")
    manifest["policy"] = policy
    input_value = copy.deepcopy(manifest.get("input") or {})
    input_value.update({
        "mfaSegmentsSha256": words_sha,
        "alignmentNote": f"{aligner} forced alignment of the frozen approved text plus "
                         "deterministic boundary rules; text and unit IDs unchanged.",
        "parentAnchor": str(parent_anchor),
        "parentAnchorSha256": parent_anchor_sha,
        "mediaSha256": source["mediaSha256"],
        "mediaDurationSeconds": source["mediaDurationSeconds"],
        "windowStartSeconds": window["start"],
        "windowEndSeconds": window["end"],
        "textSha256": text_sha,
        "timingKind": f"{aligner}_forced_alignment_estimate",
        "aligner": runtime,
        "rules": rules,
    })
    manifest["input"] = input_value
    human = copy.deepcopy(manifest.get("humanReview") or {})
    human["wordAlignment"] = "pending"
    manifest["humanReview"] = human
    manifest["counts"] = {
        **(manifest.get("counts") or {}),
        "sourceUnits": len(updated),
        "sourceWords": sum(len(unit["words"]) for unit in updated),
    }
    manifest["issues"] = []
    return manifest


def _build_flat_words(aligned_units: list[dict]) -> list[dict]:
    return [{"text": word["text"], "start": word["start"], "end": word["end"]}
            for unit in aligned_units for word in unit["words"]]


def _build_segments(aligned_units: list[dict], units: list[dict]) -> list[dict]:
    segments = []
    for aligned, unit in zip(aligned_units, units):
        segments.append({
            "id": aligned["unitIndex"],
            "referenceChunkId": unit["sourceUnitId"],
            "start": aligned["words"][0]["start"],
            "end": aligned["words"][-1]["end"],
            "text": " ".join(str(unit["english"]).split()),
            "source": "whisperx",
            "timingQuality": "whisperx_forced_alignment_estimate",
            "requires_operator_review": True,
            "wordTimes": aligned["words"],
            "alignment": {"chunkId": aligned["chunkId"], "seamBefore": aligned["seamBefore"],
                          "seamAfter": aligned["seamAfter"], "wordScores": aligned["scores"]},
        })
    return segments


def _shift_summary(units: list[dict], aligned_units: list[dict]) -> dict:
    starts, ends = [], []
    for unit, aligned in zip(units, aligned_units):
        starts.append(abs(float(unit["start"]) - aligned["words"][0]["start"]))
        ends.append(abs(float(unit["end"]) - aligned["words"][-1]["end"]))
    def block(values: list[float]) -> dict:
        ordered = sorted(values)
        def pct(fraction: float) -> float:
            position = (len(ordered) - 1) * fraction
            lower = int(position)
            upper = min(lower + 1, len(ordered) - 1)
            return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower), 6)
        return {
            "count": len(values),
            "p50": pct(0.50), "p90": pct(0.90), "p95": pct(0.95), "max": round(max(values), 6),
            "over100ms": sum(value > 0.1 for value in values),
            "over250ms": sum(value > 0.25 for value in values),
            "over500ms": sum(value > 0.5 for value in values),
            "over1000ms": sum(value > 1.0 for value in values),
        }
    return {"start": block(starts), "end": block(ends)}


# Flags that make a unit required listening before approval: something in the alignment
# itself looks wrong. The "listen first" flags only order the page.
REQUIRED_FLAGS = ("seam_overlap_resolved", "word_duration_outlier", "unit_over_30s")
LISTEN_FIRST_FLAGS = ("low_edge_score", "start_shift_over_250ms", "end_shift_over_250ms")
FLAG_LABELS = {
    "seam_overlap_resolved": "两段对齐的交界有重叠，已取中点",
    "word_duration_outlier": "有词特别长",
    "unit_over_30s": "整句超过 30 秒",
    "low_edge_score": "句首或句尾词的对齐分数低",
    "start_shift_over_250ms": "句首比旧时间轴移动超过 0.25 秒",
    "end_shift_over_250ms": "句尾比旧时间轴移动超过 0.25 秒",
    "chunk_seam": "在两段对齐的交界",
}
REVIEW_FIELDS = ["listenOrder", "listenRequired", "unitId", "english", "chunkId",
                 "parentStart", "parentEnd", "whisperxStart", "whisperxEnd",
                 "startShiftSeconds", "endShiftSeconds", "pauseBeforeSeconds", "pauseAfterSeconds",
                 "firstWordScore", "lastWordScore", "flags", "clip"]


def _review_rows(units: list[dict], aligned_units: list[dict], issues: list[dict] | None = None, *,
                 flag_word_seconds: float, flag_edge_score: float = 0.4) -> list[dict]:
    """One row per unit, in unit order, with why to listen to it and in which order."""
    resolved = {unit_id for issue in issues or [] if issue.get("type") == "seam_overlap_resolved"
                for unit_id in issue["sourceUnitIds"]}
    rows = []
    for position, (unit, aligned) in enumerate(zip(units, aligned_units)):
        words, scores = aligned["words"], aligned.get("scores") or []
        start, end = words[0]["start"], words[-1]["end"]
        start_shift = abs(float(unit["start"]) - start)
        end_shift = abs(float(unit["end"]) - end)
        before = start - aligned_units[position - 1]["words"][-1]["end"] if position else None
        after = (aligned_units[position + 1]["words"][0]["start"] - end
                 if position + 1 < len(aligned_units) else None)
        first_score = scores[0] if scores else None
        last_score = scores[-1] if scores else None
        flags = []
        if unit["sourceUnitId"] in resolved:
            flags.append("seam_overlap_resolved")
        if any(word["end"] - word["start"] > flag_word_seconds for word in words):
            flags.append("word_duration_outlier")
        if end - start > 30:
            flags.append("unit_over_30s")
        if any(score is not None and score < flag_edge_score for score in (first_score, last_score)):
            flags.append("low_edge_score")
        if start_shift > 0.25:
            flags.append("start_shift_over_250ms")
        if end_shift > 0.25:
            flags.append("end_shift_over_250ms")
        if aligned.get("seamBefore") or aligned.get("seamAfter"):
            flags.append("chunk_seam")
        required = any(flag in REQUIRED_FLAGS for flag in flags)
        rank = (0 if required else 1 if any(flag in LISTEN_FIRST_FLAGS for flag in flags)
                else 2 if "chunk_seam" in flags else 3)
        rows.append({
            "listenOrder": 0,
            "listenRequired": required,
            "rank": rank,
            "unitId": unit["sourceUnitId"],
            "english": " ".join(str(unit["english"]).split()),
            "chunkId": aligned.get("chunkId"),
            "parentStart": round(float(unit["start"]), 4),
            "parentEnd": round(float(unit["end"]), 4),
            "whisperxStart": round(start, 4),
            "whisperxEnd": round(end, 4),
            "startShiftSeconds": round(start_shift, 4),
            "endShiftSeconds": round(end_shift, 4),
            "pauseBeforeSeconds": round(before, 4) if before is not None else None,
            "pauseAfterSeconds": round(after, 4) if after is not None else None,
            "firstWordScore": first_score,
            "lastWordScore": last_score,
            "flags": ";".join(flags),
            "clip": f"review-snippets/{unit['sourceUnitId']}.wav",
            "clipSeconds": round(end - start, 4),
            "previousTail": " ".join(word["text"] for word in aligned_units[position - 1]["words"][-3:]) if position else "",
            "nextHead": (" ".join(word["text"] for word in aligned_units[position + 1]["words"][:3])
                         if position + 1 < len(aligned_units) else ""),
        })
    order = sorted(range(len(rows)), key=lambda index: (
        rows[index]["rank"], -max(rows[index]["startShiftSeconds"], rows[index]["endShiftSeconds"]), index))
    for number, index in enumerate(order, start=1):
        rows[index]["listenOrder"] = number
    return rows


def _write_review_csv(path: Path, rows: list[dict]) -> None:
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REVIEW_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _cut_review_clips(rows: list[dict], clip: Path, snippets: Path, *, offset: float = 0.0) -> None:
    """One WAV per unit, cut at exactly the candidate start and end (no padding).

    ``offset`` is the row time of the clip's first sample (the window start when the
    rows carry media times)."""
    import wave
    snippets.mkdir(parents=True, exist_ok=True)
    wanted = {Path(row["clip"]).name for row in rows}
    for stale in snippets.glob("*.wav"):
        if stale.name not in wanted:
            stale.unlink()
    with wave.open(str(clip), "rb") as source:
        rate, total = source.getframerate(), source.getnframes()
        for row in rows:
            first = max(0, int(round((row["whisperxStart"] - offset) * rate)))
            last = min(total, int(round((row["whisperxEnd"] - offset) * rate)))
            source.setpos(first)
            data = source.readframes(max(0, last - first))
            with wave.open(str(snippets / Path(row["clip"]).name), "wb") as out:
                out.setnchannels(source.getnchannels())
                out.setsampwidth(source.getsampwidth())
                out.setframerate(rate)
                out.writeframes(data)


REVIEW_PAGE_STYLE = """
:root { color-scheme: dark; --bg:#111318; --panel:#1b1f27; --line:#2b3240; --text:#e7ecf3; --muted:#9aa7b8;
        --accent:#7cc4ff; --ok:#6fd39b; --bad:#ff8a7a; --warn:#ffd27a; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }
main { max-width:920px; margin:0 auto; padding:28px 18px 120px; }
h1 { font-size:24px; margin:0 0 8px; } p { color:var(--muted); margin:6px 0; }
.bar { position:sticky; top:0; z-index:2; background:var(--bg); padding:10px 0; border-bottom:1px solid var(--line); }
.bar .stats { display:flex; flex-wrap:wrap; gap:14px; margin:6px 0; }
.bar button, .unit button { background:var(--panel); color:var(--text); border:1px solid var(--line); border-radius:8px;
        padding:6px 10px; font:inherit; font-size:14px; cursor:pointer; }
.bar button.on, .unit button.on { border-color:var(--accent); color:var(--accent); }
.unit button.on.ok { border-color:var(--ok); color:var(--ok); } .unit button.on.bad { border-color:var(--bad); color:var(--bad); }
.unit { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:12px 14px; margin:12px 0; }
.unit.required { border-left:4px solid var(--warn); }
.unit h3 { margin:0 0 4px; font-size:15px; font-weight:600; } .unit .en { color:var(--text); margin:4px 0; }
.unit .ctx { color:var(--muted); font-size:13px; } .unit audio { width:100%; margin:6px 0; }
.unit .meta { color:var(--muted); font-size:13px; font-family:ui-monospace,Menlo,monospace; }
.unit .flags span { display:inline-block; font-size:12px; color:var(--warn); border:1px solid #5a4a22; border-radius:6px; padding:0 6px; margin:2px 4px 2px 0; }
.unit .decide { display:flex; flex-wrap:wrap; gap:6px; margin-top:6px; }
.unit input { width:100%; margin-top:6px; background:#0d1015; color:var(--text); border:1px solid var(--line); border-radius:8px; padding:6px 8px; font:inherit; font-size:14px; }
.heard { font-size:13px; color:var(--muted); } .heard.done { color:var(--ok); }
"""

REVIEW_PAGE_SCRIPT = r"""
const DATA = JSON.parse(document.getElementById('data').textContent);
const KEY = 'whisperx-timeline-listening:' + DATA.anchorManifestSha256;
const BIN = 0.1, HEARD = DATA.heardFraction;
const DECISIONS = [['ok', '对', 'ok'], ['start_early', '开头带了上一句', 'bad'], ['start_late', '开头被切', 'bad'],
                   ['end_early', '结尾被切', 'bad'], ['end_late', '结尾带了下一句', 'bad'], ['other', '其他（写备注）', 'bad']];
let state = {};
try { state = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (error) { state = {}; }
let filter = 'all';
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (error) {} };
const entry = (id) => state[id] || (state[id] = {decision: null, note: '', bins: '', played: 0});
const bins = (row) => Math.max(1, Math.ceil(row.clipSeconds / BIN));
function heard(row) {
  const e = state[row.unitId]; if (!e || !e.bins) return 0;
  let count = 0; for (let i = 0; i < bins(row); i++) if (e.bins[i] === '1') count++;
  return count / bins(row);
}
function mark(row, from, to) {
  const e = entry(row.unitId), n = bins(row), cells = e.bins.padEnd(n, '0').split('');
  for (let i = Math.max(0, Math.floor(from / BIN)); i <= Math.min(n - 1, Math.floor(to / BIN)); i++) cells[i] = '1';
  e.bins = cells.join('');
}
const listened = (row) => (state[row.unitId] || {}).decision === 'ok' && heard(row) >= HEARD;
const problem = (row) => { const d = (state[row.unitId] || {}).decision; return d && d !== 'ok'; };
function summary() {
  const required = DATA.rows.filter((r) => r.listenRequired);
  const done = DATA.rows.filter(listened).length, requiredDone = required.filter(listened).length;
  const problems = DATA.rows.filter(problem).length;
  const need = Math.min(DATA.minListenedUnits, DATA.rows.length);
  const ready = problems === 0 && requiredDone === required.length && done >= need;
  document.getElementById('stats').innerHTML =
    `<span>已听并判「对」：<b>${done}</b> / ${DATA.rows.length} 句</span>` +
    `<span>必听：<b>${requiredDone}</b> / ${required.length}</span>` +
    `<span>有问题：<b>${problems}</b></span>` +
    `<span>${ready ? '✓ 可以导出去批准' : `批准需要：必听全部听完、至少 ${need} 句听完判「对」、没有问题句`}</span>`;
}
function card(row) {
  const e = state[row.unitId] || {};
  const el = document.createElement('article');
  el.className = 'unit' + (row.listenRequired ? ' required' : '');
  el.id = 'unit-' + row.unitId;
  const flags = row.flags ? row.flags.split(';').map((f) => `<span>${DATA.flagLabels[f] || f}</span>`).join('') : '';
  el.innerHTML = `<h3>${row.listenOrder}. ${row.unitId}${row.listenRequired ? ' · 必听' : ''}</h3>
    <div class="flags">${flags}</div>
    <p class="ctx">${row.previousTail ? '上一句结尾：…' + esc(row.previousTail) : '（窗口开头）'}</p>
    <p class="en">${esc(row.english)}</p>
    <p class="ctx">${row.nextHead ? '下一句开头：' + esc(row.nextHead) + '…' : '（窗口结尾）'}</p>
    <audio controls preload="none" src="${row.clip}"></audio>
    <div class="meta">新 ${row.whisperxStart.toFixed(3)} – ${row.whisperxEnd.toFixed(3)} s · 旧 ${row.parentStart.toFixed(3)} – ${row.parentEnd.toFixed(3)} s · 句首移 ${row.startShiftSeconds.toFixed(3)} s · 句尾移 ${row.endShiftSeconds.toFixed(3)} s</div>
    <div class="heard"></div>
    <div class="decide"></div>
    <input placeholder="备注：听到了什么（选「其他」时写清楚）" value="${esc(e.note || '')}">`;
  const audio = el.querySelector('audio');
  let last = 0;
  audio.addEventListener('play', () => { last = audio.currentTime; });
  audio.addEventListener('seeked', () => { last = audio.currentTime; });
  audio.addEventListener('timeupdate', () => {
    const now = audio.currentTime, step = now - last;
    if (!audio.paused && !audio.seeking && audio.playbackRate === 1 && step > 0 && step < 1.5) { mark(row, last, now); entry(row.unitId).played += step; refresh(); }
    last = now;
  });
  audio.addEventListener('ended', () => { if (audio.playbackRate === 1) mark(row, last, row.clipSeconds); refresh(); });
  const decide = el.querySelector('.decide');
  for (const [value, label, kind] of DECISIONS) {
    const button = document.createElement('button');
    button.textContent = label; button.dataset.value = value; button.className = kind;
    button.addEventListener('click', () => { entry(row.unitId).decision = value; refresh(); });
    decide.appendChild(button);
  }
  el.querySelector('input').addEventListener('input', (event) => { entry(row.unitId).note = event.target.value; save(); });
  function refresh() {
    const current = (state[row.unitId] || {}).decision, part = heard(row);
    for (const button of decide.children) button.classList.toggle('on', button.dataset.value === current);
    const label = el.querySelector('.heard');
    label.textContent = `已听 ${Math.round(part * 100)}%` + (part >= HEARD ? '' : `（需要 ${Math.round(HEARD * 100)}% 才算听过）`);
    label.classList.toggle('done', part >= HEARD);
    save(); summary();
  }
  refresh();
  return el;
}
function esc(text) { return String(text).replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]); }
function render() {
  const list = document.getElementById('list'); list.innerHTML = '';
  const rows = [...DATA.rows].sort((a, b) => a.listenOrder - b.listenOrder).filter((row) =>
    filter === 'all' || (filter === 'required' && row.listenRequired) || (filter === 'todo' && !listened(row) && !problem(row)) ||
    (filter === 'problems' && problem(row)));
  for (const row of rows) list.appendChild(card(row));
  for (const button of document.querySelectorAll('[data-filter]')) button.classList.toggle('on', button.dataset.filter === filter);
  summary();
}
document.querySelectorAll('[data-filter]').forEach((button) => button.addEventListener('click', () => { filter = button.dataset.filter; render(); }));
document.getElementById('export').addEventListener('click', () => {
  const units = {};
  for (const row of DATA.rows) {
    const e = state[row.unitId];
    if (!e || (!e.decision && !(e.bins || '').includes('1'))) continue;
    units[row.unitId] = {decision: e.decision, note: e.note || '', heardFraction: Number(heard(row).toFixed(3)),
                         playedSeconds: Number((e.played || 0).toFixed(2)), clipSeconds: row.clipSeconds};
  }
  const out = {schemaVersion: DATA.listeningSchema, anchorManifestSha256: DATA.anchorManifestSha256,
               wordsSha256: DATA.wordsSha256, exportedAt: new Date().toISOString(), units};
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'}));
  link.download = 'timeline-listening.json'; link.click();
});
render();
"""


def _write_review_html(path: Path, rows: list[dict], *, anchor_manifest_sha: str, words_sha: str,
                       min_listened_units: int) -> None:
    """The listening page: every unit, in listening order, each clip cut at the candidate edges.

    The page records per unit the reviewer's decision and how much of the clip actually
    played, keeps it in the browser, and exports ``timeline-listening.json``; ``--approve``
    takes that file. A clip that starts with the end of the previous sentence or cuts the
    first word means the start is wrong; the same at the end.
    """
    data = {
        "listeningSchema": LISTENING_SCHEMA,
        "anchorManifestSha256": anchor_manifest_sha,
        "wordsSha256": words_sha,
        "minListenedUnits": min_listened_units,
        "heardFraction": HEARD_FRACTION,
        "flagLabels": FLAG_LABELS,
        "rows": [{key: row[key] for key in ("listenOrder", "listenRequired", "unitId", "english", "flags", "clip",
                                            "clipSeconds", "whisperxStart", "whisperxEnd", "parentStart", "parentEnd",
                                            "startShiftSeconds", "endShiftSeconds", "previousTail", "nextHead")}
                 for row in rows],
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    required = sum(1 for row in rows if row["listenRequired"])
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>WhisperX 时间轴听审</title>
<style>{REVIEW_PAGE_STYLE}</style>
<main>
<h1>时间轴听审</h1>
<p>每段音频<b>正好</b>从新时间轴的句首切到句尾，没有前后垫音。听开头：有没有带上一句的尾音、第一个词有没有被切掉一点；听结尾：最后一个词有没有被切掉、有没有带下一句的开头。卡片按要听的先后排：必听（{required} 句）在最前，然后是句首或句尾分数低、比旧时间轴移动大的句子，再后是两段对齐交界的句子。</p>
<p>判断会存在这个浏览器里；听完点「导出」，把下载的 <code>timeline-listening.json</code> 交给 <code>--approve --review-file</code>。页面记录每段以 1 倍速实际播放了多少（快放不算听过），批准收据只写真正听过的句子；判了任何一句有问题就不能批准。机器审核不是人工批准。</p>
<div class="bar">
  <div class="stats" id="stats"></div>
  <button data-filter="all">全部</button> <button data-filter="required">必听</button>
  <button data-filter="todo">没听完</button> <button data-filter="problems">有问题</button>
  <button id="export">导出 timeline-listening.json</button>
</div>
<div id="list"></div>
</main>
<script id="data" type="application/json">{payload}</script>
<script>{REVIEW_PAGE_SCRIPT}</script>
</html>
"""
    path.write_text(page, encoding="utf-8")


def _build_package(parent: dict, *, manifest_path: Path, manifest: dict,
                   words_path: Path, review_csv: Path,
                   parent_package_path: Path, parent_package: dict,
                   approved: bool, reviewer: str | None, reviewed_at: str | None,
                   note: str, approval_evidence: dict | None = None) -> dict:
    package = copy.deepcopy(parent)
    package["schemaVersion"] = PACKAGE_SCHEMA
    package["status"] = "ready_for_translation" if approved else "machine_candidate_requires_review"
    package["translationEligible"] = bool(approved)
    manifest_artifact = _manifest_ref(manifest_path, manifest)
    words_artifact = _evidence(words_path)
    package["source"] = copy.deepcopy(parent["source"])
    package["transcript"] = {
        **(copy.deepcopy(parent.get("transcript") or {})),
        "model": "whisperx",                 # the timeline-package marker sfa.py looks for, whichever aligner ran
        "artifact": words_artifact,
        "note": "WhisperX wav2vec2 forced alignment of the frozen approved text; text unchanged.",
    }
    package["anchors"] = {
        **(copy.deepcopy(parent.get("anchors") or {})),
        "artifact": manifest_artifact,
        "sourceUnitCount": len(manifest["sourceUnits"]),
        "policy": copy.deepcopy(manifest.get("policy") or {}),
        "input": {
            "mfaSegmentsSha256": words_artifact["sha256"],
            "note": "Field name retained for the sentence-first schema; binds whisperx-words.json.",
        },
    }
    package["units"] = [{
        "sourceUnitId": unit["sourceUnitId"],
        "english": unit["english"],
        "start": unit["start"],
        "end": unit["end"],
        "pauseAfterSeconds": unit.get("boundary", {}).get("pauseAfterSeconds", 0.0),
    } for unit in manifest["sourceUnits"]]
    checks = ({key: "approved" for key in
               ("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries")}
              if approved else {key: "pending" for key in
                                ("sourceIdentity", "transcriptCompleteness", "wordAlignment",
                                 "sentenceAndPauseBoundaries")})
    review = {
        "schemaVersion": "sermon-english-source-review-v1",
        "humanApproval": bool(approved),
        "reviewer": reviewer if approved else None,
        "reviewedAt": reviewed_at if approved else None,
        "checks": checks,
        "reviewedSourceUnitIds": [unit["sourceUnitId"] for unit in manifest["sourceUnits"]] if approved else [],
        "anchorManifestJsonSha256": sha256_json(manifest),
        "alignedSegmentsSha256": words_artifact["sha256"],
        "reviewFile": str(review_csv),
        "reviewFileSha256": sha256_file(review_csv),
        "note": note,
        "checksInheritedFromParent": (["sourceIdentity", "transcriptCompleteness",
                                      "sentenceAndPauseBoundaries"] if approved else []),
    }
    if approval_evidence is not None:
        review["evidence"] = approval_evidence
    package["review"] = review
    package["evidence"] = [
        _package_ref(parent_package_path, parent_package),
        manifest_artifact,
        words_artifact,
        _evidence(review_csv),
    ]
    window = parent.get("source", {}).get("approvedWindow")
    if isinstance(window, dict) and isinstance(window.get("evidence"), dict):
        package["evidence"].append(window["evidence"])
    return package


def _build_receipt(*, parent_package_path: Path, parent_package: dict,
                   parent_anchor_path: Path, parent_anchor: dict,
                   manifest_path: Path, manifest: dict,
                   package_path: Path, package: dict,
                   words_path: Path, segments_path: Path,
                   review_csv: Path, review_html: Path,
                   clip: Path, runtime: dict, result: dict,
                   units: list[dict], aligned_units: list[dict],
                   shifts: dict, issues: list[dict],
                   approved: bool, reviewer: str | None, reviewed_at: str | None,
                   aligner: str = "whisperx", rules: dict | None = None) -> dict:
    rules = rules or {}
    structure_counts = rules.get("structure") or timeline_rules.structure(aligned_units)
    aligner_label = "WhisperX wav2vec2" if aligner == "whisperx" else "Cohere Transcribe 2"
    return {
        "schemaVersion": SCHEMA,
        "status": "approved" if approved else "machine_candidate_requires_review",
        "limitations": [
            f"{aligner_label} times are forced-alignment estimates, not human word-level Gold.",
            "Boundary rules are deterministic post-processing of that estimate; they are not human timing Gold either.",
            "A machine review is never human approval.",
            "The approval receipt names the units the reviewer actually heard; the others are not individually heard.",
            "Changing the Layer 1 timeline invalidates every locale; rebuild downstream for a new run.",
        ],
        "aligner": aligner,
        "rules": rules,
        "parent": {
            "package": _package_ref(parent_package_path, parent_package),
            "anchor": _manifest_ref(parent_anchor_path, parent_anchor),
            "humanApproval": bool((parent_package.get("review") or {}).get("humanApproval")),
        },
        "source": {
            "media": str(copy.deepcopy(parent_package.get("source", {}).get("media", {}))),
            "window": copy.deepcopy(parent_package.get("source", {}).get("approvedWindow", {})),
            "clip": _evidence(clip),
        },
        "text": {
            "sha256": sha256_json([" ".join(str(unit["english"]).split()) for unit in units]),
            "sourceUnitsSha256": sha256_json([unit["sourceUnitId"] for unit in units]),
            "unitCount": len(units),
            "wordCount": sum(len(unit["words"]) for unit in units),
        },
        "runtime": runtime,
        "alignment": {
            "resultSha256": sha256_json(result),
            "chunkCount": len(result.get("chunks", [])),
            "wordCount": sum(len(unit["words"]) for unit in aligned_units),
            "resultElapsedSeconds": result.get("elapsedSeconds"),
            "producerElapsedSeconds": result.get("producerElapsedSeconds"),
            "attemptCounts": result.get("attemptCounts", {}),
        },
        "structure": {
            **structure_counts,
            "seamOverlapsResolved": sum(1 for issue in issues if issue.get("type") == "seam_overlap_resolved"),
            "maxWordSeconds": round(max((word["end"] - word["start"] for unit in aligned_units
                                         for word in unit["words"]), default=0.0), 6),
        },
        "shifts": shifts,
        "issues": issues[:500],
        "issueCount": len(issues),
        "outputs": {
            "anchorManifest": _manifest_ref(manifest_path, manifest),
            "package": _package_ref(package_path, package),
            "words": _evidence(words_path),
            "segments": _evidence(segments_path),
            "reviewCsv": _evidence(review_csv),
            "reviewHtml": _evidence(review_html),
        },
        "approval": {
            "humanApproval": bool(approved),
            "reviewer": reviewer if approved else None,
            "reviewedAt": reviewed_at if approved else None,
            "reviewFileSha256": sha256_file(review_csv),
        },
    }


def _align(args: argparse.Namespace, units: list[dict], *, duration: float, clip: Path, out: Path,
           aligner: str, runtime_python: str, adapter: Path) -> dict:
    """Align window-relative units with context windows, then apply the deterministic rules.

    Shared by the English Source Package path and the anchor-manifest path. Returns the
    aligned units (window-relative), the alignment issues, the rules report, the raw
    adapter result and the runtime identity bound into the receipt and the manifest.
    """
    chunks = build_chunks(units, target_seconds=args.chunk_target_seconds,
                          max_seconds=args.chunk_max_seconds, gap_seconds=args.chunk_gap_seconds)
    window_policy = {"contextUnits": args.context_units, "contextPadSeconds": args.context_pad_seconds,
                     "contextMaxGapSeconds": args.context_max_gap_seconds,
                     "seamToleranceSeconds": args.seam_tolerance_seconds}
    chunks = add_context(chunks, units, duration=duration, context_units=args.context_units,
                         pad_seconds=args.context_pad_seconds, max_gap_seconds=args.context_max_gap_seconds)
    request = {
        "schemaVersion": REQUEST_SCHEMA,
        "audio": str(clip),
        "language": args.language,
        "device": args.device,
        "chunks": [{"id": chunk["id"], "start": chunk["window"]["start"], "end": chunk["window"]["end"],
                    "text": chunk["alignText"], "tokenCount": chunk["alignTokenCount"],
                    "core": {"start": chunk["start"], "end": chunk["end"],
                             "sourceUnitIds": [unit["sourceUnitId"] for unit in chunk["units"]]},
                    "context": chunk["context"]} for chunk in chunks],
        "alignmentWindow": window_policy,
    }
    request_path = out / "runtime-request.json"
    write_json(request_path, request)
    result_path = out / "runtime-result.json"
    result = _run_adapter(runtime_python, adapter, request_path, result_path,
                          device=args.device, language=args.language)
    aligned_units, issues = _validate_alignment(units, chunks, result, duration,
                                                max_word_seconds=args.max_word_seconds,
                                                flag_word_seconds=args.flag_word_seconds,
                                                seam_tolerance_seconds=args.seam_tolerance_seconds)
    rules_config = {
        "snap": bool(args.snap),
        "snapMaxShiftSeconds": args.snap_max_shift,
        "snapMaxDistanceSeconds": args.snap_max_distance,
        "snapMinSilenceSeconds": args.snap_min_silence,
        "silenceThresholdDb": args.silence_threshold_db,
        "silenceMinSeconds": args.silence_min_seconds,
        "minWordSeconds": args.min_word_seconds,
    }
    silences: list[dict] = []
    if rules_config["snap"]:
        silences = timeline_rules.detect_silence(
            clip, threshold_db=args.silence_threshold_db, min_seconds=args.silence_min_seconds)
    aligned_units, rules = timeline_rules.apply(
        aligned_units, silences=silences, window_start=0.0, duration=duration, config=rules_config)
    for code in ("zeroOrNegativeDuration", "overlappingAdjacentPairs", "nonMonotonicStarts"):
        _require(rules["structure"][code] == 0, "rules_structure_violation", f"{code}={rules['structure'][code]}")
    runtime = {
        **(result.get("model") or {}),
        "runtimePython": runtime_python,
        "adapter": str(adapter),
        "adapterSha256": sha256_file(adapter),
        "requestSha256": sha256_file(request_path),
        "resultSha256": sha256_file(result_path),
        "device": args.device,
        "language": args.language,
        "producerVersion": f"{aligner}-timeline-v3",
        "aligner": aligner,
        "alignmentWindow": window_policy,
    }
    return {"alignedUnits": aligned_units, "issues": issues, "rules": rules, "result": result,
            "runtime": runtime}


def _write_listening_page(out: Path, units: list[dict], aligned_units: list[dict], issues: list[dict], *,
                          clip: Path, clip_offset: float, manifest_path: Path, words_sha: str,
                          args: argparse.Namespace) -> tuple[list[dict], Path, Path, dict]:
    """Write the review CSV, the exact-boundary clips and the listening page.

    ``clip_offset`` is the media time of the clip's first sample: unit times in the rows
    are what the manifest says, the clips are cut from the window clip.
    """
    rows = _review_rows(units, aligned_units, issues, flag_word_seconds=args.flag_word_seconds,
                        flag_edge_score=args.flag_edge_score)
    review_csv = out / "timeline-review.csv"
    _write_review_csv(review_csv, rows)
    review_html = out / "timeline-review.html"
    if args.review_snippets:
        _cut_review_clips(rows, clip, out / "review-snippets", offset=clip_offset)
    _write_review_html(review_html, rows, anchor_manifest_sha=sha256_file(manifest_path),
                       words_sha=words_sha, min_listened_units=args.min_listened_units)
    policy = {
        "requiredUnitIds": [row["unitId"] for row in rows if row["listenRequired"]],
        "minListenedUnits": min(args.min_listened_units, len(rows)),
        "heardFraction": HEARD_FRACTION,
        "flagEdgeScore": args.flag_edge_score,
        "clips": "exact candidate unit start/end, no padding" if args.review_snippets else "not cut",
    }
    return rows, review_csv, review_html, policy


def _validate_parent(package_path: Path, package: dict, media_path: Path | None) -> tuple[dict, Path, Path, dict, float, float]:
    _require(package.get("schemaVersion") == PACKAGE_SCHEMA, "parent_package_schema")
    _require(not is_gemini(package), "gemini_native_timeline", RESUME)
    _require(package.get("translationEligible") is True, "parent_not_translation_eligible")
    review = package.get("review") or {}
    _require(review.get("humanApproval") is True, "parent_not_human_approved")
    anchors = package.get("anchors") or {}
    anchor_path = resolve_path((anchors.get("artifact") or {}).get("path", ""))
    _require(anchor_path.is_file(), "parent_anchor_missing", str(anchor_path))
    _require(sha256_file(anchor_path) == (anchors.get("artifact") or {}).get("sha256"), "parent_anchor_sha_changed")
    manifest = read_json(anchor_path, "parent anchor manifest")
    _require(not is_gemini(manifest), "gemini_native_timeline", RESUME)
    _require(manifest.get("schemaVersion") == ANCHOR_SCHEMA, "parent_anchor_schema")
    _require(isinstance(manifest.get("sourceUnits"), list) and manifest["sourceUnits"], "parent_units_missing")
    window = (package.get("source") or {}).get("approvedWindow") or {}
    _require(window.get("humanApproval") is True and window.get("status") == "approved", "window_not_approved")
    start, end = window.get("start"), window.get("end")
    _require(_finite(start) and _finite(end) and 0 <= start < end, "window_invalid")
    media = package.get("source", {}).get("media") or {}
    expected_media_sha = media.get("sha256")
    _require(isinstance(expected_media_sha, str), "parent_media_sha_missing")
    if media_path is None:
        media_path = resolve_path(media.get("file", ""))
    _require(media_path.is_file(), "media_missing", str(media_path))
    _require(sha256_file(media_path) == expected_media_sha, "media_sha_changed", str(media_path))
    duration = float(end) - float(start)
    _require(duration > 0, "window_empty")
    return manifest, anchor_path, media_path, package, float(start), duration


def run_candidate(args: argparse.Namespace) -> int:
    package_path = args.english_source.resolve()
    parent_package = read_json(package_path, "parent English Source Package")
    manifest, parent_anchor_path, media_path, _, window_start, duration = _validate_parent(
        package_path, parent_package, args.media.resolve() if args.media else None)
    if args.window_start is not None:
        _require(abs(args.window_start - window_start) <= 0.001, "window_start_override_mismatch")
    if args.window_end is not None:
        _require(abs(args.window_end - (window_start + duration)) <= 0.001, "window_end_override_mismatch")
    units = manifest["sourceUnits"]
    aligner = str(getattr(args, "aligner", "whisperx") or "whisperx")
    runtime_python = args.runtime_python or os.environ.get(
        "COHERE_PYTHON" if aligner == "cohere" else "WHISPERX_PYTHON", "")
    adapter = (args.adapter or Path("tools") / "ops" / f"{aligner}_align_runtime.py").resolve()
    parent_anchor_sha = sha256_file(parent_anchor_path)
    out = args.out.resolve()
    _require(not gemini_destination(out), "gemini_native_timeline", RESUME)
    out.mkdir(parents=True, exist_ok=True)
    clip = out / "source-clip.wav"
    _clip_audio(media_path, clip, window_start, duration)
    aligned = _align(args, units, duration=duration, clip=clip, out=out, aligner=aligner,
                     runtime_python=runtime_python, adapter=adapter)
    aligned_units, issues, rules = aligned["alignedUnits"], aligned["issues"], aligned["rules"]
    result, runtime = aligned["result"], aligned["runtime"]
    text_sha = sha256_json([" ".join(str(unit["english"]).split()) for unit in units])
    words = _build_flat_words(aligned_units)
    words_path = out / f"{aligner}-words.json"
    write_json(words_path, words)
    words_sha = sha256_file(words_path)
    new_manifest = _build_manifest(
        manifest, aligned_units, parent_anchor=parent_anchor_path,
        parent_anchor_sha=parent_anchor_sha, words_sha=words_sha, text_sha=text_sha,
        source={"mediaSha256": (parent_package.get("source", {}).get("media") or {}).get("sha256"),
                "mediaDurationSeconds": (parent_package.get("source", {}).get("media") or {}).get("durationSeconds")},
        runtime=runtime,
        window={"start": window_start, "end": window_start + duration},
        aligner=aligner, rules=rules)
    manifest_path = out / "anchor-manifest.json"
    write_json(manifest_path, new_manifest)
    segments_path = out / f"{aligner}-aligned-segments.json"
    write_json(segments_path, _build_segments(aligned_units, units))
    shifts = _shift_summary(units, aligned_units)
    review_rows, review_csv, review_html, listening_policy = _write_listening_page(
        out, units, aligned_units, issues, clip=clip, clip_offset=0.0, manifest_path=manifest_path,
        words_sha=words_sha, args=args)
    package = _build_package(
        parent_package, manifest_path=manifest_path, manifest=new_manifest,
        words_path=words_path, review_csv=review_csv,
        parent_package_path=package_path, parent_package=parent_package,
        approved=False, reviewer=None, reviewed_at=None,
        note=f"Timeline-only revision candidate: {aligner} forced alignment of the approved text "
             "plus deterministic boundary rules; text/window inherited from the parent approval; "
             "word alignment requires operator review.")
    package_path_out = out / "english-source.json"
    write_json(package_path_out, package)
    receipt = _build_receipt(
        parent_package_path=package_path, parent_package=parent_package,
        parent_anchor_path=parent_anchor_path, parent_anchor=manifest,
        manifest_path=manifest_path, manifest=new_manifest,
        package_path=package_path_out, package=package,
        words_path=words_path, segments_path=segments_path,
        review_csv=review_csv, review_html=review_html, clip=clip,
        runtime=runtime, result=result, units=units, aligned_units=aligned_units,
        shifts=shifts, issues=issues, approved=False, reviewer=None, reviewed_at=None,
        aligner=aligner, rules=rules)
    receipt["review"] = listening_policy
    write_json(out / f"{aligner}-timeline-receipt.json", receipt)
    print(json.dumps({
        "out": str(out), "status": receipt["status"], "units": len(units), "words": len(words),
        "startShiftP50Seconds": shifts["start"]["p50"], "startShiftP95Seconds": shifts["start"]["p95"],
        "unitsOver250ms": shifts["start"]["over250ms"], "issues": len(issues),
        "seamOverlapsResolved": sum(1 for issue in issues if issue["type"] == "seam_overlap_resolved"),
        "requiredListening": len(listening_policy["requiredUnitIds"]),
        "review": str(review_html),
    }, ensure_ascii=False))
    return 0


def _first_existing(out: Path, names: tuple[str, ...]) -> Path:
    for name in names:
        candidate = out / name
        if candidate.exists():
            return candidate
    return out / names[0]



def _probe_duration(media: Path) -> float:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(media)],
        check=True, capture_output=True, text=True)
    value = float(probe.stdout.strip())
    _require(value > 0, "media_duration_invalid", str(media))
    return value


def _shift_units(units: list[dict], delta: float) -> list[dict]:
    out = copy.deepcopy(units)
    for unit in out:
        unit["start"] = round(float(unit["start"]) + delta, 6)
        unit["end"] = round(float(unit["end"]) + delta, 6)
        for word in unit.get("words") or []:
            word["start"] = round(float(word["start"]) + delta, 6)
            word["end"] = round(float(word["end"]) + delta, 6)
    return out


def _validate_anchor_manifest(path: Path, media: Path, window_start: float | None,
                              window_end: float | None) -> tuple[dict, float, float, float]:
    manifest = read_json(path, "anchor manifest")
    _require(not is_gemini(manifest), "gemini_native_timeline", RESUME)
    _require(manifest.get("schemaVersion") == ANCHOR_SCHEMA, "anchor_manifest_schema")
    units = manifest.get("sourceUnits")
    _require(isinstance(units, list) and bool(units), "anchor_units_missing")
    _require(media.is_file(), "media_missing", str(media))
    duration = _probe_duration(media)
    expected_sha = (manifest.get("input") or {}).get("mediaSha256")
    if expected_sha:
        _require(sha256_file(media) == expected_sha, "media_sha_changed", str(media))
    start = float(window_start) if window_start is not None else 0.0
    end = float(window_end) if window_end is not None else duration
    _require(0 <= start < end <= duration + 0.05, "window_invalid", f"{start}-{end}")
    for unit in units:
        _require(bool(unit.get("english")) and bool(unit.get("words")),
                 "anchor_unit_incomplete", str(unit.get("sourceUnitId")))
    return manifest, start, end, end - start


def _build_anchor_manifest(parent: dict, aligned_units: list[dict], *, parent_path: Path,
                           parent_sha: str, words_sha: str, text_sha: str, runtime: dict,
                           aligner: str, rules: dict, window: dict) -> dict:
    manifest = copy.deepcopy(parent)
    units = manifest.get("sourceUnits")
    _require(isinstance(units, list) and len(units) == len(aligned_units),
             "anchor_unit_count_changed")
    updated = []
    for unit, aligned in zip(units, aligned_units):
        _require(unit.get("sourceUnitId") == aligned["sourceUnitId"], "unit_identity_reordered")
        new = copy.deepcopy(unit)
        words = aligned["words"]
        new["words"] = words
        new["start"] = round(words[0]["start"], 6)
        new["end"] = round(words[-1]["end"], 6)
        boundary = copy.deepcopy(new.get("boundary") or {})
        boundary["pauseAfterSeconds"] = 0.0
        new["boundary"] = boundary
        updated.append(new)
    for index, unit in enumerate(updated):
        next_start = updated[index + 1]["start"] if index + 1 < len(updated) else unit["end"]
        unit["boundary"]["pauseAfterSeconds"] = round(max(0.0, next_start - unit["end"]), 6)
    manifest["sourceUnits"] = updated
    manifest["status"] = "machine_anchor_candidate_requires_review"
    manifest["releaseEligible"] = False
    policy = copy.deepcopy(manifest.get("policy") or {})
    policy["timingBasis"] = f"{aligner}_forced_alignment"
    policy["timelineProducer"] = f"{aligner}-timeline-v3"
    policy["timelineRules"] = rules.get("rulesVersion")
    policy["timelineRulesConfig"] = rules.get("config")
    manifest["policy"] = policy
    input_value = copy.deepcopy(manifest.get("input") or {})
    input_value.update({
        "parentAnchor": str(parent_path),
        "parentAnchorSha256": parent_sha,
        "textSha256": text_sha,
        "wordsSha256": words_sha,
        "timingKind": f"{aligner}_forced_alignment_estimate",
        "aligner": runtime,
        "rules": rules,
        "windowStartSeconds": window["start"],
        "windowEndSeconds": window["end"],
    })
    manifest["input"] = input_value
    human = copy.deepcopy(manifest.get("humanReview") or {})
    human["wordAlignment"] = "pending"
    manifest["humanReview"] = human
    counts = copy.deepcopy(manifest.get("counts") or {})
    counts["sourceUnits"] = len(updated)
    counts["sourceWords"] = sum(len(unit["words"]) for unit in updated)
    manifest["counts"] = counts
    return manifest


def _build_anchor_receipt(*, parent_path: Path, parent_manifest: dict, manifest_path: Path,
                          manifest: dict, words_path: Path, segments_path: Path,
                          review_csv: Path, review_html: Path, clip: Path, runtime: dict,
                          result: dict, units: list[dict], aligned_units: list[dict],
                          shifts: dict, issues: list[dict], aligner: str, rules: dict,
                          window: dict, approved: bool = False, reviewer: str | None = None,
                          reviewed_at: str | None = None) -> dict:
    structure_counts = rules.get("structure") or timeline_rules.structure(aligned_units)
    return {
        "schemaVersion": SCHEMA,
        "mode": "anchor_manifest",
        "status": "approved" if approved else "machine_candidate_requires_review",
        "aligner": aligner,
        "rules": rules,
        "limitations": [
            f"{aligner} times are forced-alignment estimates, not human word-level Gold.",
            "Boundary rules are deterministic post-processing of that estimate.",
            "A machine review is never human approval.",
            "The approval receipt names the units the reviewer actually heard; the others are not individually heard.",
            "Changing this timeline invalidates every locale built from the manifest.",
        ],
        "parent": {
            "anchor": _manifest_ref(parent_path, parent_manifest),
            "humanReview": copy.deepcopy(parent_manifest.get("humanReview") or {}),
        },
        "source": {
            "media": copy.deepcopy(parent_manifest.get("input") or {}),
            "window": {"start": window["start"], "end": window["end"]},
            "clip": _evidence(clip),
        },
        "text": {
            "sha256": sha256_json([" ".join(str(unit["english"]).split()) for unit in units]),
            "sourceUnitsSha256": sha256_json([unit["sourceUnitId"] for unit in units]),
            "unitCount": len(units),
            "wordCount": sum(len(unit["words"]) for unit in units),
        },
        "runtime": runtime,
        "alignment": {
            "resultSha256": sha256_json(result),
            "chunkCount": len(result.get("chunks", [])),
            "wordCount": sum(len(unit["words"]) for unit in aligned_units),
            "resultElapsedSeconds": result.get("elapsedSeconds"),
            "producerElapsedSeconds": result.get("producerElapsedSeconds"),
            "attemptCounts": result.get("attemptCounts", {}),
        },
        "structure": {
            **structure_counts,
            "seamOverlapsResolved": sum(1 for issue in issues if issue.get("type") == "seam_overlap_resolved"),
            "maxWordSeconds": round(max((word["end"] - word["start"] for unit in aligned_units
                                         for word in unit["words"]), default=0.0), 6),
        },
        "shifts": shifts,
        "issues": issues[:500],
        "issueCount": len(issues),
        "outputs": {
            "anchorManifest": _manifest_ref(manifest_path, manifest),
            "words": _evidence(words_path),
            "segments": _evidence(segments_path),
            "reviewCsv": _evidence(review_csv),
            "reviewHtml": _evidence(review_html),
        },
        "approval": {
            "humanApproval": bool(approved),
            "reviewer": reviewer if approved else None,
            "reviewedAt": reviewed_at if approved else None,
            "reviewFileSha256": sha256_file(review_csv),
        },
    }


def run_anchor_candidate(args: argparse.Namespace) -> int:
    manifest_path = args.anchor_manifest.resolve()
    media_path = args.media.resolve() if args.media else None
    _require(media_path is not None, "media_required_for_anchor_mode")
    manifest, window_start, window_end, duration = _validate_anchor_manifest(
        manifest_path, media_path, args.window_start, args.window_end)
    units = manifest["sourceUnits"]
    aligner = str(args.aligner)
    runtime_python = args.runtime_python or os.environ.get(
        "COHERE_PYTHON" if aligner == "cohere" else "WHISPERX_PYTHON", "")
    adapter = (args.adapter or Path("tools") / "ops" / f"{aligner}_align_runtime.py").resolve()
    relative = _shift_units(units, -window_start)
    out = args.out.resolve()
    _require(not gemini_destination(out), "gemini_native_timeline", RESUME)
    out.mkdir(parents=True, exist_ok=True)
    clip = out / "source-clip.wav"
    _clip_audio(media_path, clip, window_start, duration)
    aligned = _align(args, relative, duration=duration, clip=clip, out=out, aligner=aligner,
                     runtime_python=runtime_python, adapter=adapter)
    aligned_relative, issues, rules = aligned["alignedUnits"], aligned["issues"], aligned["rules"]
    result, runtime = aligned["result"], aligned["runtime"]
    aligned_units = _shift_units(aligned_relative, window_start)
    text_sha = sha256_json([" ".join(str(unit["english"]).split()) for unit in units])
    words = _build_flat_words(aligned_units)
    words_path = out / f"{aligner}-words.json"
    write_json(words_path, words)
    words_sha = sha256_file(words_path)
    new_manifest = _build_anchor_manifest(
        manifest, aligned_units, parent_path=manifest_path,
        parent_sha=sha256_file(manifest_path), words_sha=words_sha, text_sha=text_sha,
        runtime=runtime, aligner=aligner, rules=rules,
        window={"start": window_start, "end": window_end})
    manifest_out = out / "anchor-manifest.json"
    write_json(manifest_out, new_manifest)
    segments_path = out / f"{aligner}-aligned-segments.json"
    write_json(segments_path, _build_segments(aligned_units, units))
    shifts = _shift_summary(units, aligned_units)
    review_rows, review_csv, review_html, listening_policy = _write_listening_page(
        out, units, aligned_units, issues, clip=clip, clip_offset=window_start, manifest_path=manifest_out,
        words_sha=words_sha, args=args)
    receipt = _build_anchor_receipt(
        parent_path=manifest_path, parent_manifest=manifest, manifest_path=manifest_out,
        manifest=new_manifest, words_path=words_path, segments_path=segments_path,
        review_csv=review_csv, review_html=review_html, clip=clip, runtime=runtime,
        result=result, units=units, aligned_units=aligned_units, shifts=shifts,
        issues=issues, aligner=aligner, rules=rules,
        window={"start": window_start, "end": window_end})
    receipt["review"] = listening_policy
    write_json(out / f"{aligner}-timeline-receipt.json", receipt)
    print(json.dumps({
        "out": str(out), "mode": "anchor_manifest", "status": receipt["status"],
        "units": len(units), "words": len(words),
        "startShiftP50Seconds": shifts["start"]["p50"],
        "startShiftP95Seconds": shifts["start"]["p95"],
        "unitsOver250ms": shifts["start"]["over250ms"], "issues": len(issues),
        "seamOverlapsResolved": sum(1 for issue in issues if issue["type"] == "seam_overlap_resolved"),
        "requiredListening": len(listening_policy["requiredUnitIds"]),
        "review": str(review_html),
    }, ensure_ascii=False))
    return 0


def _check_anchor(out: Path, paths: dict[str, Path], receipt: dict) -> int:
    errors = []
    def expect(condition: bool, code: str) -> None:
        if not condition:
            errors.append(code)
    expect(receipt.get("schemaVersion") == SCHEMA, "receipt_schema")
    for name in ("anchorManifest", "words", "reviewCsv"):
        ref = (receipt.get("outputs") or {}).get(name) or {}
        path = paths["manifest"] if name == "anchorManifest" else paths["words"] if name == "words" else paths["reviewCsv"]
        expect(ref.get("sha256") == sha256_file(path), f"{name}_sha")
    manifest = read_json(paths["manifest"], "manifest")
    units = manifest.get("sourceUnits") or []
    expect(bool(units), "manifest_units")
    expect(manifest.get("status") == "machine_anchor_candidate_requires_review", "manifest_status")
    previous = 0.0
    for unit in units:
        words = unit.get("words") or []
        if not words:
            errors.append("unit_words_empty")
            continue
        if unit.get("start") != words[0].get("start") or unit.get("end") != words[-1].get("end"):
            errors.append("unit_span_mismatch")
        for word in words:
            start, end = word.get("start"), word.get("end")
            if not (_finite(start) and _finite(end) and start >= previous - 0.001 and end > start):
                errors.append("word_timeline_invalid")
                break
            previous = end
    html_ref = (receipt.get("outputs") or {}).get("reviewHtml") or {}
    html_path = out / "timeline-review.html"
    expect(html_path.is_file() and html_ref.get("sha256") == sha256_file(html_path), "reviewHtml_sha")
    approved_path = out / "anchor-manifest.approved.json"
    if approved_path.exists():
        approved = read_json(approved_path, "approved manifest")
        expect(approved.get("status") == "timing_approved", "approved_status")
        expect((approved.get("input") or {}).get("wordsSha256") == sha256_file(paths["words"]),
               "approved_words_binding")
        approval = read_json(out / "timeline-approval-receipt.json", "approval receipt")
        listened = (approval.get("listening") or {}).get("file") or {}
        if listened:
            listened_path = resolve_path(listened.get("path", ""))
            expect(listened_path.is_file() and sha256_file(listened_path) == listened.get("sha256")
                   == approval.get("reviewFileSha256"), "listening_file_sha")
    print(json.dumps({"out": str(out), "status": "pass" if not errors else "fail",
                      "errors": sorted(set(errors))}, ensure_ascii=False))
    return 0 if not errors else 1


def _approve_anchor(out: Path, paths: dict[str, Path], receipt: dict,
                    args: argparse.Namespace) -> int:
    _require(receipt.get("status") == "machine_candidate_requires_review", "candidate_not_pending")
    _require(receipt["outputs"]["anchorManifest"]["sha256"] == sha256_file(paths["manifest"]),
             "candidate_manifest_changed")
    _require(receipt["outputs"]["words"]["sha256"] == sha256_file(paths["words"]),
             "candidate_words_changed")
    manifest = read_json(paths["manifest"], "candidate manifest")
    review_file = (args.review_file or out / "timeline-listening.json").resolve()
    _require(review_file.is_file(), "listening_file_missing",
             f"{review_file}: listen on timeline-review.html, press export, pass the file with --review-file")
    listening = _listening_summary(review_file, paths["manifest"], manifest, receipt)
    aligner = str(receipt.get("aligner") or "cohere")
    basis = (f"Word alignment approved after listening to {listening['heardUnitCount']} of "
             f"{listening['unitCount']} units at exactly the candidate boundaries "
             f"({listening['mode']}; every required unit heard). Units not listed in "
             "listening.heardUnitIds were not individually heard.")
    approval = {
        "schemaVersion": "sermon-anchor-timeline-approval-v1",
        "status": "approved",
        "humanApproval": True,
        "reviewer": args.approve,
        "reviewedAt": args.approved_at,
        "aligner": aligner,
        "anchorManifestSha256": sha256_file(paths["manifest"]),
        "alignedWordsSha256": sha256_file(paths["words"]),
        "wordAlignmentBasis": basis,
        "reviewFile": str(review_file),
        "reviewFileSha256": sha256_file(review_file),
        "listening": listening,
        "candidateReceipt": _evidence(paths["receipt"]),
        "note": "Operator approved the timing-only anchor revision; English text and unit IDs "
                "inherit the parent manifest. " + basis,
    }
    approval_path = out / "timeline-approval-receipt.json"
    write_json(approval_path, approval)
    approved = copy.deepcopy(manifest)
    approved["status"] = "timing_approved"
    approved["timelineApproval"] = {
        "humanApproval": True,
        "reviewer": args.approve,
        "reviewedAt": args.approved_at,
        "basis": basis,
        "heardUnitIds": listening["heardUnitIds"],
        "evidence": _evidence(approval_path, approval),
    }
    human = copy.deepcopy(approved.get("humanReview") or {})
    human["wordAlignment"] = "approved"
    approved["humanReview"] = human
    approved_path = out / "anchor-manifest.approved.json"
    write_json(approved_path, approved)
    print(json.dumps({"out": str(out), "status": approved["status"],
                      "manifest": str(approved_path), "units": len(approved["sourceUnits"]),
                      "heardUnits": listening["heardUnitCount"], "mode": listening["mode"]},
                     ensure_ascii=False))
    return 0

def _candidate_paths(out: Path) -> dict[str, Path]:
    """Resolve candidate files.

    The word/segment/receipt file names are historical: runs produced with
    WhisperX keep the whisperx-* names, Cohere runs write cohere-* names, and
    the generic names are accepted too. Old approved packages stay readable.
    """
    return {
        "package": out / "english-source.json",
        "manifest": out / "anchor-manifest.json",
        "words": _first_existing(out, ("cohere-words.json", "alignment-words.json",
                                       "whisperx-words.json")),
        "segments": _first_existing(out, ("cohere-aligned-segments.json",
                                          "alignment-segments.json",
                                          "whisperx-aligned-segments.json")),
        "receipt": _first_existing(out, ("timeline-receipt.json",
                                         "cohere-timeline-receipt.json",
                                         "whisperx-timeline-receipt.json")),
        "reviewCsv": out / "timeline-review.csv",
    }


def _listening_summary(path: Path, manifest_path: Path, manifest: dict, receipt: dict) -> dict:
    """What the reviewer heard, from the file the listening page exported; refuse what is not enough."""
    listening = read_json(path, "timeline listening file")
    _require(isinstance(listening, dict) and listening.get("schemaVersion") == LISTENING_SCHEMA,
             "listening_file_schema", "export timeline-listening.json from timeline-review.html")
    _require(listening.get("anchorManifestSha256") == sha256_file(manifest_path),
             "listening_file_for_another_candidate", str(path))
    entries = listening.get("units")
    _require(isinstance(entries, dict), "listening_file_units")
    unit_ids = [unit["sourceUnitId"] for unit in manifest["sourceUnits"]]
    unknown = sorted(set(entries) - set(unit_ids))
    _require(not unknown, "listening_unknown_units", ", ".join(unknown[:10]))
    for unit_id, entry in entries.items():
        _require(isinstance(entry, dict) and entry.get("decision") in (None, *LISTENING_DECISIONS),
                 "listening_bad_decision", unit_id)
        fraction = entry.get("heardFraction", 0)
        _require(_finite(fraction) and 0 <= fraction <= 1, "listening_bad_heard_fraction", unit_id)
    problems = {unit_id: entry["decision"] for unit_id, entry in entries.items()
                if entry.get("decision") not in (None, "ok")}
    _require(not problems, "listening_found_problems",
             json.dumps(problems, ensure_ascii=False) + "; do not approve this timeline")
    heard = [unit_id for unit_id in unit_ids
             if (entries.get(unit_id) or {}).get("decision") == "ok"
             and float((entries.get(unit_id) or {}).get("heardFraction", 0)) >= HEARD_FRACTION]
    policy = receipt.get("review") or {}
    required = list(policy.get("requiredUnitIds") or [])
    missing = [unit_id for unit_id in required if unit_id not in set(heard)]
    _require(not missing, "listening_required_units_not_heard", ", ".join(missing[:20]))
    minimum = min(int(policy.get("minListenedUnits", 20)), len(unit_ids))
    _require(len(heard) >= minimum, "listening_too_few_units", f"{len(heard)} heard, {minimum} needed")
    seconds = {unit["sourceUnitId"]: float(unit["end"]) - float(unit["start"]) for unit in manifest["sourceUnits"]}
    return {
        "schemaVersion": LISTENING_SCHEMA,
        "file": _evidence(path),
        "measuredBy": "timeline-review.html playback tracking",
        "heardFractionThreshold": HEARD_FRACTION,
        "mode": "all_units" if len(heard) == len(unit_ids) else "sampled",
        "unitCount": len(unit_ids),
        "heardUnitCount": len(heard),
        "heardUnitIds": heard,
        "requiredUnitIds": required,
        "minListenedUnits": minimum,
        "unitSeconds": round(sum(seconds.values()), 3),
        "heardSeconds": round(sum(seconds[unit_id] * float(entries[unit_id]["heardFraction"]) for unit_id in heard), 3),
        "exportedAt": listening.get("exportedAt"),
    }


def approve(args: argparse.Namespace) -> int:
    out = (args.from_dir or args.out).resolve()
    paths = _candidate_paths(out)
    receipt = read_json(paths["receipt"], "candidate receipt")
    if receipt.get("mode") == "anchor_manifest":
        return _approve_anchor(out, paths, receipt, args)
    _require(receipt.get("schemaVersion") == SCHEMA, "candidate_receipt_schema")
    _require(receipt.get("status") == "machine_candidate_requires_review", "candidate_not_pending")
    package = read_json(paths["package"], "candidate package")
    manifest = read_json(paths["manifest"], "candidate manifest")
    words = read_json(paths["words"], "candidate words")
    _require(receipt["outputs"]["package"]["sha256"] == sha256_file(paths["package"]), "candidate_package_changed")
    _require(receipt["outputs"]["anchorManifest"]["sha256"] == sha256_file(paths["manifest"]), "candidate_manifest_changed")
    _require(receipt["outputs"]["words"]["sha256"] == sha256_file(paths["words"]), "candidate_words_changed")
    aligner = str(receipt.get("aligner") or "whisperx")
    aligner_label = "WhisperX wav2vec2" if aligner == "whisperx" else "Cohere Transcribe 2"
    review_file = (args.review_file or out / "timeline-listening.json").resolve()
    _require(review_file.is_file(), "listening_file_missing",
             f"{review_file}: listen on timeline-review.html, press export, pass the file with --review-file")
    listening = _listening_summary(review_file, paths["manifest"], manifest, receipt)
    parent_path = resolve_path(receipt["parent"]["package"]["path"])
    parent_package = read_json(parent_path, "parent package")
    _require(sha256_file(parent_path) == receipt["parent"]["package"]["sha256"], "parent_package_changed")
    _require(len(manifest["sourceUnits"]) == len(parent_package.get("units", [])), "unit_count_changed")
    basis = (f"Word alignment approved after listening to {listening['heardUnitCount']} of "
             f"{listening['unitCount']} units at exactly the candidate boundaries "
             f"({listening['mode']}; every required unit heard). Units not listed in "
             "listening.heardUnitIds were not individually heard.")
    approval_receipt = {
        "schemaVersion": "sermon-english-source-review-v1",
        "status": "approved",
        "humanApproval": True,
        "reviewer": args.approve,
        "reviewedAt": args.approved_at,
        "checks": {key: "approved" for key in
                   ("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries")},
        "checksInheritedFromParent": ["sourceIdentity", "transcriptCompleteness", "sentenceAndPauseBoundaries"],
        "wordAlignmentBasis": basis,
        "reviewedSourceUnitIds": [unit["sourceUnitId"] for unit in manifest["sourceUnits"]],
        "anchorManifestJsonSha256": sha256_json(manifest),
        "alignedSegmentsSha256": sha256_file(paths["words"]),
        "reviewFile": str(review_file),
        "reviewFileSha256": sha256_file(review_file),
        "listening": listening,
        "candidateReceipt": _evidence(paths["receipt"]),
        "note": "Operator approved the timing-only revision. Text and source window inherit the "
                "parent approval (reviewedSourceUnitIds is that inherited text coverage). "
                f"{aligner_label} word alignment plus boundary rules: " + basis,
    }
    approval_path = out / "timeline-approval-receipt.json"
    write_json(approval_path, approval_receipt)
    approved = _build_package(
        parent_package, manifest_path=paths["manifest"], manifest=manifest,
        words_path=paths["words"], review_csv=review_file,
        parent_package_path=parent_path, parent_package=parent_package,
        approved=True, reviewer=args.approve, reviewed_at=args.approved_at,
        note="Timing-only revision approved by the operator; English text and source window "
             f"inherit the parent approval. {aligner_label} word alignment plus boundary rules: " + basis,
        approval_evidence=_evidence(approval_path, approval_receipt))
    approved_path = out / "english-source.approved.json"
    write_json(approved_path, approved)
    print(json.dumps({"out": str(out), "status": approved["status"],
                      "package": str(approved_path), "units": len(approved["units"]),
                      "heardUnits": listening["heardUnitCount"], "mode": listening["mode"]}, ensure_ascii=False))
    return 0


def check(out: Path) -> int:
    out = out.resolve()
    paths = _candidate_paths(out)
    receipt = read_json(paths["receipt"], "receipt")
    if receipt.get("mode") == "anchor_manifest":
        return _check_anchor(out, paths, receipt)
    errors = []
    def expect(condition: bool, code: str) -> None:
        if not condition:
            errors.append(code)
    expect(receipt.get("schemaVersion") == SCHEMA, "receipt_schema")
    for name, path in (("package", paths["package"]), ("anchorManifest", paths["manifest"]),
                       ("words", paths["words"]), ("reviewCsv", paths["reviewCsv"])):
        ref = (receipt.get("outputs") or {}).get(name) or {}
        expect(ref.get("sha256") == sha256_file(path), f"{name}_sha")
    package = read_json(paths["package"], "package")
    manifest = read_json(paths["manifest"], "manifest")
    expect((package.get("anchors") or {}).get("artifact", {}).get("sha256") == sha256_file(paths["manifest"]),
           "package_manifest_binding")
    expect((package.get("transcript") or {}).get("artifact", {}).get("sha256") == sha256_file(paths["words"]),
           "package_words_binding")
    units = manifest.get("sourceUnits") or []
    expect(bool(units), "manifest_units")
    previous = 0.0
    for unit in units:
        words = unit.get("words") or []
        if not words:
            errors.append("unit_words_empty")
            continue
        if unit.get("start") != words[0].get("start") or unit.get("end") != words[-1].get("end"):
            errors.append("unit_span_mismatch")
        for word in words:
            start, end = word.get("start"), word.get("end")
            if not (_finite(start) and _finite(end) and start >= previous - 0.001 and end > start):
                errors.append("word_timeline_invalid")
                break
            previous = end
    html_ref = (receipt.get("outputs") or {}).get("reviewHtml") or {}
    html_path = out / "timeline-review.html"
    expect(html_path.is_file() and html_ref.get("sha256") == sha256_file(html_path), "reviewHtml_sha")
    approved_path = out / "english-source.approved.json"
    if approved_path.exists():
        approved = read_json(approved_path, "approved package")
        expect(approved.get("translationEligible") is True, "approved_not_eligible")
        expect((approved.get("review") or {}).get("humanApproval") is True, "approved_not_human")
        expect((approved.get("anchors") or {}).get("artifact", {}).get("sha256") == sha256_file(paths["manifest"]),
               "approved_manifest_binding")
        approval = read_json(out / "timeline-approval-receipt.json", "approval receipt")
        listened = (approval.get("listening") or {}).get("file") or {}
        if listened:
            listened_path = resolve_path(listened.get("path", ""))
            expect(listened_path.is_file() and sha256_file(listened_path) == listened.get("sha256")
                   == approval.get("reviewFileSha256"), "listening_file_sha")
    print(json.dumps({"out": str(out), "status": "pass" if not errors else "fail",
                      "errors": sorted(set(errors))}, ensure_ascii=False))
    return 0 if not errors else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--english-source", type=Path, help="parent approved Layer 1 english-source.json")
    parser.add_argument("--anchor-manifest", type=Path,
                        help="parent anchor manifest (podcast path: revise one manifest, no package)")
    parser.add_argument("--out", type=Path, required=True, help="candidate output directory")
    parser.add_argument("--media", type=Path, help="override media path (must match the parent hash)")
    parser.add_argument("--window-start", type=float, help="must match the parent window")
    parser.add_argument("--window-end", type=float, help="must match the parent window")
    parser.add_argument("--aligner", choices=("whisperx", "cohere"), default="cohere",
                        help="forced-alignment backend (default cohere; pass whisperx for the legacy path)")
    parser.add_argument("--runtime-python", default="",
                        help="isolated Python for the aligner (or WHISPERX_PYTHON / COHERE_PYTHON)")
    parser.add_argument("--adapter", type=Path, default=None,
                        help="aligner adapter (default tools/ops/<aligner>_align_runtime.py)")
    parser.add_argument("--snap", action=argparse.BooleanOptionalAction, default=False,
                        help="opt-in: move unit edges (and their edge words) onto nearby silence "
                             "midpoints; measured to reduce MFA agreement, so it is off by default")
    parser.add_argument("--snap-max-shift", type=float, default=0.20)
    parser.add_argument("--snap-max-distance", type=float, default=0.30)
    parser.add_argument("--snap-min-silence", type=float, default=0.15)
    parser.add_argument("--silence-threshold-db", type=float, default=-40.0)
    parser.add_argument("--silence-min-seconds", type=float, default=0.15)
    parser.add_argument("--min-word-seconds", type=float, default=0.01)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--language", default="en")
    parser.add_argument("--chunk-target-seconds", type=float, default=18.0)
    parser.add_argument("--chunk-max-seconds", type=float, default=24.0)
    parser.add_argument("--chunk-gap-seconds", type=float, default=1.0)
    parser.add_argument("--context-units", type=int, default=1,
                        help="neighbouring units aligned with each chunk on each side and then discarded")
    parser.add_argument("--context-pad-seconds", type=float, default=1.0,
                        help="audio beyond the outermost unit, never past half the gap to the next unit")
    parser.add_argument("--context-max-gap-seconds", type=float, default=3.0,
                        help="a neighbour further than this (parent timeline) is not used as context; pad instead")
    parser.add_argument("--seam-tolerance-seconds", type=float, default=0.12,
                        help="largest overlap between two chunks' edge words that is split at its midpoint")
    parser.add_argument("--max-word-seconds", type=float, default=5.0)
    parser.add_argument("--flag-word-seconds", type=float, default=2.5)
    parser.add_argument("--flag-edge-score", type=float, default=0.4,
                        help="first/last word alignment score below this orders the unit early (uncalibrated hint)")
    parser.add_argument("--min-listened-units", type=int, default=20,
                        help="units the reviewer must hear and accept before --approve, besides the required ones")
    parser.add_argument("--review-snippets", action=argparse.BooleanOptionalAction, default=True,
                        help="cut one exact-boundary clip per unit for the listening page")
    parser.add_argument("--approve", metavar="REVIEWER",
                        help="write the approved package from an existing candidate")
    parser.add_argument("--approved-at")
    parser.add_argument("--review-file", type=Path,
                        help="timeline-listening.json exported from timeline-review.html "
                             "(defaults to <out>/timeline-listening.json)")
    parser.add_argument("--from", dest="from_dir", type=Path,
                        help="candidate directory for --approve")
    parser.add_argument("--check", action="store_true", help="validate an existing candidate")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.check:
        return check(args.out)
    if args.approve:
        _require(bool(args.approved_at), "approval_time_required")
        return approve(args)
    if not args.runtime_python:
        args.runtime_python = os.environ.get(
            "COHERE_PYTHON" if args.aligner == "cohere" else "WHISPERX_PYTHON", "")
    _require(bool(args.runtime_python), "runtime_python_required")
    if args.anchor_manifest:
        _require(args.media is not None, "media_required_for_anchor_mode")
        return run_anchor_candidate(args)
    _require(bool(args.english_source), "parent_package_required")
    return run_candidate(args)


if __name__ == "__main__":
    raise SystemExit(main())
