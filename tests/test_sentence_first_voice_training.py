"""Training entry: staging, MPS substitutions, seed and report binding.

The 2026-12-08 three-speaker run trained a new speaker with an ad-hoc command line: every epoch
wrote 11.7 GB into a Synology Drive path, the trainer had to be hand-edited for Metal, and the
seed was not recorded. These tests pin the entry that replaced it, using a fake trainer so no GPU
or model download is needed.
"""

import json
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import train_speaker_voice as V  # noqa: E402


FAKE_TRAINER = '''# stub of Qwen3-TTS finetuning/sft_12hz.py
import argparse
import os
import sys
import types

sys.modules.setdefault("torch", types.SimpleNamespace(bfloat16="bf16", float32="fp32",
                                                      manual_seed=lambda *_: None))
import torch

target_speaker_embedding = None


def Accelerator(**kwargs):
    return kwargs


def train():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init_model_path"); parser.add_argument("--output_model_path")
    parser.add_argument("--train_jsonl"); parser.add_argument("--batch_size"); parser.add_argument("--lr")
    parser.add_argument("--num_epochs"); parser.add_argument("--speaker_name")
    args = parser.parse_args()
    accelerator = Accelerator(gradient_accumulation_steps=4, mixed_precision="bf16", log_with="tensorboard")
    model = build_model()
    for epoch in range(int(args.num_epochs)):
        out = os.path.join(args.output_model_path, "checkpoint-epoch-%d" % epoch)
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "model.safetensors"), "wb") as handle:
            handle.write(b"weights-%d" % epoch)
        with open(os.path.join(out, "config.json"), "w") as handle:
            handle.write("{}")
    print("done", accelerator is not None, model)


def build_model():
    return load(torch_dtype=torch.bfloat16, attn_implementation="flash_attention_2")


def load(**kwargs):
    return kwargs


if __name__ == "__main__":
    train()
'''


def make_wav(path: Path, seconds: float = 0.5, rate: int = 24000) -> Path:
    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames)
    return path


def build_corpus(tmp_path: Path, rows: int = 2):
    clips = [make_wav(tmp_path / f"clip-{index}.wav") for index in range(rows)]
    reference = make_wav(tmp_path / "reference.wav", 1.0)
    corpus = tmp_path / "train_raw.jsonl"
    corpus.write_text(
        "".join(json.dumps({"audio": str(clip), "text": f"line {index}", "ref_audio": str(reference)}) + "\n"
                for index, clip in enumerate(clips)),
        encoding="utf-8")
    return corpus, reference


def test_seed_lands_right_after_the_torch_import(tmp_path):
    trainer = tmp_path / "trainer"
    trainer.mkdir()
    (trainer / "sft_12hz.py").write_text(FAKE_TRAINER, encoding="utf-8")
    stage = tmp_path / "stage"
    stage.mkdir()
    info = V.apply_patches(trainer, stage, seed=11)
    patched = Path(info["patched"]).read_text(encoding="utf-8")
    assert 'attn_implementation="sdpa"' in patched
    assert "torch_dtype=torch.float32" in patched
    assert 'mixed_precision="no"' in patched
    assert "import torch\ntorch.manual_seed(11)\n" in patched
    assert info["seed"] == 11
    assert len(info["applied"]) == 3
    assert info["sourceSha256"] != info["patchedSha256"]


def test_a_changed_upstream_file_fails_loudly(tmp_path):
    trainer = tmp_path / "trainer"
    trainer.mkdir()
    (trainer / "sft_12hz.py").write_text("# nothing to replace here\n", encoding="utf-8")
    stage = tmp_path / "stage"
    stage.mkdir()
    try:
        V.apply_patches(trainer, stage, seed=1)
    except SystemExit as exc:
        assert "not unique" in str(exc)
    else:
        raise AssertionError("a trainer without the expected hooks must not be patched silently")


def test_corpus_problems_are_listed(tmp_path):
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(json.dumps({"audio": str(tmp_path / "missing.wav"), "text": "x"}) + "\n",
                      encoding="utf-8")
    rows, problems = V.load_corpus(corpus, None)
    assert rows == []
    assert any("missing audio" in problem for problem in problems)


def test_empty_transcript_is_reported(tmp_path):
    clip = make_wav(tmp_path / "clip.wav")
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(json.dumps({"audio": str(clip), "text": "  "}) + "\n", encoding="utf-8")
    _, problems = V.load_corpus(corpus, None)
    assert any("empty transcript" in problem for problem in problems)


def test_reference_is_applied_to_every_row(tmp_path):
    corpus, reference = build_corpus(tmp_path)
    rows, problems = V.load_corpus(corpus, reference)
    assert not problems
    assert {row["ref_audio"] for row in rows} == {str(reference.resolve())}

FAKE_PREPARE = """# stub of Qwen3-TTS finetuning/prepare_data.py
import argparse, json
parser = argparse.ArgumentParser()
parser.add_argument("--device"); parser.add_argument("--tokenizer_model_path")
parser.add_argument("--input_jsonl"); parser.add_argument("--output_jsonl")
args = parser.parse_args()
with open(args.input_jsonl) as source, open(args.output_jsonl, "w") as target:
    for line in source:
        row = json.loads(line)
        row["audio_codes"] = [[1, 2, 3]]
        target.write(json.dumps(row) + "\\n")
"""


def test_end_to_end_staging_and_report(tmp_path, monkeypatch, capsys):
    trainer = tmp_path / "trainer"
    trainer.mkdir()
    (trainer / "sft_12hz.py").write_text(FAKE_TRAINER, encoding="utf-8")
    (trainer / "prepare_data.py").write_text(FAKE_PREPARE, encoding="utf-8")
    base = tmp_path / "base"
    base.mkdir()
    corpus, reference = build_corpus(tmp_path, rows=3)
    out = tmp_path / "evidence"
    stage = tmp_path / "stage"
    monkeypatch.setattr(sys, "argv", [
        "train_speaker_voice.py",
        "--corpus", str(corpus), "--reference", str(reference),
        "--trainer-repo", str(trainer), "--base-model", str(base),
        "--speaker-key", "esther_chung", "--speaker-name", "esther_chung",
        "--out", str(out), "--stage-root", str(stage),
        "--runtime-python", sys.executable, "--epochs", "2",
        "--keep-checkpoint-epoch", "1",
    ])
    assert V.main() == 0
    printed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    report = json.loads((out / "training-report.json").read_text(encoding="utf-8"))
    assert report["published"]["epoch"] == "checkpoint-epoch-1"
    assert report["corpus"]["rows"] == 3
    assert report["booking"]["seed"] == 7
    assert report["admission"]["productionTrainingAdmission"] is False
    assert report["machineScreen"]["status"] == "not_run"
    assert [step["name"] for step in report["steps"]] == ["prepare", "sft"]
    assert (out / "checkpoint-epoch-1" / "model.safetensors").is_file()
    assert not (out / "checkpoint-epoch-0").exists()
    assert report["published"]["modelSafetensorsSha256"] == printed["sha256"]
    assert not stage.exists(), "the local stage is removed once the checkpoint is published"
