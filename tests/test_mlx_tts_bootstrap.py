"""The one-command MLX runtime and weight bootstrap."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import bootstrap_mlx_tts as bootstrap  # noqa: E402
import tts_identity  # noqa: E402


def write_conversion(folder: Path, weights: bytes = b"converted") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.safetensors").write_bytes(weights)
    (folder / "config.json").write_text(json.dumps({"quantization": {"bits": 8, "group_size": 64, "mode": "affine"},
                                                    "talker_config": {}}), encoding="utf-8")


def fake_entry(weights: bytes = b"converted") -> dict:
    return {"speakerKey": "eric_pilot", "speakerId": "eric_geiger", "sourceSha256": "75d28ce6" + "0" * 56,
            "dirName": "checkpoint-75d28ce6-mlx8bit", "expectedSha256": hashlib.sha256(weights).hexdigest()}


def test_targets_cover_every_pinned_speaker():
    entries = bootstrap.targets()
    keys = {entry["speakerKey"] for entry in entries}
    assert keys == {"eric_pilot", "steve_bang_lee", "john_thomas", "doug_fields"}
    for entry in entries:
        assert entry["dirName"] == f"checkpoint-{entry['sourceSha256'][:8]}-mlx8bit"
        assert entry["expectedSha256"] == tts_identity.mlx_model_sha256(entry["sourceSha256"])


def test_locate_accepts_any_registered_prefix_and_only_matching_bytes(tmp_path):
    entry = fake_entry()
    short = tmp_path / "checkpoint-75d28-mlx8bit"
    long = tmp_path / "checkpoint-75d28ce6-mlx8bit"
    write_conversion(short)
    assert bootstrap.locate(tmp_path, entry) == short
    write_conversion(long)
    assert bootstrap.locate(tmp_path, entry) == long            # the longest matching prefix wins
    (long / "model.safetensors").write_bytes(b"other weights")
    assert bootstrap.locate(tmp_path, entry) == short
    (short / "model.safetensors").write_bytes(b"other weights")
    assert bootstrap.locate(tmp_path, entry) is None
    assert bootstrap.weight_problems(tmp_path, [entry])


def test_locate_rejects_a_conversion_with_other_quantization(tmp_path):
    entry = fake_entry()
    folder = tmp_path / "checkpoint-75d28-mlx8bit"
    write_conversion(folder)
    (folder / "config.json").write_text(json.dumps({"quantization": {"bits": 4, "group_size": 64, "mode": "affine"}}))
    assert bootstrap.locate(tmp_path, entry) is None


def test_dry_run_plans_without_touching_the_disk(tmp_path, capsys):
    exit_code = bootstrap.main(["--dry-run", "--env", str(tmp_path / "env"), "--runtime", str(tmp_path / "rt")])
    assert exit_code == 0
    plan = json.loads(capsys.readouterr().out)
    actions = [action["action"] for action in plan["actions"]]
    assert actions[:3] == ["python", "venv", "pip"]
    assert sum(action == "weights" for action in actions) == 4
    assert not (tmp_path / "env").exists() and not (tmp_path / "rt").exists()


def test_from_host_copies_the_matching_prefix(tmp_path):
    entry = fake_entry()
    peer = tmp_path / "peer"
    write_conversion(peer / "checkpoint-75d28-mlx8bit")
    calls = []

    def run(argv, **kwargs):
        argv = [str(part) for part in argv]
        calls.append(argv)
        if argv[0] == "ssh":
            return subprocess.CompletedProcess(argv, 0, stdout=f"/Users/peer/tts-runtime/checkpoint-75d28-mlx8bit\n",
                                              stderr="")
        destination = Path(argv[-1])
        destination.mkdir(parents=True, exist_ok=True)
        for name in ("model.safetensors", "config.json"):
            (destination / name).write_bytes((peer / "checkpoint-75d28-mlx8bit" / name).read_bytes())
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    result = bootstrap.ensure_weights(tmp_path / "rt", entry, python=Path("/usr/bin/python3"),
                                      from_host="mbp16", run=run)
    assert result["action"] == "copied"
    assert (tmp_path / "rt/checkpoint-75d28-mlx8bit/model.safetensors").read_bytes() == b"converted"
    assert any(call[0] == "rsync" and "mbp16:" in call[-2] for call in calls)


def test_from_host_refuses_when_the_peer_has_no_matching_conversion(tmp_path):
    entry = fake_entry()
    run = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, stdout="/Users/peer/tts-runtime/checkpoint-aaaaaaaa-mlx8bit\n", stderr="")
    with pytest.raises(SystemExit, match="没有登记权重"):
        bootstrap.ensure_weights(tmp_path / "rt", entry, python=Path("/usr/bin/python3"), from_host="mbp16", run=run)


def test_env_report_matches_the_pinned_versions(tmp_path):
    good = json.dumps({"python": bootstrap.PYTHON_VERSION, **bootstrap.PINS})
    run = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, stdout=good + "\n", stderr="")
    env = tmp_path / "env"
    (env / "bin").mkdir(parents=True)
    (env / "bin/python").write_bytes(b"")
    assert bootstrap.env_problems(env, run=run) == []
    stale = json.dumps({"python": bootstrap.PYTHON_VERSION, **{**bootstrap.PINS, "mlx": "0.31.0"}})
    run = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, stdout=stale + "\n", stderr="")
    problems = bootstrap.env_problems(env, run=run)
    assert problems and "0.31.0" in problems[0]
