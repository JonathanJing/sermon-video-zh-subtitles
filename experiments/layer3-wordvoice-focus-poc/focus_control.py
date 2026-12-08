#!/usr/bin/env python3
"""Deterministic mapping from a marked focus span to WordVoice word-level controls.

This module is deliberately model-free: it validates the frozen binding, resolves the
focus span on the normalised character sequence, and builds the control dicts that
WordVoice's eval() accepts. It must stay importable on a machine without torch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
NON_WORD = re.compile(r"[^\w\s]|_")
CJK = re.compile(r"([\u4e00-\u9fff])")
DIMS = {"dur", "eng", "pit", "bnd", "ton"}
MAX_TOKENS = 35
TOKEN_MS = 40


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_zh_chars(text: str) -> list[str]:
    """Mirror WordVoice's zh preprocessing: strip punctuation, split every CJK char."""
    spaced = NON_WORD.sub(" ", text)
    spaced = CJK.sub(r" \1 ", spaced)
    return re.sub(r"\s+", " ", spaced).strip().split()


def resolve_span(chars: list[str], focus_text: str, occurrence: int = 1) -> tuple[int, int]:
    targets = normalize_zh_chars(focus_text)
    if not targets:
        raise ValueError("focus text is empty after normalisation")
    hits = [
        start
        for start in range(len(chars) - len(targets) + 1)
        if chars[start:start + len(targets)] == targets
    ]
    if len(hits) < occurrence:
        raise ValueError(
            "focus %r occurrence %d not found in %r" % (focus_text, occurrence, "".join(chars))
        )
    start = hits[occurrence - 1]
    return start, start + len(targets) - 1


def quantize_ms(value_ms: float) -> int:
    tokens = max(1, min(MAX_TOKENS, int(round(value_ms / float(TOKEN_MS)))))
    return tokens * TOKEN_MS


def emphasis_controls(
    chars: list[str], span: tuple[int, int], per_char_ms: float, arm: dict
) -> dict:
    """Build one WordVoice control_dict for a single arm; empty dict means free mode."""
    start, end = span
    dims = set(arm.get("dims") or [])
    unknown = dims - DIMS
    if unknown:
        raise ValueError("unknown control dims: %s" % sorted(unknown))
    if "bnd" in dims and not arm.get("boundaries"):
        raise ValueError("arm %s requests bnd without boundaries" % arm.get("id"))
    if "dur" in dims and "durFactor" not in arm:
        raise ValueError("arm %s requests dur without durFactor" % arm.get("id"))

    controls: dict = {}
    if "dur" in dims:
        target = quantize_ms(per_char_ms * float(arm["durFactor"]))
        controls["dur"] = {index: target for index in range(start, end + 1)}
    if "eng" in dims:
        controls["eng"] = {index: float(arm["focusEng"]) for index in range(start, end + 1)}
        for index in (start - 1, end + 1):
            if 0 <= index < len(chars):
                controls["eng"][index] = float(arm["neighborEng"])
    if "pit" in dims:
        controls["pit"] = {index: float(arm["focusPit"]) for index in range(start, end + 1)}
        for index in (start - 1, end + 1):
            if 0 <= index < len(chars):
                controls["pit"][index] = float(arm["neighborPit"])
    if "bnd" in dims:
        controls["bnd"] = {int(key): value for key, value in arm["boundaries"].items()}
    return controls


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_plan(plan: dict, root: Path = REPO_ROOT, allow_missing_source_plan: bool = False) -> dict:
    """Validate the frozen binding and return the resolved mapping for rendering."""
    _require(plan.get("schemaVersion") == "wordvoice-focus-poc-spec-v1", "unexpected schemaVersion")
    _require(plan.get("targetLocale") == "zh-Hans", "this POC only covers zh-Hans")
    _require(plan.get("humanApproval") is False, "POC plan must not claim human approval")
    _require(plan.get("productionEligible") is False, "POC plan must not be production eligible")

    binding = plan["binding"]
    text = binding["targetText"]
    _require(sha256_text(text) == binding["targetTextSha256"], "approved text changed")

    baseline = root / binding["baseline"]["path"]
    _require(baseline.is_file(), "baseline audio missing: %s" % baseline)
    _require(sha256_file(baseline) == binding["baseline"]["sha256"], "baseline audio changed")

    reference = root / plan["voice"]["referenceAudioPath"]
    _require(reference.is_file(), "voice reference missing: %s" % reference)
    _require(
        sha256_file(reference) == plan["voice"]["referenceAudioSha256"], "voice reference changed"
    )

    evidence = root / binding["pauseEvidence"]["path"]
    _require(evidence.is_file(), "pause evidence missing: %s" % evidence)
    _require(sha256_file(evidence) == binding["pauseEvidence"]["sha256"], "pause evidence changed")

    source_plan = root / binding["sourcePlanPath"]
    if source_plan.is_file():
        _require(
            sha256_file(source_plan) == binding["sourcePlanJsonSha256"],
            "source plan json changed",
        )
    elif not allow_missing_source_plan:
        raise ValueError("source plan missing (use --allow-missing-source-plan): %s" % source_plan)

    chars = normalize_zh_chars(text)
    focus = plan["focus"]
    span = resolve_span(chars, focus["text"], int(focus["occurrence"]))
    _require(
        list(span) == list(focus["charSpan"]),
        "declared charSpan %s does not match resolved span %s" % (focus["charSpan"], list(span)),
    )

    arms = plan["arms"]
    _require(len({arm["id"] for arm in arms}) == len(arms), "duplicate arm id")
    _require(any(arm["engine"] == "qwen3_tts_sft" for arm in arms), "baseline arm missing")

    per_char_ms = binding["baseline"]["durationSeconds"] * 1000.0 / len(chars)
    controls = {
        arm["id"]: emphasis_controls(chars, span, per_char_ms, arm)
        for arm in arms
        if arm["engine"] == "wordvoice"
    }
    return {
        "chars": chars,
        "span": list(span),
        "focusText": "".join(chars[span[0]:span[1] + 1]),
        "perCharMs": round(per_char_ms, 2),
        "controls": controls,
        "baseline": baseline,
        "reference": reference,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--allow-missing-source-plan", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the resolved mapping as JSON")
    args = parser.parse_args(argv)

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    resolved = validate_plan(
        plan, root=args.root, allow_missing_source_plan=args.allow_missing_source_plan
    )
    if args.json:
        print(json.dumps(resolved, ensure_ascii=False, indent=2))
        return 0

    print("unit        %s" % plan["binding"]["sourceUnitId"])
    print("chars(%d)   %s" % (len(resolved["chars"]), " ".join(resolved["chars"])))
    print("focus       %s  span=%s" % (resolved["focusText"], resolved["span"]))
    print("per-char    %.2f ms (baseline 估计值，非实测)" % resolved["perCharMs"])
    for arm_id, controls in resolved["controls"].items():
        if not controls:
            print("%-3s free mode (no control)" % arm_id)
            continue
        parts = []
        for dim in ("dur", "eng", "pit", "bnd"):
            if dim in controls:
                parts.append("%s=%s" % (dim, json.dumps(controls[dim], sort_keys=True)))
        print("%-3s %s" % (arm_id, "  ".join(parts)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
