#!/usr/bin/env python3
"""Levenshtein WER with a C backend, same definition as the repository DP.

experiments/whisperx-timeline-ab/score_ab.py computes the edit distance with a
pure-Python DP plus traceback. On an eight-thousand-token episode that pass costs
minutes per system, so this module hands the same token lists to rapidfuzz, which
is installed into the ignored artifacts/gemini-transcribe1-ab/pydeps directory.
The distance and WER are identical to the DP; the substitution/deletion/insertion
split can differ only where two minimal paths tie, because the traceback
tie-break is not the same.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\u2019][a-z0-9]+)?", re.I)
DEPS = Path(__file__).resolve().parents[2] / "artifacts/gemini-transcribe1-ab/pydeps"
if DEPS.exists() and str(DEPS) not in sys.path:
    sys.path.insert(0, str(DEPS))

from rapidfuzz.distance import Levenshtein  # noqa: E402


def normalize(text: str) -> list[str]:
    return [token.lower().replace("\u2019", "'") for token in TOKEN_RE.findall(text or "")]


def counts(reference: list[str], hypothesis: list[str]) -> dict:
    rows, columns = len(reference), len(hypothesis)
    if rows == 0:
        return {"substitutions": 0, "deletions": 0, "insertions": columns,
                "distance": columns, "wer": 1.0 if columns else 0.0}
    distance = Levenshtein.distance(reference, hypothesis)
    substitutions = deletions = insertions = 0
    for operation in Levenshtein.editops(reference, hypothesis):
        if operation.tag == "replace":
            substitutions += 1
        elif operation.tag == "delete":
            deletions += 1
        else:
            insertions += 1
    return {"substitutions": substitutions, "deletions": deletions, "insertions": insertions,
            "distance": distance, "wer": round(distance / rows, 6)}


def wer_block(reference: str, hypothesis: str) -> dict:
    ref_tokens, hyp_tokens = normalize(reference), normalize(hypothesis)
    return {"referenceWords": len(ref_tokens), "hypothesisWords": len(hyp_tokens),
            "wordCountRatio": round(len(hyp_tokens) / len(ref_tokens), 6) if ref_tokens else None,
            **counts(ref_tokens, hyp_tokens)}
