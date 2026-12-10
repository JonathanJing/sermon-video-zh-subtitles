"""Remote MLX outputs are untrusted until their frozen inputs, take and receipt agree locally."""
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import tts_receive as rx

TTS = rx.tts_mlx
SPEAKER = "eric_pilot"
SOURCE = rx.tts_identity.source_sha_for_speaker(SPEAKER)
PROFILE = {"backend": "mlx", "speakerKey": SPEAKER, "modelSha256": rx.tts_identity.mlx_model_sha256(SOURCE),
           "sourceCheckpointSha256": SOURCE, "seed": 7, "temperature": 0.7, "repetitionPenalty": 1.05,
           "maxTokens": 768, "streamingIntervalSeconds": 1.0}
IDS = ["s0001", "s0002"]


def pcm(sample):
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(sample.to_bytes(2, "little", signed=True) * 200)
    return buffer.getvalue()


def speech(run, *texts):
    rows = [{"id": sid, "spokenText": text, "language": "ko", "speaker": SPEAKER, "hint": ""}
            for sid, text in zip(IDS, texts)]
    (run / "speech.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return rows


def render(run, row, sample, round_=None):
    out = run / "tts"
    out.mkdir(exist_ok=True)
    path = out / rx.MANIFEST
    manifest = json.loads(path.read_text()) if path.exists() else {
        **{k: PROFILE[k] for k in ("seed", "temperature", "repetitionPenalty", "streamingIntervalSeconds", "maxTokens")},
        "schemaVersion": TTS.SCHEMA, "sampleRate": 24000, "mlx": "0.32.5", "mlxAudio": "0.6.10",
        "speakers": {SPEAKER: {"sourceSha256": SOURCE, "modelSha256": PROFILE["modelSha256"],
                               "bits": 8, "voice": SPEAKER, "checkpoint": "/worker/model"}},
        "sentences": {}}
    sid = row["id"]
    target = out / f"{sid}.wav"
    target.write_bytes(pcm(sample))
    old = manifest["sentences"].get(sid)
    entry = {"speaker": SPEAKER, "voice": SPEAKER, "modelSha256": PROFILE["modelSha256"],
             "seed": TTS.stable_seed(PROFILE["seed"], sid, round_), "repairRound": round_,
             "inputSha256": TTS.input_hash(row), "wavSha256": rx.tts_identity.file_sha256(target)}
    extra = {"previousWavSha256": old["wavSha256"]} if old else {}
    with (out / rx.LOG).open("a") as handle:
        handle.write(json.dumps({"id": sid, "wallSeconds": 1, **entry, **extra}) + "\n")
    manifest["sentences"][sid] = entry
    manifest["sentencesRendered"] = len(manifest["sentences"])
    path.write_text(json.dumps(manifest))
    if round_:
        for folder in rx.BACKUPS:
            (run / folder / target.name).unlink(missing_ok=True)


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def change(run, fn):
    path = run / "tts" / rx.MANIFEST
    manifest = json.loads(path.read_text())
    fn(manifest)
    path.write_text(json.dumps(manifest))


@pytest.fixture
def first(tmp_path):
    local, remote = tmp_path / "weekly-ko", tmp_path / "download"
    local.mkdir()
    rows = speech(local, "첫 번째", "두 번째")
    shutil.copytree(local, remote)
    for n, row in enumerate(rows, 10):
        render(remote, row, n)
    return local, remote


@pytest.fixture
def sync_rewrite(first):
    local, remote = first
    assert rx.receive(remote, local, PROFILE, IDS) == IDS
    for n, sid in enumerate(IDS, 10):
        for folder, sample in zip(rx.BACKUPS, (n, n + 100)):
            backup = local / folder / f"{sid}.wav"
            backup.parent.mkdir(exist_ok=True)
            backup.write_bytes(pcm(sample))
        (local / "tts" / f"{sid}.wav").write_bytes(pcm(n + 200))
    rows = TTS.read_rows(local / "speech.jsonl")
    rows[0]["hint"] = "바뀐 읽기"
    (local / "speech.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    return local


def test_sync_rewrite_reuses_raw_audio_only_when_render_input_matches(sync_rewrite, tmp_path):
    local = sync_rewrite
    old_log = (local / "tts" / rx.LOG).read_bytes()
    assert rx.keep_unchanged_takes(local, PROFILE)
    assert rx.verified_ids(local, PROFILE, IDS) == IDS[1:]
    assert (local / "tts" / "s0002.wav").read_bytes() == pcm(11)
    assert not (local / "tts" / "s0001.wav").exists()
    assert all(not list((local / folder).glob("*.wav")) for folder in rx.BACKUPS)
    assert (local / "tts" / rx.LOG).read_bytes() == old_log
    before = snapshot(local)
    assert rx.keep_unchanged_takes(local, PROFILE) and snapshot(local) == before

    remote = tmp_path / "rerender"
    shutil.copytree(local, remote)
    render(remote, TTS.read_rows(remote / "speech.jsonl")[0], 33)
    assert rx.receive(remote, local, PROFILE, IDS) == IDS
    assert rx.verified_ids(local, PROFILE, IDS) == IDS
    assert (local / "tts" / "s0001.wav").read_bytes() == pcm(33)
    assert (local / "tts" / "s0002.wav").read_bytes() == pcm(11)


def test_sync_rewrite_does_not_claim_reusable_takes_from_legacy_manifest(sync_rewrite):
    local = sync_rewrite
    change(local, lambda m: m.update(schemaVersion="sentence-first-tts-mlx-v1"))
    before = snapshot(local)
    assert not rx.keep_unchanged_takes(local, PROFILE)
    assert snapshot(local) == before


@pytest.mark.parametrize("invalid", ["raw WAV", "model", "pending"])
def test_sync_rewrite_rejects_inconsistent_cache_without_changing_files(sync_rewrite, invalid):
    local = sync_rewrite
    if invalid == "raw WAV":
        (local / "tts-raw-before-trim" / "s0002.wav").write_bytes(pcm(212))
    elif invalid == "model":
        change(local, lambda m: m["speakers"][SPEAKER].update(modelSha256="different"))
    else:
        change(local, lambda m: m.update(pending={"id": "s0002"}))
    before = snapshot(local)
    with pytest.raises(rx.ValidationError):
        rx.keep_unchanged_takes(local, PROFILE)
    assert snapshot(local) == before


def test_sync_rewrite_recovers_after_interrupted_cache_update(sync_rewrite):
    local = sync_rewrite
    script = """
import json, os, sys
from pathlib import Path
import tts_receive as rx
run, profile = Path(sys.argv[1]), json.loads(sys.argv[2])
unlink = Path.unlink
def interrupt(path, *args, **kwargs):
    if path == run / 'tts-raw-before-trim' / 's0001.wav':
        os._exit(61)
    return unlink(path, *args, **kwargs)
Path.unlink = interrupt
rx.keep_unchanged_takes(run, profile)
"""
    result = subprocess.run([sys.executable, "-c", script, str(local), json.dumps(PROFILE)],
                            cwd=ROOT / "tools" / "ops", check=False)
    assert result.returncode == 61
    assert (local / rx.TRANSACTION / "committing.json").is_file()
    assert not (local / "tts/s0001.wav").exists()
    assert rx.keep_unchanged_takes(local, PROFILE)
    assert rx.verified_ids(local, PROFILE, IDS) == IDS[1:]
    assert (local / "tts/s0002.wav").read_bytes() == pcm(11)
    assert not (local / rx.TRANSACTION).exists()


@pytest.fixture
def repair(first):
    local, remote = first
    assert rx.receive(remote, local, PROFILE, IDS) == IDS
    for n, sid in enumerate(IDS, 10):
        for folder, sample in zip(rx.BACKUPS, (n, n + 100)):
            backup = local / folder / f"{sid}.wav"
            backup.parent.mkdir(exist_ok=True)
            backup.write_bytes(pcm(sample))
        (local / "tts" / f"{sid}.wav").write_bytes(pcm(n + 200))
    rows = speech(local, "새 문장", "아직 고치지 않은 둘째 문장")
    shutil.rmtree(remote)
    shutil.copytree(local, remote)
    render(remote, rows[0], 33, "r1")
    return local, remote


def receive_repair(remote, local):
    return rx.receive(remote, local, PROFILE, IDS[:1], repair_round="r1", repaired_ids=IDS[:1])


def test_repair_retires_only_changed_backups_and_cannot_reintroduce_stale_takes(repair):
    local, remote = repair
    # Simulate a stale backup still being transferred from the worker and corrupt
    # an unrelated remote WAV. Neither should touch the coordinator's own copies.
    (remote / rx.BACKUPS[0] / "s0001.wav").write_bytes(pcm(10))
    (remote / "tts" / "s0002.wav").write_bytes(b"unrelated remote bytes")
    untouched = {f: (local / f / "s0002.wav").read_bytes() for f in ("tts", *rx.BACKUPS)}
    assert receive_repair(remote, local) == IDS[:1]
    assert (local / "tts" / "s0001.wav").read_bytes() == pcm(33)
    assert all(not (local / f / "s0001.wav").exists() for f in rx.BACKUPS)
    assert all((local / f / "s0002.wav").read_bytes() == data for f, data in untouched.items())
    before = snapshot(local)
    assert receive_repair(remote, local) == IDS[:1] and snapshot(local) == before
    assert rx.verified_ids(local, PROFILE, IDS[:1], repair_round="r1") == IDS[:1]
    assert len((local / "tts" / rx.LOG).read_text().splitlines()) == 3
    rx.tts_identity.restore_raw(local)
    assert (local / "tts" / "s0001.wav").read_bytes() == pcm(33)
    assert (local / "tts" / "s0002.wav").read_bytes() == pcm(11)


@pytest.mark.parametrize("field", ["repairRound", "speaker", "voice", "modelSha256", "seed", "inputSha256",
                                   "wavSha256", "speech", "receipt", "mlxAudio", "predecessor", "sameAudio", "WAV"])
def test_wrong_return_cannot_modify_existing_audio_backups_or_logs(repair, field):
    local, remote = repair
    ids = IDS[:1]
    if field == "receipt":
        ids = IDS
    elif field == "speech":
        speech(remote, "다름", "다름")
    elif field == "mlxAudio":
        change(remote, lambda m: m.update(mlxAudio="wrong"))
    elif field == "predecessor":
        p = remote / "tts" / rx.LOG
        log = [json.loads(line) for line in p.read_text().splitlines()]
        log[-1]["previousWavSha256"] = "wrong"
        p.write_text("".join(json.dumps(e) + "\n" for e in log))
    elif field == "WAV":
        (remote / "tts" / "s0001.wav").write_bytes(pcm(33)[:-4])
    elif field == "sameAudio":
        render(remote, TTS.read_rows(remote / "speech.jsonl")[0], 10, "r1")
    else:
        change(remote, lambda m: m["sentences"]["s0001"].update({field: "wrong"}))
    before = snapshot(local)
    with pytest.raises(rx.ValidationError):
        rx.receive(remote, local, PROFILE, IDS[:1], repair_round="r1", repaired_ids=ids)
    assert snapshot(local) == before


def test_stopped_repair_reuses_only_committed_takes_even_before_final_stdout(repair):
    local, remote = repair
    change(remote, lambda m: m.update(pending={"id": "s0001"}))
    before = snapshot(local)
    assert rx.receive(remote, local, PROFILE, IDS, repair_round="r1", partial=True) == []
    assert snapshot(local) == before
    change(remote, lambda m: m.pop("pending"))
    assert rx.receive(remote, local, PROFILE, IDS, repair_round="r1", partial=True) == IDS[:1]
    assert (local / "tts" / "s0001.wav").read_bytes() == pcm(33)
    assert (local / "tts-raw-before-trim" / "s0002.wav").read_bytes() == pcm(11)


def test_first_render_validates_every_sentence_before_promotion(first):
    local, remote = first
    p = remote / "tts" / "s0002.wav"
    p.write_bytes(p.read_bytes()[:-2])
    # A matching hash over a truncated WAV still cannot bless an incomplete stream.
    change(remote, lambda m: m["sentences"]["s0002"].update(wavSha256=rx.tts_identity.file_sha256(p)))
    before = snapshot(local)
    with pytest.raises(rx.ValidationError, match="incomplete WAV"):
        rx.receive(remote, local, PROFILE, IDS)
    assert snapshot(local) == before and not (local / "tts").exists()


def test_stopped_first_render_imports_only_committed_sentences_and_validates_resume(first):
    local, remote = first
    change(remote, lambda m: m.update(pending={"id": "s0002"}))
    with (remote / "tts" / rx.LOG).open("ab") as log:
        log.write(b'{"interrupted"')
    assert rx.receive(remote, local, PROFILE, IDS, partial=True) == IDS[:1]
    assert not (local / "tts" / "s0002.wav").exists()
    assert rx.verified_ids(local, PROFILE, IDS) == IDS[:1]
    log = remote / "tts" / rx.LOG
    log.write_bytes(log.read_bytes().rsplit(b"\n", 1)[0] + b"\n")
    change(remote, lambda m: m.pop("pending"))
    assert rx.receive(remote, local, PROFILE, IDS) == IDS
    assert len((local / "tts" / rx.LOG).read_text().splitlines()) == 2
    (local / "tts" / "s0001.wav").write_bytes(b"bad")
    with pytest.raises(rx.ValidationError, match="wavSha256"):
        rx.verified_ids(local, PROFILE, IDS)
    assert rx.receive(remote, local, PROFILE, IDS) == IDS
    assert rx.verified_ids(local, PROFILE, IDS) == IDS


def test_late_first_render_cannot_overwrite_a_repaired_take(repair):
    local, remote = repair
    receive_repair(remote, local)
    render(remote, TTS.read_rows(remote / "speech.jsonl")[0], 1234)
    before = snapshot(local)
    with pytest.raises(rx.ValidationError, match="overwrite"):
        rx.receive(remote, local, PROFILE, IDS[:1])
    assert snapshot(local) == before


def test_repair_accepts_legacy_predecessor_without_binding_unproven_text(repair):
    local, remote = repair
    out = local / "tts"
    manifest = json.loads((out / rx.MANIFEST).read_text())
    legacy = {key: manifest[key] for key in ("sampleRate", "mlx", "mlxAudio", "seed", "temperature",
                                             "repetitionPenalty", "streamingIntervalSeconds")}
    legacy.update(schemaVersion="sentence-first-tts-mlx-v1", **manifest["speakers"][SPEAKER])
    (out / rx.MANIFEST).write_text(json.dumps(legacy))
    def old_log(line):
        entry = json.loads(line)
        return {key: entry[key] for key in ("id", "seed", "voice", "modelSha256", "wallSeconds")} | {"frames": 200}
    previous = [old_log(line) for line in (out / rx.LOG).read_text().splitlines()]
    prefix = "".join(json.dumps(entry) + "\n" for entry in previous)
    (out / rx.LOG).write_text(prefix)
    remote_log = remote / "tts" / rx.LOG
    remote_log.write_text(prefix + remote_log.read_text().splitlines()[-1] + "\n")
    assert receive_repair(remote, local) == IDS[:1]
    new = json.loads((out / rx.MANIFEST).read_text())
    assert new["migratedFrom"] == legacy["schemaVersion"]
    assert new["sentences"]["s0001"]["inputSha256"] == TTS.input_hash(TTS.read_rows(local / "speech.jsonl")[0])
    assert new["sentences"]["s0002"]["inputSha256"] is None


def test_crash_mid_commit_rolls_back_both_backups_wav_manifest_and_log(repair):
    local, remote = repair
    old = snapshot(local)
    script = """
import json, os, sys
from pathlib import Path
import tts_receive as rx
staged, run, profile = Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3])
unlink = Path.unlink
def interrupt(path, *args, **kwargs):
    if path == run / 'tts-before-speed' / 's0001.wav':
        os._exit(61)
    return unlink(path, *args, **kwargs)
Path.unlink = interrupt
rx.receive(staged, run, profile, ['s0001'], repair_round='r1', repaired_ids=['s0001'])
"""
    result = subprocess.run([sys.executable, "-c", script, str(remote), str(local), json.dumps(PROFILE)],
                            cwd=ROOT / "tools" / "ops", check=False)
    assert result.returncode == 61
    assert (local / rx.TRANSACTION / "committing.json").is_file()
    assert rx.verified_ids(local, PROFILE, IDS[:1], repair_round="r1") == []
    assert snapshot(local) == old
    assert receive_repair(remote, local) == IDS[:1]
