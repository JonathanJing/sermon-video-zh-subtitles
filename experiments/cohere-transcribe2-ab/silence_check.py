#!/usr/bin/env python3
"""Reference-free check: do each arm's word spans land on speech energy?

A word that sits entirely inside silence is a timing error regardless of what any
other aligner says, so this corroborates the MFA comparison without sharing its
reference.
"""
from __future__ import annotations

import json
import numpy as np
import soundfile as sf

WAV = "artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav"
MANIFEST = "artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json"
WX = "artifacts/cohere-transcribe2-ab/calib-1108/whisperx-result.json"
CO = "artifacts/cohere-transcribe2-ab/calib-1108/cohere-fa.json"

data, sr = sf.read(WAV, dtype="float32")
hop = int(0.01 * sr)
frames = len(data) // hop
rms = np.sqrt(np.mean(data[: frames * hop].reshape(frames, hop) ** 2, axis=1))
floor = float(np.percentile(rms, 15))
silent = rms < min(0.02, max(floor * 2.0, 0.002))

def span_stats(spans):
    silent_only = 0
    quiet = 0
    for start, end in spans:
        a, b = int(max(0, start) / 0.01), int(min(end, frames - 1) / 0.01)
        if b <= a:
            continue
        segment = silent[a:b + 1]
        if segment.all():
            silent_only += 1
        elif segment.mean() > 0.5:
            quiet += 1
    return silent_only, quiet

units = json.loads(open(MANIFEST, encoding="utf-8").read())["sourceUnits"]
arms = {
    "A_production_whisper1": [(float(w["start"]), float(w["end"])) for u in units for w in u["words"]],
    "B_whisperx": [(float(w["start"]), float(w["end"])) for c in json.loads(open(WX, encoding="utf-8").read())["chunks"] for w in c["words"]],
    "C_cohere_fa": [(float(w["start"]), float(w["end"])) for r in json.loads(open(CO, encoding="utf-8").read())["results"] for w in r["words"]],
}
for name, spans in arms.items():
    silent_only, quiet = span_stats(spans)
    print(f"{name}: words {len(spans)}  entirely-in-silence {silent_only} ({silent_only/len(spans):.2%})  "
          f"mostly-silent {quiet} ({quiet/len(spans):.2%})")
