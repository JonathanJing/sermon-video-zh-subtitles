"""One paid Gemini transcription per frozen source. All artifacts here are private.

The project lock covers uploads, paid dispatch and recovery. The provider has no
idempotency contract for generateContent. A lost response therefore blocks
further paid dispatch on this project, including after the ISO week changes.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import date, datetime
import fcntl
import hashlib
from importlib import resources
import json
import math
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
import wave
from zoneinfo import ZoneInfo

from ..storage.files import _digest, _persist, _read, utc_now

MODEL = "gemini-transcribe-1"
BASE = "https://generativelanguage.googleapis.com"
MODEL_PATH = f"/v1beta/models/{MODEL}"
# Standard tier per million tokens. Reserve the full model input and output
# limits, not the average observed cost of a sermon or a client-side guess.
INPUT_LIMIT, OUTPUT_LIMIT = 1_048_576, 262_144
RESERVE = (5 * INPUT_LIMIT + 30 * OUTPUT_LIMIT) // 4  # micro USD
_PENDING = {"dispatching", "unknown", "unpriced"}


class GeminiError(RuntimeError):
    def __init__(self, kind: str, message: str):
        self.kind = kind
        super().__init__(message)


def _check(ok, message, kind="config"):
    if not ok:
        raise GeminiError(kind, message)


def _alias(value):
    _check(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][\w.-]{0,63}", value, re.ASCII),
           "Gemini needs non-secret project, credential version and authorization aliases")
    return value


def _file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _evidence(path):
    try:
        value = _read(path)
    except (ValueError, OSError):
        raise GeminiError("identity", "Cannot verify previous Gemini evidence") from None
    _check(isinstance(value, dict), "Invalid Gemini evidence", "identity")
    return value


def _week():
    return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%G-W%V")


def _load_key(path):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError, AttributeError):
        raise GeminiError("config", "Cannot read the configured geminiEnvFile") from None
    values = [line.split("=", 1)[1].strip().strip("'\"") for line in lines
              if re.match(r"^\s*(?:export\s+)?GOOGLE_API_KEY\s*=", line)]
    _check(len(values) == 1 and re.fullmatch(r"[\w.-]+", values[0], re.ASCII),
           "Expected exactly one GOOGLE_API_KEY in geminiEnvFile")
    return values[0]


def _intent(wav: Path, source: dict, settings: dict) -> dict:
    _check(isinstance(settings, dict) and settings.get("uploadAuthorized") is True
           and settings.get("paidTranscriptionAuthorized") is True,
           "Google upload and transcription require explicit authorization")
    aliases = {name: _alias(settings.get(name)) for name in ("projectAlias", "credentialVersion", "authorizationId")}
    caps = {}
    for field in ("perRequestCapUsd", "weeklyCapUsd"):
        amount = settings.get(field)
        _check(type(amount) in (int, float) and math.isfinite(amount) and amount > 0, "Invalid Google budget cap")
        caps[field] = amount
    codes = settings.get("languageCodes", ["en-US"])
    _check(isinstance(codes, list) and all(isinstance(c, str) and re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]+)*", c)
                                           for c in codes), "Invalid Gemini languageCodes")
    vocab = settings.get("customVocabulary", [])
    _check(isinstance(vocab, list) and all(isinstance(v, str) and v.strip() for v in vocab), "Invalid vocabulary")
    vocab = sorted({v.strip() for v in vocab})
    _check(len(vocab) <= 1000, "Gemini supports at most 1000 vocabulary phrases")
    config = {"mode": "VERBATIM", "languageCodes": codes, "wordTimestamp": True, "diarization": False}
    if vocab:
        config["customVocabulary"] = vocab
    _check(isinstance(source, dict) and set(source) == {"sourceId", "sourceUrlHash", "mediaSha256", "date",
                                                         "windowStart", "windowEnd"}
           and isinstance(source["sourceId"], str) and source["sourceId"].strip()
           and all(isinstance(source[k], str) and re.fullmatch(r"[0-9a-f]{64}", source[k])
                   for k in ("mediaSha256", "sourceUrlHash")), "Incomplete Gemini source identity")
    try:
        date.fromisoformat(source["date"])
        with wave.open(str(wav), "rb") as audio:
            frames = audio.getnframes()
            _check((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 16000)
                   and 0 < frames <= 8 * 3600 * 16000 and wav.stat().st_size <= 2_000_000_000,
                   "Gemini requires up to 8 hours of 16 kHz mono PCM16")
            audio.setpos(frames - 1)
            _check(len(audio.readframes(1)) == 2, "Truncated Gemini WAV")
    except (ValueError, TypeError, wave.Error, EOFError, OSError):
        raise GeminiError("config", "Invalid Gemini source date or WAV") from None
    start, end = source["windowStart"], source["windowEnd"]
    _check(all(type(v) in (int, float) and math.isfinite(v) for v in (start, end))
           and 0 <= start < end and abs((end - start) - frames / 16000) <= 0.05,
           "Gemini upload does not match the source window", "identity")
    identity = {"schemaVersion": "gemini-transcribe-request-v1", **aliases, **caps, "source": source,
                "audioSha256": _file_sha(wav), "frames": frames,
                "implementationSha256": _file_sha(resources.files(__package__) / "gemini_transport.py"),
                "request": {"model": MODEL, "endpoint": MODEL_PATH + ":generateContent", "mimeType": "audio/wav",
                            "temperature": 0, "audioTranscriptionConfig": config, "vocabularySha256": _digest(vocab)}}
    return {**identity, "requestSha256": _digest(identity)}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # never forward the API key or body to another host


def _http(method, path, key, *, data=None, headers=None):
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={
        "x-goog-api-key": key, "Content-Type": "application/json", **(headers or {})})
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=1800 if data is not None else 60) as response:
        return json.loads(response.read() or b"{}")


def _active(name, file, key, audio_sha):
    deadline = time.monotonic() + 300
    while file.get("state") != "ACTIVE":
        _check(file.get("state") != "FAILED" and time.monotonic() < deadline, "Google WAV not active", "process")
        time.sleep(2)
        file = _http("GET", "/v1beta/" + name, key)
    uri = f"{BASE}/v1beta/{name}"
    # Files exposes a bytes field. Accept the binary digest and its ASCII
    # hex representation, each encoded as a JSON base64 bytes value.
    hashes = [base64.b64encode(value).decode() for value in (bytes.fromhex(audio_sha), audio_sha.encode())]
    _check(file.get("uri") == uri and ("sha256Hash" not in file or file["sha256Hash"] in hashes),
           "Google upload identity mismatch", "identity")
    return uri


def _usage(response):
    usage = response.get("usageMetadata") or {}
    if not isinstance(usage, dict):
        return {}, None
    keys = ("promptTokenCount", "candidatesTokenCount", "totalTokenCount")
    counts = {k: usage[k] for k in keys if type(usage.get(k)) is int and usage[k] >= 0}
    details = usage.get("promptTokensDetails")
    if isinstance(details, list):
        counts["promptTokensDetails"] = [
            {"modality": d["modality"], "tokenCount": d["tokenCount"]} for d in details
            if isinstance(d, dict) and d.get("modality") in ("AUDIO", "TEXT")
            and type(d.get("tokenCount")) is int and d["tokenCount"] >= 0]
    inputs, outputs = (counts.get(k, 0) for k in keys[:2])
    if not (0 < inputs <= INPUT_LIMIT and 0 < outputs <= OUTPUT_LIMIT
            and counts.get("totalTokenCount", inputs + outputs) == inputs + outputs):
        return counts, None
    # All prompt tokens are reserved at the audio rate, including the API's
    # single framing token on an audio-only request. This is not an invoice.
    return counts, (5 * inputs + 30 * outputs + 3) // 4


@contextmanager
def _locked(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / ".gemini.lock").open("a+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _ledger(path):
    if not path.exists():
        return {"schemaVersion": "gemini-project-budget-v1", "entries": []}
    ledger = _evidence(path)
    _check(ledger.get("schemaVersion") == "gemini-project-budget-v1" and isinstance(ledger.get("entries"), list)
           and all(isinstance(e, dict) and e.get("state") in _PENDING | {"released", "settled", "charged"}
                   and re.fullmatch(r"[0-9a-f]{64}", str(e.get("requestSha256")))
                   and re.fullmatch(r"\d{4}-W\d{2}", str(e.get("week"))) and e.get("requestedAt")
                   and type(e.get("costMicrousd")) is int and e["costMicrousd"] >= 0 for e in ledger["entries"]),
           "Invalid Google project ledger", "identity")
    return ledger


def reconcile(*, budget_dir: Path, project_alias: str, request_sha256: str, charged: bool) -> None:
    """An operator reconciles the exact unknown request. A charged loss is never retried."""
    directory = budget_dir / "google" / _alias(project_alias)
    with _locked(directory):
        path = directory / "ledger.json"
        ledger = _ledger(path)
        matches = [e for e in ledger["entries"] if e["requestSha256"] == request_sha256 and e["state"] in _PENDING]
        _check(len(matches) == 1 and type(charged) is bool, "No unique pending Gemini request", "identity")
        entry = matches[0]
        cache = directory / (request_sha256 + ".json")
        _check(entry["state"] == "unpriced" or not cache.exists(), "Recover the persisted response first", "identity")
        entry.update(state="settled" if entry["state"] == "unpriced" else "charged" if charged else "released",
                     costMicrousd=entry["costMicrousd"] if charged else 0, reconciledAt=utc_now(), charged=charged)
        _persist(path, ledger)


def _finish(out, intent, cached, entry, path, ledger):
    """Recover a crash after the response was committed, without calling the model again."""
    saved = _evidence(cached)
    response = saved.get("response")
    _check(saved.get("requestSha256") == intent["requestSha256"] and isinstance(response, dict)
           and saved.get("digest") == _digest(response)
           and entry.get("digest", saved["digest"]) == saved["digest"], "Invalid Gemini response binding", "identity")
    raw = out / "gemini.raw.json"
    if not raw.exists():
        _persist(raw, response)
    response_sha = _file_sha(raw)
    _check(_digest(_evidence(raw)) == saved["digest"] and entry.get("responseSha256", response_sha) == response_sha,
           "Gemini raw response changed", "identity")
    usage, estimate = _usage(response)
    if entry["state"] == "dispatching":
        entry.update(state="unpriced" if estimate is None else "settled", digest=saved["digest"],
                     responseSha256=response_sha, costMicrousd=RESERVE if estimate is None else estimate,
                     settledAt=utc_now())
        _persist(path, ledger)
    receipt = {**intent, "schemaVersion": "gemini-transcribe-receipt-v1", "model": MODEL,
               "modelVersion": response.get("modelVersion"), "responseSha256": response_sha,
               "usage": usage, "estimatedCostMicrousd": estimate, "invoiceVerified": False,
               "cleanup": entry.get("cleanup", "expiry_pending"), "requestedAt": entry["requestedAt"]}
    target = out / "gemini.receipt.json"
    if target.exists():
        _check(_evidence(target) == receipt, "Gemini receipt changed", "identity")
    else:
        _persist(target, receipt)
    candidates = response.get("candidates")
    _check(receipt["modelVersion"] == MODEL and isinstance(candidates, list) and len(candidates) == 1
           and isinstance(candidates[0], dict) and candidates[0].get("finishReason") == "STOP",
           "Gemini did not return a complete candidate", "process")
    return receipt


def _dispatch(wav, key, intent, ledger, path, cached):
    config = intent["request"]
    name = entry = None
    try:
        meta = _http("GET", MODEL_PATH, key)
        _check(meta.get("name") == "models/" + MODEL and meta.get("version") == MODEL
               and "generateContent" in meta.get("supportedGenerationMethods", [])
               and meta.get("inputTokenLimit", INPUT_LIMIT) <= INPUT_LIMIT
               and meta.get("outputTokenLimit", OUTPUT_LIMIT) <= OUTPUT_LIMIT,
               "Gemini model metadata differs from the frozen limits", "config")
        with wav.open("rb") as stream:
            size = str(wav.stat().st_size)
            uploaded = _http("POST", "/upload/v1beta/files", key, data=stream, headers={
                "Content-Type": "audio/wav", "Content-Length": size, "X-Goog-Upload-Protocol": "raw",
                "X-Goog-Upload-Operation": "upload", "X-Goog-Upload-Header-Content-Type": "audio/wav",
                "X-Goog-Upload-Header-Content-Length": size, "X-Goog-Upload-File-Name": "source.wav"})
        file = uploaded.get("file", uploaded)
        _check(re.fullmatch(r"files/[\w-]+", file.get("name", "")), "Invalid uploaded Google resource", "process")
        name = file["name"]
        uri = _active(name, file, key, intent["audioSha256"])
        _check(_file_sha(wav) == intent["audioSha256"], "WAV changed during Google upload", "identity")
        payload = {"contents": [{"role": "user", "parts": [{"fileData": {"mimeType": "audio/wav", "fileUri": uri}}]}],
                   "generationConfig": {k: config[k] for k in ("temperature", "audioTranscriptionConfig")}}
        body = json.dumps(payload, allow_nan=False).encode()
        week = _week()
        _check_budget(intent, ledger, week)
        entry = {"requestSha256": intent["requestSha256"], "requestedAt": utc_now(), "state": "dispatching",
                 "costMicrousd": RESERVE, "week": week}
        ledger["entries"].append(entry)
        _persist(path, ledger)
        try:
            response = _http("POST", config["endpoint"], key, data=body)
        except urllib.error.HTTPError as exc:
            if exc.code in {400, 401, 403, 404, 413, 429}:
                entry.update(state="released", costMicrousd=0, httpStatus=exc.code)
                raise GeminiError("process", f"Google rejected the request (HTTP {exc.code})") from None
            raise
        _persist(cached, {"requestSha256": intent["requestSha256"], "digest": _digest(response), "response": response})
    except GeminiError:
        raise
    except Exception:
        if entry is None:
            raise GeminiError("process", "Google preflight or upload failed before transcription") from None
        if not cached.exists():
            entry["state"] = "unknown"
        raise GeminiError("unknown_outcome", "Gemini dispatch interrupted. Check the project ledger.") from None
    finally:
        if name:
            try:
                _http("DELETE", "/v1beta/" + name, key)
                cleanup = "deleted"
            except Exception:
                cleanup = "expiry_pending"
            if entry:
                entry["cleanup"] = cleanup
                _persist(path, ledger)


def _check_budget(intent, ledger, week):
    _check(not any(e["state"] in _PENDING for e in ledger["entries"]),
           "Previous Gemini call still needs reconciliation", "unknown_outcome")
    committed = sum(e["costMicrousd"] for e in ledger["entries"] if e["week"] == week)
    _check(RESERVE <= int(intent["perRequestCapUsd"] * 1e6)
           and committed + RESERVE <= int(intent["weeklyCapUsd"] * 1e6),
           "Google request or weekly cap exceeded", "budget")


def transcribe(*, wav: Path, out: Path, budget_dir: Path, source: dict, settings: dict, env_file: Path) -> dict:
    """Transcribe or recover exactly this request, without consulting ambient credentials."""
    intent = _intent(wav, source, settings)
    directory = budget_dir / "google" / intent["projectAlias"]
    request_id = intent["requestSha256"]
    with _locked(out), _locked(directory):
        request = out / "gemini.request.json"
        if request.exists():
            _check(_evidence(request) == intent, "Gemini request identity changed", "identity")
        else:
            _persist(request, intent)
        path = directory / "ledger.json"
        ledger = _ledger(path)
        cached = directory / (request_id + ".json")
        entry = next((e for e in reversed(ledger["entries"]) if e["requestSha256"] == request_id
                      and e["state"] != "released"), None)
        if cached.exists():
            _check(entry and entry["state"] in ("dispatching", "settled", "unpriced"),
                   "Unbound Gemini response", "identity")
            return _finish(out, intent, cached, entry, path, ledger)
        if entry:
            _check(entry["state"] not in _PENDING, "Gemini outcome needs reconciliation", "unknown_outcome")
            raise GeminiError("identity", "Missing Gemini response for a previously charged request")
        _check(not any((out / f"gemini.{suffix}.json").exists() for suffix in ("receipt", "raw")),
               "Unbound previous Gemini results", "identity")
        _check_budget(intent, ledger, _week())
        _dispatch(wav, _load_key(env_file), intent, ledger, path, cached)
        return _finish(out, intent, cached, ledger["entries"][-1], path, ledger)
