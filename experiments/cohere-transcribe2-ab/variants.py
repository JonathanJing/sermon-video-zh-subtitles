#!/usr/bin/env python3
"""WER under two normalisation levels, plus timestamp outlier diagnosis."""
from __future__ import annotations

import json
import re
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)
EXPAND = {"gonna": ["going", "to"], "wanna": ["want", "to"], "gotta": ["got", "to"],
          "kinda": ["kind", "of"], "sorta": ["sort", "of"], "lemme": ["let", "me"],
          "gimme": ["give", "me"], "coulda": ["could", "have"], "shoulda": ["should", "have"],
          "woulda": ["would", "have"], "ain't": ["is", "not"]}
FILLERS = {"um", "uh", "uhm", "umm", "er", "erm", "ah", "eh", "mm", "hmm", "uh-huh", "mhmm"}


def tokens(text: str, production: bool) -> list[str]:
    raw = [t.lower().replace("\u2019", "'") for t in TOKEN_RE.findall(text or "")]
    if not production:
        return raw
    out = []
    for token in raw:
        if token in FILLERS:
            continue
        out.extend(EXPAND.get(token, [token]))
    return out


def counts(ref: list[str], hyp: list[str]) -> dict:
    rows, cols = len(ref), len(hyp)
    previous = list(range(cols + 1))
    for i in range(1, rows + 1):
        current = [i] + [0] * cols
        for j in range(1, cols + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
        previous = current
    return {"distance": previous[cols], "ref": rows, "hyp": cols,
            "wer": round(previous[cols] / rows, 6) if rows else 0.0}


def main() -> None:
    manifest = json.loads(Path("artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/anchor-manifest.json").read_text())
    layer1 = Path("artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1")
    ref_text = " ".join(u["english"] for u in manifest["sourceUnits"])

    systems = {
        "openai_whisper_1_raw": json.loads((layer1 / "raw-whisper.json").read_text())["text"],
        "openai_gpt_transcribe_raw": (layer1 / "raw-gpt-transcribe.txt").read_text(),
    }
    for label, name in (("cohere_asr_verbatim", "full-verbatim-mps.json"), ("cohere_asr_clean", "full-clean-mps.json")):
        data = json.loads((Path("artifacts/cohere-transcribe2-ab/asr") / name).read_text())
        systems[label] = " ".join(span["text"] for span in data["spans"])

    rows = {}
    for level in ("strict", "production"):
        production = level == "production"
        ref_tokens = tokens(ref_text, production)
        for label, text in systems.items():
            result = counts(ref_tokens, tokens(text, production))
            rows[f"{label}|{level}"] = result
            print(f"{label:28s} {level:10s} WER {result['wer']:.4%}  ({result['distance']} / {result['ref']})")

    # timestamp outliers for the forced-alignment arm
    score = json.loads(Path("artifacts/cohere-transcribe2-ab/score.json").read_text())
    fa = json.loads(Path("artifacts/cohere-transcribe2-ab/fa/full.json").read_text())
    wx = json.loads(Path("artifacts/cohere-transcribe2-ab/whisperx/full-result.json").read_text())
    pinned = 0
    for unit in fa["results"]:
        window_start = unit["window"][0]
        if unit["words"] and abs(unit["words"][0]["start"] - window_start) <= 0.05:
            pinned += 1
    print("fa units whose first word sits on the window start:", pinned, "of", len(fa["results"]))
    Path("artifacts/cohere-transcribe2-ab/variants.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
