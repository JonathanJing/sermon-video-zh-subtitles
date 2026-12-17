#!/usr/bin/env python3
"""Layer 1 sentence table for a single-speaker sermon.

  base           gpt-transcribe text chunks + the reference word times (raw-cohere.json or
                 raw-whisper.json) -> raw-text-base.json: the gpt-transcribe text as the word
                 stream, with rough times, cut into provisional sentences for the aligner
  build          a raw word file (+ optional machine fixes) -> anchor-manifest.json,
                 english-review.csv, layer1-summary.json, english-crosscheck.json,
                 english-boundaries.json
  revise         a candidate manifest + the reviewer's edits -> the final manifest and csv
  realign-raw    a revised manifest -> the aligner input for its (edited) text
  realign-apply  the aligner's answer -> the manifest with every unit's words re-timed, and
                 english-realign.json naming the units whose boundary moved

Gemini productions use only `revise` here. The weekly driver preserves native word times.

On the two-pass route (DEV-L1-005), the more accurate pass supplies the text.
`base` maps the gpt-transcribe tokens onto the reference recognizer's timed words only to
place the alignment windows; l1_whisperx.py then force-aligns that text (Cohere or WhisperX
adapter, with context windows) and `build` cuts sentences on the aligned times. The reference
recognizer's own text is the independent cross-check (--crosscheck-raw). `build` refuses a text
base that was not force-aligned. The older timing-pass base (the recognizer's text with
--text-chunks as the cross-check) is still built for runs that chose it.

Timing-pass base: segment text is assigned word by word inside its own segment, so a dropped
filler cannot drift across a pause. The text pass is never spliced into the word stream; `build`
aligns it per unit and records where the two passes disagree, so the reviewer sees both readings.

Sentences close on . ? ! except after a title, an initial or a known abbreviation ("Dr. Smith",
"the U.S. church", "Rev. 21"). A unit longer than --max-seconds is cut at the best-scored point:
the pause there, a comma or other mark before it, a conjunction after it, and how even the two
sides are; each side keeps at least two words, and there is no blind cut at the midpoint
(DEV-L1-006).

`revise` works on the candidate the reviewer saw, with that candidate's unit ids: replace a
unit's English, cut a unit before a word (splitBefore, used to give each scripture verse its own
unit), merge a unit into the previous one, or drop a unit. Units are renumbered after
it, so the receipt must bind the revised manifest, not the candidate.

This is the 2026-11-21 week-11 script with the episode-specific values turned into arguments.
"""
from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

# Keep this script usable as a standalone command in the deployment worktree.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages" / "production" / "src"))
from tongxing_production.source.english_boundaries import (  # noqa: E402,F401
    ABBREVIATIONS, BOOKS, CLOSERS, END, INITIALS, TITLE, binds_forward, closes, not_an_end,
)
from tongxing_production.source.legacy_timeline_guard import RESUME, gemini_destination, is_gemini  # noqa: E402

NORMAL = re.compile(r"[^0-9a-z']")
TEXT_SOURCE = ("timing-pass recognizer text (whisper-1 or Cohere segments), assigned per word inside its own pause "
               "segment; gpt-transcribe is the independent text cross-check and only feeds correction rules")
# The aligners' token rule (tools/ops/cohere_align_runtime.py, whisperx_align_runtime.py): a text
# word must hold at least one such token, or the aligner has nothing to time.
TOKEN = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)?", re.I)
ALNUM = re.compile(r"[0-9A-Za-z]")
CONJUNCTIONS = frozenset(("and", "but", "so", "because", "or", "then", "which", "that", "when", "if", "who",
                          "where", "while", "though", "although", "until", "unless", "since"))
MIN_CUT_WORDS = 2


def norm(text: str) -> str:
    return NORMAL.sub("", text.lower().replace("’", "'"))


def json_sha(value) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def media_sha(path: Path) -> tuple[str, float]:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    duration = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                               "-of", "csv=p=0", str(path)], check=True, capture_output=True,
                              text=True).stdout.strip()
    return digest.hexdigest(), float(duration)


def word_texts(words: list[dict], segments: list[dict]) -> list[str]:
    texts: list[str | None] = [None] * len(words)
    mid = [(w["start"] + w["end"]) / 2 for w in words]
    for seg in segments:
        lo, hi = float(seg["start"]), float(seg["end"])
        idx = [i for i, t in enumerate(mid) if lo - 0.05 <= t <= hi + 0.05]
        if not idx:
            continue
        tokens = str(seg.get("text", "")).split()
        if not tokens:
            continue
        if len(tokens) == len(idx):
            for k, i in enumerate(idx):
                texts[i] = tokens[k]
            continue
        a = [norm(words[i]["text"]) or "_" for i in idx]
        b = [norm(t) or "_" for t in tokens]
        matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
        blocks = [(m.a, m.b, m.size) for m in matcher.get_matching_blocks() if m.size]
        previous_end = 0
        for i1, j1, n in blocks:
            if i1 > 0:
                anchor = idx[i1 - 1]
                for t in range(previous_end, j1):
                    texts[anchor] = ((texts[anchor] or words[anchor]["text"]) + " " + tokens[t]).strip()
            for k in range(n):
                texts[idx[i1 + k]] = tokens[j1 + k]
            previous_end = j1 + n
    return [t if t else w["text"] for t, w in zip(texts, words)]


def cut_score(words: list[dict], i: int) -> float:
    """How good a cut before words[i] is: the pause, a mark before it, a conjunction after it, even sides."""
    gap = max(0.0, words[i]["start"] - words[i - 1]["end"])
    mark = 0.35 if words[i - 1]["text"].rstrip(CLOSERS).endswith((",", ";", ":", "—", "–")) else 0.0
    lead = 0.1 if norm(words[i]["text"]) in CONJUNCTIONS else 0.0
    left, right = words[i - 1]["end"] - words[0]["start"], words[-1]["end"] - words[i]["start"]
    balance = min(left, right) / max(left, right, 1e-6)
    return gap + mark + lead + 0.2 * balance


def chunk(words: list[dict], max_seconds: float) -> list[list[dict]]:
    """Cut a unit longer than max_seconds at its best-scored point, each side keeping two words or more."""
    if not words:
        return []
    if words[-1]["end"] - words[0]["start"] <= max_seconds or len(words) < 2 * MIN_CUT_WORDS:
        return [words]
    candidates = [i for i in range(MIN_CUT_WORDS, len(words) - MIN_CUT_WORDS + 1)
                  if not binds_forward(words[i - 1]["text"])]
    if not candidates:
        return [words]
    cut = max(candidates, key=lambda i: (round(cut_score(words, i), 6), -abs(i - len(words) / 2)))
    return chunk(words[:cut], max_seconds) + chunk(words[cut:], max_seconds)


def sentences(words: list[dict], max_seconds: float) -> list[list[dict]]:
    groups, current = [], []
    for index, word in enumerate(words):
        current.append(word)
        following = words[index + 1]["text"] if index + 1 < len(words) else None
        if closes(word["text"], following):
            groups.extend(chunk(current, max_seconds))
            current = []
    if current:
        groups.extend(chunk(current, max_seconds))
    return groups


def base_tokens(text: str) -> list[str]:
    """Whitespace words of a text, a word without a letter or digit (a dash, a lone quote) joined to its neighbour.

    The aligners time tokens of letters and digits; a word with none of them cannot be timed, and
    a sentence table keeps one timed word per written word."""
    out: list[str] = []
    pending, quotes = "", 0
    for token in text.split():
        if not ALNUM.search(token):
            quotes += token.count('"')
            # an opening mark goes with the next word, anything else (a dash, a closing mark) with the previous one
            opening = token.strip("“‘([{") == "" or (token == '"' and quotes % 2 == 1)
            if opening or not out:
                pending += token
            else:
                out[-1] += token
            continue
        quotes += token.count('"')
        out.append(pending + token)
        pending = ""
    if pending and out:
        out[-1] += pending
    return out


def tidy(text: str) -> str:
    return " ".join(base_tokens(re.sub(r"\s+([,.;:!?])", r"\1", text).strip()))


def renumber(units: list[dict]) -> None:
    for i, unit in enumerate(units):
        unit["sourceUnitId"] = f"u{i + 1:04d}"
    for i, unit in enumerate(units):
        nxt = units[i + 1]["start"] if i + 1 < len(units) else unit["end"]
        unit["boundary"]["pauseAfterSeconds"] = round(max(0.0, nxt - unit["end"]), 3)


def merge_groups(units: list[dict], merges: list[list[str]], dropped: set[str]) -> tuple[list[dict], list[dict]]:
    """Fold each group into its first unit, drop the listed units, renumber."""
    index = {unit["sourceUnitId"]: unit for unit in units}
    merged_from, absorbed = [], set()
    for group in merges:
        head = index.get(group[0])
        if head is None or any(uid in absorbed for uid in group):
            raise SystemExit(f"fixes: bad merge {group}")
        text, merged_words = head["english"], list(head["words"])
        for uid in group[1:]:
            tail = index.get(uid)
            if tail is None:
                raise SystemExit(f"fixes: bad merge tail {uid}")
            text = text.rstrip() + " " + tail["english"].strip()
            merged_words.extend(tail["words"])
            absorbed.add(uid)
        head.update({"english": text, "words": merged_words, "end": index[group[-1]]["end"],
                     "boundary": {"pauseAfterSeconds": 0.0,
                                  "clauseComplete": text.rstrip(CLOSERS).endswith(END)}})
        merged_from.append({"kept": head["sourceUnitId"], "absorbed": group[1:],
                            "seconds": round(head["end"] - head["start"], 2)})
    unknown = sorted(dropped - set(index))
    if unknown:
        raise SystemExit(f"fixes: unknown unit to drop {unknown}")
    units = [u for u in units if u["sourceUnitId"] not in absorbed and u["sourceUnitId"] not in dropped]
    for unit in units:
        unit["english"] = tidy(unit["english"])
    renumber(units)
    return units, merged_from


def apply_fixes(units: list[dict], fixes: dict) -> tuple[list[dict], dict]:
    """Machine fixes: regex rules everywhere or per unit, then merges and drops."""
    index = {unit["sourceUnitId"]: unit for unit in units}
    fixed = []
    for rule in fixes.get("global", []):
        for unit in units:
            before = unit["english"]
            unit["english"] = re.sub(rule["pattern"], rule["replacement"], unit["english"])
            if unit["english"] != before:
                fixed.append({"sourceUnitId": unit["sourceUnitId"], "kind": "global",
                              "pattern": rule["pattern"], "before": before, "after": unit["english"]})
    for unit_id, rules_for_unit in fixes.get("text", {}).items():
        unit = index.get(unit_id)
        if unit is None:
            raise SystemExit(f"fixes: unknown unit {unit_id}")
        for rule in rules_for_unit:
            before = unit["english"]
            unit["english"] = re.sub(rule["pattern"], rule["replacement"], unit["english"])
            if unit["english"] != before:
                fixed.append({"sourceUnitId": unit_id, "kind": "text", "pattern": rule["pattern"],
                              "before": before, "after": unit["english"]})
    dropped = set(fixes.get("drop", []))
    units, merged_from = merge_groups(units, fixes.get("merge", []), dropped)
    return units, {"fixes": fixed, "merges": merged_from, "dropped": sorted(dropped)}


def second_pass(units: list[dict], chunks: list[dict]) -> dict[str, dict]:
    """Per unit, the text-pass words aligned to the unit's own words, and whether the passes agree."""
    flat = [(ui, word) for ui, unit in enumerate(units) for word in unit["words"]]
    assigned: list[list[str]] = [[] for _ in units]
    covered = [False] * len(units)
    for part in chunks:
        lo, hi = float(part["start"]), float(part["end"])
        idx = [i for i, (_, w) in enumerate(flat) if lo <= (w["start"] + w["end"]) / 2 < hi]
        tokens = str(part.get("text", "")).split()
        if not idx or not tokens:
            continue
        a = [norm(flat[i][1]["text"]) or "_" for i in idx]
        b = [norm(t) or "_" for t in tokens]
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if tag == "delete":
                continue
            if tag == "equal":
                for k in range(i2 - i1):
                    assigned[flat[idx[i1 + k]][0]].append(tokens[j1 + k])
            elif i1 == i2:  # insert: belongs to the word before it
                assigned[flat[idx[max(i1 - 1, 0)]][0]].extend(tokens[j1:j2])
            else:  # replace: spread over the replaced words in order
                span, count = i2 - i1, j2 - j1
                for t in range(count):
                    assigned[flat[idx[i1 + (t * span) // count]][0]].append(tokens[j1 + t])
        for i in idx:
            covered[flat[i][0]] = True
    out = {}
    for ui, unit in enumerate(units):
        if not covered[ui]:
            continue
        text = " ".join(assigned[ui])
        mine = [n for n in (norm(t) for t in unit["english"].split()) if n]
        other = [n for n in (norm(t) for t in assigned[ui]) if n]
        out[unit["sourceUnitId"]] = {"secondPass": text, "agrees": mine == other}
    return out


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def raw_words(raw: dict) -> list[dict]:
    return [{"text": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"])}
            for w in raw.get("words", []) if str(w.get("word", "")).strip()]


def spread(tokens: list[str], lo: float, hi: float) -> list[tuple[float, float]]:
    """Times for tokens laid over lo..hi in proportion to their length (rough placement only)."""
    if hi - lo < 0.02 * len(tokens):
        middle = (lo + hi) / 2
        lo, hi = middle - 0.01 * len(tokens), middle + 0.01 * len(tokens)
    weights = [max(1, len(norm(token))) for token in tokens]
    total, cursor, out = float(sum(weights)), lo, []
    for weight in weights:
        end = cursor + (hi - lo) * weight / total
        out.append((cursor, end))
        cursor = end
    return out


def map_text(tokens: list[str], reference: list[dict], lo: float, hi: float) -> tuple[list[dict], dict]:
    """Place one text chunk's tokens on the reference words heard in the same window.

    Equal words take the reference word's times; a replaced run is spread over the replaced words;
    an inserted run goes into the gap between its neighbours; a chunk with no reference word is
    spread over the whole window. Only the alignment windows are built from these times."""
    counts = {"matched": 0, "replaced": 0, "inserted": 0, "unanchored": 0, "referenceOnly": 0}
    if not reference:
        counts["unanchored"] = len(tokens)
        return [{"text": t, "start": a, "end": b, "timing": "unanchored"} for t, (a, b) in zip(tokens, spread(tokens, lo, hi))], counts
    placed: list[dict] = []
    a = [norm(word["text"]) or "_" for word in reference]
    b = [norm(token) or "_" for token in tokens]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(j2 - j1):
                word = reference[i1 + k]
                placed.append({"text": tokens[j1 + k], "start": word["start"], "end": word["end"], "timing": "matched"})
            counts["matched"] += j2 - j1
        elif tag == "replace":
            times = spread(tokens[j1:j2], reference[i1]["start"], reference[i2 - 1]["end"])
            placed += [{"text": t, "start": x, "end": y, "timing": "replaced"} for t, (x, y) in zip(tokens[j1:j2], times)]
            counts["replaced"] += j2 - j1
        elif tag == "insert":
            left = reference[i1 - 1]["end"] if i1 > 0 else lo
            right = reference[i1]["start"] if i1 < len(reference) else hi
            times = spread(tokens[j1:j2], left, max(left, right))
            placed += [{"text": t, "start": x, "end": y, "timing": "inserted"} for t, (x, y) in zip(tokens[j1:j2], times)]
            counts["inserted"] += j2 - j1
        else:
            counts["referenceOnly"] += i2 - i1
    return placed, counts


def text_base(reference_raw: dict, chunks: list[dict], *, duration: float, max_seconds: float) -> tuple[dict, dict]:
    """The text pass as the word stream, roughly timed on the reference words, cut into provisional sentences."""
    reference = raw_words(reference_raw)
    words: list[dict] = []
    counts = {"matched": 0, "replaced": 0, "inserted": 0, "unanchored": 0, "referenceOnly": 0}
    ordered = sorted(chunks, key=lambda part: float(part["start"]))
    for position, part in enumerate(ordered):
        lo, hi = float(part["start"]), float(part["end"])
        last = position == len(ordered) - 1
        heard = [w for w in reference if lo <= (w["start"] + w["end"]) / 2 < hi or (last and (w["start"] + w["end"]) / 2 >= hi)]
        tokens = base_tokens(str(part.get("text", "")))
        placed, found = map_text(tokens, heard, lo, min(hi, duration))
        words += placed
        for key, value in found.items():
            counts[key] += value
    if not words:
        raise SystemExit("base: the text pass has no words")
    previous = 0.0
    for word in words:                      # rough but ordered, so the provisional sentences are ordered too
        word["start"] = round(min(max(word["start"], previous), duration - 0.01), 3)
        word["end"] = round(min(max(word["end"], word["start"] + 0.01), duration), 3)
        previous = word["start"]
    segments = [{"start": group[0]["start"], "end": max(w["end"] for w in group),
                 "text": " ".join(w["text"] for w in group)} for group in sentences(words, max_seconds)]
    models = sorted({str(part.get("model") or "unknown") for part in chunks})
    raw = {"duration": round(duration, 3), "text": " ".join(w["text"] for w in words), "segments": segments,
           "words": [{"word": w["text"], "start": w["start"], "end": w["end"], "timing": w["timing"]} for w in words]}
    return raw, {"schemaVersion": "sermon-l1-text-base-v1", "textModels": models, "mapping": counts,
                 "timing": "rough: the text tokens placed on the reference recognizer's words; used only for the "
                           "alignment windows and replaced by forced alignment before the sentence table is built"}


def regroup(tokens: list[str], aligned: list[dict], unit: str = "") -> list[dict]:
    """The aligner's words, put back onto the written words by token count (an aligner may split or join words)."""
    out, cursor = [], 0
    for token in tokens:
        need, used = len(TOKEN.findall(token)), []
        while sum(len(TOKEN.findall(str(word["text"]))) for word in used) < need:
            if cursor >= len(aligned):
                raise SystemExit(f"alignment ran out of words at {unit or 'the table'}: {token!r}")
            used.append(aligned[cursor])
            cursor += 1
        if not used or sum(len(TOKEN.findall(str(word["text"]))) for word in used) != need:
            raise SystemExit(f"an aligned word straddles {token!r} in {unit or 'the table'}")
        item = {"text": token, "start": round(float(used[0]["start"]), 3), "end": round(float(used[-1]["end"]), 3)}
        scores = [float(word["score"]) for word in used if isinstance(word.get("score"), (int, float))]
        if scores:
            item["score"] = round(min(scores), 4)
        out.append(item)
    if cursor != len(aligned):
        raise SystemExit(f"alignment has {len(aligned) - cursor} words more than the text")
    return out


EDGE_SCORE = 0.4
NO_PAUSE_SECONDS = 0.02


def timing_hints(words: list[dict], seams: list[dict]) -> dict:
    """The time-based evidence boundary hints are made from: resolved seams and low-scored words."""
    return {"seams": sorted(round(float(seam["boundary"]), 3) for seam in seams if "boundary" in seam),
            "lowScoreWords": [[w["start"], w["end"]] for w in words
                              if isinstance(w.get("score"), (int, float)) and w["score"] < EDGE_SCORE]}


def boundary_report(units: list[dict], hints: dict) -> dict[str, list[str]]:
    """Units whose boundary needs a listen: a resolved seam between alignment passes inside it, a low-scored
    first or last word, or a boundary with no pause to cut in. Machine hints for the review page, not a verdict;
    the thresholds are not calibrated yet (DEV-L1-007)."""
    low = {(round(a, 3), round(b, 3)) for a, b in hints.get("lowScoreWords", [])}
    reasons: dict[str, list[str]] = {}

    def add(unit_id: str, reason: str) -> None:
        if reason not in reasons.setdefault(unit_id, []):
            reasons[unit_id].append(reason)

    for index, unit in enumerate(units):
        if any(unit["start"] - 0.001 <= at <= unit["end"] + 0.001 for at in hints.get("seams", [])):
            add(unit["sourceUnitId"], "seam")
        if any((round(w["start"], 3), round(w["end"], 3)) in low for w in (unit["words"][0], unit["words"][-1])):
            add(unit["sourceUnitId"], "low_edge_score")
        if index + 1 < len(units) and units[index + 1]["start"] - unit["end"] <= NO_PAUSE_SECONDS:
            add(unit["sourceUnitId"], "no_pause")
            add(units[index + 1]["sourceUnitId"], "no_pause")
    return reasons


def write_boundaries(out: Path, manifest: dict, hints: dict, source: str) -> int:
    reasons = boundary_report(manifest["sourceUnits"], hints)
    (out / "english-boundaries.json").write_text(json.dumps(
        {"schemaVersion": "sermon-l1-boundary-hints-v1", "anchorManifestJsonSha256": json_sha(manifest), "source": source,
         "thresholds": {"edgeScore": EDGE_SCORE, "noPauseSeconds": NO_PAUSE_SECONDS}, **hints,
         "units": {uid: reasons[uid] for uid in sorted(reasons)}}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(reasons)


def crosscheck_chunks(args) -> tuple[list[dict], str] | None:
    """What the per-unit cross-check compares against: the reference recognizer, or the text pass."""
    if getattr(args, "crosscheck_raw", None) and args.crosscheck_raw.exists():
        raw = json.loads(args.crosscheck_raw.read_text(encoding="utf-8"))
        return [{"start": s["start"], "end": s["end"], "text": s.get("text", "")} for s in raw.get("segments", [])], args.crosscheck_raw.name
    if getattr(args, "text_chunks", None) and args.text_chunks.exists():
        return json.loads(args.text_chunks.read_text(encoding="utf-8")), args.text_chunks.name
    return None


def write_crosscheck(out: Path, units: list[dict], manifest_sha: str, source: tuple[list[dict], str]) -> dict:
    check = second_pass(units, source[0])
    (out / "english-crosscheck.json").write_text(json.dumps(
        {"anchorManifestJsonSha256": manifest_sha, "source": source[1], "units": check},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return check


def write_outputs(out: Path, manifest: dict) -> dict:
    units = manifest["sourceUnits"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "anchor-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with (out / "english-review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "sourceUnitId", "start", "end", "english"])
        writer.writeheader()
        for i, unit in enumerate(units):
            writer.writerow({"id": f"s{i + 1:04d}", "sourceUnitId": unit["sourceUnitId"],
                             "start": f"{unit['start']:.2f}", "end": f"{unit['end']:.2f}",
                             "english": unit["english"]})
    summary = {"units": len(units), "words": manifest["counts"]["sourceWords"],
               "duration": manifest["input"]["mediaDurationSeconds"],
               "mediaSha256": manifest["input"]["mediaSha256"],
               "maxUnitSeconds": max(u["end"] - u["start"] for u in units),
               "over12s": sum(1 for u in units if u["end"] - u["start"] > 12.01),
               "anchorManifestJsonSha256": json_sha(manifest), "out": str(out)}
    (out / "layer1-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    return summary


def base(args) -> dict:
    if gemini_destination(args.out.parent):
        raise SystemExit(RESUME)
    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    chunks = json.loads(args.text_chunks.read_text(encoding="utf-8"))
    duration = args.duration or float(reference.get("duration") or 0.0)
    if duration <= 0:
        raise SystemExit("base needs --duration (the reference file has none)")
    raw, meta = text_base(reference, chunks, duration=duration, max_seconds=args.max_seconds)
    raw["textBase"] = {**meta, "textChunks": args.text_chunks.name, "textChunksSha256": file_sha(args.text_chunks),
                       "reference": args.reference.name, "referenceSha256": file_sha(args.reference)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    summary = {"out": str(args.out), "words": len(raw["words"]), "segments": len(raw["segments"]), **meta["mapping"],
               "textModels": meta["textModels"]}
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def aligned_text_words(raw: dict) -> list[dict]:
    """The words of a force-aligned text base: one per written word of its segments, with the aligned times."""
    quality = str(raw.get("timingQuality") or "")
    if not quality.endswith("forced_alignment"):
        raise SystemExit("build: a text base must be force-aligned first (l1_whisperx.py); its times are rough")
    tokens = [token for segment in raw.get("segments", []) for token in base_tokens(str(segment.get("text", "")))]
    aligned = [{"text": str(w["word"]), "start": float(w["start"]), "end": float(w["end"]),
                **({"score": w["score"]} if isinstance(w.get("score"), (int, float)) else {})} for w in raw.get("words", [])]
    return regroup(tokens, aligned)


def build(args) -> dict:
    if gemini_destination(args.out):
        raise SystemExit(RESUME)
    raw = json.loads(args.raw.read_text(encoding="utf-8"))
    if raw.get("textBase"):
        words = aligned_text_words(raw)
    else:
        whisper_words = raw_words(raw)
        per_word = word_texts(whisper_words, raw["segments"])
        words = [{"text": text, "start": w["start"], "end": w["end"]} for text, w in zip(per_word, whisper_words)]

    units = []
    for i, group in enumerate(sentences(words, args.max_seconds)):
        english = tidy(" ".join(w["text"] for w in group))
        if english:
            english = english[0].upper() + english[1:]
        units.append({
            "sourceUnitId": f"u{i + 1:04d}", "english": english,
            "start": round(group[0]["start"], 3), "end": round(group[-1]["end"], 3),
            "boundary": {"pauseAfterSeconds": 0.0, "clauseComplete": english.rstrip(CLOSERS).endswith(END)},
            "words": [{"text": w["text"], "start": round(w["start"], 3), "end": round(w["end"], 3)}
                      for w in group],
        })
    renumber(units)
    text_base_meta = raw.get("textBase")

    applied = None
    if args.fixes and args.fixes.exists():
        units, applied = apply_fixes(units, json.loads(args.fixes.read_text(encoding="utf-8")))
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "english-fixes-applied.json").write_text(
            json.dumps(applied, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    sha, duration = (args.media_sha256, args.media_duration) if args.media_sha256 else media_sha(args.media)
    manifest = {
        "schemaVersion": "sermon-sentence-anchor-manifest-v2",
        "status": "machine_anchor_candidate_requires_review",
        "releaseEligible": False,
        "humanReview": {"englishTranscriptCompleteness": "pending",
                        "sentenceAndPauseBoundaries": "pending",
                        "speakerAttribution": "pending"},
        "policy": {
            "unitPolicy": "sermon_single_speaker_clause_v1",
            "timingBasis": args.timing_basis,
            "textSource": (f"{'/'.join(text_base_meta['textModels'])} text as written (the base), force-aligned "
                           f"({raw.get('timingQuality')}); {text_base_meta['reference']} recognition is the independent "
                           "cross-check and never changes the text" if text_base_meta else TEXT_SOURCE),
            "speakerSource": args.speaker_source,
            "splitRule": (f"sentence close on .?! except after a title, an initial or a known abbreviation; then max "
                          f"{args.max_seconds:g} s at the best-scored cut (pause, mark before, conjunction after, even "
                          f"sides), at least {MIN_CUT_WORDS} words each side, no blind midpoint"),
        },
        "input": {"source": args.timing_source, "sourceUrl": args.source_url, "date": args.date,
                  "mediaSha256": sha, "mediaDurationSeconds": duration,
                  "whisperSegments": len(raw.get("segments", [])), "words": len(words),
                  **({"textBase": {key: text_base_meta[key] for key in ("schemaVersion", "textModels", "textChunks",
                                                                         "textChunksSha256", "reference", "referenceSha256")
                                   if key in text_base_meta}} if text_base_meta else {})},
        "counts": {"sourceUnits": len(units), "sourceWords": len(words)},
        "sourceUnits": units,
    }
    summary = write_outputs(args.out, manifest)
    summary["machineFixes"] = len(applied["fixes"]) if applied else 0
    source = crosscheck_chunks(args)
    if source:
        check = write_crosscheck(args.out, units, summary["anchorManifestJsonSha256"], source)
        summary["secondPassDisagreements"] = sum(1 for row in check.values() if not row["agrees"])
    alignment = raw.get("alignment") or raw.get("whisperx") or {}
    summary["boundaryHints"] = write_boundaries(args.out, manifest, timing_hints(words, alignment.get("seamsResolved") or []),
                                                args.raw.name)
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def split_units(units: list[dict], splits: list[dict], *, native_words: bool = False) -> list[dict]:
    """Cut units before the named word, in place: the first piece keeps the id, the next ones are `<id>.2`, `<id>.3`.

    Used to give each scripture verse its own unit (docs/design/l1-scripture-alignment.zh.md). The
    English words are not changed: a unit is cut only when its text has one token per timed word,
    so both pieces keep exactly the words they are heard with. Later edits (mergeWithPrevious,
    drop) may name a piece by its `<id>.N` id."""
    wanted: dict[str, list[int]] = {}
    for item in splits:
        unit_id, word = item.get("sourceUnitId"), item.get("word")
        if not isinstance(word, int) or isinstance(word, bool):
            raise SystemExit(f"edits: bad split {item}")
        wanted.setdefault(unit_id, []).append(word)
    index = {unit["sourceUnitId"]: position for position, unit in enumerate(units)}
    record = []
    for unit_id in sorted(wanted, key=lambda uid: index.get(uid, -1)):
        if unit_id not in index:
            raise SystemExit(f"edits: cannot split unknown unit {unit_id}")
        position = index[unit_id]
        unit = units[position]
        tokens, words = unit["english"].split(), unit["words"]
        cuts = sorted(set(wanted[unit_id]))
        if not native_words and len(tokens) != len(words):
            raise SystemExit(f"edits: {unit_id} text does not have one token per word; cannot split it")
        if cuts[0] < 1 or cuts[-1] > len(words) - 1:
            raise SystemExit(f"edits: split of {unit_id} must leave words on both sides")
        pieces = []
        for number, (lo, hi) in enumerate(zip([0, *cuts], [*cuts, len(words)]), start=1):
            if native_words:
                # A single whitespace token can span several Gemini words.
                from tongxing_production.source.gemini_layer1 import join_words
                text = join_words(words[lo:hi])
            else:
                text = " ".join(tokens[lo:hi])
            pieces.append({**json.loads(json.dumps(unit)), "sourceUnitId": unit_id if number == 1 else f"{unit_id}.{number}",
                           "english": text, "words": words[lo:hi], "start": words[lo]["start"], "end": words[hi - 1]["end"],
                           "boundary": {"pauseAfterSeconds": 0.0, "clauseComplete": text.rstrip(CLOSERS).endswith(END)}})
        units[position:position + 1] = pieces
        index = {u["sourceUnitId"]: i for i, u in enumerate(units)}
        record.append({"sourceUnitId": unit_id, "beforeWords": cuts, "pieces": [p["sourceUnitId"] for p in pieces]})
    return record


def revise_manifest(manifest: dict, edits: dict) -> tuple[dict, dict]:
    """Apply the reviewer's edits to the candidate they reviewed. Returns (revised manifest, record)."""
    native = "gemini" in manifest.get("input", {})
    if native:
        from tongxing_production.source.gemini_layer1 import join_words, revise_words, validate_manifest
        validate_manifest(manifest)
    units = json.loads(json.dumps(manifest["sourceUnits"]))
    index = {unit["sourceUnitId"]: unit for unit in units}
    order = [unit["sourceUnitId"] for unit in units]
    replaced = []
    for unit_id, text in (edits.get("replace") or {}).items():
        unit = index.get(unit_id)
        text = str(text).strip() if native else tidy(str(text))
        if unit is None or not text:
            raise SystemExit(f"edits: bad replacement for {unit_id}")
        if text != unit["english"]:
            replaced.append({"sourceUnitId": unit_id, "before": unit["english"], "after": text})
            if native:
                revise_words(unit, text)
            else:
                unit["english"] = text
            unit["boundary"]["clauseComplete"] = text.rstrip(CLOSERS).endswith(END)
    cuts = list(edits.get("splitBefore") or [])
    if native and replaced and not any(edits.get(k) for k in ("mergeWithPrevious", "splitBefore", "drop")):
        # Adding a sentence end inside a row can split it only at an existing word edge.
        for before, after in zip(manifest["sourceUnits"], units):
            for i, (old, new) in enumerate(zip(before["words"], after["words"])):
                if old["text"] == new["text"] or i + 1 == len(after["words"]):
                    continue
                following = after["words"][i + 1]
                if (following["before"] and closes(new["text"], following["text"])
                        and not closes(old["text"], following["text"])):
                    cuts.append({"sourceUnitId": after["sourceUnitId"], "word": i + 1})
    split = split_units(units, cuts, native_words=native)
    index = {unit["sourceUnitId"]: unit for unit in units}
    order = [unit["sourceUnitId"] for unit in units]
    dropped = set(edits.get("drop") or [])
    groups: list[list[str]] = []
    for unit_id in sorted(set(edits.get("mergeWithPrevious") or []), key=order.index if order else None):
        if unit_id not in index or order.index(unit_id) == 0:
            raise SystemExit(f"edits: cannot merge {unit_id} into a previous unit")
        previous = order[order.index(unit_id) - 1]
        if unit_id in dropped or previous in dropped:
            raise SystemExit(f"edits: {unit_id} is both merged and dropped")
        if groups and groups[-1][-1] == previous:
            groups[-1].append(unit_id)
        else:
            groups.append([previous, unit_id])
    units, merged = merge_groups(units, groups, dropped)
    revised = {**manifest, "counts": {**manifest["counts"], "sourceUnits": len(units)}, "sourceUnits": units}
    if native:
        evidence = dict(manifest["input"]["gemini"])
        if dropped:
            evidence["droppedWordIds"] = [*evidence.get("droppedWordIds", []),
                                          *(word["wordId"] for uid in order if uid in dropped for word in index[uid]["words"])]
        revised["input"] = {**manifest["input"], "gemini": evidence}
        for unit in units:
            unit["english"] = join_words(unit["words"])
            unit["sourceWordIds"] = [w["wordId"] for w in unit["words"]]
            unit["boundary"].setdefault("basis", "review_regrouped")
            unit["boundary"]["clauseComplete"] = unit["english"].rstrip(CLOSERS).endswith(END)
            if "durationSeconds" in unit:
                unit["durationSeconds"] = round(unit["end"] - unit["start"], 3)
        revised["counts"]["sourceWords"] = sum(len(unit["words"]) for unit in units)
        validate_manifest(revised)
    record = {"candidateAnchorManifestJsonSha256": json_sha(manifest),
              "revisedAnchorManifestJsonSha256": json_sha(revised),
              "replaced": replaced, "splits": split, "merges": merged, "dropped": sorted(dropped)}
    return revised, record


def revise(args) -> dict:
    manifest = json.loads(args.candidate.read_text(encoding="utf-8"))
    if "gemini" not in manifest.get("input", {}) and gemini_destination(args.out):
        raise SystemExit(RESUME)
    edits = json.loads(args.edits.read_text(encoding="utf-8"))
    try:
        revised, record = revise_manifest(manifest, edits)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    summary = write_outputs(args.out, revised)
    (args.out / "english-edits-applied.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    summary.update(replaced=len(record["replaced"]), splits=len(record["splits"]), merges=len(record["merges"]), dropped=len(record["dropped"]))
    source = crosscheck_chunks(args)
    if source:
        write_crosscheck(args.out, revised["sourceUnits"], summary["anchorManifestJsonSha256"], source)
    if "gemini" in revised.get("input", {}):
        from tongxing_production.source.gemini_layer1 import boundary_hints
        (args.out / "english-boundaries.json").write_text(
            json.dumps(boundary_hints(revised), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    elif args.boundaries and args.boundaries.exists():         # the time-based hints follow the words into the new units
        hints = json.loads(args.boundaries.read_text(encoding="utf-8"))
        summary["boundaryHints"] = write_boundaries(args.out, revised, {key: hints.get(key, []) for key in ("seams", "lowScoreWords")},
                                                    hints.get("source", args.boundaries.name))
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def set_pauses(units: list[dict]) -> None:
    for i, unit in enumerate(units):
        nxt = units[i + 1]["start"] if i + 1 < len(units) else unit["end"]
        unit["boundary"]["pauseAfterSeconds"] = round(max(0.0, nxt - unit["end"]), 3)


def realign_input(manifest: dict) -> dict:
    """The table's own text, one segment per unit, as the aligner's input (l1_whisperx.py --raw-whisper)."""
    if is_gemini(manifest):
        raise SystemExit(RESUME)
    segments = []
    for unit in manifest["sourceUnits"]:
        tokens = base_tokens(unit["english"])
        if not tokens or not unit["end"] > unit["start"]:
            raise SystemExit(f"realign: {unit['sourceUnitId']} has no text or no time to align")
        segments.append({"start": unit["start"], "end": unit["end"], "text": " ".join(tokens), "sourceUnitId": unit["sourceUnitId"]})
    return {"duration": manifest["input"]["mediaDurationSeconds"], "text": " ".join(seg["text"] for seg in segments),
            "segments": segments, "words": [],
            "textBase": {"schemaVersion": "sermon-l1-realign-input-v1", "anchorManifestJsonSha256": json_sha(manifest)}}


def realign_apply(manifest: dict, aligned_raw: dict, *, threshold: float) -> tuple[dict, dict, list[dict]]:
    """Re-time every unit's words from one alignment pass over the table's text; name the units whose
    first or last word moved by more than `threshold` seconds (they go back to the reviewer)."""
    if is_gemini(manifest):
        raise SystemExit(RESUME)
    if (aligned_raw.get("textBase") or {}).get("anchorManifestJsonSha256") != json_sha(manifest):
        raise SystemExit("realign: the alignment was made for another sentence table")
    if not str(aligned_raw.get("timingQuality") or "").endswith("forced_alignment"):
        raise SystemExit("realign: the answer is not a forced alignment")
    units = json.loads(json.dumps(manifest["sourceUnits"]))
    counts = [len(base_tokens(unit["english"])) for unit in units]
    aligned = [{"text": str(w["word"]), "start": float(w["start"]), "end": float(w["end"]),
                **({"score": w["score"]} if isinstance(w.get("score"), (int, float)) else {})} for w in aligned_raw["words"]]
    words = regroup([token for unit in units for token in base_tokens(unit["english"])], aligned)
    moved, position = [], 0
    for unit, count in zip(units, counts):
        new = words[position:position + count]
        position += count
        shift = (round(new[0]["start"] - unit["start"], 3), round(new[-1]["end"] - unit["end"], 3))
        unit.update(english=" ".join(w["text"] for w in new), start=new[0]["start"], end=new[-1]["end"],
                    words=[{"text": w["text"], "start": w["start"], "end": w["end"]} for w in new])
        unit["boundary"]["clauseComplete"] = unit["english"].rstrip(CLOSERS).endswith(END)
        if max(abs(shift[0]), abs(shift[1])) > threshold:
            moved.append({"sourceUnitId": unit["sourceUnitId"], "startShiftSeconds": shift[0], "endShiftSeconds": shift[1]})
    set_pauses(units)
    for before, after in zip(units, units[1:]):
        if after["start"] < before["end"] - 0.001:
            raise SystemExit(f"realign: {before['sourceUnitId']} and {after['sourceUnitId']} overlap")
    revised = {**manifest, "sourceUnits": units}
    alignment = aligned_raw.get("alignment") or aligned_raw.get("whisperx") or {}
    report = {"schemaVersion": "sermon-l1-realign-v1", "beforeAnchorManifestJsonSha256": json_sha(manifest),
              "anchorManifestJsonSha256": json_sha(revised), "thresholdSeconds": threshold, "units": len(units),
              "timingQuality": aligned_raw.get("timingQuality"),
              "aligner": {key: alignment.get(key) for key in ("aligner", "modelId", "name", "adapterSha256", "requestSha256",
                                                               "resultSha256", "audioSha256") if alignment.get(key) is not None},
              "movedUnits": moved}
    return revised, report, words


def realign(args) -> dict:
    if gemini_destination(args.out.parent if args.command == "realign-raw" else args.out):
        raise SystemExit(RESUME)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if args.command == "realign-raw":
        raw = realign_input(manifest)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        summary = {"out": str(args.out), "segments": len(raw["segments"])}
        print(json.dumps(summary, ensure_ascii=False))
        return summary
    aligned_raw = json.loads(args.aligned.read_text(encoding="utf-8"))
    revised, report, words = realign_apply(manifest, aligned_raw, threshold=args.threshold)
    summary = write_outputs(args.out, revised)
    (args.out / "english-realign.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    source = crosscheck_chunks(args)
    if source:
        write_crosscheck(args.out, revised["sourceUnits"], summary["anchorManifestJsonSha256"], source)
    alignment = aligned_raw.get("alignment") or aligned_raw.get("whisperx") or {}
    summary["boundaryHints"] = write_boundaries(args.out, revised, timing_hints(words, alignment.get("seamsResolved") or []),
                                                args.aligned.name)
    summary["movedUnits"] = [row["sourceUnitId"] for row in report["movedUnits"]]
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    t = commands.add_parser("base", help="the text pass as the word stream, roughly timed for the aligner")
    t.add_argument("--reference", type=Path, required=True, help="raw-cohere.json or raw-whisper.json (timed words)")
    t.add_argument("--text-chunks", type=Path, required=True, help="gpt-transcribe-chunks.json")
    t.add_argument("--duration", type=float, help="media duration (the reference file may not carry one)")
    t.add_argument("--max-seconds", type=float, default=15.0, help="longest provisional sentence handed to the aligner")
    t.add_argument("--out", type=Path, required=True, help="raw-text-base.json")
    b = commands.add_parser("build", help="sentence table from a timed word stream")
    b.add_argument("--raw", type=Path, required=True,
                   help="raw-aligned.json (force-aligned text base), or the timing pass (raw-cohere.json / raw-whisper.json)")
    b.add_argument("--media", type=Path, help="source media, hashed unless --media-sha256 is given")
    b.add_argument("--media-sha256")
    b.add_argument("--media-duration", type=float)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--source-url", required=True)
    b.add_argument("--date", required=True, help="the Sunday this message belongs to, YYYY-MM-DD")
    b.add_argument("--speaker-source", required=True, help="how the speaker was determined (manifest policy text)")
    b.add_argument("--max-seconds", type=float, default=12.0)
    b.add_argument("--fixes", type=Path, help="machine fixes: global / text / merge / drop")
    b.add_argument("--text-chunks", type=Path, help="gpt-transcribe-chunks.json: the cross-check of a timing-pass base")
    b.add_argument("--crosscheck-raw", type=Path, help="the reference recognizer (raw-cohere.json): the cross-check of a text base")
    b.add_argument("--timing-basis", default="OpenAI whisper-1 verbose_json word timestamps",
                   help="policy text for the word-timing source")
    b.add_argument("--timing-source", default="raw-whisper.json",
                   help="manifest input.source; use raw-whisperx.json for WhisperX timing")
    r = commands.add_parser("revise", help="apply the reviewer's edits to a candidate manifest")
    r.add_argument("--candidate", type=Path, required=True)
    r.add_argument("--edits", type=Path, required=True, help="JSON: replace / splitBefore / mergeWithPrevious / drop")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--text-chunks", type=Path, help="gpt-transcribe-chunks.json: rewrite the per-unit cross-check for the revised units")
    r.add_argument("--crosscheck-raw", type=Path, help="the reference recognizer: rewrite the per-unit cross-check")
    r.add_argument("--boundaries", type=Path, help="the candidate's english-boundaries.json: carry the time-based hints")
    q = commands.add_parser("realign-raw", help="the aligner input for a revised table's text")
    q.add_argument("--manifest", type=Path, required=True)
    q.add_argument("--out", type=Path, required=True)
    a = commands.add_parser("realign-apply", help="re-time a revised table from the aligner's answer")
    a.add_argument("--manifest", type=Path, required=True, help="the table realign-raw was made from")
    a.add_argument("--aligned", type=Path, required=True, help="l1_whisperx.py output for realign-raw")
    a.add_argument("--threshold", type=float, default=0.3, help="seconds a unit edge may move before it is reviewed again")
    a.add_argument("--crosscheck-raw", type=Path)
    a.add_argument("--text-chunks", type=Path)
    a.add_argument("--out", type=Path, required=True)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "build":
        if not args.media_sha256 and not args.media:
            raise SystemExit("build needs --media or --media-sha256 with --media-duration")
        if args.media_sha256 and args.media_duration is None:
            raise SystemExit("--media-sha256 needs --media-duration")
        build(args)
    elif args.command == "base":
        base(args)
    elif args.command == "revise":
        revise(args)
    else:
        realign(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
