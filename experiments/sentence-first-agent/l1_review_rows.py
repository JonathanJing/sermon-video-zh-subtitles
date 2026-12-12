#!/usr/bin/env python3
"""What the English review page shows for one candidate sentence table.

Cuts one 16 kHz mono WAV per unit from source.wav (stdlib wave, exact sample boundaries) and
writes rows.json: per unit the text, the times, and the reasons to look at it:

  edited     a machine fix changed the text (the page shows the text before the fix)
  reviewer   the reviewer changed the text in an earlier round (the page shows the text before it)
  disagree   the two transcription passes read this unit differently (the page shows the other reading)
  boundary   the aligner left a hint that this unit's edge may be off (--boundaries): a resolved seam
             between two alignment passes, a low-scored first or last word, or no pause to cut in
  moved      after the reviewer's edits the table was aligned again and this unit's first or last
             word moved by more than the threshold (--realign); only these come back for a listen
  number     the text has a number or a chapter/verse reference
  long       longer than --long-seconds
  scripture  part of a scripture reading l1_scripture.py found (--scripture); the page asks the
             reviewer to confirm it or keep the speaker's words, and rows.json carries the spans

The output directory is the review step's asset directory: rows.json and slices/<unit>.wav.
This is the 2026-11-21 week-11 review page builder without the page: the page is
apps/review-web/english.html, and this script only prepares its data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import wave
from pathlib import Path

NUMBER = re.compile(r"\b\d[\d,.:]*\b")
SCRIPTURE = re.compile(r"\b(?:chapter|verse|chapters|verses)\s+\w+", re.I)


def slice_wav(source: wave.Wave_read, start: float, end: float, target: Path) -> None:
    rate = source.getframerate()
    first = max(0, round(start * rate))
    last = min(source.getnframes(), round(end * rate))
    source.setpos(first)
    data = source.readframes(max(0, last - first))
    with wave.open(str(target), "wb") as out:
        out.setnchannels(source.getnchannels())
        out.setsampwidth(source.getsampwidth())
        out.setframerate(rate)
        out.writeframes(data)


REASONS = {"verse_not_read_whole": "没有念完整节", "verse_skipped_inside_span": "中间跳过了某节",
           "verse_across_units": "一节跨了几句", "verse_boundary_inside_unit": "节的分界在句子中间",
           "negation_mismatch": "否定词与经文不一致"}
# The review page has an English mode: each text it shows carries an English twin named <field>En.
REASONS_EN = {"verse_not_read_whole": "a verse was not read in full", "verse_skipped_inside_span": "a verse in the middle was skipped",
              "verse_across_units": "one verse runs across several sentences", "verse_boundary_inside_unit": "a verse boundary falls inside a sentence",
              "negation_mismatch": "a negation differs from the Scripture text"}
TRANSCRIPTION = "gpt-transcribe 文本为底稿，Cohere 本地强制对齐给词级时间，Cohere 本地识别做第二遍文字核对；不是 MFA 对齐"
TRANSCRIPTION_EN = ("gpt-transcribe gives the text, local Cohere forced alignment gives the word timings, and local Cohere "
                    "recognition checks the text in a second pass; this is not MFA alignment")
BOUNDARY = {"seam": "两段对齐的交界", "low_edge_score": "首尾词对齐分数低", "no_pause": "边界处没有停顿"}
BOUNDARY_EN = {"seam": "where two alignment passes meet", "low_edge_score": "first or last word aligned with a low score",
               "no_pause": "no pause at the boundary"}
GEMINI_NOTES = {
    "zh": "Gemini Transcribe 1 逐字稿和原生词时间，已在本地检查句界。没有第二路识别核对，请留意标记句和前后文。",
    "en": "Gemini Transcribe 1 provided the verbatim text and word times. Boundaries were checked locally. "
          "There was no second transcription. Check the flagged sentences in context.",
}
GEMINI_HINTS = {
    "gemini_large_trim": ("句尾缩短超过 300 毫秒，请听原声", "End trimmed by over 300 ms. Check the recording."),
    "gemini_consonant": ("已补入疑似尾辅音，核对下一词起音", "Possible final consonant restored. Check the next onset."),
    "gemini_recovered_tail": ("已补入疑似尾音或音节，请核对发音是否完整", "Possible final sound or syllable restored. Check the full word."),
    "gemini_uncertain_release": ("句尾后另有擦音，请核对归属", "Check the hiss after the cut against the final word."),
    "gemini_background": ("句尾有持续背景声，请复听完整停顿", "Steady background sound. Listen through the pause."),
    "gemini_timing_drift": ("有声空档前词时间疑似压缩，请整段复听", "Possibly compressed word times before an audio gap. Listen to the full passage."),
    "gemini_zero_duration_repeat": ("重复词缺少有效时长，仅供复听，须人工定位后再批准", "Repeated word with no duration. Review only. Manual timing required before approval."),
    "gemini_weak_tail": ("尾音位置不明确", "Uncertain ending"),
    "gemini_extended_tail": ("尾音延长，请听原声", "Continued speech after the last word. Check the recording."),
    "gemini_breath": ("句尾疑似换气，请复听尾辅音", "Possible breath after speech. Check the final consonant."),
    "gemini_shifted_onset": ("首词起点已移至停顿后，请复听", "Onset moved past a pause. Check the first word."),
    "gemini_leading": ("检查首词起音", "Check the first word's onset"),
    "gemini_audio_gap": ("有声片段没有对应的词时间", "Audio without timed words"),
    "gemini_long": ("长句缺少可靠切点", "No reliable break in a long sentence"),
    "gemini_fast": ("语速异常", "Unusual speech rate"),
    "gemini_repetition": ("重复片段", "Repeated passage"),
    "gemini_negation": ("请核对重复出现的否定词", "Check repeated negation"),
    "gemini_name": ("核对专名", "Check a proper name"),
}
BOUNDARY.update({key: pair[0] for key, pair in GEMINI_HINTS.items()})
BOUNDARY_EN.update({key: pair[1] for key, pair in GEMINI_HINTS.items()})


def scripture_view(scripture: dict, manifest_sha: str, carried: dict | None = None) -> dict:
    """What the English page shows for each span: reference, kind, the verses per unit, why it needs a look.

    `carried` holds the reviewer's earlier confirmations by canonical reference (a re-cut round
    renumbers units and span ids, so a confirmation follows the verses, not the ids)."""
    if scripture.get("anchorManifestJsonSha256") != manifest_sha:
        raise SystemExit("scripture.json was built from another sentence table")
    spans = []
    for span in scripture["spans"]:
        spans.append({"spanId": span["spanId"], "canonicalRef": span["canonicalRef"], "displayRef": span["displayRef"],
                      "kind": span["kind"], "status": span["decision"]["status"],
                      "reasons": [REASONS.get(code, code) for code in span["decision"]["reasons"]],
                      "reasonsEn": [REASONS_EN.get(code, code) for code in span["decision"]["reasons"]],
                      "recutNeeded": span["recut"]["needed"], "sourceUnitIds": span["sourceUnitIds"],
                      "verses": [{"verse": v["verse"], "sourceUnitIds": v["sourceUnitIds"], "wholeVerse": v["wholeVerse"]}
                                 for v in span["verses"]],
                      "carried": (carried or {}).get(span["canonicalRef"])})
    return {"scriptureJsonSha256": hashlib.sha256(json.dumps(scripture, ensure_ascii=False, sort_keys=True,
                                                             separators=(",", ":")).encode("utf-8")).hexdigest(),
            "spans": spans}


def bound(sidecar: dict | None, manifest_sha: str, name: str) -> dict | None:
    """A hint file made for another sentence table says nothing about this one: it is left out, not trusted."""
    if sidecar is None:
        return None
    if sidecar.get("anchorManifestJsonSha256") != manifest_sha:
        print(f"{name} was built from another sentence table; its hints are not shown", file=sys.stderr)
        return None
    return sidecar


def build_rows(manifest: dict, *, fixes: dict | None = None, crosscheck: dict | None = None, long_seconds: float = 12.0,
               reviewer_edits: dict | None = None, scripture: dict | None = None, boundaries: dict | None = None,
               realigned: dict | None = None) -> list[dict]:
    edited: dict[str, dict] = {}
    for item in (fixes or {}).get("fixes", []):
        edited.setdefault(item["after"], item)
    mine = {item["after"]: item["before"] for item in (reviewer_edits or {}).get("replaced", [])}
    checked = (crosscheck or {}).get("units", {})
    in_span = {unit_id: span["spanId"] for span in (scripture or {}).get("spans", []) for unit_id in span["sourceUnitIds"]}
    hints = (boundaries or {}).get("units", {})
    moved = {row["sourceUnitId"]: row for row in (realigned or {}).get("movedUnits", [])}
    rows = []
    for unit in manifest["sourceUnits"]:
        text, unit_id = unit["english"], unit["sourceUnitId"]
        flags = []
        if text in mine:
            flags.append("reviewer")
        elif text in edited:
            flags.append("edited")
        second = checked.get(unit_id)
        if second and not second["agrees"]:
            flags.append("disagree")
        if unit_id in hints:
            flags.append("boundary")
        if unit_id in moved:
            flags.append("moved")
        if NUMBER.search(text) or SCRIPTURE.search(text):
            flags.append("number")
        if unit["end"] - unit["start"] > long_seconds:
            flags.append("long")
        if unit_id in in_span:
            flags.append("scripture")
        rows.append({"id": unit_id, "start": unit["start"], "end": unit["end"],
                     "seconds": round(unit["end"] - unit["start"], 2), "english": text, "flags": flags,
                     "before": mine[text] if text in mine else (edited[text]["before"] if text in edited else None),
                     "secondPass": second["secondPass"] if second and not second["agrees"] else None,
                     "audio": f"slices/{unit_id}.wav"})
        if unit_id in in_span:
            rows[-1]["scripture"] = in_span[unit_id]
        if unit_id in hints:
            rows[-1]["boundary"] = [BOUNDARY.get(code, code) for code in hints[unit_id]]
            rows[-1]["boundaryEn"] = [BOUNDARY_EN.get(code, code) for code in hints[unit_id]]
        if unit_id in moved:
            rows[-1]["moved"] = {"startShiftSeconds": moved[unit_id]["startShiftSeconds"],
                                 "endShiftSeconds": moved[unit_id]["endShiftSeconds"]}
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--manifest", type=Path, required=True, help="candidate anchor-manifest.json")
    parser.add_argument("--audio", type=Path, required=True, help="source.wav (PCM)")
    parser.add_argument("--out", type=Path, required=True, help="asset directory for the review step")
    parser.add_argument("--fixes-applied", type=Path, help="english-fixes-applied.json")
    parser.add_argument("--crosscheck", type=Path, help="english-crosscheck.json")
    parser.add_argument("--reviewer-edits", type=Path, help="english-edits-applied.json from an earlier review round")
    parser.add_argument("--scripture", type=Path, help="scripture.json from l1_scripture.py for this sentence table")
    parser.add_argument("--scripture-carry", type=Path, help="earlier confirmations by canonical reference (a re-cut round)")
    parser.add_argument("--boundaries", type=Path, help="english-boundaries.json from l1_anchor.py for this sentence table")
    parser.add_argument("--realign", type=Path, help="english-realign.json: the units whose edge moved after the reviewer's edits")
    parser.add_argument("--file-name", default="")
    parser.add_argument("--transcription", default=TRANSCRIPTION)
    parser.add_argument("--transcription-en", help="the English twin of --transcription")
    parser.add_argument("--long-seconds", type=float, default=12.0)
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if "gemini" in manifest.get("input", {}):
        args.transcription, args.transcription_en = GEMINI_NOTES["zh"], GEMINI_NOTES["en"]
    load = lambda path: json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else None
    scripture = load(args.scripture)
    view = None
    manifest_sha = hashlib.sha256(json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if scripture is not None:
        view = scripture_view(scripture, manifest_sha, load(args.scripture_carry))
    rows = build_rows(manifest, fixes=load(args.fixes_applied), crosscheck=load(args.crosscheck), long_seconds=args.long_seconds,
                      reviewer_edits=load(args.reviewer_edits), scripture=view,
                      boundaries=bound(load(args.boundaries), manifest_sha, "english-boundaries.json"),
                      realigned=bound(load(args.realign), manifest_sha, "english-realign.json"))
    slices = args.out / "slices"
    slices.mkdir(parents=True, exist_ok=True)
    wanted = {f"{row['id']}.wav" for row in rows}
    for stale in slices.glob("*.wav"):                       # a rebuilt candidate renumbers its units
        if stale.name not in wanted:
            stale.unlink()
    with wave.open(str(args.audio), "rb") as source:
        for row in rows:
            slice_wav(source, row["start"], row["end"], slices / f"{row['id']}.wav")
    duration = manifest["input"]["mediaDurationSeconds"]
    data = {"summary": {"fileName": args.file_name, "durationSeconds": duration, "window": {"start": 0.0, "end": duration},
                        "transcription": args.transcription,
                        # a note passed in by hand without its English twin is shown as written
                        **({"transcriptionEn": args.transcription_en or TRANSCRIPTION_EN}
                           if args.transcription_en or args.transcription == TRANSCRIPTION else {})},
            "rows": rows}
    if view is not None:
        data["scripture"] = view
    (args.out / "rows.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"rows": len(rows), "flagged": sum(1 for row in rows if row["flags"]),
                      "counts": {name: sum(1 for row in rows if name in row["flags"])
                                 for name in ("reviewer", "edited", "disagree", "boundary", "moved", "number", "long", "scripture")},
                      "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
