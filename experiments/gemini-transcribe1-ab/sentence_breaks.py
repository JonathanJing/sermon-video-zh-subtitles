#!/usr/bin/env python3
"""How well does an ASR's own sentence punctuation match the approved units?

The Layer 1 sentence table does not come from any ASR: it comes from the anchor
builder plus human review. This script measures, for one transcript at a time,
how far an ASR's own sentence breaks line up with those approved unit edges, so
that "it splits sentences for me" can be judged instead of assumed.

For every system the tokens are aligned to the approved tokens with difflib. A
system token that is followed by . ! or ? is a system sentence end. A system
sentence end is "correct" when it lands on an approved unit's last token.
Recall is the share of approved unit ends that the system also ends there.

Gemini additionally carries word times, so its punctuation sentences are also
timed and matched to the nearest approved unit edge to show what the consumer
would actually get.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import statistics
from pathlib import Path

TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:['\u2019][A-Za-z0-9]+)?")
BOUNDARY_RE = re.compile(r"[.!?]+")


def tokenize(text: str) -> tuple[list[str], set[int]]:
    """Return lower-cased tokens and the indices that end a sentence."""
    tokens, boundary_after = [], set()
    matches = list(TOKEN_RE.finditer(text or ""))
    for index, match in enumerate(matches):
        tokens.append(match.group(0).lower().replace("\u2019", "'"))
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        if BOUNDARY_RE.search(text[match.end():stop]):
            boundary_after.add(index)
    return tokens, boundary_after


def percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if "spans" in payload:
        return " ".join(span.get("text", "") for span in payload["spans"]).strip()
    return str(payload.get("text", ""))


def approved_units(manifest: dict) -> tuple[list[str], set[int], dict[int, str]]:
    tokens, ends, unit_of = [], set(), {}
    for unit in manifest["sourceUnits"]:
        words = unit.get("words") or []
        for word in words:
            for token in TOKEN_RE.findall(word["text"]):
                unit_of[len(tokens)] = unit["sourceUnitId"]
                tokens.append(token.lower().replace("\u2019", "'"))
        ends.add(len(tokens) - 1)
    return tokens, ends, unit_of


def boundary_agreement(ref_tokens, ref_ends, hyp_tokens, hyp_ends):
    matcher = difflib.SequenceMatcher(None, ref_tokens, hyp_tokens, autojunk=False)
    ref_to_hyp: dict[int, int] = {}
    hyp_to_ref: dict[int, int] = {}
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            ref_to_hyp[block.a + offset] = block.b + offset
            hyp_to_ref[block.b + offset] = block.a + offset
    mapped = [index for index in hyp_ends if index in hyp_to_ref]
    correct = [index for index in mapped if hyp_to_ref[index] in ref_ends]
    reachable = [index for index in ref_ends if index in ref_to_hyp]
    covered = [index for index in reachable if ref_to_hyp[index] in hyp_ends]
    return {
        "systemSentenceEnds": len(hyp_ends),
        "mappedToApproved": len(mapped),
        "unmapped": len(hyp_ends) - len(mapped),
        "precision": round(len(correct) / len(mapped), 4) if mapped else None,
        "approvedUnitEnds": len(ref_ends),
        "approvedReachable": len(reachable),
        "recall": round(len(covered) / len(reachable), 4) if reachable else None,
    }


def timed_sentences(text: str, spans: list[dict]) -> list[dict]:
    """Split one transcript into punctuation sentences with word-derived times.

    The text and the word list can disagree by a token (the model may join or
    split a word in the two views), so text tokens are aligned to the expanded
    word tokens before any boundary is turned into a time.
    """
    words = [word for span in spans for word in span["words"]]
    word_tokens, token_word = [], []
    for index, word in enumerate(words):
        for token in TOKEN_RE.findall(word["text"]):
            word_tokens.append(token.lower().replace("’", "'"))
            token_word.append(index)
    matches = list(TOKEN_RE.finditer(text))
    text_tokens = [match.group(0).lower().replace("’", "'") for match in matches]
    matcher = difflib.SequenceMatcher(None, word_tokens, text_tokens, autojunk=False)
    text_to_word: dict[int, int] = {}
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            text_to_word[block.b + offset] = token_word[block.a + offset]
    sentences, start, last_word = [], 0, None
    for index, match in enumerate(matches):
        if index in text_to_word:
            last_word = text_to_word[index]
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        if not (BOUNDARY_RE.search(text[match.end():stop]) or index + 1 == len(matches)):
            continue
        first_word = None
        for look in range(start, index + 1):
            if look in text_to_word:
                first_word = text_to_word[look]
                break
        if first_word is None or last_word is None or last_word < first_word:
            start = index + 1
            continue
        sentences.append({"text": text[matches[start].start():match.end()].strip(),
                          "start": float(words[first_word]["start"]),
                          "end": float(words[last_word]["end"])})
        start = index + 1
    return sentences


def nearest_edges(edges: list[float], targets: list[float], window: float):
    errors, matched = [], 0
    for target in targets:
        if not edges:
            continue
        closest = min(edges, key=lambda edge: abs(edge - target))
        error = abs(closest - target)
        if error <= window:
            matched += 1
            errors.append(error)
    return {"targets": len(targets), "matched": matched,
            "share": round(matched / len(targets), 4) if targets else None,
            "p50": round(percentile(errors, 0.5), 3) if errors else None,
            "p95": round(percentile(errors, 0.95), 3) if errors else None}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--system", action="append", required=True, metavar="NAME=PATH")
    parser.add_argument("--unit-edges", type=Path, default=None,
                        help="manifest whose words give the approved unit edges (defaults to --manifest)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, default=None)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    ref_tokens, ref_ends, _ = approved_units(manifest)
    edge_manifest = json.loads(args.unit_edges.read_text(encoding="utf-8")) if args.unit_edges else manifest
    unit_starts, unit_ends = [], []
    for unit in edge_manifest["sourceUnits"]:
        words = unit.get("words") or []
        if words and all("start" in word for word in (words[0], words[-1])):
            unit_starts.append(float(words[0]["start"]))
            unit_ends.append(float(words[-1]["end"]))

    rows = {}
    for spec in args.system:
        name, _, path = spec.partition("=")
        payload = json.loads(Path(path).read_text(encoding="utf-8")) if path.endswith(".json") else None
        text = read_text(Path(path))
        hyp_tokens, hyp_ends = tokenize(text)
        row = {"path": path, "tokens": len(hyp_tokens),
               "sentences": len(hyp_ends),
               "avgWordsPerSentence": round(len(hyp_tokens) / len(hyp_ends), 2) if hyp_ends else None,
               **boundary_agreement(ref_tokens, ref_ends, hyp_tokens, hyp_ends)}
        if payload and "spans" in payload and unit_starts:
            sentences = timed_sentences(text, payload["spans"])
            if sentences:
                row["timing"] = {
                    "sentences": len(sentences),
                    "startVsApproved": nearest_edges([item["start"] for item in sentences], unit_starts, 1.0),
                    "endVsApproved": nearest_edges([item["end"] for item in sentences], unit_ends, 1.0),
                }
        rows[name] = row

    report = {"schemaVersion": "gemini-transcribe1-ab-sentence-breaks-v1",
              "manifest": str(args.manifest),
              "approvedUnits": len(manifest["sourceUnits"]), "approvedTokens": len(ref_tokens),
              "systems": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["| 系统 | 句数 | 平均词/句 | 系统句尾数 | 对上批准句尾 | 精确率 | 召回率 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for name, row in rows.items():
        lines.append(f"| {name} | {row['sentences']} | {row['avgWordsPerSentence']} | {row['systemSentenceEnds']} | "
                     f"{row['mappedToApproved']} | {row['precision']:.1%} | {row['recall']:.1%} |")
    if any("timing" in row for row in rows.values()):
        lines += ["", "| 系统 | 句数 | 句首对上批准句首（±1 秒）| 句尾对上批准句尾（±1 秒）| P50 / P95 句尾误差 |",
                  "|---|---:|---|---|---|"]
        for name, row in rows.items():
            timing = row.get("timing")
            if not timing:
                continue
            start, end = timing["startVsApproved"], timing["endVsApproved"]
            lines.append(f"| {name} | {timing['sentences']} | {start['matched']}/{start['targets']}（{start['share']:.1%}）| "
                         f"{end['matched']}/{end['targets']}（{end['share']:.1%}）| {end['p50']} / {end['p95']} 秒 |")
    markdown = "\n".join(lines)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown + "\n", encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
