#!/usr/bin/env python3
"""Build a Layer 1 candidate from Gemini Transcribe 1 alone, plus its review page.

"Layer 1" here means the English sentence table a reviewer approves before any
translation: sentence text, boundaries, word times and one audio slice per unit.
Nothing else participates: the text and the word times both come from the single
gemini-transcribe-1 response, sentences are cut at the model's own punctuation,
and each sentence end is pulled back to the last voiced 10 ms frame with an
energy gate (signal processing, not a second model). No gpt-transcribe, no Cohere,
no WhisperX, no MFA.

Outputs, under artifacts/sentence-first-agent/<run>/:
  clip.json, setup.json, sentences.jsonl, slices/<id>.wav,
  anchor-manifest.json, english-source.json, gemini-layer1.json, run.md
and, for the page, artifacts/weekly-auto/<production>/ with the gate opened as a
rehearsal (the page shows 演练 and a decision there is not human approval).
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import math
import re
import shutil
import sys
import wave
from pathlib import Path

import numpy as np

TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:['\u2019][A-Za-z0-9]+)?")
BOUNDARY_RE = re.compile(r"[.!?]+")
NUMBER_RE = re.compile(r"\b\d[\d,.:]*\b")
GATE = "l1.english-review"


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def split_sentences(text: str, words: list[dict]) -> list[dict]:
    """Cut the model's transcript at its own sentence punctuation."""
    word_tokens, token_word = [], []
    for index, word in enumerate(words):
        for token in TOKEN_RE.findall(word["text"]):
            word_tokens.append(token.lower().replace("\u2019", "'"))
            token_word.append(index)
    matches = list(TOKEN_RE.finditer(text))
    text_tokens = [match.group(0).lower().replace("\u2019", "'") for match in matches]
    matcher = difflib.SequenceMatcher(None, word_tokens, text_tokens, autojunk=False)
    text_to_word = {}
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
        phrase = text[matches[start].start():match.end()].strip()
        sentences.append({"english": phrase, "firstWord": first_word, "lastWord": last_word,
                          "words": words[first_word:last_word + 1]})
        start = index + 1
    for sentence in sentences:
        sentence["startRaw"] = float(sentence["words"][0]["start"])
        sentence["endRaw"] = float(sentence["words"][-1]["end"])
    return sentences


def energy_gate(samples: np.ndarray, rate: int, frame: float = 0.01):
    step = int(rate * frame)
    count = len(samples) // step
    frames = samples[:count * step].reshape(count, step).astype(np.float32) / 32768.0
    rms = np.sqrt((frames ** 2).mean(axis=1))
    noise = float(np.percentile(rms, 20))
    return rms, frame, max(noise * 3.0, 0.0045)


def trimmed_end(rms, frame, start, end, floor, threshold):
    first = max(0, int(math.floor(start / frame)))
    last = min(len(rms) - 1, int(math.ceil(end / frame)) - 1)
    for index in range(last, first - 2, -1):
        if rms[index] >= threshold:
            return min(end, max(floor, (index + 1) * frame + 0.04))
    return max(floor, start + 0.25)


def slice_wav(source: wave.Wave_read, start: float, end: float, target: Path) -> None:
    rate = source.getframerate()
    first = max(0, int(round(start * rate)))
    last = min(source.getnframes(), int(round(end * rate)))
    source.setpos(first)
    data = source.readframes(max(0, last - first))
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(source.getnchannels())
        out.setsampwidth(source.getsampwidth())
        out.setframerate(rate)
        out.writeframes(data)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", type=Path, required=True, help="gemini_asr.py result.json")
    parser.add_argument("--media", type=Path, required=True, help="16 kHz mono WAV used for ASR")
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--production", required=True)
    parser.add_argument("--work-root", type=Path, default=Path("."))
    parser.add_argument("--window-end", type=float, default=None)
    parser.add_argument("--episode-title", required=True)
    parser.add_argument("--episode-speaker", required=True)
    parser.add_argument("--episode-date", required=True)
    parser.add_argument("--source-url", default="")
    args = parser.parse_args()

    result = read_json(args.result)
    text = " ".join(span["text"] for span in result["spans"]).strip()
    words = [{"text": word["text"], "start": round(float(word["start"]), 3), "end": round(float(word["end"]), 3)}
             for span in result["spans"] for word in span["words"]]
    sentences = split_sentences(text, words)

    with wave.open(str(args.media), "rb") as handle:
        rate, frames = handle.getframerate(), handle.getnframes()
        assert handle.getnchannels() == 1 and handle.getsampwidth() == 2
        samples = np.frombuffer(handle.readframes(frames), dtype=np.int16)
        duration = frames / rate
        window_end = min(args.window_end or duration, duration)
        rms, frame_seconds, threshold = energy_gate(samples, rate)

        run = args.run
        (run / "slices").mkdir(parents=True, exist_ok=True)
        rows, trims = [], []
        for index, sentence in enumerate(sentences, start=1):
            start = max(0.0, sentence["startRaw"])
            floor = float(sentence["words"][-1]["start"]) + 0.08
            end = trimmed_end(rms, frame_seconds, start, min(sentence["endRaw"], window_end),
                              floor, threshold)
            end = max(start + 0.2, min(end, window_end))
            trims.append(round(max(0.0, sentence["endRaw"] - end), 3))
            sentence_id = "s%04d" % index
            row = {"id": sentence_id, "english": sentence["english"],
                   "start": round(start, 3), "end": round(end, 3), "pauseAfter": 0.0,
                   "words": sentence["words"], "sourceUnitId": "u%04d" % index}
            rows.append(row)
            slice_wav(handle, start, end, run / "slices" / (sentence_id + ".wav"))
        for index, row in enumerate(rows):
            following = rows[index + 1]["start"] if index + 1 < len(rows) else window_end
            row["pauseAfter"] = round(max(0.0, following - row["end"]), 3)
        rows = [row for row in rows if row["end"] > row["start"]]
        for order, row in enumerate(rows, start=1):
            row["id"], row["sourceUnitId"] = "s%04d" % order, "u%04d" % order

    words_out = [{"text": word["text"], "start": word["start"], "end": word["end"]} for row in rows for word in row["words"]]
    (run / "sentences.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    clip = {"media": str(args.media.resolve()), "mediaStart": 0.0, "mediaEnd": window_end,
            "windowStart": 0.0, "units": [0, len(rows) - 1], "firstSourceUnitId": rows[0]["sourceUnitId"],
            "lastSourceUnitId": rows[-1]["sourceUnitId"], "marginBefore": 0.0, "marginAfter": 0.0,
            "layer1Producer": "gemini-transcribe-1"}
    (run / "clip.json").write_text(json.dumps(clip, ensure_ascii=False, indent=1), encoding="utf-8")
    setup = {"schemaVersion": "sentence-first-setup-v1", "run": str(run),
             "inputs": {"media": str(args.media.resolve()), "anchor": None, "window": [0.0, window_end]},
             "layer1": {"producer": "gemini-transcribe-1", "onlyModel": True,
                        "sentenceSource": "model punctuation", "endTrim": "10 ms energy gate"}}
    (run / "setup.json").write_text(json.dumps(setup, ensure_ascii=False, indent=1), encoding="utf-8")

    anchor = {"schemaVersion": "sermon-sentence-anchor-manifest-v2", "status": "ai_candidate_unreviewed",
              "releaseEligible": False, "humanReview": {"humanApproval": False, "checks": {}},
              "policy": {"unitPolicy": "gemini_transcribe_1_punctuation_v1",
                         "timingBasis": "gemini-transcribe-1 forced-aligned word offsets",
                         "textSource": "gemini-transcribe-1"},
              "input": {"media": str(args.media.resolve()), "mediaSha256": sha256(args.media),
                        "window": {"start": 0.0, "end": round(window_end, 3)},
                        "geminiResult": str(args.result), "geminiResultSha256": sha256(args.result)},
              "counts": {"sourceUnits": len(rows), "words": len(words_out)},
              "sourceUnits": [{"sourceUnitId": row["sourceUnitId"], "english": row["english"],
                               "start": row["start"], "end": row["end"],
                               "boundary": {"pauseAfterSeconds": row["pauseAfter"]},
                               "words": row["words"]} for row in rows]}
    (run / "anchor-manifest.json").write_text(json.dumps(anchor, ensure_ascii=False, indent=1), encoding="utf-8")
    package = {"schemaVersion": "sermon-english-source-package-v1", "status": "draft_ai_candidate",
               "translationEligible": False,
               "source": {"sourceUrl": args.source_url, "date": args.episode_date,
                          "window": {"start": 0.0, "end": round(window_end, 3)},
                          "media": {"path": str(args.media.resolve()), "sha256": sha256(args.media),
                                    "durationSeconds": round(duration, 3)}},
               "transcript": {"model": "gemini-transcribe-1", "textModel": "gemini-transcribe-1",
                              "artifact": str(args.result.resolve()), "artifactSha256": sha256(args.result),
                              "note": "Gemini Transcribe 1 verbatim transcript; no second pass, no aligner"},
               "anchors": {"artifact": {"path": str((run / 'anchor-manifest.json').resolve()),
                                        "sha256": sha256(run / "anchor-manifest.json")},
                           "sourceUnitCount": len(rows), "policy": anchor["policy"]},
               "units": [{"sourceUnitId": row["sourceUnitId"], "english": row["english"],
                          "start": row["start"], "end": row["end"],
                          "pauseAfterSeconds": row["pauseAfter"]} for row in rows],
               "review": {"schemaVersion": "sermon-english-source-review-v1", "humanApproval": False,
                          "checks": {"sourceIdentity": "pending", "transcriptCompleteness": "pending",
                                     "wordAlignment": "pending", "sentenceAndPauseBoundaries": "pending"}},
               "evidence": [{"path": str((run / 'anchor-manifest.json').resolve()),
                             "sha256": sha256(run / "anchor-manifest.json")},
                            {"path": str(args.result.resolve()), "sha256": sha256(args.result)}]}
    (run / "english-source.json").write_text(json.dumps(package, ensure_ascii=False, indent=1), encoding="utf-8")

    trims_sorted = sorted(trims)
    stats = {"sentences": len(rows), "words": len(words_out), "windowSeconds": round(window_end, 3),
             "trimMedianSeconds": round(trims_sorted[len(trims_sorted) // 2], 3),
             "trimP95Seconds": round(trims_sorted[int(len(trims_sorted) * 0.95)], 3),
             "trimOver05Share": round(sum(1 for t in trims if t > 0.5) / len(trims), 4),
             "sentencesPerMinute": round(len(rows) / (window_end / 60), 2),
             "meanWords": round(sum(len(TOKEN_RE.findall(row["english"])) for row in rows) / len(rows), 2)}
    (run / "gemini-layer1.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    (run / "run.md").write_text(
        "# Gemini-only Layer 1（演练）：" + args.episode_title + "\n\n" +
        "- 只用 gemini-transcribe-1：文本与词时间来自同一次响应；句子按模型标点切；句尾用 10 ms 能量门裁到最后一个有声帧。\n"
        "- 没有 gpt-transcribe、没有第二遍识别、没有 Cohere/WhisperX/MFA 对齐。\n"
        "- 审核页以演练（rehearsal）打开：页面上的决定不算人工批准，也不生成生产收据。\n",
        encoding="utf-8")

    # ---- review page data
    work_root = args.work_root.resolve()
    sys.path.insert(0, str(work_root / "tools" / "ops"))
    import review_gates  # noqa: E402
    store = review_gates.Store(work_root)
    record = {"production": args.production, "rehearsal": True,
              "episode": {"sunday": args.episode_date, "title": args.episode_title, "speaker": args.episode_speaker},
              "runs": {}, "stages": {}, "openedAt": review_gates.now_iso(), "layer1": "gemini-transcribe-1"}
    store.write_production(record)
    assets = store.production_dir(args.production) / "media" / GATE
    if assets.exists():
        shutil.rmtree(assets)
    (assets / "slices").mkdir(parents=True, exist_ok=True)
    for row in rows:
        shutil.copyfile(run / "slices" / (row["id"] + ".wav"), assets / "slices" / (row["id"] + ".wav"))
    page_rows = []
    for index, row in enumerate(rows):
        flags = []
        if NUMBER_RE.search(row["english"]):
            flags.append("number")
        if row["end"] - row["start"] > 12:
            flags.append("long")
        if trims[index] > 0.8:
            flags.append("boundary")
        page_rows.append({"id": row["id"], "start": row["start"], "end": row["end"],
                          "seconds": round(row["end"] - row["start"], 3), "english": row["english"],
                          "flags": flags, "before": rows[index - 1]["english"] if index else None,
                          "audio": "slices/" + row["id"] + ".wav"})
    data = {"summary": {"fileName": args.media.name, "durationSeconds": round(window_end, 3),
                        "window": {"start": 0.0, "end": round(window_end, 3)},
                        "transcription": "Gemini Transcribe 1 逐字转写 + 自带词时间（单次请求）；句子按模型标点切，句尾用能量门裁到最后一个有声帧。没有第二遍识别，也没有本地强制对齐；句尾仍可能偏晚。",
                        "transcriptionEn": "One gemini-transcribe-1 request gives both the verbatim text and the word times; sentences are cut at the model's own punctuation and each end is pulled back to the last voiced 10 ms frame. No second pass and no local forced aligner; ends can still run late."},
            "rows": page_rows, "video": None}
    bindings = {"sentencesJsonlSha256": sha256(run / "sentences.jsonl"),
                "geminiResultSha256": sha256(args.result)}
    gate = store.open_gate(args.production, gate_id=GATE, kind="english", title="英文表批准",
                           bindings=bindings, data=data, assets_root=assets,
                           summary="%d 句；仅 Gemini Transcribe 1；演练" % len(rows), state="open")
    print(json.dumps({"production": args.production, "gate": GATE, "revision": gate["revision"],
                      "rows": len(page_rows), "run": str(run.resolve()), "assets": str(assets),
                      "stats": stats}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
