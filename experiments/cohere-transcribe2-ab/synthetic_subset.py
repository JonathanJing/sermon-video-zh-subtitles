#!/usr/bin/env python3
"""How do the three arms do on the words whose production timing was synthesised?"""
from __future__ import annotations

import json
import re
import statistics

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)

def toks(t):
    return [x.lower().replace("\u2019", "'") for x in TOKEN_RE.findall(t or "")]

manifest = json.load(open("artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json", encoding="utf-8"))
case = json.load(open("artifacts/whisperx-timeline-ab/case-20261108/case.json", encoding="utf-8"))
mfa = json.load(open("artifacts/whisperx-timeline-ab/mfa-all-v3/mfa-aligned.json", encoding="utf-8"))
UNIT_GUARD = 0.75

chunk_span = {c["chunkId"]: (float(c["start"]), float(c["end"])) for c in mfa["chunks"]}
mfa_kept = {}
for w in mfa["words"]:
    span = chunk_span.get(w["chunkId"])
    if not span:
        continue
    if float(w["start"]) - span[0] < UNIT_GUARD or span[1] - float(w["end"]) < UNIT_GUARD:
        continue
    mfa_kept[int(w["tokenIndex"])] = (float(w["start"]), float(w["end"]))

synthetic = {t["index"] for t in case["tokens"] if t["timingSource"] == "synthetic_span"}

def flatten(payload, key):
    out = []
    for item in payload[key]:
        words = item["words"]
        cursor = 0
        unit = next(u for u in manifest["sourceUnits"] if u["sourceUnitId"] == (item.get("sourceUnitId") or item.get("id")))
        for word in unit["words"]:
            count = len(toks(word["text"]))
            piece = words[cursor:cursor + count]
            cursor += count
            out.append((piece[0]["start"], piece[-1]["end"]) if piece else None)
    return out

arms = {
    "A_production_whisper1": [(float(w["start"]), float(w["end"])) for u in manifest["sourceUnits"] for w in u["words"]],
    "B_whisperx": flatten(json.load(open("artifacts/cohere-transcribe2-ab/calib-1108/whisperx-result.json", encoding="utf-8")), "chunks"),
    "C_cohere_fa": flatten(json.load(open("artifacts/cohere-transcribe2-ab/calib-1108/cohere-fa.json", encoding="utf-8")), "results"),
}

def stats(values):
    values = sorted(values)
    pick = lambda q: values[min(int(q * len(values)), len(values) - 1)]
    return {"n": len(values), "p50": round(pick(.5), 3), "p95": round(pick(.95), 3), "max": round(values[-1], 3)}

for name, arm in arms.items():
    errors = [abs((arm[i][0] + arm[i][1]) / 2 - (mfa_kept[i][0] + mfa_kept[i][1]) / 2)
              for i in sorted(mfa_kept) if i in synthetic and arm[i]]
    print(f"{name}  synthetic-subset mid error: {stats(errors)}")
