"""Unit tests for lag_loop voice resolution (sync-run repair)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parents[1]
EXPERIMENTS = HERE / "experiments" / "sentence-first-agent"


def load(name: str):
    if name in sys.modules:
        return sys.modules[name]
    sys.path.insert(0, str(EXPERIMENTS))
    spec = importlib.util.spec_from_file_location(name, EXPERIMENTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[name] = module
    return module


def test_explicit_voices_cover_every_speaker():
    lag = load("lag_loop")
    rows = [{"speaker": "john_thomas"}, {"speaker": "steve_bang_lee"}]
    voices = lag.resolve_voices(["john_thomas=/j", "steve_bang_lee=/s"], None, rows)
    assert voices == [("john_thomas", "/j"), ("steve_bang_lee", "/s")]


def test_missing_voice_is_rejected():
    lag = load("lag_loop")
    rows = [{"speaker": "john_thomas"}, {"speaker": "steve_bang_lee"}]
    try:
        lag.resolve_voices(["john_thomas=/j"], None, rows)
    except SystemExit as exc:
        assert "steve_bang_lee" in str(exc)
    else:
        raise AssertionError("missing speaker checkpoint must fail")


def test_legacy_checkpoint_covers_a_single_speaker_run():
    lag = load("lag_loop")
    rows = [{"speaker": "steve_bang_lee"}, {"speaker": "steve_bang_lee"}]
    assert lag.resolve_voices([], "/checkpoints/steve", rows) == [("steve_bang_lee", "/checkpoints/steve")]


def test_legacy_checkpoint_does_not_guess_for_two_speakers():
    lag = load("lag_loop")
    rows = [{"speaker": "john_thomas"}, {"speaker": "steve_bang_lee"}]
    try:
        lag.resolve_voices([], "/one", rows)
    except SystemExit:
        pass
    else:
        raise AssertionError("--checkpoint must not cover a two-speaker run")


def test_apply_revisions_updates_target_and_note(tmp_path):
    import json

    lag = load("lag_loop")
    path = tmp_path / "translations.jsonl"
    path.write_text(
        json.dumps({"id": "s0001", "locale": "zh-Hans", "target": "第一句很长", "reviewNote": "pass"}) + "\n"
        + json.dumps({"id": "s0002", "locale": "zh-Hans", "target": "第二句", "reviewNote": "pass"}) + "\n",
        encoding="utf-8")
    assert lag.apply_revisions(tmp_path, {"s0001": {"target": "第一句", "note": "revised: lag trim"}}) == 1
    data = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert data[0]["target"] == "第一句"
    assert data[0]["reviewNote"] == "revised: lag trim"
    assert data[1] == {"id": "s0002", "locale": "zh-Hans", "target": "第二句", "reviewNote": "pass"}


def test_apply_revisions_leaves_untouched_rows_byte_identical(tmp_path):
    import json

    lag = load("lag_loop")
    path = tmp_path / "translations.jsonl"
    original = json.dumps({"id": "s0001", "locale": "ko", "target": "한 문장", "reviewNote": "pass"},
                          ensure_ascii=False)
    path.write_text(original + "\n", encoding="utf-8")
    assert lag.apply_revisions(tmp_path, {}) == 0
    assert path.read_text(encoding="utf-8").strip() == original


def _write_report(run, name, payload):
    (run / name).write_text(json.dumps(payload) + "\n", encoding="utf-8")


def test_lag_loop_refuses_text_cuts_before_the_cheaper_levers(tmp_path):
    lag = load("lag_loop")
    try:
        lag.require_levers(tmp_path, skip=False)
    except SystemExit as exc:
        assert "silence" in str(exc)
    else:
        raise AssertionError("text trimming must wait for silence trim / speed fit")


def test_lag_loop_accepts_after_silence_trim(tmp_path):
    lag = load("lag_loop")
    _write_report(tmp_path, "tts-silence-trim.json", {"savedSeconds": 170.0})
    found = lag.require_levers(tmp_path, skip=False)
    assert "silenceTrim" in found


def test_lag_loop_accepts_after_speed_fit(tmp_path):
    lag = load("lag_loop")
    _write_report(tmp_path, "speed-fit.json", {"summary": {"adjusted": 124}})
    found = lag.require_levers(tmp_path, skip=False)
    assert "speedFit" in found


def test_lag_loop_skip_flag_bypasses_the_gate(tmp_path):
    lag = load("lag_loop")
    assert lag.require_levers(tmp_path, skip=True) == {}


def test_orphan_spoken_forms_are_pruned(tmp_path):
    lag = load("lag_loop")
    path = tmp_path / "review.json"
    path.write_text(__import__("json").dumps({"spokenForms": {"1980 年": "一九八零年", "第 146 页": "第一百四十六页"}}),
                    encoding="utf-8")
    orphans = lag.prune_orphan_spoken_forms(path, ["然后在 1980 年，天花消灭了。"])
    assert orphans == ["第 146 页"]
    remaining = __import__("json").loads(path.read_text(encoding="utf-8"))["spokenForms"]
    assert remaining == {"1980 年": "一九八零年"}


def test_no_orphans_leaves_the_file_byte_identical(tmp_path):
    lag = load("lag_loop")
    path = tmp_path / "review.json"
    original = "{\"spokenForms\": {\"2024 年\": \"二零二四年\"}}"
    path.write_text(original, encoding="utf-8")
    assert lag.prune_orphan_spoken_forms(path, ["他在 2024 年退役。"]) == []
    assert path.read_text(encoding="utf-8") == original


def _local_run(run, monkeypatch, *extra):
    lag = load("lag_loop")
    (run / "tts").mkdir()
    (run / "tts" / "s0001.wav").write_bytes(b"previous")
    _write_report(run, "speech.jsonl", {"id": "s0001", "speaker": "eric_pilot"})
    _write_report(run, "sentences.jsonl", {"id": "s0001"})
    (run / "slices").mkdir()
    _write_report(run, "slices/slices.json", [{"id": "s0001", "budgetSeconds": 1}])
    _write_report(run, "schedule.json", {"summary": {"maxLagSeconds": 0, "sentencesOverLag8s": 0}})
    monkeypatch.setattr(sys, "argv", ["lag_loop.py", "--run", str(run), "--locale", "zh-Hans",
                                      "--local", "--python", sys.executable, "--execute", *extra])
    return lag


def test_wrong_backend_or_weights_leave_the_previous_render_intact(tmp_path, monkeypatch):
    lag = _local_run(tmp_path, monkeypatch, "--checkpoint", str(tmp_path), "--backend", "mlx")
    _write_report(tmp_path, "tts/tts-batches.jsonl", {"ids": ["s0001"]})
    with pytest.raises(SystemExit, match="conflicting render backends"):
        lag.main()
    sys.argv[-1] = "torch"
    with pytest.raises(SystemExit, match="mismatched torch weights"):
        lag.main()
    assert (tmp_path / "tts" / "s0001.wav").read_bytes() == b"previous"
    assert not (tmp_path / lag.PENDING_RENDER).exists()


def test_legacy_pending_torch_render_reuses_its_original_directory(tmp_path, monkeypatch):
    lag = _local_run(tmp_path, monkeypatch, "--checkpoint", str(tmp_path))
    _write_report(tmp_path, "tts/tts-batches.jsonl", {"ids": ["s0001"]})
    _write_report(tmp_path, lag.PENDING_RENDER, {"iteration": 1})
    source = lag.tts_identity.source_sha_for_speaker("eric_pilot")
    monkeypatch.setattr(lag, "checkpoint_weights_sha256", lambda _: source)
    calls = []
    monkeypatch.setattr(lag, "run", calls.append)
    assert lag.main() == 0
    render, finish = calls
    assert render[1].endswith("tts_sentences.py")
    assert render[render.index("--batch-size") + 1] == "8"
    assert render[render.index("--expect-checkpoint-sha256") + 1] == source
    assert render[render.index("--min-available-gib") + 1] == "15.0"
    assert render[render.index("--out") + 1] == str(tmp_path / "tts")
    assert finish[1].endswith("finish_run.py")


def test_mlx_renders_all_speakers_before_swapping_the_previous_takes(tmp_path, monkeypatch):
    lag = _local_run(tmp_path, monkeypatch, "--voice", "eric_pilot=/eric", "--voice", "john_thomas=/john")
    with (tmp_path / "speech.jsonl").open("a") as speech:
        speech.write(json.dumps({"id": "s0002", "speaker": "john_thomas"}) + "\n")
    _write_report(tmp_path, "tts/tts-mlx-manifest.json",
                  {"schemaVersion": "sentence-first-tts-mlx-v2", "seed": 11, "temperature": 0.65,
                   "repetitionPenalty": 1.04, "maxTokens": 640, "streamingIntervalSeconds": 0.5})
    _write_report(tmp_path, lag.PENDING_RENDER, {"iteration": 1, "backend": "mlx", "phase": "render"})
    for folder in ("tts-raw-before-trim", "tts-before-speed"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "s0001.wav").write_bytes(b"backup")
    pins = {name: lag.tts_identity.mlx_model_sha256(lag.tts_identity.source_sha_for_speaker(key))
            for name, key in (("eric", "eric_pilot"), ("john", "john_thomas"))}
    monkeypatch.setattr(lag, "checkpoint_weights_sha256", lambda path: pins[path.name])
    fail_second = True

    def render(command):
        if command[1].endswith("finish_run.py"):
            assert (tmp_path / "tts/s0002.wav").read_bytes() == b"john"
            return
        assert command[1].endswith("tts_mlx.py") and "--batch-size" not in command
        assert command[command.index("--min-available-gib") + 1] == "8.0"
        assert command[command.index("--seed") + 1] == "11"
        assert command[command.index("--temperature") + 1] == "0.65"
        assert command[command.index("--repetition-penalty") + 1] == "1.04"
        assert command[command.index("--max-tokens") + 1] == "640"
        assert command[command.index("--streaming-interval") + 1] == "0.5"
        name = Path(command[command.index("--checkpoint") + 1]).name
        assert command[command.index("--expect-model-sha256") + 1] == pins[name]
        out = Path(command[command.index("--out") + 1])
        assert out.parent != tmp_path and out.name == "tts"
        out.mkdir(parents=True, exist_ok=True)
        _write_report(out, "tts-mlx-manifest.json", {})
        if name == "john" and fail_second:
            raise RuntimeError("interrupted")
        (out / ("s0001.wav" if name == "eric" else "s0002.wav")).write_bytes(name.encode())

    monkeypatch.setattr(lag, "run", render)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "argv", [*sys.argv, "--seed", "8"])
        with pytest.raises(SystemExit, match="--seed differs"):
            lag.main()
    with pytest.raises(RuntimeError, match="interrupted"):
        lag.main()
    assert (tmp_path / "tts/s0001.wav").read_bytes() == b"previous"
    assert (tmp_path / "tts-raw-before-trim/s0001.wav").read_bytes() == b"backup"
    fail_second = False
    assert lag.main() == 0
    assert (tmp_path / "tts/s0001.wav").read_bytes() == b"eric"
    for old in ("tts-raw-before-trim", "tts-before-speed", lag.PENDING_RENDER, lag.STAGING):
        assert not (tmp_path / old).exists()
