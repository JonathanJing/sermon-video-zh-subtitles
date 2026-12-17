"""The MLX streaming renderer: seeds, streamed writes, retries, resume, identity.

These tests never load MLX or a checkpoint: _import_mlx and load_model are the
seams, and the fake model returns chunks the way mlx-audio does.
"""

import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import wave

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import tts_mlx as M  # noqa: E402


RATE = 24000


class FakeModel:
    sample_rate = RATE

    def __init__(self, chunks=2, samples_per_chunk=12000, fail_times=0):
        self.chunks = chunks
        self.samples_per_chunk = samples_per_chunk
        self.fail_times = fail_times
        self.calls = 0
        self.options = []

    def generate(self, **kwargs):
        self.calls += 1
        self.options.append(kwargs)
        if self.calls <= self.fail_times:
            raise RuntimeError("transient")
        amplitude = (FakeMx.last_seed % 20000 + 1) / 32767
        return iter([SimpleNamespace(audio=np.full(self.samples_per_chunk, amplitude, dtype=np.float32),
                                     sample_rate=RATE, token_count=12) for _ in range(self.chunks)])


class FakeMx:
    last_seed = 0

    class random:
        @staticmethod
        def seed(value):
            FakeMx.last_seed = value

    @staticmethod
    def clear_cache():
        return None

    @staticmethod
    def get_active_memory():
        return 3 * 10**9

    @staticmethod
    def get_peak_memory():
        return 4 * 10**9

    @staticmethod
    def get_cache_memory():
        return 0


def write_speech(path, rows):
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


def make_rows(n=2):
    return [{"id": f"s{i:04d}", "spokenText": "一句话。", "language": "zh-Hans",
             "speaker": "eric_pilot"} for i in range(1, n + 1)]


def test_stable_seed_is_order_independent_and_id_specific():
    assert M.stable_seed(7, "s0011") == M.stable_seed(7, "s0011")
    assert M.stable_seed(7, "s0011") != M.stable_seed(7, "s0012")
    assert M.stable_seed(7, "s0011") != M.stable_seed(8, "s0011")


def test_language_codes_map_the_speech_values():
    assert M.lang_code("zh-Hans") == M.lang_code("Chinese") == "chinese"
    assert M.lang_code("ko") == M.lang_code("Korean") == "korean"
    assert M.lang_code("es") == M.lang_code("Spanish") == "spanish"


def test_write_stream_swaps_in_a_complete_wav(tmp_path):
    target = tmp_path / "s0001.wav"
    chunk = SimpleNamespace(audio=np.full(12000, 0.5, dtype=np.float32), sample_rate=RATE)
    seconds, frames, peak = M.write_stream(target, iter([chunk, chunk]), RATE)
    assert seconds == pytest.approx(1.0)
    assert frames == 24000
    assert peak == pytest.approx(0.5)
    assert target.is_file()
    assert not (tmp_path / "s0001.partial.wav").exists()
    with wave.open(str(target), "rb") as handle:
        assert handle.getframerate() == RATE
        assert handle.getnframes() == 24000


def test_write_stream_rejects_a_chunk_with_a_different_rate(tmp_path):
    chunks = iter([SimpleNamespace(audio=np.zeros(12000, dtype=np.float32), sample_rate=22050)])
    with pytest.raises(ValueError, match="sample rate"):
        M.write_stream(tmp_path / "s0001.wav", chunks, RATE)


def test_render_one_retries_once_then_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "_import_mlx", lambda: FakeMx)
    model = FakeModel(fail_times=2)
    row = make_rows(1)[0]
    args = SimpleNamespace(seed=7, temperature=0.7, repetition_penalty=1.05, max_tokens=768,
                           streaming_interval=1.0)
    with pytest.raises(SystemExit, match="failed twice"):
        M.render_one(model, row, args, "eric_pilot", RATE, tmp_path)
    assert model.calls == 2
    assert list(tmp_path.iterdir()) == []


def test_render_one_succeeds_on_the_second_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "_import_mlx", lambda: FakeMx)
    model = FakeModel(chunks=1, samples_per_chunk=24000, fail_times=1)
    args = SimpleNamespace(seed=7, temperature=0.7, repetition_penalty=1.05, max_tokens=768,
                           streaming_interval=1.0)
    entry = M.render_one(model, make_rows(1)[0], args, "eric_pilot", RATE, tmp_path)
    assert entry["attempt"] == 2
    assert (tmp_path / "s0001.wav").is_file()


def install_fake_runtime(monkeypatch, model=None):
    monkeypatch.setattr(M, "_import_mlx", lambda: FakeMx)
    monkeypatch.setattr(M, "load_model", lambda checkpoint: model or FakeModel())
    monkeypatch.setattr(M, "package_version", lambda name: "test-" + name)
    monkeypatch.setattr(M, "journal_render", lambda *args, **fields: None)
    for voice in ("eric_pilot", "steve_bang_lee"):
        source = M.tts_identity.source_sha_for_speaker(voice)
        monkeypatch.setitem(M.tts_identity.MLX_8BIT_SHA256, source, hashlib.sha256(voice.encode()).hexdigest())


def run_main(monkeypatch, tmp_path, rows, *extra, voice="eric_pilot", bits=8):
    speech = tmp_path / "speech.jsonl"
    write_speech(speech, rows)
    checkpoint = tmp_path / voice
    checkpoint.mkdir(exist_ok=True)
    if not (checkpoint / "model.safetensors").exists():
        (checkpoint / "model.safetensors").write_bytes(voice.encode())
    config = {"quantization": {"bits": bits, "group_size": 64, "mode": "affine"}, "talker_config": {"spk_id": {voice: 3000},
              "codec_language_id": {"chinese": 2055, "spanish": 2054, "korean": 2064}}}
    (checkpoint / "config.json").write_text(json.dumps(config))
    argv = ["tts_mlx.py", "--speech", str(speech), "--checkpoint", str(checkpoint),
            "--out", str(tmp_path / "tts"), "--min-available-gib", "0", "--abort-below-gib", "0",
            "--allow-concurrent", *extra]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(M, "admission", lambda device, required: {"device": device, "availableGiB": 99.0,
                                                                  "requiredGiB": required, "pass": True})
    return M.main()


def test_dry_run_prints_the_plan_without_loading_the_model(tmp_path, monkeypatch, capsys):
    install_fake_runtime(monkeypatch)
    monkeypatch.setattr(M, "load_model", lambda checkpoint: pytest.fail("dry run must not load a model"))
    assert run_main(monkeypatch, tmp_path, make_rows(2), "--dry-run") == 0
    out = capsys.readouterr().out
    assert '"memoryAdmission"' in out
    assert '"pending": 2' in out


def test_a_run_writes_wavs_log_rows_and_a_manifest(tmp_path, monkeypatch):
    install_fake_runtime(monkeypatch)
    assert run_main(monkeypatch, tmp_path, make_rows(2)) == 0
    tts = tmp_path / "tts"
    assert (tts / "s0001.wav").is_file() and (tts / "s0002.wav").is_file()
    rows = [json.loads(line) for line in (tts / "tts-log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["id"] for row in rows] == ["s0001", "s0002"]
    assert rows[0]["seed"] == M.stable_seed(7, "s0001")
    assert rows[0]["voice"] == "eric_pilot"
    assert rows[0]["modelSha256"] == hashlib.sha256(b"eric_pilot").hexdigest()
    manifest = json.loads((tts / "tts-mlx-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schemaVersion"] == "sentence-first-tts-mlx-v2"
    assert manifest["sentencesRendered"] == 2
    assert manifest["sampleRate"] == RATE


def test_resume_skips_an_existing_take(tmp_path, monkeypatch, capsys):
    install_fake_runtime(monkeypatch)
    assert run_main(monkeypatch, tmp_path, make_rows(1)) == 0
    assert run_main(monkeypatch, tmp_path, make_rows(2)) == 0
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last == {"rendered": 1, "skipped": 1, "failed": []}


@pytest.mark.parametrize("samples", [[], [0.0], [np.nan], [np.inf], [-np.inf]])
def test_invalid_samples_never_replace_a_take(tmp_path, samples):
    path = tmp_path / "s0001.wav"
    path.write_bytes(b"approved")
    with pytest.raises(ValueError, match="empty|non-finite"):
        M.write_stream(path, [SimpleNamespace(audio=samples, sample_rate=RATE)], RATE)
    assert path.read_bytes() == b"approved"
    assert not path.with_suffix(".partial.wav").exists()


@pytest.mark.parametrize("count,limit", [(0, 768), (2, 24), (2, 23)])
def test_early_eos_and_token_cap_retry_without_publishing(tmp_path, monkeypatch, count, limit):
    model = FakeModel(chunks=count)
    install_fake_runtime(monkeypatch, model)
    with pytest.raises(SystemExit, match="failed twice"):
        run_main(monkeypatch, tmp_path, make_rows(1), "--max-tokens", str(limit))
    assert model.calls == 2
    assert not list((tmp_path / "tts").rglob("*.wav"))
    assert not (tmp_path / "tts" / "tts-log.jsonl").exists()
    assert manifest(tmp_path)["sentences"] == {}


def manifest(root):
    return json.loads((root / "tts" / M.MANIFEST).read_text())


def repair_args(root, tag="r1"):
    ids = root / "repair-ids.json"
    ids.write_text('["s0001"]')
    return ["--repair-round", tag, "--only-ids-file", str(ids)]


def test_full_final_chunk_and_language_names_pass_through_to_mlx(tmp_path, monkeypatch):
    model = FakeModel(chunks=2)
    install_fake_runtime(monkeypatch, model)
    rows = make_rows(3)
    rows[0]["hint"] = "gentle"
    rows[1]["language"] = "ko"
    rows[2]["language"] = "Spanish"
    run_main(monkeypatch, tmp_path, rows, "--max-tokens", "25")
    assert [call["lang_code"] for call in model.options] == ["chinese", "korean", "spanish"]
    assert model.options[0]["instruct"] == "gentle"
    assert all(call["stream"] for call in model.options)
    assert manifest(tmp_path)["maxTokens"] == 25


def test_production_conversions_are_bound_to_the_registry_sources():
    for speaker, prefix in (("eric_pilot", "a5dc8be7"), ("steve_bang_lee", "9bb89a3f"), ("john_thomas", "b68223ca"), ("doug_fields", "4d14fbe5")):
        source = M.tts_identity.source_sha_for_speaker(speaker)
        model = M.tts_identity.mlx_model_sha256(source)
        assert len(model) == 64 and model.startswith(prefix) and model != source


def test_checkpoint_pin_and_precision_checked_before_dry_run_and_noop(tmp_path, monkeypatch):
    install_fake_runtime(monkeypatch)
    rows = make_rows(1)
    run_main(monkeypatch, tmp_path, rows)
    for flags in ([], ["--dry-run"]):
        with pytest.raises(SystemExit, match="weight pin"):
            run_main(monkeypatch, tmp_path, rows, *flags, "--expect-model-sha256", "b" * 64)
        with pytest.raises(SystemExit, match="8-bit"):
            run_main(monkeypatch, tmp_path, rows, *flags, bits=16)
    (tmp_path / "eric_pilot" / "model.safetensors").write_bytes(b"other model")
    with pytest.raises(SystemExit, match="weights differ"):
        run_main(monkeypatch, tmp_path, rows, "--dry-run")


def test_unknown_language_fails_before_loading(tmp_path, monkeypatch):
    install_fake_runtime(monkeypatch)
    with pytest.raises(SystemExit, match="unsupported checkpoint languages"):
        run_main(monkeypatch, tmp_path, [dict(make_rows(1)[0], language="vi")])


@pytest.mark.parametrize("flag", ["--seed", "--temperature", "--streaming-interval", "--max-tokens"])
def test_interrupted_render_freezes_settings_before_first_take(tmp_path, monkeypatch, flag):
    install_fake_runtime(monkeypatch, FakeModel(fail_times=2))
    with pytest.raises(SystemExit, match="failed twice"):
        run_main(monkeypatch, tmp_path, make_rows())
    assert manifest(tmp_path)["seed"] == 7
    with pytest.raises(SystemExit, match="frozen MLX setting"):
        run_main(monkeypatch, tmp_path, make_rows(), flag, "11")


def test_orphan_and_legacy_torch_wavs_cannot_be_adopted_as_mlx(tmp_path, monkeypatch):
    install_fake_runtime(monkeypatch)
    out = tmp_path / "tts"
    out.mkdir()
    (out / "s0001.wav").write_bytes(b"old")
    with pytest.raises(SystemExit, match="no renderer identity"):
        run_main(monkeypatch, tmp_path, make_rows())
    (out / "tts-batches.jsonl").write_text('{"ids":["s0001"]}\n')
    with pytest.raises(SystemExit, match="Torch"):
        run_main(monkeypatch, tmp_path, make_rows())
    assert not (out / "s0002.wav").exists()
    assert not (out / M.MANIFEST).exists()


def test_migrate_v1_uses_log_to_restore_both_speaker_identities(tmp_path, monkeypatch):
    install_fake_runtime(monkeypatch)
    rows = make_rows()
    rows[1]["speaker"] = "steve_bang_lee"
    for row in rows:
        speaker = row["speaker"]
        run_main(monkeypatch, tmp_path, rows, "--only-speaker", speaker, voice=speaker)
    out = tmp_path / "tts"
    before = manifest(tmp_path)
    assert set(before["speakers"]) == {"eric_pilot", "steve_bang_lee"}
    assert len(before["sentences"]) == 2
    legacy = {k: before[k] for k in ("seed", "temperature", "repetitionPenalty", "streamingIntervalSeconds",
                                      "sampleRate", "mlx", "mlxAudio")}
    legacy.update(schemaVersion="sentence-first-tts-mlx-v1", **before["speakers"]["steve_bang_lee"])
    (out / M.MANIFEST).write_text(json.dumps(legacy))
    log = out / "tts-log.jsonl"
    old_log = [{k: entry[k] for k in ("id", "modelSha256", "voice", "seed", "frames")}
               for entry in M.read_rows(log)]
    write_speech(log, old_log)
    run_main(monkeypatch, tmp_path, rows, "--only-speaker", "eric_pilot", *repair_args(tmp_path))
    after = manifest(tmp_path)
    assert after["migratedFrom"] == legacy["schemaVersion"]
    assert after["sentences"]["s0002"]["wavSha256"] == before["sentences"]["s0002"]["wavSha256"]
    assert after["sentences"]["s0002"]["inputSha256"] is None
    assert set(after["speakers"]) == set(before["speakers"])
    assert after["sentencesRendered"] == 2


def test_review_round_is_new_but_retry_is_idempotent_and_preserves_other_takes(tmp_path, monkeypatch):
    model = FakeModel()
    install_fake_runtime(monkeypatch, model)
    rows = make_rows()
    run_main(monkeypatch, tmp_path, rows)
    before = manifest(tmp_path)["sentences"]
    out = tmp_path / "tts"
    for name in ("tts-raw-before-trim", "tts-before-speed"):
        backup = tmp_path / name
        backup.mkdir()
        (backup / "s0001.wav").write_bytes((out / "s0001.wav").read_bytes())
    (out / "s0001.wav").write_bytes(b"trimmed")
    run_main(monkeypatch, tmp_path, rows, *repair_args(tmp_path))
    after = manifest(tmp_path)["sentences"]
    assert after["s0001"]["repairRound"] == "r1"
    assert after["s0001"]["seed"] != before["s0001"]["seed"]
    assert after["s0001"]["wavSha256"] != before["s0001"]["wavSha256"]
    assert after["s0002"] == before["s0002"]
    assert not list(tmp_path.glob("tts-*/*wav"))
    run_main(monkeypatch, tmp_path, rows, *repair_args(tmp_path))
    assert model.calls == 3
    assert len(M.read_rows(out / "tts-log.jsonl")) == 3
    assert manifest(tmp_path)["sentences"] == after
    rows[0]["spokenText"] = "changed"
    with pytest.raises(SystemExit, match="spoken input changed"):
        run_main(monkeypatch, tmp_path, rows, *repair_args(tmp_path))
    run_main(monkeypatch, tmp_path, rows, *repair_args(tmp_path, "r2"))
    assert manifest(tmp_path)["sentences"]["s0001"]["inputSha256"] == M.input_hash(rows[0])


def test_identical_repair_rejected_and_backups_survive(tmp_path, monkeypatch):
    install_fake_runtime(monkeypatch)
    rows = make_rows(1)
    run_main(monkeypatch, tmp_path, rows)
    old = manifest(tmp_path)["sentences"]
    target = tmp_path / "tts" / "s0001.wav"
    backup = tmp_path / "tts-raw-before-trim" / target.name
    backup.parent.mkdir()
    backup.write_bytes(target.read_bytes())
    target.write_bytes(b"trimmed")
    monkeypatch.setattr(FakeMx.random, "seed", lambda value: None)
    with pytest.raises(SystemExit, match="reproduced the previous take"):
        run_main(monkeypatch, tmp_path, rows, *repair_args(tmp_path))
    assert target.read_bytes() == b"trimmed"
    assert M.file_sha256(backup) == old["s0001"]["wavSha256"]
    assert manifest(tmp_path)["sentences"] == old
    assert "finishedAt" not in manifest(tmp_path)


@pytest.mark.parametrize("after_swap", [False, True])
def test_interrupted_commit_recovered_once_through_dry_run(tmp_path, monkeypatch, after_swap):
    model = FakeModel()
    install_fake_runtime(monkeypatch, model)
    rows = make_rows(1)
    out = tmp_path / "tts"
    with monkeypatch.context() as patch:
        if after_swap:
            real_save = M.save_manifest

            def interrupt_save(path, value):
                if value["sentences"]:
                    raise KeyboardInterrupt
                real_save(path, value)

            patch.setattr(M, "save_manifest", interrupt_save)
        else:
            def interrupt_replace(*args, **kwargs):
                raise KeyboardInterrupt

            patch.setattr(M, "finish_pending", interrupt_replace)
        with pytest.raises(KeyboardInterrupt):
            run_main(patch, tmp_path, rows)
    pending = manifest(tmp_path)["pending"]
    run_main(monkeypatch, tmp_path, rows, "--dry-run")
    assert manifest(tmp_path)["pending"] == pending
    run_main(monkeypatch, tmp_path, rows)
    assert model.calls == 1
    assert "pending" not in manifest(tmp_path)
    assert M.file_sha256(out / "s0001.wav") == pending["wavSha256"]
    assert len(M.read_rows(out / "tts-log.jsonl")) == 1


def test_yield_only_after_committing_a_whole_take_then_resume(tmp_path, monkeypatch, capsys):
    install_fake_runtime(monkeypatch)
    request = tmp_path / "yield"
    request.touch()
    rows = make_rows(3)
    assert run_main(monkeypatch, tmp_path, rows, "--yield-request", str(request)) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"yielded": True, "rendered": 1, "remaining": 2}
    saved = manifest(tmp_path)
    assert list(saved["sentences"]) == ["s0001"] and not {"pending", "finishedAt"} & saved.keys()
    assert run_main(monkeypatch, tmp_path, rows) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["skipped"] == 1
    assert manifest(tmp_path)["sentences"]["s0001"] == saved["sentences"]["s0001"]
    assert manifest(tmp_path)["finishedAt"]
