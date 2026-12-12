"""Compare two November 8 replays at frozen Gemini word IDs. Evaluation only."""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote

import audit_layer1 as audit


def fixed_pairs(reference, before, after, kept):
    """Keep lost edges as failures. A new split cannot replace an old endpoint."""
    original, old, new = map(audit.flatten, (reference, before, after))
    fields = ("wordId", "text", "before", "rawStart", "rawEnd")
    if len(old) != len(new) or any(a.get(k) != b.get(k) for a, b in zip(old, new) for k in fields):
        raise ValueError("Gemini word stream changed")
    mapping, _ = audit.map_words(original, old)
    _, base = audit.compare_edges(reference, before, kept, mapping)
    groups = {"start": [], "end": [], "extraEnd": []}
    for field, pos in (("start", 0), ("end", -1)):
        left = {u["words"][pos]["wordId"]: u for u in before}
        right = {u["words"][pos]["wordId"]: u for u in after}
        for span in audit.edges(reference):
            i = span[pos]
            if i not in kept or i not in mapping:
                continue
            word = old[mapping[i][pos]]
            wid = word["wordId"]
            if wid not in left or audit.tokens(original[i]["text"]) != audit.tokens(word["text"]):
                continue
            group = field
            if i not in base[field]:
                if field == "start":
                    continue
                group = "extraEnd"  # old end still maps, but its original start failed the paired guard
            u, v = left[wid], right.get(wid)
            target = kept[i][field]
            groups[group].append({
                "wordId": wid, "index": i, "beforeId": u["sourceUnitId"], "afterId": v and v["sourceUnitId"],
                "beforeMs": round(1000*(u[field]-target)), "afterMs": v and round(1000*(v[field]-target)),
                "reason": new[mapping[i][pos]].get("tailCorrection" if field == "end" else "onsetCorrection"),
            })
    return groups


def segmentation(reference, candidate):
    """Match approved text at exact final tokens. Score boundary kinds separately.

    Older reviewed anchors include splitEvidence. Weekly tables only record
    clauseComplete, which is a proxy and must be reported as such.
    """
    explicit = all("splitEvidence" in u["boundary"] for u in reference)
    if not explicit and not all(type(u["boundary"].get("clauseComplete")) is bool for u in reference):
        raise ValueError("missing or mixed reference boundary labels")

    def boundaries(units, approved):
        ends, tokens, n = {}, [], 0
        for unit in units:
            b = unit["boundary"]
            if approved:
                complete = (b["splitEvidence"]["kind"] == "source_sentence_end"
                            if explicit else b["clauseComplete"])
                words = [{"text": unit["english"]}]
            else:
                complete = b["basis"] in ("punctuation", "end_of_audio")
                words = unit["words"]
            size = len(audit.offsets(words))
            if not size:
                raise ValueError("empty boundary token")
            n += size
            ends[n-1] = "sentence" if complete else "clause"
            tokens.extend(words)
        return ends, tokens

    left, original = boundaries(reference, True)
    right, hypothesis = boundaries(candidate, False)
    _, alignment = audit.map_words(original, hypothesis)
    matches = [(kind, right[alignment[i]]) for i, kind in left.items() if alignment.get(i) in right]

    def counts(kind=None):
        approved = sum(kind is None or k == kind for k in left.values())
        given = sum(kind is None or k == kind for k in right.values())
        hits = sum(kind is None or x == y == kind for x, y in matches)
        return {"hits": hits, "approved": approved, "candidate": given,
                "precision": audit.ratio(hits, given), "recall": audit.ratio(hits, approved),
                "f1": audit.ratio(2*hits, approved+given)}

    return {"labels": "splitEvidence" if explicit else "clauseCompleteProxy",
            "all": counts(), "sentence": counts("sentence"), "clause": counts("clause"),
            "crossType": sum(x != y for x, y in matches),
            "unmappedApproved": len(left.keys() - alignment.keys()),
            "unmappedCandidate": len(right.keys() - set(alignment.values()))}


def score(rows):
    old = [r["beforeMs"] for r in rows]
    new = [r["afterMs"] for r in rows if r["afterMs"] is not None]
    before = audit.errors_ms(old)
    after = audit.errors_ms(new)
    after["missing"] = len(rows) - len(new)
    after["within200ms"] = audit.ratio(sum(abs(v) <= 200 for v in new), len(rows))
    restored = [r for r in rows if abs(r["beforeMs"]) > 200 and r["afterMs"] is not None and abs(r["afterMs"]) <= 200]
    lost = [r for r in rows if abs(r["beforeMs"]) <= 200 and (r["afterMs"] is None or abs(r["afterMs"]) > 200)]
    return {"denominator": len(rows), "before": before, "after": after, "restored": len(restored),
            "regressions": len(lost), "restoredBy": dict(Counter(r["reason"] or "other" for r in restored))}


LABELS = {
    "background": "持续背景声覆盖原句尾，请听完整空档并核对最后一个词",
    "unvoiced_gap": "停顿后有疑似换气声，复听末尾辅音",
    "quiet_decay": "轻声衰减后已进入静音，缩短等待",
    "short_release": "短词时间不足，补入尾音或下一音节",
    "shared_pause": "连读跨过原句界，联动下一句起音",
}


def listening_page(out, before, after, rows, notes):
    def audio(root, folder, uid, label):
        if not re.fullmatch(r"u[0-9]+", uid):
            raise ValueError("invalid review ID")
        source = root / folder / (uid + ".wav")
        if not source.is_file() or not source.resolve().is_relative_to(audit.ART.resolve()):
            raise ValueError("missing private audio")
        path = quote(os.path.relpath(source, out))
        return f'<div>{label}<audio preload="none" controls src="{path}"></audio></div>'

    issues = [r for r in rows if abs(r["beforeMs"]) > 200 or abs(r["afterMs"]) > 200]
    issues.sort(key=lambda r: (abs(r["afterMs"]) <= 200, -abs(r["afterMs"]), r["beforeId"]))
    left, right = (root / "slices" for root in (before, after))
    if left.resolve() == right.resolve():
        raise ValueError("need distinct candidate directories")
    units = {u["sourceUnitId"]: u for u in audit.read(after / "anchor-manifest.json")["sourceUnits"]}
    cards = []
    for r in issues:
        first, last = r["beforeId"], r["afterId"]
        note = notes.get(first) or LABELS.get(r["reason"], "请复听原声，确认末词位置")
        unit = units[last]
        unresolved = abs(r["afterMs"]) > 200
        status = "仍超差" if unresolved else "已进入容差"
        samples = (audio(before, "slices", first, "原切片") + audio(after, "slices", last, "新切片")
                   + audio(after, "context", last, "新切片前后各 1 秒"))
        cards.append(f'''<article class="{'warn' if unresolved else 'ok'}" id="{first}">
<small>{status}　{first} → {last}　·　新句尾 {unit["end"]:.3f} 秒</small>
<strong>{r["beforeMs"]:+d} → {r["afterMs"]:+d} ms</strong>
<p lang="en">{escape(unit["english"])}</p>{escape(note)}<section>{samples}</section></article>''')
    passed = sum(abs(r["afterMs"]) <= 200 for r in rows)
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>句尾复听 · Gemini Transcribe 1</title>
<style>body{{max-width:950px;margin:32px auto;padding:0 16px;background:#f1f5f3;color:#153c39;font:16px/1.65 system-ui}}
article{{border-left:5px solid #25826a;border-radius:12px;margin:16px 0;padding:18px;background:white}}
.warn{{border-color:#bf582f}}.warn strong{{color:#90350e}}strong{{display:block;font-size:23px}}
p{{font:21px/1.5 Georgia,serif;margin:8px 0}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:16px}}
section div,small{{font-size:14px;color:#495c5a}}audio{{display:block;width:100%;height:38px}}</style>
<body>2026.11.08　/　GEMINI TRANSCRIBE 1　/　en-US<h1>句尾复听 · {len(issues)} 处</h1>
固定 {len(rows)} 个原末词，{passed} 个进入 ±200 ms。负值偏早，正值偏晚。先听仍超差的句子。<br>
顺序号随断句变化，按同一原词配对。MFA 只作旧时间参照。机器候选，未人工批准。
{''.join(cards)}<script>document.addEventListener('play', e=>{{
for (const a of document.querySelectorAll('audio')) if (a!==e.target) a.pause()
}},true)</script></body></html>'''


def compare(before, after, out, notes=None):
    if not all(p.resolve().is_relative_to(audit.ART.resolve()) for p in (before, after, out)):
        raise ValueError("keep review material under artifacts/")
    paths = [root / "anchor-manifest.json" for root in (before, after)]
    manifests = [audit.read(p) for p in paths]
    for manifest in manifests:
        meta = manifest["input"]["gemini"]
        if (meta["responseSha256"] != audit.sha(audit.RESPONSES["en-US"])
                or meta["audioSha256"] != audit.sha(audit.AUDIO) or meta["replay"] is not True):
            raise ValueError("requires two replays of the same pinned recording")
    groups = fixed_pairs(audit.read(audit.REFERENCE)["sourceUnits"],
                         *(m["sourceUnits"] for m in manifests), audit.kept_mfa(audit.read(audit.MFA)))
    summary = {"schemaVersion": "gemini-fixed-edges-v1", "beforeSha256": audit.sha(paths[0]),
               "afterSha256": audit.sha(paths[1]), "referenceSha256": audit.sha(audit.REFERENCE),
               "mfaSha256": audit.sha(audit.MFA), "scriptSha256": audit.sha(Path(__file__)),
               "humanApproval": False, "scores": {k: score(rows) for k, rows in groups.items()}}
    if any(s["after"]["missing"] for s in summary["scores"].values()):
        raise ValueError("frozen endpoints lost. Do not substitute new ones")
    html = listening_page(out, before, after, groups["end"], audit.read(notes) if notes else {})
    out.mkdir(parents=True, exist_ok=False)
    for name, obj in (("summary.json", summary), ("edges.private.json", groups)):
        (out / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "句尾对照.html").write_text(html, encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--notes", type=Path)
    print(json.dumps(compare(**vars(parser.parse_args()))["scores"]))
