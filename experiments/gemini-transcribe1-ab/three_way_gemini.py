#!/usr/bin/env python3
"""Word-timing calibration against MFA, with Gemini Transcribe 1 added.

The 2026-11-08 episode (460 units / 6,136 words) has an independent MFA
alignment, so the arms can be compared against a model reference that has
chunk-edge protection (0.75 s), the same guard the WhisperX A/B used.
This is experiments/cohere-transcribe2-ab/three_way.py plus arm D, so the
published three-way numbers are reproduced unchanged as a self-check.

Arm A  production anchor manifest (whisper-1 word times, 131 synthetic spans)
Arm B  WhisperX wav2vec2 forced alignment of the approved text
Arm C  Cohere Transcribe 2 forced alignment of the approved text
Arm D  Gemini Transcribe 1 own transcript, own forced-aligned word times
MFA    third model estimate, not human Gold
"""
from __future__ import annotations

import argparse
import difflib
import json
import statistics
from pathlib import Path

import importlib.util
import re

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)
EDGE_GUARD = 0.75


def tokens(text: str) -> list[str]:
    return [t.lower().replace("\u2019", "'") for t in TOKEN_RE.findall(text or "")]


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


def expand(words):
    out = []
    for word in words:
        start, end = float(word["start"]), float(word["end"])
        for token in tokens(word["text"]):
            out.append((token, start, end))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--whisperx", type=Path, required=True)
    ap.add_argument("--cohere", type=Path, required=True)
    ap.add_argument("--gemini", type=Path, required=True)
    ap.add_argument("--mfa", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--markdown", type=Path, default=None)
    args = ap.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    units = manifest["sourceUnits"]

    # flattened approved WORDS (MFA's tokenIndex is a word index, not a token index)
    ref = []
    for unit in units:
        for word in unit.get("words") or []:
            ref.append({"unit": unit["sourceUnitId"], "text": word["text"],
                        "start": float(word["start"]), "end": float(word["end"])})

    def map_units(payload, key):
        """Regroup an arm's word/token stream back onto the approved words.

        Arms may split a word internally ('narrow-minded' -> two tokens), so the
        arm's tokens are consumed in the count each approved word needs.
        """
        per_unit = {}
        for item in payload[key]:
            uid = item.get("sourceUnitId") or item.get("id")
            per_unit[uid] = expand(item["words"])
        arm = [None] * len(ref)
        mismatched = 0
        spelled = 0
        position = 0
        for unit in units:
            uid = unit["sourceUnitId"]
            words = unit.get("words") or []
            wanted = [t for w in words for t in tokens(w["text"])]
            got = per_unit.get(uid, [])
            if len(got) != len(wanted):
                mismatched += 1
                position += len(words)
                continue
            if [t for t, _, _ in got] != wanted:
                # same token count, different spelling (e.g. the approved text and
                # the word table disagree on a proper noun) -> keep the positional map
                spelled += 1
            cursor = 0
            for offset, word in enumerate(words):
                count = len(tokens(word["text"]))
                piece = got[cursor:cursor + count]
                cursor += count
                arm[position + offset] = (piece[0][1], piece[-1][2])
            position += len(words)
        map_units.last_mismatched = mismatched
        map_units.last_spelled = spelled
        return arm

    arm_a = [(word_start["start"], word_start["end"]) for word_start in ref]
    wx = json.loads(args.whisperx.read_text(encoding="utf-8"))
    arm_b = map_units(wx, "chunks")
    cohere = json.loads(args.cohere.read_text(encoding="utf-8"))
    arm_c = map_units(cohere, "results")

    # Arm D: Gemini's own transcript, mapped token by token onto the approved
    # words. A word whose tokens never matched stays None and drops out of the
    # comparison, exactly like the ASR arm in the 12-02 scorer.
    gemini = json.loads(args.gemini.read_text(encoding="utf-8"))
    token_word, wanted_tokens = [], []
    for index, item in enumerate(ref):
        for token in tokens(item["text"]):
            wanted_tokens.append(token)
            token_word.append(index)
    hypothesis = []
    for span in gemini["spans"]:
        for word in span["words"]:
            hypothesis.extend((token, float(word["start"]), float(word["end"]))
                              for token in tokens(word["text"]))
    per_word = [[] for _ in ref]
    matcher = difflib.SequenceMatcher(None, wanted_tokens, [t for t, _, _ in hypothesis], autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            _, start, end = hypothesis[block.b + offset]
            per_word[token_word[block.a + offset]].append((start, end))
    arm_d = [(min(s for s, _ in pieces), max(e for _, e in pieces)) if pieces else None
             for pieces in per_word]

    mfa = json.loads(args.mfa.read_text(encoding="utf-8"))
    chunk_span = {chunk["chunkId"]: (float(chunk["start"]), float(chunk["end"])) for chunk in mfa["chunks"]}
    mfa_kept, mfa_guarded = {}, 0
    for word in mfa["words"]:
        index = int(word["tokenIndex"])
        span = chunk_span.get(word["chunkId"])
        if span is None:
            continue
        if float(word["start"]) - span[0] < EDGE_GUARD or span[1] - float(word["end"]) < EDGE_GUARD:
            mfa_guarded += 1
            continue
        mfa_kept[index] = (float(word["start"]), float(word["end"]))

    indices = sorted(mfa_kept)
    arms = {"A_production_whisper1": arm_a, "B_whisperx": arm_b, "C_cohere_fa": arm_c,
            "D_gemini_asr": arm_d}

    def compare(arm, name):
        common = [i for i in indices if arm[i] is not None]
        mid, st, en, rows, signed_mid, signed_end = [], [], [], [], [], []
        for i in common:
            a = arm[i]
            m = mfa_kept[i]
            mid.append(abs((a[0] + a[1]) / 2 - (m[0] + m[1]) / 2))
            st.append(abs(a[0] - m[0]))
            en.append(abs(a[1] - m[1]))
            signed_mid.append((a[0] + a[1]) / 2 - (m[0] + m[1]) / 2)
            signed_end.append(a[1] - m[1])
            rows.append(a)
        cuts = {str(c): round(sum(v <= c for v in mid) / len(mid), 4) for c in (0.05, 0.1, 0.2, 0.5)} if mid else {}
        return {"arm": name, "comparedWords": len(common), "midAbsDiff": spread(mid),
                "startAbsDiff": spread(st), "endAbsDiff": spread(en), "within": cuts,
                "signedMidMean": round(sum(signed_mid) / len(signed_mid), 4) if signed_mid else None,
                "signedMidP50": round(percentile(signed_mid, 0.5), 4) if signed_mid else None,
                "signedEndMean": round(sum(signed_end) / len(signed_end), 4) if signed_end else None,
                "signedEndP50": round(percentile(signed_end, 0.5), 4) if signed_end else None,
                "structure": structure([(r[0], r[1]) for r in rows])}

    results = {name: compare(arm, name) for name, arm in arms.items()}

    # which arm is closer, per word and per unit edge
    closer = {"mid": {k: 0 for k in arms}, "start": {k: 0 for k in arms}, "end": {k: 0 for k in arms}}
    for i in indices:
        for metric, slot in (("mid", lambda r: (r[0] + r[1]) / 2), ("start", lambda r: r[0]), ("end", lambda r: r[1])):
            errs = {}
            for name, arm in arms.items():
                if arm[i] is None:
                    continue
                errs[name] = abs(slot(arm[i]) - slot(mfa_kept[i]))
            if not errs:
                continue
            best = min(errs.values())
            leaders = [n for n, v in errs.items() if v <= best + 1e-9]
            for leader in leaders:
                closer[metric][leader] += 1 / len(leaders)
    closer = {metric: {k: round(v, 1) for k, v in row.items()} for metric, row in closer.items()}

    # Gemini against each baseline on the words all of them share
    pairwise = {}
    if "D_gemini_asr" in arms:
        for name, baseline in arms.items():
            if name == "D_gemini_asr":
                continue
            row = {"mid": [0, 0, 0], "end": [0, 0, 0]}
            for i in indices:
                if arm_d[i] is None or baseline[i] is None:
                    continue
                d_mid = abs((arm_d[i][0] + arm_d[i][1]) / 2 - (mfa_kept[i][0] + mfa_kept[i][1]) / 2)
                b_mid = abs((baseline[i][0] + baseline[i][1]) / 2 - (mfa_kept[i][0] + mfa_kept[i][1]) / 2)
                d_end = abs(arm_d[i][1] - mfa_kept[i][1])
                b_end = abs(baseline[i][1] - mfa_kept[i][1])
                for slot, error_d, error_b in (("mid", d_mid, b_mid), ("end", d_end, b_end)):
                    if abs(error_d - error_b) <= 1e-9:
                        row[slot][1] += 1
                    elif error_d < error_b:
                        row[slot][0] += 1
                    else:
                        row[slot][2] += 1
            pairwise[name] = row

    # unit-level edges, only units whose first and last token survived the MFA guard
    unit_index = {}
    for position, item in enumerate(ref):
        unit_index.setdefault(item["unit"], []).append(position)
    unit_stats = {}
    for name, arm in arms.items():
        starts, ends = [], []
        for uid, positions in unit_index.items():
            first, last = positions[0], positions[-1]
            if first not in mfa_kept or last not in mfa_kept or arm[first] is None or arm[last] is None:
                continue
            starts.append(abs(arm[first][0] - mfa_kept[first][0]))
            ends.append(abs(arm[last][1] - mfa_kept[last][1]))
        unit_stats[name] = {"units": len(starts),
                            "start": {**spread(starts),
                                      "within_0.2": round(sum(v <= 0.2 for v in starts) / len(starts), 4) if starts else 0},
                            "end": {**spread(ends),
                                    "within_0.2": round(sum(v <= 0.2 for v in ends) / len(ends), 4) if ends else 0}}

    report = {"schemaVersion": "gemini-transcribe1-four-way-v1",
              "episode": "2026-11-08", "mfaEdgeGuardSeconds": EDGE_GUARD,
              "mfaWords": len(mfa["words"]), "mfaGuardedOut": mfa_guarded,
              "comparableWords": len(indices),
              "reference": "MFA 3.4.2 (third model estimate, not human Gold)",
              "mapMismatchedUnits": {"B_whisperx": getattr(map_units, "last_mismatched", None)},
              "gemini": {"matchedWords": sum(1 for x in arm_d if x), "hypothesisTokens": len(hypothesis)},
              "arms": results, "closer": closer, "geminiPairwise": pairwise, "units": unit_stats}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"可比较词 {len(indices)}（MFA {len(mfa['words'])} 词，边缘保护剔除 {mfa_guarded}）", "",
             "| 臂 | 词数 | mid P50 | mid P90 | mid P95 | max | ≤0.1s | ≤0.2s | 零/负 | 重叠 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, block in results.items():
        mid = block["midAbsDiff"]
        lines.append(f"| {name} | {block['comparedWords']} | {mid.get('p50', 0):.3f} | {mid.get('p90', 0):.3f} | "
                     f"{mid.get('p95', 0):.3f} | {mid.get('max', 0):.3f} | {block['within'].get('0.1', 0):.1%} | "
                     f"{block['within'].get('0.2', 0):.1%} | {block['structure']['zeroOrNegative']} | "
                     f"{block['structure']['overlappingAdjacentPairs']} |")
    lines += ["", "| 更接近 MFA 的词数 | " + " | ".join(arms) + " |",
              "|---|" + "---:|" * len(arms)]
    for metric, row in closer.items():
        lines.append(f"| {metric} | " + " | ".join(f"{row[k]:.0f}" for k in arms) + " |")
    lines += ["", "| 句首 / 句尾 误差 P50 / P95 / ≤0.2s | 单元数 |", "|---|---:|"]
    for name, block in unit_stats.items():
        s, e = block["start"], block["end"]
        lines.append(f"| {name} 句首 | {block['units']} | {s.get('p50', 0):.3f} / {s.get('p95', 0):.3f} / {s.get('within_0.2', 0):.1%} |")
        lines.append(f"| {name} 句尾 | {block['units']} | {e.get('p50', 0):.3f} / {e.get('p95', 0):.3f} / {e.get('within_0.2', 0):.1%} |")
    lines += ["", "| 臂 | 有符号 mid 均值 / P50（正=晚） | 有符号 end 均值 / P50 |", "|---|---:|---:|"]
    for name, block in results.items():
        lines.append(f"| {name} | {block['signedMidMean']:+.3f} / {block['signedMidP50']:+.3f} | "
                     f"{block['signedEndMean']:+.3f} / {block['signedEndP50']:+.3f} |")
    if pairwise:
        lines += ["", "| D_gemini_asr 对基线（同一批可比较词） | 基线 | D 更近 | 平 | 基线更近 |",
                  "|---|---|---:|---:|---:|"]
        for name, row in pairwise.items():
            lines.append(f"| mid | {name} | {row['mid'][0]} | {row['mid'][1]} | {row['mid'][2]} |")
            lines.append(f"| end | {name} | {row['end'][0]} | {row['end'][1]} | {row['end'][2]} |")
    md = "\n".join(lines)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(md + "\n", encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
