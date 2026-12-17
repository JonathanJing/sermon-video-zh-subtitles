#!/usr/bin/env python3
"""Build a WhisperX alignment request from the approved Layer 1 units.

Chunks are the approved units, widened by a pad so a slightly-off parent
boundary cannot clip the words under test.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--audio", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pad", type=float, default=0.35)
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--ids", default="")
    args = p.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    units = manifest["sourceUnits"]
    if args.ids:
        wanted = set(args.ids.split(","))
        units = [u for u in units if u["sourceUnitId"] in wanted]
    if args.first:
        units = units[args.first:]
    if args.limit:
        units = units[: args.limit]

    chunks = []
    for unit in units:
        text = unit["english"].strip()
        tokens = TOKEN_RE.findall(text)
        if not tokens:
            continue
        start = max(0.0, float(unit["start"]) - args.pad)
        end = float(unit["end"]) + args.pad
        chunks.append({"id": unit["sourceUnitId"], "start": round(start, 3),
                       "end": round(end, 3), "text": text, "tokenCount": len(tokens)})

    payload = {"schemaVersion": "sermon-whisperx-alignment-request-v1",
               "audio": str(args.audio.resolve()), "language": "en",
               "device": "cpu", "chunks": chunks}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"chunks": len(chunks), "tokens": sum(c["tokenCount"] for c in chunks),
                      "out": str(args.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
