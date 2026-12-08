#!/usr/bin/env python3
"""One-off: post-focal compression probe (focus loud + whole tail deaccented)."""
import json
import sys
from pathlib import Path

REPO = Path("/Users/jonathan_jing/SynologyDrive/GitHub/Active/sermon-video-zh-subtitles")
sys.path.insert(0, str(REPO / "experiments/layer3-wordvoice-focus-poc"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from wordvoice_local import prepare

wv = prepare(REPO / "artifacts/layer3-wordvoice-focus-poc/WordVoice-main", device="cpu")
prompt_audio = REPO / "artifacts/multilingual-prosody-poc/2026-09-20-lion-of-judah-zh-Hans-v1/render/units/unit-0002.wav"
prompt_text = "你有一个仇敌，是一头吼叫的狮子。"
text = "而他的吼声压倒了撒但的吼声。"
controls = {
    "eng": {4: 0.45, 5: 0.68, 6: 0.68, 7: 0.68, 8: 0.24, 9: 0.24, 10: 0.24, 11: 0.24, 12: 0.24},
    "dur": {5: 300, 6: 300, 7: 300},
}
out = REPO / "artifacts/layer3-wordvoice-focus-poc/2026-12-09-u006-extreme/arm-X4.wav"
wv.eval(prompt_text, str(prompt_audio), text, controls, str(out), "zh")
print("wrote", out)
