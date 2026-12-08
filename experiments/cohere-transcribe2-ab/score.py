#!/usr/bin/env python3
"""Score Cohere Transcribe 2 against the production Layer 1 evidence.

Arms
  parent     production timeline shipped in this episode's anchor manifest
             (OpenAI whisper-1 word times mapped onto the approved text)
  whisperx   WhisperX wav2vec2 forced alignment of the approved text
             (the repository's timeline reference; validated against MFA)
  cohere_fa  Cohere Transcribe 2 forced alignment of the approved text
  cohere_asr Cohere Transcribe 2 transcription with its own word timestamps

WER is measured against the human-approved English text. Timestamp error is
measured against the WhisperX arm, which is a model reference, not human gold.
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


def load_scorer():
    path = Path("experiments/whisperx-timeline-ab/score_ab.py")
    spec = importlib.util.spec_from_file_location("wx_score_ab", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tokens(text: str) -> list[str]:
    return [t.lower().replace("\u2019", "'") for t in TOKEN_RE.findall(text or "")]


def expand(words):
    """Split each word into lexical tokens, keeping that word's span."""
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
    overlaps = [max(0.0, e1 - s2) for (s1, e1), (s2, e2) in zip(rows, rows[1:]) if s2 < e1 - 1e-6]
    nonmono = sum(1 for (s1, _), (s2, _) in zip(rows, rows[1:]) if s2 < s1 - 1e-6)
    return {"words": len(rows), "zeroOrNegative": zero, "overlappingAdjacentPairs": len(overlaps),
            "nonMonotonicStarts": nonmono, "overlapSeconds": spread(overlaps),
            "durations": spread([e - s for s, e in rows])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--layer1", type=Path, required=True)
    ap.add_argument("--whisperx", type=Path, required=True)
    ap.add_argument("--fa", type=Path, default=None)
    ap.add_argument("--asr", type=Path, default=None)
    ap.add_argument("--asr-clean", type=Path, default=None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--markdown", type=Path, default=None)
    args = ap.parse_args()

    scorer = load_scorer()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    units = manifest["sourceUnits"]

    # reference: lexical tokens per unit, each carrying its approved word span
    ref_per_unit = {}
    ref_flat = []  # (unit, token, start, end)
    for unit in units:
        uid = unit["sourceUnitId"]
        items = expand(unit.get("words") or [])
        ref_per_unit[uid] = items
        ref_flat.extend((uid, token, start, end) for token, start, end in items)
    ref_text = " ".join(u["english"] for u in units)
    ref_tokens = [item[1] for item in ref_flat]

    def map_arm(arm_per_unit, name):
        """Align an arm's per-unit tokens to the reference tokens, positionally."""
        mapped = [None] * len(ref_flat)
        index_of = {}
        for position, (uid, _, _, _) in enumerate(ref_flat):
            index_of.setdefault(uid, []).append(position)
        for uid, wanted in ref_per_unit.items():
            base = index_of[uid]
            got = arm_per_unit.get(uid, [])
            if not got:
                continue
            if [t for t, _, _ in got] == [t for t, _, _ in wanted]:
                for offset, (_, start, end) in enumerate(got):
                    mapped[base[offset]] = (start, end)
                continue
            sm = difflib.SequenceMatcher(None, [t for t, _, _ in wanted], [t for t, _, _ in got], autojunk=False)
            for block in sm.get_matching_blocks():
                for offset in range(block.size):
                    _, start, end = got[block.b + offset]
                    mapped[base[block.a + offset]] = (start, end)
        return mapped

    # arm: parent (production whisper-1 timeline)
    parent_per_unit = {u["sourceUnitId"]: expand(u.get("words") or []) for u in units}
    arm_parent = map_arm(parent_per_unit, "parent")

    # arm: whisperx
    wx = json.loads(args.whisperx.read_text(encoding="utf-8"))
    wx_per_unit = {chunk["id"]: expand(chunk["words"]) for chunk in wx["chunks"]}
    arm_wx = map_arm(wx_per_unit, "whisperx")

    # arm: cohere forced alignment
    arm_fa, fa_meta = None, {}
    if args.fa and args.fa.exists():
        fa = json.loads(args.fa.read_text(encoding="utf-8"))
        fa_per_unit = {item["sourceUnitId"]: expand(item["words"]) for item in fa["results"]}
        arm_fa = map_arm(fa_per_unit, "cohere_fa")
        fa_meta = {"units": fa.get("units"), "words": fa.get("words"),
                   "unalignedWords": fa.get("unalignedWords"),
                   "elapsedSeconds": fa.get("elapsedSeconds"),
                   "device": fa.get("device"), "dtype": fa.get("dtype"), "pad": fa.get("pad")}

    # arm: cohere ASR (own transcript)
    asr_arms, asr_texts = {}, {}
    for path, label in ((args.asr, "cohere_asr_verbatim"), (args.asr_clean, "cohere_asr_clean")):
        if not path or not path.exists():
            continue
        asr = json.loads(path.read_text(encoding="utf-8"))
        hyp, text = [], ""
        for span in asr["spans"]:
            text += " " + span["text"]
            for word in span["words"]:
                hyp.extend((token, float(word["start"]), float(word["end"]))
                           for token in tokens(word["text"]))
        arm = [None] * len(ref_flat)
        sm = difflib.SequenceMatcher(None, ref_tokens, [t for t, _, _ in hyp], autojunk=False)
        matched = 0
        for block in sm.get_matching_blocks():
            for offset in range(block.size):
                _, start, end = hyp[block.b + offset]
                arm[block.a + offset] = (start, end)
                matched += 1
        asr_arms[label] = (arm, {"hypothesisWords": len(hyp), "matchedWords": matched,
                                 "computeSeconds": asr.get("computeSeconds"), "rtfx": asr.get("rtfx"),
                                 "device": asr.get("device"), "dtype": asr.get("dtype"),
                                 "audioSeconds": asr.get("audioSeconds"),
                                 "transcriptMode": asr.get("transcriptMode")})
        asr_texts[label] = text.strip()

    # text accuracy
    gpt_raw = (args.layer1 / "raw-gpt-transcribe.txt").read_text(encoding="utf-8")
    raw_whisper = json.loads((args.layer1 / "raw-whisper.json").read_text(encoding="utf-8"))
    wer_rows = {
        "openai_whisper_1_raw": scorer.wer_block(ref_text, str(raw_whisper.get("text", ""))),
        "openai_gpt_transcribe_raw": scorer.wer_block(ref_text, gpt_raw),
    }
    for label, text in asr_texts.items():
        if text.strip():
            wer_rows[label] = scorer.wer_block(ref_text, text)

    # timestamp error vs whisperx
    def compare(arm, name, drop_unaligned=False):
        mid, st, en, missing = [], [], [], 0
        rows = []
        for index, target in enumerate(arm):
            ref_time = arm_wx[index]
            if target is None or ref_time is None:
                missing += 1
                continue
            mid.append(abs((target[0] + target[1]) / 2 - (ref_time[0] + ref_time[1]) / 2))
            st.append(abs(target[0] - ref_time[0]))
            en.append(abs(target[1] - ref_time[1]))
            rows.append(target)
        cuts = {str(c): round(sum(v <= c for v in mid) / len(mid), 4) for c in (0.05, 0.1, 0.2, 0.5)} if mid else {}
        return {"arm": name, "matchedWords": len(mid), "missingWords": missing,
                "midAbsDiff": spread(mid), "startAbsDiff": spread(st), "endAbsDiff": spread(en),
                "within": cuts, "structure": structure(rows)}

    arms = {"parent_whisper1": compare(arm_parent, "parent_whisper1"),
            "whisperx_reference": compare(arm_wx, "whisperx_reference")}
    if arm_fa is not None:
        arms["cohere_fa"] = compare(arm_fa, "cohere_fa")
        arms["cohere_fa"]["meta"] = fa_meta
    for label, (arm, meta) in asr_arms.items():
        arms[label] = compare(arm, label)
        arms[label]["meta"] = meta

    report = {"schemaVersion": "cohere-transcribe2-ab-score-v1",
              "reference": {"tokens": len(ref_flat), "units": len(units),
                            "approvedText": "layer1/anchor-manifest.json sourceUnits[].english"},
              "timestampReference": "whisperx (model reference, not human gold)",
              "wer": wer_rows, "timestamps": arms,
              "cohereAsrText": asr_texts}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["| Arm | WER | Sub | Del | Ins | Ref tokens | Hyp tokens |", "|---|---:|---:|---:|---:|---:|---:|"]
    for name, block in wer_rows.items():
        lines.append(f"| {name} | {block['wer']:.4%} | {block['substitutions']} | {block['deletions']} | "
                     f"{block['insertions']} | {block['referenceWords']} | {block['hypothesisWords']} |")
    lines += ["", "| Arm | matched | mid P50 | mid P90 | mid P95 | mid max | ≤0.1s | ≤0.2s | zero/neg | overlaps |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, block in arms.items():
        mid = block["midAbsDiff"]
        lines.append(f"| {name} | {block['matchedWords']} | {mid.get('p50', 0):.3f} | {mid.get('p90', 0):.3f} | "
                     f"{mid.get('p95', 0):.3f} | {mid.get('max', 0):.3f} | "
                     f"{block['within'].get('0.1', 0):.1%} | {block['within'].get('0.2', 0):.1%} | "
                     f"{block['structure']['zeroOrNegative']} | {block['structure']['overlappingAdjacentPairs']} |")
    md = "\n".join(lines)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(md + "\n", encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
