"""Bounded correction to the standard speech estimate, validated on a separate track."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from statistics import mean, median

from build_speech import DEFAULTS


SCHEMA = "sentence-first-speech-timing-v1"
MEASUREMENT = "raw-pcm16-edge-trim-v1"
MARGIN_SECONDS = 0.5
MAX_ESTIMATE_SECONDS = 45
MIN_TRAIN_TRACKS = 2
MIN_ROWS_PER_TRAIN_TRACK = 20
MIN_TRAIN_ROWS = 80
MIN_HOLDOUT_ROWS = 40
MIN_FACTOR, MAX_FACTOR = 0.80, 1.25


@dataclass(frozen=True)
class Observation:
    input_sha: str
    wav_sha: str
    estimate: float
    actual: float
    budget: float


def standard_estimate(row: dict, locale: str) -> float | None:
    """Custom reading rates and prompted deliveries do not share this calibration."""
    _, pattern, rate = DEFAULTS[locale]
    spoken = row.get("spokenText", "")
    if row.get("hint") or not isinstance(spoken, str):
        return None
    estimate = round(len(re.findall(pattern, spoken.lower())) / rate, 2)
    return estimate if 0 < estimate <= MAX_ESTIMATE_SECONDS and row.get("estimatedSeconds") == estimate else None


def adjusted(estimate: float, model: dict) -> float:
    if not model:
        return estimate
    low, high = model["estimateRangeSeconds"]
    return round(estimate * model["factor"], 3) if low <= estimate <= high else estimate


def _summarize(rows: list[Observation], estimates: list[float]) -> tuple[dict, set[str]]:
    over_budget = {row.input_sha for row in rows if row.actual - row.budget > MARGIN_SECONDS}
    selected = {row.input_sha for row, estimate in zip(rows, estimates, strict=True)
                if estimate - row.budget > MARGIN_SECONDS}
    missed = over_budget - selected
    errors = [abs(estimate - row.actual) for row, estimate in zip(rows, estimates, strict=True)]
    return {"maeSeconds": round(mean(errors), 4), "missed": len(missed),
            "extra": len(selected - over_budget), "selected": len(selected)}, missed


def fit(tracks: list[list[Observation]]) -> dict:
    """Reserve the latest eligible track and deduplicate spoken inputs across tracks."""
    if not tracks:
        return {"method": "default", "reason": "insufficient_verified_tracks"}
    holdout = list({row.input_sha: row for row in tracks[0]}.values())
    seen = {row.input_sha for row in holdout}
    training, training_tracks = [], 0
    for track in tracks[1:]:
        distinct = {row.input_sha: row for row in track if row.input_sha not in seen}
        if len(distinct) >= MIN_ROWS_PER_TRAIN_TRACK:
            training.extend(distinct.values())
            seen.update(distinct)
            training_tracks += 1
    validated = {"trainingRows": len(training), "trainingTracks": training_tracks, "holdoutRows": len(holdout),
                 "marginSeconds": MARGIN_SECONDS}
    result = {"method": "default", "reason": "insufficient_verified_tracks", "validation": validated}
    if training_tracks < MIN_TRAIN_TRACKS or len(training) < MIN_TRAIN_ROWS or len(holdout) < MIN_HOLDOUT_ROWS:
        return result

    factor = round(median(row.actual / row.estimate for row in training), 4)
    if not MIN_FACTOR <= factor <= MAX_FACTOR:
        return {**result, "reason": "factor_outside_support"}
    support = sorted(row.estimate for row in training)
    edge = len(support) // 20
    model = {"factor": factor, "estimateRangeSeconds": [support[edge], support[-1 - edge]]}
    baseline, baseline_missed = _summarize(holdout, [row.estimate for row in holdout])
    candidate, candidate_missed = _summarize(holdout, [adjusted(row.estimate, model) for row in holdout])
    validated.update(baseline=baseline, candidate=candidate)
    gain = baseline["maeSeconds"] - candidate["maeSeconds"]
    if (candidate_missed - baseline_missed or candidate["extra"] + candidate["missed"] > baseline["extra"] + baseline["missed"]
            or gain < max(0.05, 0.10 * baseline["maeSeconds"])):
        return {**result, "reason": "holdout_not_improved"}
    return {"method": "scale", "model": model, "validation": validated}


def read_profile(path: Path, locale: str, *, expected_sha: str | None = None) -> tuple[dict, str]:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha is not None and digest != expected_sha:
        raise ValueError("frozen speech timing profile SHA-256 differs")
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("schemaVersion") != SCHEMA or data.get("locale") != locale
            or data.get("measurement") != MEASUREMENT or data.get("method") not in ("default", "scale")):
        raise ValueError("speech timing profile does not match this locale or calibration version")
    identity = data.get("renderIdentity")
    if not isinstance(identity, dict):
        raise ValueError("speech timing profile is missing its render identity")
    if data["method"] == "scale":
        model = data.get("model") or {}
        interval, factor = model.get("estimateRangeSeconds"), model.get("factor")
        if (identity.get("backend") != "mlx" or not identity.get("speakerKey")
                or not isinstance(factor, (float, int)) or not MIN_FACTOR <= factor <= MAX_FACTOR
                or not isinstance(interval, list) or len(interval) != 2
                or any(not isinstance(x, (float, int)) for x in interval)
                or not 0 < interval[0] <= interval[1] <= MAX_ESTIMATE_SECONDS):
            raise ValueError("speech timing profile model is outside its supported bounds")
    return data, digest
