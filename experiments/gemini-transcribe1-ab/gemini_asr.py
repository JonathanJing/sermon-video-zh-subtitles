#!/usr/bin/env python3
"""Transcribe one audio file with Gemini Transcribe 1 and keep its word times.

The model is a Google Audio model reached through the Gemini API. A single
GenerateContent call takes the whole recording through the Files API and returns
forced-aligned word timestamps (AudioTranscriptionConfig.wordTimestamp). This
script only runs the paid request and records the raw response; scoring lives in
score_gemini.py and three_way_gemini.py.

The API key is read from an existing env file and never written to any output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

BASE = "https://generativelanguage.googleapis.com"
UPLOAD_URL = BASE + "/upload/v1beta/files"
MODEL = "gemini-transcribe-1"
OFFSET_RE = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?([0-9.]+)s$")


def read_key(env_file: Path | None) -> str:
    if env_file and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("GOOGLE_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
            if line.startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
        if os.environ.get(name):
            return os.environ[name]
    raise SystemExit("GOOGLE_API_KEY or GEMINI_API_KEY not found")


def seconds(value) -> float:
    """Parse a model offset such as '11.080s' or '1m2.5s'."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    match = OFFSET_RE.match(text)
    if not match:
        return float(text.rstrip("s"))
    hours, minutes, secs = match.groups()
    return (int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(secs))


def transcription_config(language_codes: str) -> dict:
    config = {"wordTimestamp": True}
    codes = [code.strip() for code in (language_codes or "").split(",") if code.strip()]
    if codes:
        config["languageCodes"] = codes
    return config


def mime_for(path: Path) -> str:
    return {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
            ".flac": "audio/flac", ".ogg": "audio/ogg"}.get(path.suffix.lower(), "audio/wav")


def audio_seconds(path: Path) -> float:
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / float(handle.getframerate())
    import subprocess
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def request_json(url: str, key: str, payload: dict | None = None, timeout: float = 120,
                 method: str | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"x-goog-api-key": key}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers,
                                     method=method or ("POST" if data else "GET"))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def upload(path: Path, key: str, timeout: float) -> dict:
    data = path.read_bytes()
    mime = mime_for(path)
    headers = {
        "x-goog-api-key": key,
        "X-Goog-Upload-Protocol": "raw",
        "X-Goog-Upload-Operation": "upload",
        "X-Goog-Upload-Header-Content-Type": mime,
        "X-Goog-Upload-Header-Content-Length": str(len(data)),
        "X-Goog-Upload-File-Name": path.name,
        "Content-Type": mime,
    }
    request = urllib.request.Request(UPLOAD_URL, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def wait_active(name: str, key: str, timeout: float, poll: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while True:
        info = request_json(f"{BASE}/v1beta/{name}", key, timeout=60)
        state = info.get("state")
        if state == "ACTIVE":
            return info
        if state == "FAILED":
            raise RuntimeError(f"file processing failed: {info}")
        if time.time() > deadline:
            raise TimeoutError(f"file {name} still {state} after {timeout}s")
        time.sleep(poll)


def parse_parts(response: dict) -> tuple[list[dict], list[str], str | None]:
    candidates = response.get("candidates") or []
    if not candidates:
        return [], [], None
    candidate = candidates[0]
    spans, languages = [], []
    for part in (candidate.get("content") or {}).get("parts") or []:
        transcript = part.get("audioTranscription") or part.get("audio_transcription") or {}
        words = []
        for word in transcript.get("words") or []:
            text = word.get("word") or word.get("text") or ""
            if not text.strip():
                continue
            words.append({"text": text,
                          "start": round(seconds(word.get("startOffset", word.get("start_offset", 0))), 3),
                          "end": round(seconds(word.get("endOffset", word.get("end_offset", 0))), 3)})
        language = transcript.get("languageCode") or transcript.get("language_code")
        if language and language not in languages:
            languages.append(language)
        text = part.get("text") or transcript.get("text") or ""
        if words or text.strip():
            spans.append({"text": text.strip(), "languageCode": language, "words": words})
    return spans, languages, candidate.get("finishReason")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--language-codes", default="",
                        help="comma-separated BCP-47 hints; empty means auto-detect")
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--retries", type=int, default=2)
    args = parser.parse_args()

    key = read_key(args.env_file)
    payload_bytes = args.audio.read_bytes()
    digest = hashlib.sha256(payload_bytes).hexdigest()
    duration = audio_seconds(args.audio)
    print(f"audio {args.audio} {duration:.3f}s {len(payload_bytes)} bytes sha256 {digest[:16]}…", flush=True)

    started = time.time()
    uploaded = upload(args.audio, key, args.timeout)
    file_info = uploaded.get("file", uploaded)
    name = file_info["name"]
    print(f"uploaded {name} state={file_info.get('state')}", flush=True)
    active = wait_active(name, key, args.timeout)
    upload_seconds = time.time() - started
    print(f"file active in {upload_seconds:.1f}s uri={active.get('uri')}", flush=True)

    payload = {
        "contents": [{"role": "user", "parts": [{"fileData": {"mimeType": mime_for(args.audio),
                                                              "fileUri": active["uri"]}}]}],
        "generationConfig": {"temperature": args.temperature,
                             "audioTranscriptionConfig": transcription_config(args.language_codes)},
    }
    url = f"{BASE}/v1beta/models/{args.model}:generateContent"
    attempt = 0
    while True:
        attempt += 1
        try:
            response = request_json(url, key, payload, timeout=args.timeout)
            break
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors="replace")
            if error.code in (429, 500, 502, 503, 504) and attempt <= args.retries:
                print(f"retry {attempt} after HTTP {error.code}: {body[:200]}", flush=True)
                time.sleep(10 * attempt)
                continue
            raise SystemExit(f"HTTP {error.code}: {body[:1000]}")
    elapsed = time.time() - started

    spans, languages, finish = parse_parts(response)
    words = sum(len(span["words"]) for span in spans)
    usage = response.get("usageMetadata") or {}
    result = {
        "schemaVersion": "gemini-transcribe1-ab-asr-v1",
        "model": args.model,
        "request": {"endpoint": url, "temperature": args.temperature,
                    "audioTranscriptionConfig": transcription_config(args.language_codes),
                    "promptParts": "audio only (no text prompt)",
                    "fileUri": active["uri"], "fileName": name},
        "audio": {"path": str(args.audio), "seconds": round(duration, 3),
                  "bytes": len(payload_bytes), "sha256": digest},
        "requestedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "uploadSeconds": round(upload_seconds, 2),
        "elapsedSeconds": round(elapsed, 2),
        "rtfx": round(duration / elapsed, 2) if elapsed else None,
        "finishReason": finish,
        "languages": languages,
        "usage": usage,
        "parts": len(spans),
        "words": words,
        "spans": spans,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    raw = args.out.with_suffix(".raw.json")
    raw.write_text(json.dumps(response, ensure_ascii=False), encoding="utf-8")
    transcript = args.out.with_suffix(".txt")
    transcript.write_text(" ".join(span["text"] for span in spans if span["text"]).strip() + "\n", encoding="utf-8")
    print(json.dumps({"elapsedSeconds": result["elapsedSeconds"], "rtfx": result["rtfx"],
                      "parts": len(spans), "words": words, "languages": languages,
                      "finishReason": finish, "usage": usage}, ensure_ascii=False), flush=True)
    print(f"wrote {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
