"""Identify a Gemini Layer 1 before a legacy tool pays for ASR or replaces its word times."""
from __future__ import annotations

import json
from pathlib import Path

MODEL = "gemini-transcribe-1"
NATIVE = "gemini_native_word_offsets"
RESUME = "This Layer 1 uses Gemini Transcribe 1 and its native word times. Resume it with tools/ops/weekly_auto.py."


def is_gemini(value: dict) -> bool:
    """Recognize a weekly record, a candidate manifest or an approved English package."""
    transcript = value.get("transcript") or {}
    binding = (value.get("anchors") or {}).get("input") or {}
    return (value.get("transcriptionRoute") == MODEL
            or "gemini" in (value.get("input") or {})
            or (value.get("policy") or {}).get("timingBasis") == NATIVE
            or binding.get("timingKind") == NATIVE
            or MODEL in (transcript.get("model"), transcript.get("textModel")))


def gemini_destination(out: Path) -> bool:
    """Check only the selected output and its own run, including a pending request."""
    root = out.resolve()
    if any((root / name).exists() for name in ("gemini.request.json", "gemini.receipt.json", "gemini.raw.json")):
        return True
    if root.name == "candidate" and root.parent.name == "layer1" and gemini_destination(root.parent):
        return True
    paths = [root / name for name in ("anchor-manifest.json", "candidate/anchor-manifest.json",
                                      "english-source.json", "english-source.approved.json")]
    # The weekly driver freezes its route before there is a Google request to inspect.
    run = root.parent
    if root.name == "layer1" and run.name.endswith("-source") and run.parent.name == "sentence-first-agent":
        paths.append(run.parent.parent / "weekly-auto" / run.name.removesuffix("-source") / "production.json")
    return any(is_gemini(json.loads(path.read_bytes())) for path in paths if path.is_file())


def gemini_audio(audio: Path) -> bool:
    """Protect the bound source even when an operator chooses a different output."""
    source = audio.resolve().parent
    return source.name == "source" and gemini_destination(source.parent / "layer1")
