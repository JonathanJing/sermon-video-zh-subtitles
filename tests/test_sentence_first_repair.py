"""Exercise the repair CLI without loading a model or touching the host's render lock."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shlex
import signal
import subprocess
import sys
from types import SimpleNamespace
import wave

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments" / "sentence-first-agent"))
import repair_sentence as repair  # noqa: E402


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(repair.render_lock, "DEFAULT_PATH", tmp_path / "renderer.lock")
    monkeypatch.setattr(repair.render_lock, "load_warning", lambda: None)
    root = tmp_path / "run with spaces"
    root.mkdir()
    rows = [{"id": sid, "speaker": "eric_pilot", "language": "Spanish", "spokenText": "Hola."}
            for sid in ("s0001", "s0002", "s0003")]
    (root / "speech.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    (root / "decisions.json").write_text('{"sync":true}')
    for folder in ("tts", "tts-raw-before-trim", "tts-before-speed"):
        (root / folder).mkdir()
        for row in rows:
            (root / folder / f"{row['id']}.wav").write_bytes(f"old {folder} {row['id']}".encode())
    return root


def snapshot(run):
    return {path.relative_to(run): path.read_bytes() for path in run.rglob("*") if path.is_file()}


def cli(run):
    return ["--run", str(run), "--id", "s0002", "--locale", "es", "--local",
            "--voice", "eric_pilot=/voice", "--voice", "another=/other", "--apply"]


def test_rejects_unidentified_or_conflicting_takes_even_with_explicit_backend(run):
    before = snapshot(run)
    with pytest.raises(SystemExit, match="identity"):
        repair.main([*cli(run), "--backend", "mlx"])
    assert snapshot(run) == before
    (run / "tts/tts-batches.jsonl").write_text('{"ids":["s0001","s0002"]}\n')
    with pytest.raises(SystemExit, match="cannot repair a torch run with mlx"):
        repair.main([*cli(run), "--backend", "mlx"])


def test_mlx_missing_runtime_preserves_current_take_and_both_backups(run):
    (run / "tts/tts-mlx-manifest.json").write_text("{}")
    before = snapshot(run)
    with pytest.raises(FileNotFoundError):
        repair.main([*cli(run), "--python", str(run / "missing")])
    assert snapshot(run) == before


@pytest.mark.parametrize("reason,code,signum", [
    ("memory admission failed: 2.0 GiB available", 1, None),
    ("MLX: checkpoint weights differ", 3, None),
    ("", None, signal.SIGTERM),
    ("", None, signal.SIGKILL),
])
def test_nested_mlx_failure_reaches_the_worker_without_a_traceback(run, reason, code, signum):
    (run / "tts/tts-mlx-manifest.json").write_text("{}")
    before = snapshot(run)
    runtime = run.parent / "simulated-mlx-python"
    body = (f"import os; os.kill(os.getpid(), {int(signum)})" if signum else
            f"import sys; print({reason!r}, file=sys.stderr); sys.exit({code})")
    runtime.write_text(f"#!{sys.executable}\n{body}\n")
    runtime.chmod(0o755)
    done = subprocess.run([sys.executable, repair.__file__, *cli(run), "--python", str(runtime)],
                          capture_output=True, text=True)
    assert done.returncode == (128 + signum if signum else code)
    assert done.stderr.splitlines() == ([f"TTS_RENDERER_SIGNAL {int(signum)}"] if signum else [reason])
    assert snapshot(run) == before
    assert not list(run.glob(".tts-repair-*"))


def test_manual_repair_keeps_nondefault_mlx_settings(run, capsys):
    (run / "tts/tts-mlx-manifest.json").write_text(json.dumps({
        "seed": 11, "temperature": 0.8, "repetitionPenalty": 1.08, "maxTokens": 411,
        "streamingIntervalSeconds": 0.5, "speakers": {"eric_pilot": {"voice": "original"}},
    }))
    assert repair.main(cli(run)[:-1]) == 0
    plan = json.loads(capsys.readouterr().out.splitlines()[0])
    command = plan["command"]
    for flag, value in (("--seed", "11"), ("--temperature", "0.8"), ("--repetition-penalty", "1.08"),
                        ("--max-tokens", "411"), ("--streaming-interval", "0.5"), ("--voice", "original")):
        assert command[command.index(flag) + 1] == value
    with pytest.raises(SystemExit, match="seed differs"):
        repair.main([*cli(run), "--seed", "7"])


def test_mlx_checks_round_and_audio_and_prints_the_actual_player(run, monkeypatch, capsys):
    manifest = run / "tts/tts-mlx-manifest.json"
    manifest.write_text("{}")
    rounds = []

    def renderer(command, **kwargs):
        arg = lambda key: command[command.index(key) + 1]
        assert Path(command[1]).name == "tts_mlx.py" and arg("--checkpoint") == "/voice"
        assert json.loads(Path(arg("--only-ids-file")).read_text()) == ["s0002"]
        assert arg("--expect-model-sha256") == "b" * 64 and arg("--seed") == "7"
        rounds.append(arg("--repair-round"))
        # The renderer is responsible for the atomic replacement and stale backup cleanup.
        target = run / "tts/s0002.wav"
        target.write_bytes(rounds[-1].encode())
        for folder in ("tts-raw-before-trim", "tts-before-speed"):
            (run / folder / target.name).unlink(missing_ok=True)
        take = {"repairRound": rounds[-1], "wavSha256": hashlib.sha256(target.read_bytes()).hexdigest()}
        manifest.write_text(json.dumps({"sentences": {"s0002": take}}))
        return subprocess.CompletedProcess(command, 0, stdout='{"repairedIds":["s0002"]}\n')

    monkeypatch.setattr(repair.subprocess, "run", renderer)
    args = [*cli(run), "--backend", "mlx", "--expect-model-sha256", "b" * 64]
    for extra in (["--repair-round", "r1"], [], []):
        assert repair.main([*args, *extra]) == 0
    assert rounds[0] == "r1" and len(set(rounds)) == 3
    receipt = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert receipt["repairedIds"] == ["s0002"]
    finish, player = map(shlex.split, receipt["next"])
    assert finish[2:] == ["--run", str(run), "--restore-raw", "--no-video", "--gap", "0.05"]
    assert player == ["open", str(run / "review-player.html")]
    # A stale receipt or a different file cannot turn an empty renderer response into a repair.
    monkeypatch.setattr(repair.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="{}"))
    with pytest.raises(SystemExit, match="did not confirm"):
        repair.main(args)


@pytest.fixture
def torch_run(run):
    (run / "tts/tts-batches.jsonl").write_text('{"ids":["s0001","s0002"],"seed":7,"batchSize":2}\n')
    (run / "tts/tts-log.jsonl").write_text('{"id":"s0003","batchSize":1}\n')
    return run


def torch_renderer(command, *, check, pass_fds):
    arg = lambda key: command[command.index(key) + 1]
    ids = json.loads(Path(arg("--only-ids-file")).read_text())
    assert ids == ["s0001", "s0002"] and check and pass_fds
    assert Path(command[1]).name == "tts_sentences.py" and arg("--batch-size") == "2"
    assert arg("--device") == "mps" and arg("--dtype") == "float32"
    assert arg("--seed") == "7"
    assert "--expect-checkpoint-sha256" in command
    with pytest.raises(SystemExit, match="another TTS renderer"):
        repair.render_lock.acquire("competitor")
    staged = Path(arg("--out"))
    assert staged != Path(arg("--speech")).parent / "tts"
    for sid in ids:
        with wave.open(str(staged / f"{sid}.wav"), "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", ""))
            wav.writeframes(b"\x01\x00" * 16)
    (staged / "tts-batches.jsonl").write_text(json.dumps({"ids": ids, "batchSize": 2}) + "\n")
    (staged / "tts-log.jsonl").write_text("".join(json.dumps({"id": sid, "batchSize": 2}) + "\n" for sid in ids))


def test_torch_repair_refuses_a_different_seed(torch_run):
    before = snapshot(torch_run)
    with pytest.raises(SystemExit, match="seed differs"):
        repair.main([*cli(torch_run), "--seed", "4"])
    assert snapshot(torch_run) == before


def test_torch_repair_commits_complete_original_window_and_appends_logs(torch_run, monkeypatch, capsys):
    monkeypatch.setattr(repair.subprocess, "run", torch_renderer)
    before = snapshot(torch_run)
    assert repair.main(cli(torch_run)) == 0
    receipt = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert receipt["mode"] == "torch" and receipt["repairedIds"] == ["s0001", "s0002"]
    after = snapshot(torch_run)
    for path, data in before.items():
        if path.name == "s0003.wav":
            assert after[path] == data
        elif path.suffix == ".wav":
            if path.parent.name == "tts":
                assert after[path].startswith(b"RIFF")
            else:
                assert path not in after
    assert [r["id"] for r in repair.read_rows(torch_run / "tts/tts-log.jsonl")] == ["s0003", "s0001", "s0002"]
    assert len(repair.read_rows(torch_run / "tts/tts-batches.jsonl")) == 2


@pytest.mark.parametrize("failure", ["renderer", "missing_take", "bad_log", "replace"])
def test_torch_failed_window_leaves_old_takes_backups_and_logs_intact(torch_run, monkeypatch, failure):
    def renderer(command, **kwargs):
        torch_renderer(command, **kwargs)
        staged = Path(command[command.index("--out") + 1])
        if failure == "renderer":
            raise subprocess.CalledProcessError(1, command)
        if failure == "missing_take":
            (staged / "s0002.wav").unlink()
        if failure == "bad_log":
            (staged / "tts-log.jsonl").write_text("")

    replace = Path.replace

    def fail_once(path, target):
        if failure == "replace" and path.name == "tts-log.jsonl" and path.parent.name.startswith(".tts-repair-"):
            raise OSError("log replacement failed")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_once)
    monkeypatch.setattr(repair.subprocess, "run", renderer)
    before = snapshot(torch_run)
    with pytest.raises((subprocess.CalledProcessError, OSError, SystemExit)):
        repair.main([*cli(torch_run), "--backend", "torch"])
    assert snapshot(torch_run) == before
    with repair.render_lock.locked("next repair"):
        pass


def test_torch_restart_rolls_back_interrupted_commit_before_the_next_render(torch_run, monkeypatch):
    before = snapshot(torch_run)
    out = torch_run / "tts"
    interrupted = out / ".tts-repair-interrupted"
    ids = ["s0001", "s0002"]
    targets, stale = repair.window_paths(torch_run, ids)
    for path in targets + stale:
        saved = interrupted / "previous" / path.relative_to(torch_run)
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.hardlink_to(path)
    (interrupted / "ids.json").write_text(json.dumps(ids))
    (interrupted / "committing").touch()
    (out / "s0001.wav").unlink()
    (out / "s0001.wav").write_bytes(b"partially installed")
    (torch_run / "tts-before-speed/s0002.wav").unlink()

    def stop_after_recovery(command, **kwargs):
        assert not interrupted.exists()
        for path, old in before.items():
            assert (torch_run / path).read_bytes() == old
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(repair.subprocess, "run", stop_after_recovery)
    with pytest.raises(subprocess.CalledProcessError):
        repair.main(cli(torch_run))
    assert snapshot(torch_run) == before


def test_manual_followup_rebuilds_speed_fit_and_schedule_from_raw_takes(run, monkeypatch):
    import finish_run

    rows = [{"id": f"s{i + 1:04d}", "start": i, "end": i + 1, "english": "Hi."} for i in range(3)]
    (run / "sentences.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    (run / "translations.jsonl").write_text("".join(json.dumps({"id": r["id"], "target": "Hola."}) + "\n" for r in rows))
    (run / "review.json").write_text('{"locale":"es","speaker":"eric_pilot"}')
    (run / "speed-fit.json").write_text('{"summary":{"adjusted":999}}')
    # s0001 had both processing steps, s0002 has just been repaired, s0003 only had speed fitting.
    for folder in ("tts-before-speed", "tts-raw-before-trim"):
        (run / folder / "s0002.wav").unlink()
    (run / "tts-raw-before-trim/s0003.wav").unlink()
    for i, folder in enumerate(("tts-raw-before-trim", "tts", "tts-before-speed"), 1):
        with wave.open(str(run / folder / f"s{i:04d}.wav"), "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", ""))
            wav.writeframes(b"\x01\x00" * (2400 * i))

    def command(args, **kwargs):
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"review mp3")
            return subprocess.CompletedProcess(args, 0)
        return subprocess.run(args, **kwargs)

    monkeypatch.setattr(finish_run, "subprocess", SimpleNamespace(run=command))
    monkeypatch.setattr(sys, "argv", shlex.split(repair.next_steps(run)[0])[1:])
    assert finish_run.main() == 0
    assert json.loads((run / "speed-fit.json").read_text())["summary"]["adjusted"] == 0
    schedule = json.loads((run / "schedule.json").read_text())
    assert schedule["summary"]["gapSeconds"] == 0.05
    assert [r["dubSeconds"] for r in schedule["sentences"]] == [0.1, 0.2, 0.3]
    assert (run / "review-player.html").is_file()
