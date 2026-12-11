"""Offline, one weekly SFA sermon per invocation. No dispatch or approval path."""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import shutil

from tongxing_production.source import gemini_layer1 as layer
import audit_layer1 as audit
from compare_layer1_edges import fixed_pairs, score
from listen_layer1 import build
from replay_layer1 import write_review


def reference_words(ref, chunks):
    """Use the historical word clock. Do not silently remap edited words to neighbouring times."""
    words = audit.flatten(ref)
    clock = [(w, c) for c in chunks for w in c["words"]]
    if len(clock) != len(words):
        raise ValueError("Historical alignment length changed")
    full, guarded, changed = {}, {}, set()
    for i, ((original, chunk), word) in enumerate(zip(clock, words)):
        if (not 0 <= original["start"] < original["end"]
                or any(original[k] != word[k] for k in ("start", "end"))
                or (i and words[i-1]["end"] > word["start"])):
            raise ValueError("Historical alignment clock changed")
        if audit.tokens(original["text"]) != audit.tokens(word["text"]):
            changed.add(i)
        full[i] = original
        if (original["start"] - chunk["start"] >= audit.EDGE_GUARD
                and chunk["end"] - original["end"] >= audit.EDGE_GUARD):
            guarded[i] = original
    # Require an approved edge word to match the English actually displayed.
    for unit, pair in zip(ref, audit.edges(ref)):
        english = audit.tokens(unit["english"])
        for pos, i in zip((0, -1), pair):
            labels = audit.tokens(words[i]["text"])
            if not labels or not english or labels[pos] != english[pos]:
                full.pop(i, None)
                guarded.pop(i, None)
    return full, guarded, changed


def reference(run, receipt):
    folder = run / "layer1"
    source = audit.read(run / "source/source.json")
    approval = audit.read(folder / "english-source.json")
    anchor = audit.read(folder / "anchor-manifest.json")
    window = audit.read(folder / "window-approval.json")
    origin, review = approval["source"], approval["review"]
    media_hash = layer.file_hash(run / "source/episode.mp4")
    expected = {"sourceId": source["fileId"], "sourceUrlHash": sha256(source["url"].encode()).hexdigest(),
                "mediaSha256": media_hash, "date": origin["date"],
                "windowStart": window["start"], "windowEnd": window["end"]}
    if (receipt["schemaVersion"] != "gemini-transcribe-receipt-v1" or receipt["source"] != expected
            or receipt["request"]["audioTranscriptionConfig"] != {
                "mode": "VERBATIM", "languageCodes": ["en-US"], "wordTimestamp": True, "diarization": False}
            or window["humanApproval"] is not True or window["status"] != "approved"
            or any(origin["approvedWindow"].get(k) != v for k, v in window.items())
            or not media_hash == source["sha256"] == origin["media"]["sha256"] == window["mediaSha256"]
            == anchor["input"]["mediaSha256"] or anchor["input"]["date"] != origin["date"]
            or not source["folderUrl"] == origin["sourceUrl"] == anchor["input"]["sourceUrl"]
            or review["humanApproval"] is not True or review["anchorManifestJsonSha256"] != layer.json_hash(anchor)
            or approval["anchors"]["artifact"]["sha256"] != layer.file_hash(folder / "anchor-manifest.json")):
        raise ValueError("Expected the same approved weekly source and pinned en-US recording")
    evidence = {Path(row["path"]).name: row["sha256"] for row in approval["evidence"]}
    for name in ("anchor-manifest.json", "window-approval.json", "aligned-words.json",
                 "english-approval-receipt.json", "english-review.csv", "english-review-decision.json"):
        if evidence.get(name) != layer.file_hash(folder / name):
            raise ValueError("Changed English review evidence")
    alignment = audit.read(folder / "raw-whisperx.json")["whisperx"]
    result = audit.read(folder / "whisperx-result.json")
    ref = anchor["sourceUnits"]
    if (alignment["audioSha256"] != receipt["audioSha256"] or result["audioSamples"] != receipt["frames"]
            or any(alignment[k+"Sha256"] != layer.file_hash(folder / f"whisperx-{k}.json")
                   for k in ("request", "result"))
            or audit.flatten(ref) != audit.read(folder / "aligned-words.json")
            or any(u[k] != v[k] for u, v in zip(ref, approval["units"], strict=True)
                   for k in ("sourceUnitId", "english", "start", "end"))):
        raise ValueError("Expected the original approved word clock")
    return source["url"], ref, reference_words(ref, result["chunks"])


def scores(ref, before, after, kept):
    groups = fixed_pairs(ref, before, after, kept)
    return {name: score(rows) for name, rows in groups.items()}, groups


def baseline(path, raw, info):
    manifest = audit.read(path)
    layer.validate_response_binding(manifest, raw)
    meta = manifest["input"]["gemini"]
    if (meta["replay"] or any(meta[k] != info[k] for k in ("audioSha256", "requestSha256", "responseSha256"))
            or manifest["humanReview"]["humanApproval"] is not False):
        raise ValueError("Different recording, request or baseline status")
    return manifest["sourceUnits"]


def evaluate(source_run, capture, out, before, first_pass=None):
    if out.exists() or not all(p.resolve().is_relative_to(audit.ART.resolve())
                               for p in (source_run, capture, out, before, first_pass) if p):
        raise ValueError("Keep private inputs and fresh outputs under artifacts/")
    info = audit.read(capture / "gemini.receipt.json")
    url, ref, (full, guarded, changed) = reference(source_run, info)
    audio = source_run / "source/source.wav"
    # build_candidate also writes the plain transcript next to its receipt.
    # Keep even this derived file away from the capture and production tree.
    candidate = out / "candidate"
    candidate.mkdir(parents=True)
    for name in ("gemini.request.json", "gemini.receipt.json", "gemini.raw.json"):
        shutil.copyfile(capture / name, candidate / name)
    receipt, raw = candidate / "gemini.receipt.json", candidate / "gemini.raw.json"
    layer.build_candidate(wav=audio, raw=raw, receipt=receipt, out=candidate, source_url=url)
    write_review(candidate, audio, info["source"], receipt, raw, candidate / "gemini.request.json")
    path = candidate / "anchor-manifest.json"
    manifest = audit.read(path)
    layer.validate_response_binding(manifest, raw)
    units = manifest["sourceUnits"]
    checks, slices = audit.check_review(candidate, units, audit.read(raw), audio)
    package = audit.read(candidate / "english-source.json")
    if (any(checks["errors"].values()) or package["review"]["humanApproval"] is not False
            or package["translationEligible"] is not False or manifest["releaseEligible"] is not False
            or any(layer.file_hash(audit.ROOT / row["path"]) != row["sha256"] for row in package["evidence"])):
        raise ValueError("Invalid candidate review package")
    old = baseline(before, raw, info)
    fixed, groups = scores(ref, old, units, guarded)
    unguarded, _ = scores(ref, old, units, full)
    strict, _ = scores(ref, old, units, {i: row for i, row in guarded.items() if i not in changed})
    matches, _ = audit.map_words(audit.flatten(ref), audit.flatten(units))
    eligible, edges = audit.compare_edges(ref, units, guarded, matches)
    timing = {side: {key: audit.errors_ms([edge[key] for edge in rows.values()])
                     for key in ("raw", "effective")} for side, rows in edges.items()}
    # Edits can change interior tokens. Use the approved sentence text itself
    # for WER and segmentation, and the original word table only for timing.
    displayed = [{"words": [{"text": u["english"]}]} for u in ref]
    _, mapping = audit.map_words(audit.flatten(displayed), audit.flatten(units))
    wer, edits = audit.wer_differences(ref, units)
    files = {"script": Path(__file__), "audio": audio, "candidate": path, "response": raw,
             "package": candidate / "english-source.json", "before": before,
             "approval": source_run / "layer1/english-source.json",
             "reference": source_run / "layer1/anchor-manifest.json",
             "alignment": source_run / "layer1/whisperx-result.json"}
    summary = {"schemaVersion": "gemini-weekly-replay-v1", "episode": info["source"]["date"],
               "arm": "en-US", "humanApproval": False, "productionEligible": False,
               "timingReference": "WhisperX", "guardSeconds": audit.EDGE_GUARD,
               "retainedWords": len(guarded), "approvedUnitsWithBothEndsMapped": eligible,
               "timing": timing, "fixed": fixed, "fixedWithoutGuard": unguarded,
               "fixedOriginalLabels": strict,
               "historicalRelabeledEdges": {k: sum(row["index"] in changed for row in rows)
                                             for k, rows in groups.items()},
               "wordError": wer, "unitEndAgreement": audit.sentence_scores(displayed, units, mapping),
               "structure": checks, "structurePassed": True}
    if first_pass:
        files["firstPass"] = first_pass
        summary["fixedFirstPass"], _ = scores(ref, old, baseline(first_pass, raw, info), guarded)
    summary["sha256"] = {key: layer.file_hash(file) for key, file in files.items()}
    layer.write_json(out / "summary.json", summary)
    layer.write_json(out / "diagnostics.private.json", {"timing": edges, "fixed": groups, "edits": edits,
                     "sliceErrors": slices, "relabeledWords": sorted(changed)})
    return build(candidate, out, audio)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source-run", "capture", "out", "before", "first-pass"):
        parser.add_argument("--" + arg, type=Path, required=arg != "first-pass")
    print(evaluate(**vars(parser.parse_args())))
