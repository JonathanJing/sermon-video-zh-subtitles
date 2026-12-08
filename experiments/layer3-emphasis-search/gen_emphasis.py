#!/usr/bin/env python3
"""Emphasis search: generate instruction variants for approved sentences.

Candidates only. No claim of control: this asks whether the fine-tuned checkpoint can
produce an audible prominent word under different instruct prompts, so a human can hear it.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path("/Users/jonathan_jing/SynologyDrive/GitHub/Active/sermon-video-zh-subtitles")
CKPT = ROOT / "artifacts/model-routing/macbook-tts/checkpoint-75d28"
JOB = ROOT / "artifacts/post-live-runs/2026-10-04/resi-69ba7a66/zh-publication-v1/audio-render/job.json"
OUT = ROOT / "artifacts/layer3-emphasis-search/2026-12-08"

FOCUS_WORDS = ["撒但", "魔鬼", "耶稣", "基督", "十字架", "恩典", "盼望", "复活", "罪", "信心", "圣灵", "福音"]


def pick_sentences(limit: int) -> list[dict]:
    units = json.loads(JOB.read_text(encoding="utf-8"))["units"]
    picked, seen = [], set()
    for unit in units:
        text = (unit.get("text") or "").strip()
        if not (8 <= len(text) <= 22) or text in seen:
            continue
        for word in FOCUS_WORDS:
            index = text.find(word)
            if index < 0 or index == 0 or index + len(word) >= len(text):
                continue
            picked.append({"unitIndex": unit.get("unitIndex"), "text": text, "focus": word, "focusIndex": index})
            seen.add(text)
            break
        if len(picked) >= limit:
            break
    return picked


VARIANTS = [
    {"id": "V0", "instruct": None, "temperature": 0.9},
    {"id": "V1", "instruct": "重读「{focus}」这个词。", "temperature": 0.9},
    {"id": "V2", "instruct": "把「{focus}」读得更重、更慢，其余部分放轻。", "temperature": 0.9},
    {"id": "V3", "instruct": "把「{focus}」读得更重、更慢，其余部分放轻。", "temperature": 1.1},
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--variants", type=int, default=4)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    import numpy as np
    import soundfile as sf
    import torch
    from qwen_tts.inference.qwen3_tts_model import Qwen3TTSModel

    sentences = pick_sentences(args.limit)
    out_dir = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "plan.json").write_text(
        json.dumps({"checkpoint": str(CKPT), "speaker": "eric_pilot", "sentences": sentences,
                    "variants": VARIANTS[:args.variants]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    started_load = time.time()
    model = Qwen3TTSModel.from_pretrained(str(CKPT), dtype=torch.float32, device_map="mps")
    print("model loaded in %.1fs" % (time.time() - started_load), flush=True)

    results = []
    for item in sentences:
        for variant in VARIANTS[:args.variants]:
            instruct = None if variant["instruct"] is None else variant["instruct"].format(focus=item["focus"])
            torch.manual_seed(1000 + int(item["unitIndex"]) * 10 + int(variant["id"][1]))
            started = time.time()
            wavs, sr = model.generate_custom_voice(
                text=item["text"],
                speaker="eric_pilot",
                language="Chinese",
                instruct=instruct or "",
                do_sample=True,
                temperature=variant["temperature"],
                top_p=0.9,
                max_new_tokens=1200,
            )
            seconds = time.time() - started
            name = "u%04d-%s.wav" % (int(item["unitIndex"]), variant["id"])
            path = out_dir / name
            sf.write(str(path), np.asarray(wavs[0], dtype=np.float32), sr)
            audio_seconds = len(wavs[0]) / float(sr)
            results.append({**item, "variant": variant["id"], "instruct": instruct, "path": str(path),
                            "audioSeconds": round(audio_seconds, 2), "synthesisSeconds": round(seconds, 2),
                            "rtf": round(seconds / max(1e-6, audio_seconds), 2)})
            print("%s %.2fs audio %.2fs wall rtf %.2f" % (name, audio_seconds, seconds, results[-1]["rtf"]), flush=True)
    (out_dir / "generation.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("done", len(results), "candidates", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
