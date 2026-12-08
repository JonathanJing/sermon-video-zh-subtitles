#!/usr/bin/env python3
"""Shadow acoustic diagnostic: did the focus control actually move the three characters?

This is NOT a gate. It only reports whether the requested control is visible in the
signal (loudness / pitch of the focus characters relative to their neighbours), so a
human can spend listening time on the arms that are worth hearing. Emphasis itself
remains a listening judgement.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import focus_control as fc


def load_aligner(repo: Path):
    for path in (repo, repo / "CosyVoice", repo / "CosyVoice" / "third_party" / "Matcha-TTS", repo / "xxh_tools"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    from get_timestamp_mmsfa import MMSFA_Aligner

    return MMSFA_Aligner(model_path=str(repo / "checkpoints" / "mms_fa"), device="cpu")


def char_metrics(aligner, wav: Path, chars: list[str]) -> list[dict]:
    import librosa
    import numpy as np
    import soundfile as sf

    text = " ".join(chars)
    aligned = aligner.infer(str(wav), text, "zh")
    audio, sr = sf.read(str(wav), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    rms_all = float(np.sqrt((audio**2).mean())) + 1e-9
    rows = []
    for item in aligned:
        start = int(item["start"] * sr)
        end = min(len(audio), int(item["end"] * sr))
        if end <= start:
            continue
        chunk = audio[start:end]
        rms = float(np.sqrt((chunk**2).mean())) + 1e-9
        voiced = chunk[np.abs(chunk) > 0.01]
        f0 = float("nan")
        if voiced.size > sr // 20:
            try:
                f0_series, _, _ = librosa.pyin(
                    voiced, fmin=70, fmax=400, sr=sr, frame_length=1024
                )
                f0_series = f0_series[~np.isnan(f0_series)]
                if f0_series.size:
                    f0 = float(np.median(f0_series))
            except Exception:  # noqa: BLE001 - diagnostic only
                pass
        rows.append(
            {
                "char": item["word"],
                "start": round(float(item["start"]), 3),
                "end": round(float(item["end"]), 3),
                "db": round(20 * np.log10(rms / rms_all), 2),
                "f0": None if f0 != f0 else round(f0, 1),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--wordvoice-repo", type=Path, required=True)
    args = parser.parse_args(argv)

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    run_dir = args.run_dir.resolve()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    chars = fc.normalize_zh_chars(plan["binding"]["targetText"])
    start, end = plan["focus"]["charSpan"]
    focus = set(range(start, end + 1))
    neighbours = {start - 1, end + 1}

    aligner = load_aligner(args.wordvoice_repo.resolve())
    report = {"planSha256": manifest.get("planSha256"), "focusChars": chars[start:end + 1], "arms": {}}
    for arm in manifest["arms"]:
        rows = char_metrics(aligner, Path(arm["audioPath"]), chars)
        if not rows:
            report["arms"][arm["armId"]] = {"error": "alignment returned nothing"}
            continue
        focus_db = [row["db"] for index, row in enumerate(rows) if index in focus]
        neigh_db = [row["db"] for index, row in enumerate(rows) if index in neighbours]
        focus_f0 = [row["f0"] for index, row in enumerate(rows) if index in focus and row["f0"]]
        neigh_f0 = [row["f0"] for index, row in enumerate(rows) if index in neighbours and row["f0"]]
        report["arms"][arm["armId"]] = {
            "rows": rows,
            "focusMinusNeighbourDb": round(sum(focus_db) / len(focus_db) - sum(neigh_db) / len(neigh_db), 2)
            if neigh_db
            else None,
            "focusF0Hz": round(sum(focus_f0) / len(focus_f0), 1) if focus_f0 else None,
            "neighbourF0Hz": round(sum(neigh_f0) / len(neigh_f0), 1) if neigh_f0 else None,
        }
        print(
            "%-3s focus-neighbour %+.2f dB   F0 %s vs %s Hz"
            % (
                arm["armId"],
                report["arms"][arm["armId"]]["focusMinusNeighbourDb"] or 0.0,
                report["arms"][arm["armId"]]["focusF0Hz"],
                report["arms"][arm["armId"]]["neighbourF0Hz"],
            )
        )
        print("    " + " ".join("%s:%.1f" % (row["char"], row["db"]) for row in rows))

    out = run_dir / "focus-diagnostic.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
