"""ElevenLabs v4 Layer 3 POC: synthesize the frozen units with one cloned voice.

Key resolution: ELEVENLABS_API_KEY, else 1Password op://Personal/ElevenLabs/password.
The key is never printed, logged or written to a receipt.
Outputs are written under the artifacts directory; this module makes no release claims.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API_ROOT = "https://api.elevenlabs.io/v1"
KEY_ENV = "ELEVENLABS_API_KEY"
OP_REF = "op://Personal/elevenlabs.io API Key/credential"
SAMPLE_RATE = 24000


class PocError(RuntimeError):
    pass


def resolve_key() -> str:
    key = os.environ.get(KEY_ENV, "").strip()
    if key:
        return key
    try:
        out = subprocess.run(["op", "read", OP_REF], capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is not None and out.returncode == 0 and out.stdout.strip():
        return out.stdout.strip()
    raise PocError("no API key: set " + KEY_ENV + " or store one at " + OP_REF)


def pcm16_to_wav(pcm: bytes, rate: int = SAMPLE_RATE, channels: int = 1) -> bytes:
    if not pcm:
        raise PocError("empty PCM payload")
    block = channels * 2
    if len(pcm) % block:
        raise PocError("PCM length is not a whole number of frames: " + str(len(pcm)))
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE" + b"fmt "
    header += struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * block, block, 16)
    header += b"data" + struct.pack("<I", len(pcm))
    return header + pcm


def build_body(plan: dict, unit: dict) -> dict:
    body = {"text": unit["text"], "model_id": plan["modelId"], "seed": plan["seed"]}
    if unit.get("previousText"):
        body["previous_text"] = unit["previousText"]
    if unit.get("nextText"):
        body["next_text"] = unit["nextText"]
    if unit.get("languageCode"):
        body["language_code"] = unit["languageCode"]
    return body


def synthesize(key: str, plan: dict, unit: dict, timeout: int = 180) -> dict:
    url = API_ROOT + "/text-to-speech/" + plan["voiceId"] + "?output_format=" + plan["outputFormat"]
    payload = json.dumps(build_body(plan, unit), ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("xi-api-key", key)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "audio/pcm")
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            audio = resp.read()
            headers = dict(resp.headers.items())
            status = resp.status
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode("utf-8", "replace")
        raise PocError("HTTP " + str(exc.code) + ": " + detail) from None
    wall = round(time.time() - started, 3)
    return {
        "wav": pcm16_to_wav(audio),
        "status": status,
        "wallSeconds": wall,
        "pcmBytes": len(audio),
        "requestId": headers.get("request-id") or headers.get("Request-Id"),
        "characterCost": headers.get("character-cost"),
    }


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return round(float(out.stdout.strip()), 3)


def run(plan_path: Path, out_dir: Path, only: str | None, dry_run: bool, voice_id: str | None = None) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if voice_id:
        plan["voiceId"] = voice_id
    out_dir.mkdir(parents=True, exist_ok=True)
    key = None if dry_run else resolve_key()
    results = []
    for unit in plan["units"]:
        if only and unit["id"] != only:
            continue
        wav_path = out_dir / (unit["id"] + ".wav")
        receipt_path = out_dir / (unit["id"] + ".json")
        if wav_path.exists() and receipt_path.exists():
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            if receipt.get("targetTextSha256") == unit["targetTextSha256"]:
                receipt["reused"] = True
                results.append(receipt)
                continue
        if dry_run:
            results.append({"id": unit["id"], "dryRun": True, "body": build_body(plan, unit)})
            continue
        out = synthesize(key, plan, unit)
        wav_path.write_bytes(out["wav"])
        receipt = {
            "id": unit["id"],
            "locale": unit["locale"],
            "provider": plan["provider"],
            "modelId": plan["modelId"],
            "voiceId": plan["voiceId"],
            "seed": plan["seed"],
            "variant": unit.get("variant"),
            "targetTextSha256": unit["targetTextSha256"],
            "audioSha256": hashlib.sha256(out["wav"]).hexdigest(),
            "bytes": len(out["wav"]),
            "wallSeconds": out["wallSeconds"],
            "requestId": out["requestId"],
            "characterCost": out["characterCost"],
            "audioSeconds": probe_duration(wav_path),
            "characters": len(unit["text"]),
            "productionEligible": False,
            "humanApproval": False,
        }
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=1), encoding="utf-8")
        results.append(receipt)
    manifest = {
        "schemaVersion": "layer3-elevenlabs-poc-run-v1",
        "plan": str(plan_path),
        "voiceId": plan["voiceId"],
        "modelId": plan["modelId"],
        "units": results,
        "productionEligible": False,
        "humanApproval": False,
    }
    (out_dir / "run-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ElevenLabs v4 Layer 3 POC")
    ap.add_argument("--plan", default=str(Path(__file__).with_name("plan.json")))
    ap.add_argument("--out", required=True)
    ap.add_argument("--unit")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--voice-id")
    args = ap.parse_args(argv)
    try:
        manifest = run(Path(args.plan), Path(args.out), args.unit, args.dry_run, args.voice_id)
    except PocError as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(manifest, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())