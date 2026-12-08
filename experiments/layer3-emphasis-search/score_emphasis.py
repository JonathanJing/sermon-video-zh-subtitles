#!/usr/bin/env python3
"""Score emphasis candidates and build a blind listening page (diagnostic only)."""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path

ROOT = Path("/Users/jonathan_jing/SynologyDrive/GitHub/Active/sermon-video-zh-subtitles")
ALIGN_REPO = ROOT / "artifacts/layer3-wordvoice-focus-poc/WordVoice-main"

sys.path.insert(0, str(ALIGN_REPO / "xxh_tools"))

CJK = __import__("re").compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def load_aligner():
    from get_timestamp_mmsfa import MMSFA_Aligner

    return MMSFA_Aligner(model_path=str(ALIGN_REPO / "checkpoints/mms_fa"), device="cpu")


def char_metrics(aligner, wav: Path, chars: list[str]) -> list[dict]:
    import librosa
    import numpy as np
    import soundfile as sf

    aligned = aligner.infer(str(wav), " ".join(chars), "zh")
    if len(aligned) != len(chars):
        return []
    audio, sr = sf.read(str(wav), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=16000)
        sr = 16000
    f0, _voiced, _prob = librosa.pyin(audio, fmin=70, fmax=400, sr=sr, frame_length=1024)
    times = librosa.times_like(f0, sr=sr)
    rows = []
    for item in aligned:
        start, end = float(item["start"]), float(item["end"])
        mask = (times >= start) & (times < end)
        chunk_f0 = f0[mask]
        chunk_f0 = chunk_f0[~np.isnan(chunk_f0)]
        seg = audio[int(start * sr):max(int(start * sr) + 1, int(end * sr))]
        rows.append({
            "char": item["word"], "start": start, "end": end,
            "durMs": (end - start) * 1000,
            "engDb": 20 * float(np.log10(np.sqrt((seg ** 2).mean()) + 1e-9)),
            "f0Range": float(chunk_f0.max() - chunk_f0.min()) if chunk_f0.size > 1 else 0.0,
            "f0Median": float(np.median(chunk_f0)) if chunk_f0.size else None,
        })
    return rows


def score(rows: list[dict], focus_index: int, focus_len: int) -> dict:
    focus = rows[focus_index:focus_index + focus_len]
    if not focus:
        return {}
    neighbours = rows[max(0, focus_index - 1):focus_index] + rows[focus_index + focus_len:focus_index + focus_len + 1]
    if not neighbours:
        return {}
    delta_dur = statistics.mean(r["durMs"] for r in focus) / max(1e-6, statistics.mean(r["durMs"] for r in neighbours))
    delta_eng = statistics.mean(r["engDb"] for r in focus) - statistics.mean(r["engDb"] for r in neighbours)
    f0r = statistics.mean(r["f0Range"] for r in focus) - statistics.mean(r["f0Range"] for r in neighbours)
    composite = (delta_dur - 1.0) * 10 + delta_eng + (f0r / 20.0)
    return {"durRatio": round(delta_dur, 3), "engDeltaDb": round(delta_eng, 2), "f0RangeDelta": round(f0r, 1), "composite": round(composite, 3)}


def build_page(out_dir: Path, sentences: list[dict], scored: list[dict]) -> Path:
    by_unit = {}
    for item in scored:
        by_unit.setdefault(item["unitIndex"], []).append(item)
    rng = random.Random(20261208)
    cards, key = [], []
    for index, sentence in enumerate(sentences, start=1):
        rows = by_unit.get(sentence["unitIndex"], [])
        if len(rows) < 2:
            continue
        plain = next((r for r in rows if r["variant"] == "V0"), rows[0])
        strong = next((r for r in rows if r["variant"] == "V2"), None)
        if strong is None:
            strong = max(rows, key=lambda r: r["score"]["composite"])
        pair = [plain, strong] if strong is not plain else rows[:2]
        rng.shuffle(pair)
        key.append({"sentence": index, "unitIndex": sentence["unitIndex"], "text": sentence["text"], "focus": sentence["focus"],
                    "order": [p["variant"] for p in pair], "scores": {p["variant"]: p["score"] for p in pair}})
        players = "".join(
            "<div class=row><span class=tag>%s</span><audio controls preload=metadata src=%s></audio></div>"
            % (chr(65 + pos), Path(p["path"]).name)
            for pos, p in enumerate(pair)
        )
        cards.append(
            "<section class=card><h2>第 %d 句</h2><p class=target>重音目标：<b>%s</b></p>"
            "<p class=text>%s</p>%s"
            "<div class=q><label>哪一条把重音放在目标词上？</label>"
            "<select data-q=pick-%d><option value=''>未选</option><option>A</option><option>B</option><option>听不出</option></select></div>"
            "<div class=q><label>自然度 1-5（可选）</label><input type=number min=1 max=5 data-q=natural-%d></div>"
            "<button onclick=submitOne(%d)>提交</button> <span class=status id=status-%d></span></section>"
            % (index, sentence["focus"], sentence["text"], players, index, index, index, index)
        )
    page = """<!doctype html><html lang=zh-Hans><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>强调搜索盲听</title>
<style>
body{font-family:system-ui,-apple-system,"PingFang SC",sans-serif;margin:0 auto;padding:1rem;max-width:52rem;line-height:1.6}
.card{border:1px solid #d0d7de;border-radius:10px;padding:1rem 1.25rem;margin:1rem 0}
h1{font-size:1.2rem}h2{font-size:.95rem;margin:.2rem 0}.target{color:#b3261e;margin:.2rem 0}
.text{color:#57606a;font-size:.9rem;margin:.2rem 0 .6rem}
.row{display:flex;gap:.6rem;align-items:center;margin:.3rem 0}.tag{font-weight:600;width:1rem}
audio{flex:1;min-width:0}
.q{display:flex;gap:.5rem;align-items:center;margin:.4rem 0}.q label{min-width:14rem;font-size:.9rem}
select,input{padding:.35rem;border-radius:6px;border:1px solid #8c959f;background:transparent;color:inherit}
button{padding:.45rem .9rem;border-radius:8px;border:1px solid #8c959f;background:rgba(127,127,127,.12);color:inherit}
.warn{background:rgba(212,167,44,.18);border:1px solid #d4a72c;border-radius:8px;padding:.75rem 1rem}
</style>
<h1>强调搜索盲听（10 句）</h1>
<p class=warn>候选选择实验，不是可控合成。每句两条：一条无指令基线、一条声学打分最高的强调候选，顺序已打乱。
答案写入 answers.jsonl；身份与打分见页面下方折叠区，听完再展开。</p>
__CARDS__
<details><summary>对照答案与打分</summary><pre>__KEY__</pre></details>
<script>
async function submitOne(i){
  const s=document.getElementById("status-"+i);
  const payload={sentence:i, pick:document.querySelector("[data-q=pick-"+i+"]").value,
                  natural:document.querySelector("[data-q=natural-"+i+"]").value,
                  device:(localStorage.getItem("wv-device")||"unknown")};
  if(!payload.pick){s.textContent="先选一条";return;}
  try{const r=await fetch("/api/answers",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
    if(!r.ok)throw new Error("HTTP "+r.status); s.textContent="已提交";}catch(e){s.textContent="提交失败："+e.message;}
}
</script>"""
    page = page.replace("__CARDS__", "\n".join(cards)).replace("__KEY__", json.dumps(key, ensure_ascii=False, indent=1))
    path = out_dir / "listen.html"
    path.write_text(page, encoding="utf-8")
    (out_dir / "blind-key.json").write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/layer3-emphasis-search/2026-12-08")
    args = parser.parse_args(argv)
    out = args.out
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    generation = json.loads((out / "generation.json").read_text(encoding="utf-8"))
    aligner = load_aligner()

    scored = []
    for item in generation:
        chars = CJK.findall(item["text"])
        rows = char_metrics(aligner, Path(item["path"]), chars)
        if not rows:
            print("align failed:", item["path"])
            continue
        focus_chars = CJK.findall(item["focus"])
        start = chars.index(focus_chars[0])
        result = score(rows, start, len(focus_chars))
        scored.append({**item, "score": result, "chars": len(chars)})
        print("%-18s %s" % (Path(item["path"]).name, result))

    (out / "scores.json").write_text(json.dumps(scored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    page = build_page(out, plan["sentences"], scored)
    print("wrote", page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
