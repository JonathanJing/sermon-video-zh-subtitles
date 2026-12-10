"""Freeze weekly timing calibration from locally verifiable historical MLX takes."""
from __future__ import annotations

from array import array
import hashlib
import io
from itertools import islice
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterable
import wave

import tts_receive  # also exposes the existing standalone sentence-first modules
import speech_timing
from trim_tts_silence import THRESHOLD_RATIO, edge_bounds


PROFILE = "speech-timing-profile.json"
SAMPLE_RATE = 24000
MAX_WAV_SECONDS = 45
MAX_HISTORY = 5
MAX_ROWS_PER_TRACK = 160


def _duration(path: Path, entry: dict) -> float | None:
    max_bytes = 2 * SAMPLE_RATE * MAX_WAV_SECONDS + 4096
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes or hashlib.sha256(data).hexdigest() != entry["wavSha256"]:
        return None
    with wave.open(io.BytesIO(data), "rb") as wav:
        frames = wav.getnframes()
        if ((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, SAMPLE_RATE)
                or not 0 < frames <= SAMPLE_RATE * MAX_WAV_SECONDS or entry.get("frames", frames) != frames):
            return None
        pcm = array("h", wav.readframes(frames))
    if len(pcm) != frames:
        return None
    bounds = edge_bounds(pcm, SAMPLE_RATE, THRESHOLD_RATIO)
    if bounds is None:
        return None
    trimmed = (bounds[1] - bounds[0]) / SAMPLE_RATE
    original = frames / SAMPLE_RATE
    actual = original if trimmed >= original - 1e-3 else trimmed
    return round(actual, 4) if actual >= 0.1 else None


def _samples_from_track(run: Path, locale: str, profile: dict) -> tuple[dict, list[speech_timing.Observation]] | None:
    if run.is_symlink():
        return None
    manifest_path = tts_receive._file(run, Path("tts", tts_receive.MANIFEST))
    speech_path = tts_receive._file(run, Path("speech.jsonl"))
    if not (manifest_path.is_file() and speech_path.is_file()):
        return None
    digests = tts_receive.tts_identity.file_sha256
    snapshot = {"manifestSha256": digests(manifest_path), "speechSha256": digests(speech_path)}
    manifest = tts_receive._manifest(run, profile)  # strict v2 checker, no legacy migration or writes
    rows = tts_receive._rows(run)
    entries = manifest.get("sentences", {})
    if ("pending" in manifest or manifest.get("migratedFrom") or not manifest.get("finishedAt")
            or manifest.get("sentencesRendered") != len(rows) or entries.keys() != rows.keys()):
        return None
    expected_language = tts_receive.tts_mlx.lang_code(speech_timing.DEFAULTS[locale][0])
    if any(tts_receive.tts_mlx.lang_code(row["language"]) != expected_language for row in rows.values()):
        return None
    eligible = []
    seen_inputs = set()
    for sid, row in rows.items():
        entry = entries[sid]
        estimate = speech_timing.standard_estimate(row, locale)
        budget = row.get("budgetSeconds")
        if (entry.get("repairRound") is not None or estimate is None
                or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget <= 0):
            continue
        tts_receive._identity(entry, row, profile, None)
        if entry["inputSha256"] in seen_inputs:
            continue
        seen_inputs.add(entry["inputSha256"])
        eligible.append((sid, entry, estimate, budget))
    # Sample the full sentence order evenly before opening WAVs, keeping startup I/O bounded.
    count = min(len(eligible), MAX_ROWS_PER_TRACK)
    observations = []
    for index in range(count):
        sid, entry, estimate, budget = eligible[index * len(eligible) // count]
        try:
            actual = _duration(tts_receive._raw(run, sid), entry)
        except (OSError, ValueError, EOFError, wave.Error):
            continue
        if actual is not None:
            observations.append(speech_timing.Observation(entry["inputSha256"], entry["wavSha256"],
                                                           estimate, actual, budget))
    if snapshot != {"manifestSha256": digests(manifest_path), "speechSha256": digests(speech_path)}:
        return None
    samples = [[row.input_sha, row.wav_sha, row.estimate, row.actual, row.budget] for row in observations]
    snapshot["samplesSha256"] = hashlib.sha256(json.dumps(samples, separators=(",", ":")).encode()).hexdigest()
    snapshot["samples"] = len(samples)
    return snapshot, observations


def _identity(profile: dict) -> dict:
    identity = dict(profile)
    if identity.get("backend") == "mlx":
        identity.setdefault("mlx", tts_receive.PINS["mlx"])
        identity.setdefault("mlxAudio", tts_receive.PINS["mlx-audio"])
    return identity


def freeze_profile(run: Path, locale: str, profile: dict, history_runs: Iterable[Path]) -> tuple[Path, str]:
    """Use newest-first completed historical tracks; the first durable result always wins."""
    path = run / PROFILE
    identity = _identity(profile)
    if not path.exists():
        snapshots, tracks = [], []
        if identity.get("backend") == "mlx" and identity.get("modelSha256"):
            visited = {run.resolve()}
            for prior in islice(history_runs, MAX_HISTORY):
                resolved = prior.resolve()
                if resolved in visited:
                    continue
                visited.add(resolved)
                try:
                    result = _samples_from_track(prior, locale, identity)
                except (OSError, ValueError, KeyError, TypeError, AttributeError, wave.Error):
                    continue
                if result is not None and len(result[1]) >= speech_timing.MIN_ROWS_PER_TRAIN_TRACK:
                    snapshot, samples = result
                    snapshots.append(snapshot)
                    tracks.append(samples)
        data = {"schemaVersion": speech_timing.SCHEMA, "locale": locale, "renderIdentity": identity,
                "measurement": speech_timing.MEASUREMENT, "sources": snapshots, **speech_timing.fit(tracks)}
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=run, prefix=".speech-timing-") as handle:
            json.dump(data, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            try:
                os.link(handle.name, path)
            except FileExistsError:
                pass
            else:
                fd = os.open(run, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
    frozen, digest = speech_timing.read_profile(path, locale)
    if frozen["renderIdentity"] != identity:
        raise ValueError("frozen speech timing profile has a different render identity")
    return path, digest
