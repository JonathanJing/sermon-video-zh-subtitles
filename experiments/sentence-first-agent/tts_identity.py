"""Shared model pins and on-disk evidence for the sentence-first TTS backends."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path


REGISTRY = Path(__file__).resolve().parents[2] / "config" / "speaker-voice-registry.json"

# Registry model.safetensors -> mlx-audio 0.6.10 conversion, affine 8-bit,
# group size 64. Both sides were hashed on 2026-12-08. A new conversion needs
# its own verified pin even when the speaker and source checkpoint are unchanged.
MLX_8BIT_SHA256 = {
    "75d28ce6022b3df3a72df3dd6dbc01e53f584d685770d60ea04b341920968c9a":
        "a5dc8be7874851406a357ba8b57cc5ed9bcc2e44345170ecca57623eb180bf28",
    "b480bc6ab05863ccf1971bb7d968d99b31f64c5570d21d9cb7d10d4c993953a9":
        "9bb89a3f6dbf4b944fa42020e09ebdb8098044428a8d39ed21aeed2aa5ee3a48",
    "3f722b17b8e204e60d376fc08ef631b9d55a6a1eb02c106d612bf12b5d855c8c":
        "b68223cae170a136559c5ac523450f6b2aa4bcf5f150e7d786e3311ab6ebe027",
    # doug_fields, converted locally on 2026-12-12 from the registered source checkpoint
    "010b54bc4a305a62292cb3eb37492f161957cdb66128a61843a1be268841c95b":
        "4d14fbe5259f20abeaa682fd703d54782ea79a9eeccb35e917368dc4ddc3a364",
}


def source_sha_for_speaker(speaker_key: str) -> str | None:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    return next((s["checkpoint"]["checkpointSha256"] for s in registry["speakers"]
                 if s["speakerKey"] == speaker_key), None)


def mlx_model_sha256(source_sha: str) -> str | None:
    return MLX_8BIT_SHA256.get(source_sha)


def mlx_checkpoint_name(source_sha: str) -> str | None:
    """Directory name of the pinned conversion, derived from the registered source hash."""
    if not mlx_model_sha256(source_sha):
        return None
    return f"checkpoint-{source_sha[:8]}-mlx8bit"


def mlx_generation_args(manifest: dict, speaker_key: str) -> list[str]:
    """Replay the original generation settings for one voice, including custom manual runs."""
    args = []
    speaker = manifest.get("speakers", {}).get(speaker_key)
    if speaker:
        args += ["--voice", speaker["voice"]]
    for field, flag in (("temperature", "--temperature"), ("repetitionPenalty", "--repetition-penalty"),
                        ("maxTokens", "--max-tokens"), ("streamingIntervalSeconds", "--streaming-interval")):
        if field in manifest:
            args += [flag, str(manifest[field])]
    return args


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def raw_wav(out: Path, sid: str) -> Path:
    """Trimming and then speed fitting may have replaced the playable take."""
    for folder in ("tts-raw-before-trim", "tts-before-speed"):
        original = out.parent / folder / f"{sid}.wav"
        if original.is_file():
            return original
    return out / f"{sid}.wav"


def restore_raw(run: Path) -> None:
    """Reset trimming and speed fitting before merging a repaired track."""
    for folder in ("tts-raw-before-trim", "tts-before-speed"):
        for backup in sorted((run / folder).glob("s*.wav")):
            target = run / "tts" / backup.name
            if folder == "tts-raw-before-trim":
                # Retire the later copy first so an interrupted restore cannot
                # overwrite the original with a trimmed take on retry.
                (run / "tts-before-speed" / backup.name).unlink(missing_ok=True)
            if target.is_file():
                backup.replace(target)
            else:
                backup.unlink()
    for name in ("speed-fit.json", "tts-silence-trim.json"):
        (run / name).unlink(missing_ok=True)


def mlx_talker_config(checkpoint: Path) -> dict:
    config = json.loads((checkpoint / "config.json").read_text(encoding="utf-8"))
    if config.get("quantization") != {"bits": 8, "group_size": 64, "mode": "affine"}:
        raise ValueError("expected an affine 8-bit MLX checkpoint with group size 64")
    return config["talker_config"]


@lru_cache(maxsize=16)
def _kickoff_sha256(path: Path, fingerprint: tuple[int, ...]) -> str:
    # A gate and its binding can be read repeatedly in one tick. The actual
    # renderer always hashes the weights again, independently of this cache.
    return file_sha256(path)


def find_mlx_checkpoint(folders: list[Path], source_sha: str) -> Path | None:
    """Only offer a conversion whose settings and actual weights match the registered pin."""
    expected = mlx_model_sha256(source_sha)
    if not expected:
        return None
    for folder in folders:
        for path in sorted(folder.glob("checkpoint-*-mlx8bit")):
            prefix = path.name.removeprefix("checkpoint-").removesuffix("-mlx8bit")
            if len(prefix) < 5 or not source_sha.startswith(prefix):
                continue
            try:
                mlx_talker_config(path)
                weights = path / "model.safetensors"
                stat = weights.stat()
                key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                if _kickoff_sha256(weights, key) == expected:
                    return path
            except (OSError, ValueError, KeyError, AttributeError):
                continue
    return None


def detect_backend(out: Path) -> str | None:
    """Resolve interrupted pre-migration runs from durable evidence, never from WAV names."""
    backends = set()
    if (out / "tts-mlx-manifest.json").is_file():
        backends.add("mlx")
    if (out / "tts-batches.jsonl").is_file():
        backends.add("torch")
    log = out / "tts-log.jsonl"
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if "batchSize" in entry:
                backends.add("torch")
            if "modelSha256" in entry:
                backends.add("mlx")
    if len(backends) > 1:
        raise ValueError(f"{out}: mixed Torch and MLX render evidence")
    if not backends and any(not p.name.endswith(".partial.wav") for p in out.glob("*.wav")):
        raise ValueError(f"{out}: existing WAVs have no renderer identity")
    return next(iter(backends), None)
