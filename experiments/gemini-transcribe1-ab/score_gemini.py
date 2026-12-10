#!/usr/bin/env python3
"""Score Gemini Transcribe 1 on the 2026-12-02 Layer 1 evidence.

Arms
  parent_whisper1     production timeline shipped in the anchor manifest
                      (OpenAI whisper-1 word times on the approved text)
  whisperx_reference  WhisperX wav2vec2 forced alignment of the approved text
                      (the repository timeline reference; MFA-calibrated)
  cohere_fa           Cohere Transcribe 2 forced alignment of the approved text
  cohere_asr_verbatim Cohere Transcribe 2 transcription, own word timestamps
  cohere_asr_clean    same, clean transcript mode
  gemini_asr          Gemini Transcribe 1 transcription, own forced-aligned
                      word timestamps

Text is scored against the human-approved English with two normalisations.
Timestamp error is measured against the WhisperX arm, a model reference and not
human gold. The mapping code follows experiments/cohere-transcribe2-ab/score.py
so the published Cohere numbers can be reproduced as a self-check.
"""
from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import re
import statistics
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tokens(text: str) -> list[str]:
    return [t.lower().replace("\u2019", "'") for t in TOKEN_RE.findall(text or "")]


def expand(words):
    out = []
    for word in words:
        start, end = float(word["start"]), float(word["end"])
        for token in tokens(word["text"]):
            out.append((token, start, end))
    return out


def percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def spread(values):
    if not values:
        return {"count": 0}
    return {"count": len(values), "p50": round(percentile(values, .5), 4),
            "p90": round(percentile(values, .9), 4), "p95": round(percentile(values, .95), 4),
            "p99": round(percentile(values, .99), 4), "max": round(max(values), 4),
            "mean": round(statistics.fmean(values), 4)}


def structure(rows):
    zero = sum(1 for s, e in rows if e - s <= 0)
    overlaps = sum(1 for (s1, e1), (s2, e2) in zip(rows, rows[1:]) if s2 < e1 - 1e-6)
    nonmono = sum(1 for (s1, _), (s2, _) in zip(rows, rows[1:]) if s2 < s1 - 1e-6)
    return {"words": len(rows), "zeroOrNegative": zero, "overlappingAdjacentPairs": overlaps,
            "nonMonotonicStarts": nonmono}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--layer1", type=Path, required=True)
    parser.add_argument("--whisperx", type=Path, required=True)
    parser.add_argument("--cohere-fa", type=Path, default=None)
    parser.add_argument("--cohere-asr", type=Path, default=None)
    parser.add_argument("--cohere-asr-clean", type=Path, default=None)
    parser.add_argument("--gemini", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, default=None)
    parser.add_argument("--wer", choices=("on", "off"), default="on",
                        help="off skips the quadratic WER pass and reports timing only")
    args = parser.parse_args()

    fastwer = load_module("gemini_fastwer", Path(__file__).with_name("fastwer.py"))
    variants = load_module("cohere_variants", Path("experiments/cohere-transcribe2-ab/variants.py"))

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    units = manifest["sourceUnits"]

    ref_per_unit, ref_flat = {}, []
    for unit in units:
        uid = unit["sourceUnitId"]
        items = expand(unit.get("words") or [])
        ref_per_unit[uid] = items
        ref_flat.extend((uid, token, start, end) for token, start, end in items)
    ref_text = " ".join(u["english"] for u in units)
    ref_tokens = [item[1] for item in ref_flat]
    word_starts = {uid: [i for i, item in enumerate(ref_flat) if item[0] == uid] for uid in ref_per_unit}

    def map_units(payload, key):
        """Align an arm's per-unit word stream onto the approved tokens."""
        per_unit = {}
        for item in payload[key]:
            uid = item.get("sourceUnitId") or item.get("id")
            per_unit[uid] = expand(item["words"])
        arm = [None] * len(ref_flat)
        for uid, base in word_starts.items():
            got = per_unit.get(uid) or []
            wanted = ref_per_unit[uid]
            if not got:
                continue
            if [t for t, _, _ in got] == [t for t, _, _ in wanted]:
                for offset, (_, start, end) in enumerate(got):
                    arm[base[offset]] = (start, end)
                continue
            matcher = difflib.SequenceMatcher(None, [t for t, _, _ in wanted],
                                              [t for t, _, _ in got], autojunk=False)
            for block in matcher.get_matching_blocks():
                for offset in range(block.size):
                    _, start, end = got[block.b + offset]
                    arm[base[block.a + offset]] = (start, end)
        return arm

    def map_stream(spans):
        """Align a free-running transcript onto the approved tokens."""
        hypothesis = []
        for span in spans:
            for word in span["words"]:
                hypothesis.extend((token, float(word["start"]), float(word["end"]))
                                  for token in tokens(word["text"]))
        arm = [None] * len(ref_flat)
        matcher = difflib.SequenceMatcher(None, ref_tokens, [t for t, _, _ in hypothesis], autojunk=False)
        matched = 0
        for block in matcher.get_matching_blocks():
            for offset in range(block.size):
                _, start, end = hypothesis[block.b + offset]
                arm[block.a + offset] = (start, end)
                matched += 1
        return arm, hypothesis, matched

    arms = {}
    arms["parent_whisper1"] = map_units({"chunks": units}, "chunks")
    whisperx = json.loads(args.whisperx.read_text(encoding="utf-8"))
    arms["whisperx_reference"] = map_units(whisperx, "chunks")
    if args.cohere_fa and args.cohere_fa.exists():
        arms["cohere_fa"] = map_units(json.loads(args.cohere_fa.read_text(encoding="utf-8")), "results")

    texts, hypotheses = {}, {}
    for path, label in ((args.cohere_asr, "cohere_asr_verbatim"),
                        (args.cohere_asr_clean, "cohere_asr_clean")):
        if not path or not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        arm, hypothesis, matched = map_stream(payload["spans"])
        arms[label] = arm
        hypotheses[label] = {"hypothesisWords": len(hypothesis), "matchedWords": matched,
                             "meta": {k: payload.get(k) for k in
                                      ("elapsedSeconds", "rtfx", "device", "dtype", "audioSeconds")}}
        texts[label] = " ".join(span["text"] for span in payload["spans"]).strip()

    gemini = json.loads(args.gemini.read_text(encoding="utf-8"))
    arm, hypothesis, matched = map_stream(gemini["spans"])
    arms["gemini_asr"] = arm
    hypotheses["gemini_asr"] = {"hypothesisWords": len(hypothesis), "matchedWords": matched,
                                "meta": {k: gemini.get(k) for k in
                                         ("elapsedSeconds", "rtfx", "uploadSeconds", "parts", "words",
                                          "languages", "finishReason", "usage")}}
    texts["gemini_asr"] = " ".join(span["text"] for span in gemini["spans"]).strip()

    # text accuracy (quadratic, optional)
    wer_rows, production = {}, {}
    if args.wer == "on":
        gpt_raw = (args.layer1 / "raw-gpt-transcribe.txt").read_text(encoding="utf-8")
        raw_whisper = json.loads((args.layer1 / "raw-whisper.json").read_text(encoding="utf-8"))
        systems = {"openai_whisper_1_raw": str(raw_whisper.get("text", "")),
                   "openai_gpt_transcribe_raw": gpt_raw, **texts}
        for label, text in systems.items():
            block = fastwer.wer_block(ref_text, text)
            wer_rows[label] = {k: block[k] for k in
                               ("wer", "distance", "referenceWords", "hypothesisWords")}
        production = {label: fastwer.counts(variants.tokens(ref_text, True), variants.tokens(text, True))
                      for label, text in systems.items()}

    # timestamp error against whisperx
    def compare(name):
        arm_values = arms[name]
        reference = arms["whisperx_reference"]
        mid, starts, ends, rows, missing = [], [], [], [], 0
        for index, target in enumerate(arm_values):
            expected = reference[index]
            if target is None or expected is None:
                missing += 1
                continue
            mid.append(abs((target[0] + target[1]) / 2 - (expected[0] + expected[1]) / 2))
            starts.append(abs(target[0] - expected[0]))
            ends.append(abs(target[1] - expected[1]))
            rows.append(target)
        cuts = {str(c): round(sum(v <= c for v in mid) / len(mid), 4) for c in (0.05, 0.1, 0.2, 0.5)} if mid else {}
        return {"arm": name, "matchedWords": len(mid), "missingWords": missing,
                "midAbsDiff": spread(mid), "startAbsDiff": spread(starts),
                "endAbsDiff": spread(ends), "within": cuts, "structure": structure(rows)}

    timing = {name: compare(name) for name in arms}

    # unit edges: the first and last word of each approved sentence unit
    unit_positions = {}
    for index, (uid, _, _, _) in enumerate(ref_flat):
        unit_positions.setdefault(uid, []).append(index)
    edges = {}
    for name, arm_values in arms.items():
        starts, ends = [], []
        for positions in unit_positions.values():
            first, last = positions[0], positions[-1]
            values = (arm_values[first], arm_values[last],
                      arms["whisperx_reference"][first], arms["whisperx_reference"][last])
            if any(value is None for value in values):
                continue
            starts.append(abs(values[0][0] - values[2][0]))
            ends.append(abs(values[1][1] - values[3][1]))
        edges[name] = {"units": len(starts), "startAbsDiff": spread(starts),
                       "endAbsDiff": spread(ends),
                       "startWithin02": round(sum(v <= 0.2 for v in starts) / len(starts), 4) if starts else 0,
                       "endWithin02": round(sum(v <= 0.2 for v in ends) / len(ends), 4) if ends else 0}
    for name, meta in hypotheses.items():
        timing[name]["meta"] = meta["meta"]
        timing[name]["hypothesisWords"] = meta["hypothesisWords"]
        timing[name]["matchedToApproved"] = meta["matchedWords"]

    report = {"schemaVersion": "gemini-transcribe1-ab-score-v1",
              "reference": {"tokens": len(ref_flat), "units": len(units),
                            "approvedText": "anchor-manifest sourceUnits[].english"},
              "timestampReference": "whisperx (model reference, not human gold)",
              "wer": wer_rows, "werProduction": production, "timestamps": timing, "unitEdges": edges}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = []
    if wer_rows:
        lines += ["| Arm | WER strict | WER production | Edits | Ref tokens | Hyp tokens |",
                  "|---|---:|---:|---:|---:|---:|"]
        for name, block in wer_rows.items():
            lines.append(f"| {name} | {block['wer']:.4%} | {production[name]['wer']:.4%} | "
                         f"{block['distance']} | {block['referenceWords']} | {block['hypothesisWords']} |")
    lines += ["| Arm | matched | mid P50 | mid P90 | mid P95 | max | ≤0.1s | ≤0.2s | zero/neg | overlaps |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, block in timing.items():
        mid = block["midAbsDiff"]
        lines.append(f"| {name} | {block['matchedWords']} | {mid.get('p50', 0):.3f} | {mid.get('p90', 0):.3f} | "
                     f"{mid.get('p95', 0):.3f} | {mid.get('max', 0):.3f} | "
                     f"{block['within'].get('0.1', 0):.1%} | {block['within'].get('0.2', 0):.1%} | "
                     f"{block['structure']['zeroOrNegative']} | {block['structure']['overlappingAdjacentPairs']} |")
    lines += ["", "| Arm | units | sentence start P50 / P95 / ≤0.2s | sentence end P50 / P95 / ≤0.2s |",
              "|---|---:|---|---|"]
    for name, block in edges.items():
        start, end = block["startAbsDiff"], block["endAbsDiff"]
        lines.append(f"| {name} | {block['units']} | {start.get('p50', 0):.3f} / {start.get('p95', 0):.3f} / "
                     f"{block['startWithin02']:.1%} | {end.get('p50', 0):.3f} / {end.get('p95', 0):.3f} / "
                     f"{block['endWithin02']:.1%} |")
    markdown = "\n".join(lines)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown + "\n", encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
