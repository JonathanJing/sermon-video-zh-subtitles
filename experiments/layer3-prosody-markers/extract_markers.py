#!/usr/bin/env python3
"""Character-level prosody features and sparse markers (Stage 0 of the marker route).

Turns one authorised (wav, exact text) pair into per-character duration / pitch /
energy / shape / pause bins and a marker-annotated text stream. No model, no GPU:
this only prepares training text and lets us check coverage and distributions
before any fine-tuning is paid for.

The five dimensions are quantised with fixed global thresholds (see below); a
marker is emitted only when a character deviates from the speaker default, so an
unmarked text stream means "natural, no override".
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
PUA_BASE = 0xE000
PRE_DIMS = ("dur", "f0", "eng", "shape")
ALL_DIMS = PRE_DIMS + ("pause",)
BIN_COUNT = {"dur": 5, "f0": 5, "eng": 3, "shape": 3, "pause": 5}
DEFAULT_BIN = {"dur": 2, "f0": 2, "eng": 1, "shape": 1, "pause": 0}
THRESHOLDS = {
    "dur_ratio": [0.6, 0.9, 1.2, 1.6],
    "f0_semitones": [-3.0, -1.0, 1.0, 3.0],
    "eng_db": [-3.0, 3.0],
    "shape_semitone_per_sec": [-0.5, 0.5],
    "pause_seconds": [0.05, 0.18, 0.40, 1.00],
}
DECISIONS = {
    "dur": "duration ratio against the speaker median character length",
    "f0": "median F0 in semitones against the speaker median voice pitch",
    "eng": "character RMS in dB against the utterance median",
    "shape": "linear F0 slope inside the character, semitones per second",
    "pause": "silence after the character, b0 <0.05s / b1 <=0.18 / b2 <=0.40 / b3 <=1.0 / b4 longer",
}


def build_codes() -> dict:
    codes = {}
    offset = 0
    for dim in ALL_DIMS:
        for index in range(BIN_COUNT[dim]):
            codes[(dim, index)] = chr(PUA_BASE + offset)
            offset += 1
    return codes


CODES = build_codes()
CODE_TO_BIN = {char: key for key, char in CODES.items()}


def chars_of(text: str) -> list[str]:
    """Keep only CJK characters: punctuation, digits and latin never carry markers."""
    return CJK.findall(text)


def quantize(value: float, thresholds: list[float]) -> int:
    for index, edge in enumerate(thresholds):
        if value < edge:
            return index
    return len(thresholds)


def bins_for(features: list[dict], refs: dict) -> list[dict]:
    out = []
    for item in features:
        out.append(
            {
                "dur": quantize(item["durMs"] / refs["durMs"], THRESHOLDS["dur_ratio"]),
                "f0": None if item["f0St"] is None else quantize(item["f0St"], THRESHOLDS["f0_semitones"]),
                "eng": quantize(item["engDb"] - refs["engDb"], THRESHOLDS["eng_db"]),
                "shape": None if item["shapeStPerSec"] is None else quantize(item["shapeStPerSec"], THRESHOLDS["shape_semitone_per_sec"]),
                "pause": quantize(item["pauseAfterSec"], THRESHOLDS["pause_seconds"]),
            }
        )
    return out


def emit_markers(chars: list[str], bins: list[dict], dims=ALL_DIMS) -> str:
    if len(chars) != len(bins):
        raise ValueError("chars and bins differ in length")
    unknown = set(dims) - set(ALL_DIMS)
    if unknown:
        raise ValueError("unknown dims: %s" % sorted(unknown))
    pieces = []
    for char, row in zip(chars, bins):
        for dim in PRE_DIMS:
            if dim in dims and row[dim] is not None and row[dim] != DEFAULT_BIN[dim]:
                pieces.append(CODES[(dim, row[dim])])
        pieces.append(char)
        if "pause" in dims and row["pause"] != DEFAULT_BIN["pause"]:
            pieces.append(CODES[("pause", row["pause"])])
    return "".join(pieces)


def parse_markers(text: str) -> tuple[list[str], list[dict]]:
    """Inverse of emit_markers: returns characters and their (default-filled) bins."""
    chars, bins = [], []
    pending = {"dur": DEFAULT_BIN["dur"], "f0": DEFAULT_BIN["f0"], "eng": DEFAULT_BIN["eng"], "shape": DEFAULT_BIN["shape"]}
    for char in text:
        if char in CODE_TO_BIN:
            dim, index = CODE_TO_BIN[char]
            if dim == "pause":
                if not bins:
                    raise ValueError("pause marker before any character")
                bins[-1]["pause"] = index
            else:
                pending[dim] = index
            continue
        if not CJK.match(char):
            continue
        chars.append(char)
        bins.append({**pending, "pause": DEFAULT_BIN["pause"]})
        pending = {"dur": DEFAULT_BIN["dur"], "f0": DEFAULT_BIN["f0"], "eng": DEFAULT_BIN["eng"], "shape": DEFAULT_BIN["shape"]}
    return chars, bins


def _f0_track(audio: np.ndarray, sr: int):
    import librosa

    f0, _, _ = librosa.pyin(audio, fmin=70, fmax=400, sr=sr, frame_length=1024)
    times = librosa.times_like(f0, sr=sr)
    return f0, times


def extract_features(wav: Path, chars: list[str], aligner) -> list[dict]:
    import librosa
    import soundfile as sf

    aligned = aligner.infer(str(wav), " ".join(chars), "zh")
    if len(aligned) != len(chars):
        raise ValueError("aligner returned %d words for %d characters" % (len(aligned), len(chars)))

    audio, sr = sf.read(str(wav), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=16000)
        sr = 16000
    f0, times = _f0_track(audio, sr)
    voiced = f0[~np.isnan(f0)]
    if voiced.size == 0:
        raise ValueError("no voiced frames")
    ref_f0 = float(np.median(voiced))

    rows = []
    for index, item in enumerate(aligned):
        start, end = float(item["start"]), float(item["end"])
        mask = (times >= start) & (times < end)
        chunk_f0 = f0[mask]
        chunk_f0 = chunk_f0[~np.isnan(chunk_f0)]
        seg = audio[int(start * sr):max(int(start * sr) + 1, int(end * sr))]
        eng_db = float(20 * np.log10(np.sqrt((seg ** 2).mean()) + 1e-9))
        if chunk_f0.size == 0:
            median_f0, st, slope = None, None, None
        else:
            median_f0 = float(np.median(chunk_f0))
            st = 12.0 * np.log2(median_f0 / ref_f0)
            if chunk_f0.size >= 2:
                slope = float(np.polyfit(times[mask][~np.isnan(f0[mask])], 12.0 * np.log2(chunk_f0 / ref_f0), 1)[0])
            else:
                slope = 0.0
        next_start = float(aligned[index + 1]["start"]) if index + 1 < len(aligned) else end
        rows.append(
            {
                "char": item["word"],
                "start": round(start, 3),
                "end": round(end, 3),
                "durMs": round((end - start) * 1000, 1),
                "f0Hz": None if median_f0 is None else round(median_f0, 1),
                "f0St": None if st is None else round(float(st), 2),
                "engDb": round(eng_db, 2),
                "shapeStPerSec": None if slope is None else round(slope, 2),
                "pauseAfterSec": round(max(0.0, next_start - end), 3),
            }
        )
    return rows


def speaker_refs(features: list[dict]) -> dict:
    """Utterance-level placeholders; production must use the speaker-wide medians."""
    return {
        "durMs": float(np.median([item["durMs"] for item in features])) or 1.0,
        "engDb": float(np.median([item["engDb"] for item in features])),
        "note": "utterance median used as placeholder for the speaker median",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--text", required=True)
    parser.add_argument("--aligner-repo", type=Path, required=True, help="WordVoice checkout holding mms_fa")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--dims", default="dur,pause", help="comma list of dur,f0,eng,shape,pause")
    args = parser.parse_args(argv)

    repo = args.aligner_repo.resolve()
    for path in (repo, repo / "xxh_tools"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    from get_timestamp_mmsfa import MMSFA_Aligner

    aligner = MMSFA_Aligner(model_path=str(repo / "checkpoints" / "mms_fa"), device="cpu")
    chars = chars_of(args.text)
    features = extract_features(args.wav, chars, aligner)
    refs = speaker_refs(features)
    bins = bins_for(features, refs)
    dims = tuple(part.strip() for part in args.dims.split(",") if part.strip())
    marked = emit_markers(chars, bins, dims)

    payload = {
        "wav": str(args.wav),
        "text": args.text,
        "chars": chars,
        "features": features,
        "refs": refs,
        "bins": bins,
        "dims": list(dims),
        "markedText": marked,
        "stats": {
            "chars": len(chars),
            "markers": sum(1 for char in marked if char in CODE_TO_BIN),
            "binHistogram": {
                dim: {
                    **{str(index): sum(1 for row in bins if row[dim] == index) for index in range(BIN_COUNT[dim])},
                    "unknown": sum(1 for row in bins if row[dim] is None),
                }
                for dim in dims
            },
        },
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("wrote %s (%d chars, %d markers)" % (args.out, len(chars), payload["stats"]["markers"]))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
