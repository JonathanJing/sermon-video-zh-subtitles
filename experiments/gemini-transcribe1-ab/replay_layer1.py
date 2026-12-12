"""Build an ineligible review candidate from a frozen A/B response, without a network client."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import wave

from tongxing_production.source import gemini_layer1 as l1

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/sentence-first-agent"))
import l1_review_rows  # noqa: E402


def replay(result: Path, audio: Path, out: Path, reference: Path) -> dict:
    if not out.resolve().is_relative_to((ROOT / "artifacts").resolve()) or out.exists():
        raise ValueError("choose a fresh output directory under artifacts/")
    record = json.loads(result.read_bytes())
    raw = result.with_suffix(".raw.json")
    data = json.loads(raw.read_bytes())
    with wave.open(str(audio), "rb") as handle:
        duration = handle.getnframes() / handle.getframerate()
    if (record["model"] != l1.MODEL or record["audio"]["sha256"] != l1.file_hash(audio)
            or record["audio"]["seconds"] != round(duration, 3) or record["finishReason"] != "STOP"
            or data["usageMetadata"] != record["usage"]):
        raise ValueError("A/B result and recording do not match")
    parts = data["candidates"][0]["content"]["parts"]
    if len(parts) != len(record["spans"]):
        raise ValueError("incorrect raw response")
    for part, span in zip(parts, record["spans"]):
        t = part["audioTranscription"]
        if (t["text"].strip() != span["text"] or len(t["words"]) != len(span["words"])
                or any(a["word"] != b["text"] or any(
                    float(a[k + "Offset"].removesuffix("s")) != b[k] for k in ("start", "end"))
                       for a, b in zip(t["words"], span["words"]))):
            raise ValueError("word or offset differs from the A/B capture")
    package = json.loads(reference.read_bytes())
    origin = package["source"]
    url = origin["sourceUrl"]
    media = ROOT / origin["media"]["file"]
    window = origin["approvedWindow"]
    if (not window["humanApproval"] or window["status"] != "approved"
            or l1.file_hash(media) != origin["media"]["sha256"] or window["mediaSha256"] != origin["media"]["sha256"]
            or abs(window["end"] - window["start"] - duration) > .05):
        raise ValueError("source window mismatch")
    source = {"sourceId": reference.parent.parent.name, "sourceUrlHash": sha256(url.encode()).hexdigest(),
              "mediaSha256": origin["media"]["sha256"], "date": origin["date"],
              "mediaDurationSeconds": origin["media"]["durationSeconds"],
              "windowStart": window["start"], "windowEnd": window["end"]}
    # This is a local association with the experiment, never a paid-dispatch receipt.
    request = {k: record["request"][k] for k in ("temperature", "audioTranscriptionConfig")}
    request.update(model=record["model"], experimentSha256=l1.file_hash(result))
    out.mkdir(parents=True)
    receipt = out / "gemini.replay.json"
    l1.write_json(receipt, {"schemaVersion": l1.REPLAY, "source": source, "request": request,
                            "model": record["model"], "modelVersion": data["modelVersion"],
                            "requestSha256": l1.json_hash(request), "responseSha256": l1.file_hash(raw),
                            "audioSha256": record["audio"]["sha256"], "referenceSha256": l1.file_hash(reference)})
    report = l1.build_candidate(wav=audio, raw=raw, receipt=receipt, out=out, source_url=url)
    write_review(out, audio, source, receipt, raw, result)
    return report


def write_review(out, audio, source, receipt, raw, result):
    """Emit the same ineligible review materials for A/B and weekly recordings."""
    anchor = out / "anchor-manifest.json"
    manifest = json.loads(anchor.read_bytes())
    l1_review_rows.main(["--manifest", str(anchor), "--audio", str(audio), "--out", str(out),
                         "--boundaries", str(out / "english-boundaries.json"), "--file-name", audio.name])
    units = manifest["sourceUnits"]
    l1.write_json(out / "words.json", [word for unit in units for word in unit["words"]])
    with (out / "sentences.jsonl").open("x", encoding="utf-8") as stream:
        for i, unit in enumerate(units, 1):
            row = {**unit, "id": f"s{i:04d}", "pauseAfter": unit["boundary"]["pauseAfterSeconds"]}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    l1.write_json(out / "english-source.json", {
        "schemaVersion": "gemini-layer1-review-candidate-v1", "status": "draft_ai_candidate",
        "translationEligible": False, "rehearsal": True, "source": source,
        "review": {"humanApproval": False, "checks": {k: "pending" for k in
                    ("sourceIdentity", "transcriptCompleteness", "wordAlignment", "sentenceAndPauseBoundaries")}},
        "anchors": {"artifact": {"path": str(anchor.resolve().relative_to(ROOT)), "sha256": l1.file_hash(anchor)},
                    "sourceUnitCount": len(units)}, "transcript": manifest["input"]["gemini"],
        "evidence": [{"path": str(p.resolve().relative_to(ROOT)), "sha256": l1.file_hash(p)}
                     for p in (receipt, raw, result, audio, out / "rows.json", out / "english-boundaries.json")]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("result", "audio", "out", "reference"):
        parser.add_argument("--" + name, required=True, type=Path)
    print(json.dumps(replay(**vars(parser.parse_args())), ensure_ascii=False))
