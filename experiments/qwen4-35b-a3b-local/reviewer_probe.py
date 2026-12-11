#!/usr/bin/env python3
"""Probe a local MLX chat model as a bilingual subtitle reviewer."""
from __future__ import annotations
import argparse, json, re, time, urllib.request
from pathlib import Path

PROMPT = """你是英译中字幕的独立审核员。英文原文来自口语证道转写，包含口头填充、重复和转写噪音；中文候选允许省略这些口头填充，但不得遗漏实质内容。

请判断中文候选相对英文原文是否存在严重意思错误，类型包括：
- omission：遗漏实质内容
- addition：加入英文没有的信息
- negation：否定或肯定被译反
- number：数字、章节号、年份错误
- entity：人名、地名、经文卷名、术语错误
- meaning_shift：整体意思偏移
只放宽口头填充和语序；轻微润色差异不算错误。

只输出一个 JSON 对象，不要解释文字：
{{"verdict":"pass"或"fail","errorType":"omission|addition|negation|number|entity|meaning_shift|none","evidence":"不超过 30 字"}}

英文原文：
{english}

中文候选：
{candidate}"""

def parse_verdict(text):
    cleaned = text.strip()
    cleaned = re.sub(r"^`{3}(?:json)?\s*|\s*`{3}$", "", cleaned, flags=re.S)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(cleaned[start:end+1])
    except json.JSONDecodeError:
        return None
    verdict = str(obj.get("verdict","")).strip().lower()
    if verdict not in {"pass","fail"}:
        return None
    return {"verdict": verdict, "errorType": str(obj.get("errorType","")).strip().lower(), "evidence": str(obj.get("evidence",""))[:120]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=Path, required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    ap.add_argument("--model", required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--max-tokens", type=int, default=200)
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))["cases"]
    if args.limit: cases = cases[:args.limit]
    results = []
    for index, case in enumerate(cases, 1):
        message = PROMPT.format(english=case["english"], candidate=case["candidate"])
        body = json.dumps({"model": args.model, "messages": [{"role":"user","content":message}], "temperature": 0, "top_p": 1.0, "top_k": 1, "seed": 42, "max_tokens": args.max_tokens}).encode()
        req = urllib.request.Request(args.base_url.rstrip("/") + "/chat/completions", data=body, headers={"Content-Type": "application/json"})
        started = time.monotonic(); error = None; raw = ""; usage = {}
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                data = json.load(resp)
            raw = str(data["choices"][0]["message"].get("content") or "")
            usage = data.get("usage") or {}
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        elapsed = round(time.monotonic() - started, 3)
        parsed = parse_verdict(raw) if raw else None
        results.append({"caseId": case["caseId"], "segmentId": case["segmentId"], "type": case["type"], "expected": case["expected"], "injection": case.get("injection"), "verdict": parsed["verdict"] if parsed else None, "errorType": parsed["errorType"] if parsed else None, "evidence": parsed["evidence"] if parsed else None, "raw": raw[:600], "parseOk": parsed is not None, "elapsedSeconds": elapsed, "usage": usage, "error": error})
        print(f"{index}/{len(cases)} {case['caseId']} expected={case['expected']} got={results[-1]['verdict']} type={results[-1]['errorType']}", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in results) + "\n", encoding="utf-8")
    corrupted = [r for r in results if r["expected"] == "fail"]
    clean = [r for r in results if r["expected"] == "pass"]
    detected = sum(r["verdict"] == "fail" for r in corrupted)
    clean_pass = sum(r["verdict"] == "pass" for r in clean)
    parse_ok = sum(r["parseOk"] for r in results)
    family_hit = sum(r["verdict"] == "fail" and r["errorType"] == r["type"] for r in corrupted)
    summary = {"model": args.model, "caseCount": len(results), "parseOk": parse_ok, "corruptedCount": len(corrupted), "detected": detected, "detectionRatePercent": round(100*detected/len(corrupted),2) if corrupted else None, "errorFamilyHit": family_hit, "errorFamilyHitPercent": round(100*family_hit/len(corrupted),2) if corrupted else None, "cleanCount": len(clean), "cleanPass": clean_pass, "falsePositiveRatePercent": round(100*(len(clean)-clean_pass)/len(clean),2) if clean else None, "latencySeconds": {"mean": round(sum(r["elapsedSeconds"] for r in results)/len(results),3), "max": max(r["elapsedSeconds"] for r in results)}, "byType": {f: {"n": sum(r["type"]==f for r in corrupted), "detected": sum(r["verdict"]=="fail" and r["type"]==f for r in corrupted), "familyHit": sum(r["verdict"]=="fail" and r["errorType"]==f and r["type"]==f for r in corrupted)} for f in sorted({r["type"] for r in corrupted})}}
    (args.output.parent / (args.output.stem + ".summary.json")).write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))

if __name__ == "__main__":
    raise SystemExit(main())
