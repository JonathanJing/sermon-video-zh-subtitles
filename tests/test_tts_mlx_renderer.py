"""The MLX streaming renderer: seeds, streamed writes, retries, resume, identity.

These tests never load MLX or a checkpoint: _import_mlx and load_model are the
seams, and the fake model returns chunks the way mlx-audio does.
"""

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
    def __init__(self, chunks=2, samples_per_chunk=12000, fail_times=0):
        self.chunks = chunks
        self.samples_per_chunk = samples_per_chunk
        self.fail_times = fail_times
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("transient")
        return iter([SimpleNamespace(audio=np.full(self.samples_per_chunk, 0.1, dtype=np.float32),
                                     sample_rate=RATE) for _ in range(self.chunks)])


class FakeMx:
    class random:
        @staticmethod
        def seed(value):
            return None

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
    assert M.lang_code("zh-Hans") == "zh"
    assert M.lang_code("ko") == "ko"
    assert M.lang_code("es") == "es"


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
    with pytest.raises(SystemExit, match="sample rate"):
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
    monkeypatch.setattr(M, "checkpoint_weights_sha256", lambda checkpoint: "a" * 64)
    monkeypatch.setattr(M.render_lock, "acquire", lambda out, label, allow_concurrent=False: SimpleNamespace(name="lock"))
    monkeypatch.setattr(M.render_lock, "release", lambda lock: None)


def run_main(monkeypatch, tmp_path, rows, *extra):
    speech = tmp_path / "speech.jsonl"
    write_speech(speech, rows)
    checkpoint = tmp_path / "checkpoint"
    checkpoint.mkdir()
    (checkpoint / "model.safetensors").write_bytes(b"weights")
    argv = ["tts_mlx.py", "--speech", str(speech), "--checkpoint", str(checkpoint),
            "--out", str(tmp_path / "tts"), "--min-available-gib", "0", *extra]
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
    assert rows[0]["modelSha256"] == "a" * 64
    manifest = json.loads((tts / "tts-mlx-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schemaVersion"] == "sentence-first-tts-mlx-v1"
    assert manifest["sentencesRendered"] == 2
    assert manifest["sampleRate"] == RATE


def test_resume_skips_an_existing_take(tmp_path, monkeypatch, capsys):
    install_fake_runtime(monkeypatch)
    tts = tmp_path / "tts"
    tts.mkdir()
    (tts / "s0001.wav").write_bytes(b"existing")
    assert run_main(monkeypatch, tmp_path, make_rows(2)) == 0
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last == {"rendered": 1, "skipped": 1, "failed": []}
