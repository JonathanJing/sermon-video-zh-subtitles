#!/usr/bin/env python3
"""Text WER for one episode against a human-approved English manifest.

Each --system is name=path. A .txt is read verbatim; a JSON with a "spans"
list (Gemini or Cohere transcript shape) is joined per span; any other JSON
uses its "text" field. Both normalisations from the Cohere A/B are reported:
strict and production (contraction expansion, filler removal).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if "spans" in payload:
        return " ".join(span.get("text", "") for span in payload["spans"]).strip()
    if "text" in payload:
        return str(payload["text"])
    raise SystemExit(f"cannot read text from {path}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--system", action="append", required=True, metavar="NAME=PATH")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, default=None)
    args = parser.parse_args()

    fastwer = load_module("gemini_fastwer", Path(__file__).with_name("fastwer.py"))
    variants = load_module("cohere_variants", Path("experiments/cohere-transcribe2-ab/variants.py"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    reference = " ".join(unit["english"] for unit in manifest["sourceUnits"])

    rows = {}
    for spec in args.system:
        name, _, path = spec.partition("=")
        text = read_text(Path(path))
        block = fastwer.wer_block(reference, text)
        production = fastwer.counts(variants.tokens(reference, True), variants.tokens(text, True))
        rows[name] = {"path": path, "wer": block["wer"], "distance": block["distance"],
                      "referenceWords": block["referenceWords"],
                      "hypothesisWords": block["hypothesisWords"],
                      "werProduction": production["wer"],
                      "distanceProduction": production["distance"]}

    report = {"schemaVersion": "gemini-transcribe1-ab-text-wer-v1",
              "manifest": str(args.manifest), "units": len(manifest["sourceUnits"]),
              "reference": "sourceUnits[].english", "systems": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["| System | WER strict | WER production | Edits | Ref tokens | Hyp tokens |",
             "|---|---:|---:|---:|---:|---:|"]
    for name, row in rows.items():
        lines.append(f"| {name} | {row['wer']:.4%} | {row['werProduction']:.4%} | {row['distance']} | "
                     f"{row['referenceWords']} | {row['hypothesisWords']} |")
    markdown = "\n".join(lines)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown + "\n", encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
