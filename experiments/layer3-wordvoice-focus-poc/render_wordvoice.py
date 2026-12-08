#!/usr/bin/env python3
"""Emit or execute the WordVoice single-sentence arms for the focus POC.

Local machines without torch can run --emit, which freezes the exact calls and
identity. Only a GPU host inside a WordVoice checkout may run --execute.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import focus_control as fc


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wav_duration(path: Path) -> float:
    """WordVoice writes float32 WAV, which the stdlib wave module rejects."""
    try:
        import soundfile

        return float(soundfile.info(str(path)).duration)
    except Exception:  # noqa: BLE001 - fall back to 16-bit PCM handling
        import wave

        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / float(handle.getframerate())


def build_calls(plan: dict, resolved: dict, run_dir: Path) -> list[dict]:
    calls = []
    for arm in plan["arms"]:
        if arm["engine"] != "wordvoice":
            continue
        calls.append(
            {
                "armId": arm["id"],
                "label": arm["label"],
                "lang": "zh",
                "promptText": plan["voice"]["promptText"],
                "promptSpeech": str(resolved["reference"]),
                "ttsText": plan["binding"]["targetText"],
                "controlDict": resolved["controls"][arm["id"]],
                "savePath": str(run_dir / ("arm-%s.wav" % arm["id"])),
                "note": arm.get("note", ""),
            }
        )
    return calls


def identity(plan: dict, resolved: dict, repo: Path | None) -> dict:
    data = {
        "planSha256": None,
        "targetTextSha256": fc.sha256_text(plan["binding"]["targetText"]),
        "baselineSha256": sha256_file(resolved["baseline"]),
        "referenceSha256": sha256_file(resolved["reference"]),
        "model": plan["model"],
        "writtenAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if repo is not None:
        try:
            import subprocess

            data["codeCommit"] = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        except Exception as error:  # noqa: BLE001 - identity is best effort
            data["codeCommitError"] = str(error)
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=fc.REPO_ROOT)
    parser.add_argument("--allow-missing-source-plan", action="store_true")
    parser.add_argument("--execute", action="store_true", help="needs a WordVoice checkout")
    parser.add_argument("--wordvoice-repo", type=Path)
    parser.add_argument("--device", default="cpu", help="cpu (default) or cuda:0")
    parser.add_argument("--arms", nargs="*", help="subset of arm ids to render")
    args = parser.parse_args(argv)

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    resolved = fc.validate_plan(
        plan, root=args.root, allow_missing_source_plan=args.allow_missing_source_plan
    )
    run_dir = args.out_dir.resolve() if args.out_dir.is_absolute() else (Path.cwd() / args.out_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    calls = build_calls(plan, resolved, run_dir)
    if args.arms:
        wanted = set(args.arms)
        calls = [call for call in calls if call["armId"] in wanted]
        if not calls:
            raise SystemExit("--arms matched no wordvoice arm: %s" % sorted(wanted))
    manifest_path = run_dir / "manifest.json"
    plan_sha = hashlib.sha256(args.plan.read_bytes()).hexdigest()
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        if existing.get("planSha256") not in (None, plan_sha):
            raise SystemExit("run dir belongs to a different plan: %s" % manifest_path)
    manifest = identity(plan, resolved, args.wordvoice_repo if args.execute else None)
    manifest["planSha256"] = plan_sha
    manifest["status"] = "executed" if args.execute else "emitted"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "calls.json").write_text(
        json.dumps({"calls": calls}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if not args.execute:
        print("emitted %d wordvoice calls to %s" % (len(calls), run_dir / "calls.json"))
        for call in calls:
            print("  %-3s %s" % (call["armId"], json.dumps(call["controlDict"], sort_keys=True)))
        return 0

    if args.wordvoice_repo is None:
        raise SystemExit("--execute needs --wordvoice-repo")
    repo = args.wordvoice_repo.resolve()
    try:
        from wordvoice_local import prepare  # imported lazily: needs torch

        wv = prepare(repo, device=args.device)
    except Exception as error:  # noqa: BLE001
        raise SystemExit("cannot prepare WordVoice from %s: %s" % (repo, error))

    receipts = []
    for call in calls:
        target = Path(call["savePath"])
        if target.exists():
            target.unlink()
        wv.eval(
            call["promptText"],
            call["promptSpeech"],
            call["ttsText"],
            call["controlDict"],
            str(target),
            call["lang"],
        )
        if not target.is_file():
            raise SystemExit("arm %s produced no audio" % call["armId"])
        receipts.append(
            {
                "armId": call["armId"],
                "audioPath": str(target),
                "audioSha256": sha256_file(target),
                "durationSeconds": round(wav_duration(target), 3),
                "controlDict": call["controlDict"],
            }
        )
        (run_dir / ("receipt-%s.json" % call["armId"])).write_text(
            json.dumps(receipts[-1], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print("rendered %s -> %s" % (call["armId"], target))

    baseline = {
        "armId": "A0",
        "audioPath": str(resolved["baseline"]),
        "audioSha256": sha256_file(resolved["baseline"]),
        "durationSeconds": round(wav_duration(resolved["baseline"]), 3),
        "controlDict": {},
        "note": "existing Qwen3-TTS unit audio, not re-rendered",
    }
    (run_dir / "receipt-A0.json").write_text(
        json.dumps(baseline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # merge with any receipts from earlier partial runs so a subset run does not drop arms
    by_id = {}
    for receipt_path in sorted(run_dir.glob("receipt-*.json")):
        try:
            payload = json.loads(receipt_path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        by_id[payload.get("armId")] = payload
    by_id["A0"] = baseline
    for receipt in receipts:
        by_id[receipt["armId"]] = receipt
    arm_order = [arm["id"] for arm in plan["arms"]]
    manifest["status"] = "rendered"
    manifest["arms"] = sorted(
        by_id.values(), key=lambda row: arm_order.index(row["armId"]) if row.get("armId") in arm_order else 99
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("done: %d arms in %s" % (len(manifest["arms"]), run_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
