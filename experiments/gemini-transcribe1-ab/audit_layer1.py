#!/usr/bin/env python3
"""Read-only 11-08 Layer 1 audit. Only summary.json may leave artifacts/.

The production candidate is never aligned or edited here. MFA is the *existing*
independent timing reference. Spellings in the approved English table reflect
human edits to another ASR, so a difference is a review lead, not a verdict.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import difflib
import hashlib
import json
from pathlib import Path
import re
import unicodedata
import wave

from three_way_gemini import EDGE_GUARD, percentile, tokens
from wer_text import load_module

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "artifacts"
SERMON = ART / "sentence-first-agent/20261108-sermon-source"
AUDIO = SERMON / "media/sermon-16k.wav"
REFERENCE = SERMON / "layer1/anchor-manifest.json"
APPROVAL = REFERENCE.with_name("english-source.json")
MFA = ART / "whisperx-timeline-ab/mfa-all-v3/mfa-aligned.json"
OLD = ART / "sentence-first-agent/20261211-gemini-l1/anchor-manifest.json"
RESPONSES = {name: ART / f"gemini-transcribe1-ab/episode-11-08{suffix}/result.raw.json"
             for name, suffix in [("auto", ""), ("en-US", "-pinned")]}
NEGATIVE = set("not no never none neither nor nobody nothing nowhere without cannot".split())
NUMERIC = set(("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
               "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
               "hundred thousand million billion first second third fourth fifth sixth seventh eighth ninth tenth").split())


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(text):
    return "".join(unicodedata.normalize("NFC", text).split())


def transcript(units):
    return " ".join(u["english"] for u in units)


def ratio(n, d):
    return round(n / d, 6) if d else None


def offsets(words):
    return [(token, i) for i, word in enumerate(words) for token in tokens(word["text"])]


def edges(units):
    first = 0
    for unit in units:
        last = first + len(unit["words"]) - 1
        yield first, last
        first = last + 1


def flatten(units):
    return [w for u in units for w in u["words"]]


def map_words(ref_words, words):
    """Reproduce the token map in three_way_gemini, retaining both index spaces."""
    ref, hyp = offsets(ref_words), offsets(words)
    matching = difflib.SequenceMatcher(None, [t for t, _ in ref], [t for t, _ in hyp], autojunk=False)
    matches = defaultdict(list)
    token_map = {}
    for a, b, size in matching.get_matching_blocks():
        for i in range(size):
            matches[ref[a+i][1]].append(hyp[b+i][1])
            token_map[a+i] = b+i
    return matches, token_map


def sentence_scores(ref_units, units, token_map):
    """All unit ends count, including unmapped tokens and duration-based cuts."""
    def last_tokens(rows):
        n = 0
        for row in rows:
            size = len(offsets(row["words"]))
            n += size
            if size:
                yield n - 1
    ref, hyp = set(last_tokens(ref_units)), set(last_tokens(units))
    mapped = {token_map[idx] for idx in ref if idx in token_map}
    hits = len(mapped & hyp)
    return {"approved": len(ref_units), "candidate": len(units), "hits": hits,
            "precision": ratio(hits, len(units)), "recall": ratio(hits, len(ref_units)),
            "unmappedApproved": len(ref_units)-len(mapped),
            "unmappedCandidate": len(units)-len(hyp.intersection(token_map.values()))}


def kept_mfa(mfa):
    chunks = {row["chunkId"]: row for row in mfa["chunks"]}
    return {int(w["tokenIndex"]): w for w in mfa["words"] if w["chunkId"] in chunks
            and w["start"] - chunks[w["chunkId"]]["start"] >= EDGE_GUARD
            and chunks[w["chunkId"]]["end"] - w["end"] >= EDGE_GUARD}


def errors_ms(values):
    absolute = list(map(abs, values))
    return {"count": len(values), "p50AbsMs": percentile(absolute, .50) if values else None,
            "p95AbsMs": round(percentile(absolute, .95), 2) if values else None,
            "earlyOver200ms": sum(v < -200 for v in values), "lateOver200ms": sum(v > 200 for v in values),
            "within200ms": ratio(sum(v <= 200 for v in absolute), len(values))}


def compare_edges(ref_units, units, kept, matches):
    """Only pair an edge if it is the very same complete word at a unit edge.

    PR #1715 also requires both original unit edges to survive the MFA guard
    and token matching. We retain that filter for all paired comparisons.
    """
    ref, hyp = flatten(ref_units), flatten(units)
    starts, ends = {}, {}
    for unit, (start, end) in zip(units, edges(units)):
        starts[start] = ends[end] = unit["sourceUnitId"]
    rows = {"start": {}, "end": {}}
    eligible = 0
    for first, last in edges(ref_units):
        if not all(i in kept and i in matches for i in (first, last)):
            continue
        eligible += 1
        for field, i, pos, ids in (("start", first, 0, starts), ("end", last, -1, ends)):
            k = matches[i][pos]
            if k not in ids or tokens(ref[i]["text"]) != tokens(hyp[k]["text"]):
                continue
            target = kept[i][field]
            rows[field][i] = {"id": ids[k], "refWord": i,
                              "raw": round((hyp[k]["raw" + field.title()] - target)*1000),
                              "effective": round((hyp[k][field] - target)*1000)}
    return eligible, rows


def legacy_ends(ref_units, kept):
    """Map 11-08 auto raw words to unique legacy row ends without duplicated abbreviations."""
    words = raw_words(read(RESPONSES["auto"]))
    legacy = defaultdict(list)
    for unit in read(OLD)["sourceUnits"]:
        w = unit["words"][-1]
        legacy[(w["text"], w["start"], w["end"])].append(unit["end"])
    ref = flatten(ref_units)
    match, _ = map_words(ref, words)
    results = {}
    for first, last in edges(ref_units):
        if not all(i in kept and i in match for i in (first, last)):
            continue
        w = words[match[last][-1]]
        times = legacy[(w["text"], w["rawStart"], w["rawEnd"])]
        if len(times) == 1 and tokens(ref[last]["text"]) == tokens(w["text"]):
            results[last] = {"autoRaw": round((w["rawEnd"] - kept[last]["end"])*1000),
                             "rehearsal": round((times[0] - kept[last]["end"])*1000)}
    return results


def timing_scores(ref_units, units, kept, matches):
    eligible, rows = compare_edges(ref_units, units, kept, matches)
    old = legacy_ends(ref_units, kept)
    common = old.keys() & rows["end"].keys()
    report = {"mfaGuardSeconds": EDGE_GUARD, "mfaRetainedWords": len(kept),
              "approvedUnitsWithBothEndsMapped": eligible, "approvedUnits": len(ref_units)}
    for field, pairs in rows.items():
        report[field] = {arm: errors_ms([v[arm] for v in pairs.values()]) for arm in ("raw", "effective")}
    report["legacyCommonEnds"] = {
        **{arm: errors_ms([old[i][arm] for i in common]) for arm in ("autoRaw", "rehearsal")},
        "candidate": errors_ms([rows["end"][i]["effective"] for i in common]),
        "legacyEligible": len(old)}
    return report, rows


def risk_flags(before, after):
    def neg(t):
        return t in NEGATIVE or t.endswith("n't")

    def num(t):
        return t in NUMERIC or any(c.isdigit() for c in t)

    return [k for k, rule in (("negation", neg), ("number", num))
            if list(filter(rule, before)) != list(filter(rule, after))]


def wer_differences(ref_units, units):
    import fastwer  # optional rapidfuzz dependency, see experiment README
    variants = load_module("cohere_variants", Path(__file__).resolve().parents[1] / "cohere-transcribe2-ab/variants.py")
    ref_text, text = transcript(ref_units), transcript(units)
    ref, hyp = variants.tokens(ref_text, True), variants.tokens(text, True)
    ids = [u["sourceUnitId"] for u in units for _ in variants.tokens(u["english"], True)]
    details = []
    for op, a, b, c, d in fastwer.Levenshtein.opcodes(ref, hyp):
        if op == "equal":
            continue
        details.append({"operation": op, "id": ids[min(c, len(ids)-1)] if ids else None,
                        "before": ref[a:b], "after": hyp[c:d], "context": hyp[max(c-6, 0):d+6],
                        "flags": risk_flags(ref[a:b], hyp[c:d])})
    return {"strict": fastwer.wer_block(ref_text, text),
            "production": {"referenceWords": len(ref), "hypothesisWords": len(hyp), **fastwer.counts(ref, hyp)},
            "changedSpans": len(details),
            "negationSpans": sum("negation" in d["flags"] for d in details),
            "numberSpans": sum("number" in d["flags"] for d in details)}, details


def raw_words(response):
    return [{"text": w["word"], "rawStart": float(w["startOffset"].removesuffix("s")),
             "rawEnd": float(w["endOffset"].removesuffix("s"))}
            for p in response["candidates"][0]["content"]["parts"] for w in p["audioTranscription"]["words"]]


def check_slices(units, folder, audio):
    errors = []
    with wave.open(str(audio), "rb") as source:
        rate = source.getframerate()
        for unit in units:
            uid = unit["sourceUnitId"]
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", uid):
                raise ValueError("Invalid slice ID")
            start, end = (round(unit[field]*rate) for field in ("start", "end"))
            try:
                with wave.open(str(folder / f"{uid}.wav"), "rb") as clip:
                    source.setpos(start)
                    if (source.getparams()[:3] != clip.getparams()[:3] or clip.getnframes() != end-start
                            or clip.readframes(end-start) != source.readframes(end-start)):
                        errors.append(uid)
            except (OSError, wave.Error, EOFError):
                errors.append(uid)
    return errors


def structure(units, raw, duration):
    words = flatten(units)
    parts = raw["candidates"][0]["content"]["parts"]
    text = " ".join(p["audioTranscription"]["text"] for p in parts)
    original = raw_words(raw)
    current = transcript(units)
    errors = {
        "responseTextMismatch": int(compact(text) != compact(current)),
        "rawCountDifference": abs(len(original)-len(words)),
        "rawWordMismatch": sum(any(w.get(key) != v for key, v in item.items()) for w, item in zip(words, original)),
        "invalidWordIds": len(words)-len({w["wordId"] for w in words if w.get("wordId")}),
        "wordIdSequenceMismatch": int([w["wordId"] for w in words] != [
            f"p{j}-w{i}" for j, p in enumerate(parts) for i, _ in enumerate(p["audioTranscription"]["words"])]),
        "unitWordIdsMismatch": sum(u.get("sourceWordIds") != [w["wordId"] for w in u["words"]] for u in units),
        "invalidUnitIds": len(units)-len({u["sourceUnitId"] for u in units if u.get("sourceUnitId")}),
        "wordBounds": sum(not 0 <= w["start"] < w["end"] <= duration for w in words),
        "overlaps": sum(a["end"] > b["start"] for a, b in zip(words, words[1:])),
        "wordUnitEdgeMismatch": sum(not u["words"] or u["words"][0]["start"] != u["start"]
                                    or u["words"][-1]["end"] != u["end"] for u in units),
        "unitWordTextMismatch": sum(compact(u["english"]) != compact("".join(w["text"] for w in u["words"]))
                                    for u in units),
        "pauseMismatch": sum(abs(a["boundary"]["pauseAfterSeconds"] - (b["start"]-a["end"])) > .0005
                             for a, b in zip(units, units[1:])),
    }
    return {"words": len(words), "units": len(units), "questions": current.count("?"),
            "rawQuestions": text.count("?"), "longUnits": sum(u["end"]-u["start"] > 12 for u in units),
            "errors": errors}


def check_review(candidate, units, raw, audio):
    words = flatten(units)
    with wave.open(str(audio), "rb") as handle:
        checks = structure(units, raw, handle.getnframes()/handle.getframerate())
    slices = check_slices(units, candidate / "slices", audio)
    checks["errors"]["sliceContentMismatch"] = len(slices)
    checks["errors"]["sliceCountDifference"] = abs(len(list((candidate / "slices").glob("*.wav")))-len(units))
    checks["errors"]["wordFileMismatch"] = int(read(candidate / "words.json") != words)
    rows = read(candidate / "rows.json")["rows"]
    checks["errors"]["reviewRowsMismatch"] = int(len(rows) != len(units) or any(
        row["id"] != u["sourceUnitId"] or row["audio"] != f"slices/{u['sourceUnitId']}.wav"
        or any(row[k] != u[k] for k in ("english", "start", "end")) for row, u in zip(rows, units)))
    return checks, slices


def audit(candidate, out):
    if not out.resolve().is_relative_to(ART.resolve()):
        raise ValueError("The diagnostic file must stay under artifacts/")
    path = candidate / "anchor-manifest.json"
    manifest = read(path)
    units = manifest["sourceUnits"]
    if not units or not all(u["words"] for u in units):
        raise ValueError("Candidate contains empty units")
    words = flatten(units)
    info = manifest["input"]["gemini"]
    arm, = [name for name, response in RESPONSES.items() if sha(response) == info["responseSha256"]]
    raw = read(RESPONSES[arm])
    mfa = read(MFA)
    approval = read(APPROVAL)
    replay = read(candidate / "gemini.replay.json")
    package = read(candidate / "english-source.json")
    if (approval["review"]["humanApproval"] is not True or approval["anchors"]["artifact"]["sha256"] != sha(REFERENCE)
            or not sha(AUDIO) == mfa["source"]["audioSha256"] == info["audioSha256"] == read(OLD)["input"]["mediaSha256"]
            or replay["referenceSha256"] != sha(APPROVAL)
            or replay["responseSha256"] != info["responseSha256"]
            or sha(candidate / "gemini.replay.json") != info["receiptSha256"]
            or package["anchors"]["artifact"]["sha256"] != sha(path)
            or package["review"]["humanApproval"] is not False or package["translationEligible"] is not False
            or any(sha(ROOT / ref["path"]) != ref["sha256"] for ref in package["evidence"])):
        raise ValueError("Source or reference binding mismatch")
    ref = read(REFERENCE)["sourceUnits"]
    checks, slices = check_review(candidate, units, raw, AUDIO)
    matches, token_map = map_words(flatten(ref), words)
    timing, edges_private = timing_scores(ref, units, kept_mfa(mfa), matches)
    wer, edits = wer_differences(ref, units)
    summary = {"schemaVersion": "gemini-layer1-offline-audit-v1", "episode": "2026-11-08", "arm": arm,
               "sha256": {name: sha(file) for name, file in {
                   "script": Path(__file__), "candidate": path, "response": RESPONSES[arm],
                   "reference": REFERENCE, "approval": APPROVAL, "mfa": MFA, "audio": AUDIO,
                   "old": OLD, "oldRaw": RESPONSES["auto"], "package": candidate / "english-source.json"}.items()},
               "humanApproval": False, "referenceKind": "edited_approved_text_and_model_timing",
               "structure": checks, "wordError": wer,
               "unitEndAgreement": sentence_scores(ref, units, token_map), "timing": timing,
               "structurePassed": not any(checks["errors"].values())}
    out.mkdir(parents=True, exist_ok=True)
    for filename, record in [("diagnostics.private.json", {"sliceErrors": slices, "edits": edits, "timing": edges_private}),
                             ("summary.json", summary)]:
        with (out / filename).open("x", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.candidate, args.out)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["structurePassed"] else 1)
