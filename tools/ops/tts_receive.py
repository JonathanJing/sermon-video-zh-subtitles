"""Verify MLX takes before retaining them for sync or receiving them from a remote job."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
from functools import wraps
import json
import os
from pathlib import Path
import shutil
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments" / "sentence-first-agent"))
from bootstrap_mlx_tts import PINS
import tts_identity
import tts_mlx


MANIFEST = tts_mlx.MANIFEST
LOG = "tts-log.jsonl"
BACKUPS = ("tts-raw-before-trim", "tts-before-speed")
TRANSACTION = ".tts-receive"


class ValidationError(ValueError):
    """The remote result or the local take conflicts with the requested identity."""


def _validate(function):
    @wraps(function)
    def checked(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ValidationError:
            raise
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, FileNotFoundError) as exc:
            raise ValidationError(f"incomplete or invalid MLX result: {exc}") from exc
    return checked


def _file(root: Path, relative: Path) -> Path:
    path = root / relative
    if relative.is_absolute() or ".." in relative.parts or any(
        (root / ancestor).is_symlink() for ancestor in (relative, *relative.parents)
    ):
        raise ValidationError(f"unsafe TTS artifact path: {relative}")
    if path.exists() and not path.is_file():
        raise ValidationError(f"expected a regular file: {path}")
    return path


def _rows(run: Path, ids: list[str] | None = None) -> dict:
    speech = tts_mlx.read_rows(_file(run, Path("speech.jsonl")))
    rows = {row["id"]: row for row in speech}
    if (not rows or len(rows) != len(speech)
            or any(not isinstance(sid, str) or not sid or Path(sid).name != sid or sid in (".", "..")
                   for sid in rows)
            or (ids is not None and (not ids or len(set(ids)) != len(ids) or not set(ids) <= rows.keys()))):
        raise ValidationError("expected unique sentence IDs selected from the local speech.jsonl")
    return rows


def _manifest(run: Path, profile: dict, *, local: bool = False) -> dict:
    path = _file(run, Path("tts", MANIFEST))
    if _file(run, Path("tts", "tts-batches.jsonl")).exists():
        raise ValidationError("cannot receive MLX audio into a Torch run")
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    expected = {key: profile[key] for key in
                ("seed", "temperature", "repetitionPenalty", "maxTokens", "streamingIntervalSeconds")}
    expected.update(mlx=profile.get("mlx", PINS["mlx"]), mlxAudio=profile.get("mlxAudio", PINS["mlx-audio"]),
                    sampleRate=24000)
    key = profile["speakerKey"]
    if profile["backend"] != "mlx" or not isinstance(manifest, dict):
        raise ValidationError("expected a weekly MLX manifest")
    if local:
        backend = tts_identity.detect_backend(run / "tts")
        if backend == "torch":
            raise ValidationError("cannot replace locally recorded Torch takes")
        if backend == "mlx" and (not path.exists() or manifest.get("schemaVersion") == "sentence-first-tts-mlx-v1"):
            manifest = tts_mlx.migrate_v1(run / "tts", manifest, tts_mlx.read_rows(run / "speech.jsonl"), expected)
    if not manifest and not path.exists():
        return {}
    expected["schemaVersion"] = tts_mlx.SCHEMA
    for name, value in expected.items():
        if manifest.get(name) != value:
            raise ValidationError(f"{path}: MLX setting {name} differs from the frozen profile")
    speakers = manifest.get("speakers")
    if not isinstance(speakers, dict) or set(speakers) != {key} or not isinstance(manifest.get("sentences"), dict):
        raise ValidationError(f"{path}: missing sentences or incorrect speaker")
    speaker = speakers[key]
    for field, value in (("sourceSha256", profile["sourceCheckpointSha256"]), ("modelSha256", profile["modelSha256"]),
                         ("voice", key), ("bits", 8)):
        if speaker.get(field) != value:
            raise ValidationError(f"{key}: speaker {field} differs from the frozen profile")
    return manifest


def _identity(entry: dict, row: dict, profile: dict, round_: str | None, *, current_input: bool = True) -> None:
    sid, speaker = row["id"], profile["speakerKey"]
    expected = {"speaker": speaker, "voice": speaker, "modelSha256": profile["modelSha256"],
                "seed": tts_mlx.stable_seed(profile["seed"], sid, round_), "repairRound": round_}
    if current_input:
        expected["inputSha256"] = tts_mlx.input_hash(row)
    if row["speaker"] != speaker or (row.get("voice") or speaker) != speaker:
        raise ValidationError(f"{sid}: speech speaker or voice differs from the frozen profile")
    for key, value in expected.items():
        if key not in entry or entry[key] != value:
            raise ValidationError(f"{sid}: {key} differs from the requested take")


def _raw(run: Path, sid: str) -> Path:
    for folder in (*BACKUPS, "tts"):
        wav = _file(run, Path(folder, f"{sid}.wav"))
        if wav.exists():
            return wav
    return wav


def _wav(path: Path, sha: str) -> None:
    if not path.is_file() or tts_identity.file_sha256(path) != sha:
        raise ValidationError(f"{path.name}: WAV missing or differs from manifest wavSha256")
    try:
        with wave.open(str(path), "rb") as wav:
            n = wav.getnframes()
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 24000) or not n:
                raise ValidationError(f"{path.name}: expected nonempty mono 16-bit 24 kHz WAV")
            while n:
                count = min(n, 65536)
                if len(wav.readframes(count)) != 2 * count:
                    raise ValidationError(f"{path.name}: incomplete WAV")
                n -= count
    except (wave.Error, EOFError) as exc:
        raise ValidationError(f"{path.name}: invalid WAV") from exc


def _logs(staged: Path, ids: list[str], partial: bool) -> dict:
    by_id = {sid: [] for sid in ids}
    with _file(staged, Path("tts", LOG)).open("rb") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeError):
                if partial and not line.endswith(b"\n"):  # worker died during the last append
                    break
                raise
            if "batchSize" in entry:
                raise ValidationError("unexpected Torch log in MLX transfer")
            if entry.get("id") in by_id:
                by_id[entry["id"]].append(entry)
    return by_id


def _rollback(run: Path, work: Path) -> None:
    marker = work / "committing.json"
    if marker.is_file():
        # Leave the original hard links intact until the full rollback has completed,
        # so a second interruption can replay it.
        for name, existed in json.loads(marker.read_text()).items():
            target = _file(run, Path(name))
            if existed:
                restore = work / "restore.tmp"
                restore.unlink(missing_ok=True)
                restore.hardlink_to(work / "previous" / name)
                restore.replace(target)
            else:
                target.unlink(missing_ok=True)
        marker.unlink()
    if work.exists():
        shutil.rmtree(work)


@contextmanager
def _locked(run: Path):
    # Receivers and local receipt checks share one inode even across worker retries.
    handle = os.open(run, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        work = run / TRANSACTION
        if work.is_symlink():
            raise ValidationError(f"invalid receive transaction: {work}")
        _rollback(run, work)
        yield work
    finally:
        os.close(handle)


def _commit(run: Path, work: Path, replacements: list[Path], stale: list[Path]) -> None:
    previous = {}
    for relative in [*replacements, *stale]:
        target = _file(run, relative)
        previous[str(relative)] = target.exists()
        if target.exists():
            backup = work / "previous" / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.hardlink_to(target)
    marker = work / "committing.json"
    draft = work / "intent.tmp"
    draft.write_text(json.dumps(previous))
    draft.replace(marker)
    (run / "tts").mkdir(exist_ok=True)
    for relative in replacements:
        (work / "new" / relative).replace(run / relative)
    for relative in stale:
        (run / relative).unlink(missing_ok=True)
    marker.unlink()


@_validate
def verified_ids(run: Path, profile: dict, ids: list[str], *, repair_round: str | None = None) -> list[str]:
    """Return locally committed requested takes, rechecking speech, settings and actual raw bytes."""
    with _locked(run):
        rows = _rows(run, ids)
        local = _manifest(run, profile, local=True)
        pending = (local.get("pending") or {}).get("id")
        verified = []
        for sid in ids:
            entry = local.get("sentences", {}).get(sid)
            if sid == pending or not entry or entry.get("repairRound") != repair_round:
                continue
            _identity(entry, rows[sid], profile, repair_round)
            if not _file(run, Path("tts", f"{sid}.wav")).is_file():
                raise ValidationError(f"{sid}: playable WAV missing")
            _wav(_raw(run, sid), entry.get("wavSha256"))
            verified.append(sid)
        return verified


@_validate
def keep_unchanged_takes(run: Path, profile: dict) -> bool:
    """Prepare a sync rerender from verified original WAVs and the rebuilt speech."""
    with _locked(run) as work:
        relative_manifest = Path("tts", MANIFEST)
        path = _file(run, relative_manifest)
        if not path.exists() or json.loads(path.read_text(encoding="utf-8")).get("schemaVersion") == "sentence-first-tts-mlx-v1":
            return False  # Legacy takes have no recorded speech hash.
        manifest = _manifest(run, profile)
        if "pending" in manifest:
            raise ValidationError("reconcile the uncommitted MLX take before rewriting the track")
        rows = _rows(run)
        entries = manifest["sentences"]
        if entries.keys() - rows.keys():
            raise ValidationError("rewritten speech dropped previously rendered sentence IDs")
        replacements, stale = [], []
        changed = False
        try:
            for sid, row in rows.items():
                relative = Path("tts", f"{sid}.wav")
                playable, original = _file(run, relative), _raw(run, sid)
                if sid not in entries:
                    if original.exists():
                        raise ValidationError(f"{sid}: existing WAV has no manifest entry")
                    continue
                entry = entries[sid]
                _identity(entry, row, profile, entry["repairRound"], current_input=False)
                if entry["repairRound"] is not None or entry.get("inputSha256") != tts_mlx.input_hash(row):
                    del entries[sid]
                    stale.append(relative)
                    changed = True
                else:
                    if not playable.is_file():
                        raise ValidationError(f"{sid}: playable WAV missing")
                    _wav(original, entry["wavSha256"])
                    if original != playable:
                        restored = work / "new" / relative
                        restored.parent.mkdir(parents=True, exist_ok=True)
                        restored.hardlink_to(original)
                        replacements.append(relative)
                for folder in BACKUPS:
                    backup = Path(folder, relative.name)
                    if _file(run, backup).exists():
                        stale.append(backup)
            if changed:
                manifest["sentencesRendered"] = len(entries)
                manifest.pop("finishedAt", None)
                draft = work / "new" / relative_manifest
                draft.parent.mkdir(parents=True, exist_ok=True)
                draft.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                replacements.insert(0, relative_manifest)
            if replacements or stale:
                _commit(run, work, replacements, stale)
        finally:
            _rollback(run, work)
        return True


@_validate
def receive(staged: Path, run: Path, profile: dict, ids: list[str], *, repair_round: str | None = None,
            repaired_ids: list[str] | None = None, partial: bool = False) -> list[str]:
    """Install only this request's checked raw takes. A stopped job may supply a committed subset."""
    if staged.resolve() == run.resolve():
        raise ValidationError("remote results must be downloaded to an isolated staging directory")
    if repair_round is not None and repaired_ids != ids and not (partial and repaired_ids is None):
        raise ValidationError("repairedIds differs from the repair request")
    with _locked(run) as work:
        rows = _rows(run, ids)
        if tts_identity.file_sha256(_file(staged, Path("speech.jsonl"))) != tts_identity.file_sha256(run / "speech.jsonl"):
            raise ValidationError("remote speech.jsonl differs from this request")
        incoming = _manifest(staged, profile)
        if not incoming:
            if partial:
                return []
            raise ValidationError("remote MLX manifest missing")
        pending = (incoming.get("pending") or {}).get("id")
        if pending and not partial:
            raise ValidationError("remote manifest has an uncommitted take")
        entries = incoming["sentences"]
        chosen = [sid for sid in ids if sid in entries and sid != pending]
        if partial and repair_round is not None:
            # The worker can stop after the final WAV, log and manifest commit but
            # before stdout receives repairedIds. Older or pending takes remain local.
            chosen = [sid for sid in chosen if entries[sid].get("repairRound") == repair_round]
        if not partial and chosen != ids:
            raise ValidationError("requested sentence IDs missing from the remote manifest")
        if not chosen:
            return []
        logs = _logs(staged, chosen, partial)
        local = _manifest(run, profile, local=True)
        if local.get("pending"):
            raise ValidationError("local renderer has an unfinished take; reconcile its manifest first")
        if not local:
            local = {key: incoming[key] for key in incoming if key not in ("pending", "sentences", "finishedAt")}
            local["sentences"] = {}
        additions = []
        replacements = []
        stale = []
        fresh = work / "new" / "tts"
        fresh.mkdir(parents=True)
        try:
            for sid in chosen:
                entry, row = entries[sid], rows[sid]
                _identity(entry, row, profile, repair_round)
                digest = entry.get("wavSha256")
                relative = Path("tts", f"{sid}.wav")
                playable = _file(staged, relative)
                if not playable.is_file():
                    raise ValidationError(f"{sid}: remote playable WAV missing")
                remote_wav = playable if repair_round is not None else _raw(staged, sid)
                _wav(remote_wav, digest)
                history = logs[sid]
                if not history or any(history[-1].get(k) != v for k, v in entry.items()):
                    raise ValidationError(f"{sid}: renderer log does not match the manifest")
                old = local["sentences"].get(sid)
                target, original = _file(run, relative), _raw(run, sid)
                if old == entry and target.exists() and original.exists() and tts_identity.file_sha256(original) == digest:
                    continue  # an already processed take can have valid trim/speed backups
                if old != entry:
                    if repair_round is None:
                        if old or target.exists() or original.exists():
                            raise ValidationError(f"{sid}: first render would overwrite an existing take")
                    else:
                        if not old or not target.exists() or old.get("repairRound") == repair_round:
                            raise ValidationError(f"{sid}: missing or conflicting previous repair take")
                        _identity(old, row, profile, old["repairRound"], current_input=False)
                        previous = old["wavSha256"]
                        _wav(original, previous)
                        predecessor = history[-1].get("previousWavSha256")
                        if predecessor is None and len(history) >= 2:
                            predecessor = history[-2].get("wavSha256")
                        if predecessor != previous or previous == digest:
                            raise ValidationError(f"{sid}: remote repair did not replace the current local take")
                    additions.append(history[-1])
                shutil.copyfile(remote_wav, fresh / target.name)
                _wav(fresh / target.name, digest)
                replacements.append(relative)
                stale.extend(Path(folder, target.name) for folder in BACKUPS)
                local["sentences"][sid] = entry
            if replacements:
                local["sentencesRendered"] = len(local["sentences"])
                if not partial and incoming.get("finishedAt") and rows.keys() <= local["sentences"].keys():
                    local["finishedAt"] = incoming["finishedAt"]
                (fresh / MANIFEST).write_text(json.dumps(local, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                # Publish a manifest before the first WAV so an interrupted initial install
                # remains recognizably MLX while the coordinator reopens the transaction.
                replacements.insert(0, Path("tts", MANIFEST))
                if additions:
                    log = _file(run, Path("tts", LOG))
                    before = log.read_bytes().rstrip(b"\n") if log.exists() else b""
                    with (fresh / LOG).open("wb") as handle:
                        if before:
                            handle.write(before + b"\n")
                        for entry in additions:
                            handle.write((json.dumps(entry, ensure_ascii=False) + "\n").encode())
                    replacements.append(Path("tts", LOG))
                _commit(run, work, replacements, stale)
        finally:
            _rollback(run, work)
        return chosen
