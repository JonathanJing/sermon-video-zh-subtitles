"""Private listening sheet for audited single-speaker replays. No network or approval actions."""
from __future__ import annotations

import argparse
from collections import defaultdict
from html import escape
from pathlib import Path
import re
import wave

from audit_layer1 import ART, AUDIO, NUMERIC, read, sha


def clock(seconds):
    minutes, rest = divmod(round(seconds * 1000), 60000)
    return f"{minutes:02d}:{rest / 1000:06.3f}"


def content_risk(edit):
    def numeric(tokens):
        return any(t in NUMERIC or t.isnumeric() for t in tokens)
    return ("negation" in edit["flags"] or
            ("number" in edit["flags"] and numeric(edit["before"]) != numeric(edit["after"])))


def drift_spans(units):
    """Play compressed words together through the next raw onset, even across unit cuts."""
    spans, pending = {}, []
    start = None
    for unit in units:
        for word in unit["words"]:
            if word.get("driftHint"):
                if start is None:
                    start = word["rawStart"]
                if not pending or pending[-1] != unit["sourceUnitId"]:
                    pending.append(unit["sourceUnitId"])
            elif pending:
                for uid in pending:
                    spans[uid] = (pending[0], start, word["rawStart"])
                start, pending = None, []
    return spans


def excerpt_with_context(original, path, start, end):
    rate = original.getframerate()
    first = max(0, round(start * rate) - rate)
    last = min(original.getnframes(), round(end * rate) + rate)
    original.setpos(first)
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as excerpt:
        excerpt.setparams(original.getparams())
        while first < last:
            block = original.readframes(min(rate, last-first))
            if not block:
                raise ValueError("Truncated review audio")
            excerpt.writeframesraw(block)
            first += len(block) // (original.getnchannels() * original.getsampwidth())


def build(candidate, audit, audio=AUDIO):
    if not all(p.resolve().is_relative_to(ART.resolve()) for p in (candidate, audit)):
        raise ValueError("Keep private review material inside artifacts/")
    report = read(audit / "summary.json")
    detail = read(audit / "diagnostics.private.json")
    if (report["sha256"]["audio"] != sha(audio)
            or report["sha256"]["candidate"] != sha(candidate / "anchor-manifest.json")
            or report["sha256"]["package"] != sha(candidate / "english-source.json")):
        raise ValueError("Expected a matching audited replay")
    reference = report.get("timingReference", "MFA")
    by_id, edges = defaultdict(list), defaultdict(dict)
    for edit in detail["edits"]:
        by_id[edit["id"]].append(edit)
    for side in ("start", "end"):
        for edge in detail["timing"][side].values():
            if abs(edge["effective"]) > 200:
                edges[edge["id"]][side] = edge["effective"]
    units = read(candidate / "anchor-manifest.json")["sourceUnits"]
    quarantine = any(w.get("zeroDurationRepeat") for u in units for w in u["words"])
    warning = ""
    if quarantine:
        from tongxing_production.source.gemini_layer1 import validate_response_binding
        from audit_layer1 import check_review
        raw = candidate / "gemini.raw.json"
        validate_response_binding(read(candidate / "anchor-manifest.json"), raw, require_timed_words=False)
        checks, _ = check_review(candidate, units, read(raw), audio)
        if (report["structurePassed"] or report.get("diagnosticOnly") is not True
                or {k: n for k, n in checks["errors"].items() if n} != {"wordBounds": 1}):
            raise ValueError("Expected an isolated untimed repeat in a diagnostic replay")
        warning = "<p><strong>仅供诊断。重复词缺有效时长，未解决前不能批准或交接。</strong></p>"
    elif not report["structurePassed"]:
        raise ValueError("Expected a matching audited replay")
    drift = drift_spans(units)
    rows = read(candidate / "rows.json")["rows"]
    context = candidate / "context"
    context.mkdir()
    gaps = candidate / "gaps"
    cards = []
    with wave.open(str(audio), "rb") as original:
        for row, unit in zip(rows, units, strict=True):
            uid = row["id"]
            if (not re.fullmatch(r"u[0-9]+", uid) or uid != unit["sourceUnitId"]
                    or any(row[k] != unit[k] for k in ("english", "start", "end"))):
                raise ValueError("Rows changed after the audit")
            start, end = row["start"], row["end"]
            excerpt_with_context(original, context / (uid + ".wav"), start, end)
            edits = by_id[uid]
            tags, notes = [], []
            gap_button = ""
            pause = unit["boundary"]["pauseAfterSeconds"]
            if uid in drift:
                tags.append("drift")
                leader, lo, hi = drift[uid]
                if uid == leader:
                    excerpt_with_context(original, candidate / "drift" / (uid + ".wav"), lo, hi)
                gap_button = f'<button data-dir="drift" data-source="{leader}">听整段及后续空档</button>'
            if any(w.get("tailHint") in ("gemini_uncertain_release", "gemini_consonant", "gemini_background",
                                         "gemini_recovered_tail")
                   or w.get("tailCorrection") == "background" for w in unit["words"]):
                tags.append("release")
            if pause >= 2 and (unit["words"][-1].get("gapHint")
                               or unit["words"][-1].get("tailCorrection") == "background"
                               or unit["words"][-1].get("tailHint") == "gemini_background"):
                tags.append("gap")
                notes.append(f"句后有声空档 {pause:.2f} 秒，核对是否漏词或时间错位")
                excerpt_with_context(original, gaps / (uid + ".wav"), end, end+pause)
                gap_button += '<button data-dir="gaps">听完整空档及前后各 1 秒</button>'
            if any(content_risk(e) for e in edits):
                tags.append("focus")
                notes.append("核对否定或数字")
            if any(e["flags"] for e in edits):
                tags.append("number")
            if edits:
                tags.append("word")
            for side, delta in edges[uid].items():
                tags.append(side)
                if side == "end" and delta < 0:
                    tags.append("early")
                notes.append(("句首" if side == "start" else "句尾") + f"相对 {reference} {delta:+d} ms")
            if not row["flags"] and not edges[uid] and not edits:
                tags.append("sample")
            notes.extend(row.get("boundary") or [])
            diff = "".join('<div class="diff">已审稿 <b>' + escape(" ".join(e["before"]) or "∅")
                           + '</b>　候选 <b>' + escape(" ".join(e["after"]) or "∅") + '</b></div>' for e in edits)
            cards.append(f'''<article id="{uid}" data-tags="{' '.join(tags)}">
<small>{uid}　{clock(start)} – {clock(end)}　{end-start:.2f} 秒</small>
<p lang="en">{escape(row["english"])}</p>{diff}
<div class="risk">{escape(' · '.join(notes))}</div>
<button data-dir="slices">▶ 精确切片</button> <button data-dir="context">听前后各 1 秒</button> {gap_button}</article>''')
    stats = report["timing"]["end"]["effective"]
    rate_text = f'{stats["within200ms"]:.2%}' if stats["count"] else "无可比数据"
    heading = f'''<header>{escape(report["episode"])}　 /　GEMINI TRANSCRIBE 1　 /　{escape(report["arm"])}
<h1>英文逐句复听</h1>{len(cards)} 句 · 机器候选 · 未经人工批准{warning}
<p>本次分组中可比句尾 ±200 ms 达标率为 {rate_text}（可比 {stats["count"]} 个）。
{escape(reference)} 是旧对齐参照。已审稿含人工编辑，∅ 表示该侧没有对应词。请以原声为准。</p></header>'''
    page = candidate / "试听.html"
    with page.open("x", encoding="utf-8") as stream:
        stream.write(HEAD + heading + NAV + "".join(cards) + SCRIPT)
    return page


HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Layer 1 · 英文逐句复听</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:0 14px 60px;max-width:880px;background:#f4f6f3;color:#172e2e;font:16px/1.55 system-ui}
header{padding:32px 5px 8px;color:#285952;font-size:14px}h1{margin:6px 0;font-size:32px}
nav{position:sticky;top:0;background:#f4f6f3;padding:8px 0;border-bottom:1px solid #bdcfc9;z-index:1}
select,input,button{font:inherit;border:1px solid #bed2c9;border-radius:8px;background:white;padding:7px 10px;color:#164d44;max-width:100%}
select,input{width:43%}input{margin:0 1%}button{cursor:pointer}button:hover,button:first-of-type{background:#105d52;color:white}
audio{width:100%;height:38px}#now,small{font-size:14px;color:#475f5a;font-variant-numeric:tabular-nums}
article{background:white;border:1px solid #dee7e1;border-radius:14px;margin-top:14px;padding:18px;scroll-margin-top:165px}
article.active{outline:2px solid #157f6b}article p{font:21px/1.45 Georgia,serif;margin:10px 0}
.risk{margin:9px 0;color:#90451d;font-size:14px}.diff{color:#435851;font-size:15px}.diff b{color:#213e37}
</style><body>"""

NAV = """<nav><select aria-label="复听分类" id="kind"><option value="focus">优先 · 否定或数字</option>
<option value="drift">疑似时间压缩</option><option value="release">尾辅音或背景声</option>
<option value="gap">长有声空档</option><option value="early">句尾偏早</option><option value="end">全部句尾偏差</option><option value="start">句首偏差</option>
<option value="number">所有否定及数字差异</option><option value="word">全部英文差异</option>
<option value="sample">无提示抽听</option><option value="all">全篇按时间</option></select>
<input id="query" aria-label="查找句号或英文" placeholder="查句号或英文"><span id="count"></span>
<div id="now" role="status">选择切片或上下文 · 原速播放</div><audio controls preload="none"></audio></nav>"""

SCRIPT = """<script>
const $=s=>document.querySelector(s), items=[...document.querySelectorAll('article')], player=$('audio');
const kind=$('#kind'), query=$('#query');
function show(){
  const q=query.value.trim().toLowerCase();
  let count=0;
  for(const card of items){
    card.hidden=!(kind.value==='all'||card.dataset.tags.split(' ').includes(kind.value))||!card.textContent.toLowerCase().includes(q);
    if(!card.hidden) count++;
  }
  $('#count').textContent=count+' 句';
}
kind.onchange=show;
query.oninput=()=>{if(query.value)kind.value='all';show()};
document.addEventListener('click',event=>{
  const button=event.target.closest('button');
  if(!button)return;
  const card=button.closest('article');
  $('.active')?.classList.remove('active');
  card.classList.add('active');
  $('#now').textContent=card.id+' · '+button.textContent;
  player.src=button.dataset.dir+'/'+(button.dataset.source||card.id)+'.wav';
  player.playbackRate=1;
  player.play().catch(()=>{$('#now').textContent='请用浏览器打开本地文件，并保留同目录中的音频。'});
});
if(location.hash||!items.some(c=>c.dataset.tags.includes('focus')))kind.value='all';
show();
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    print(build(**vars(parser.parse_args())))
