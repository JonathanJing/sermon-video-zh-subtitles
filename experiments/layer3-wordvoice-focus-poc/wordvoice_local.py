#!/usr/bin/env python3
"""Local (Apple Silicon / CPU) loader for WordVoice.

The upstream inference script hardcodes several CUDA assumptions that only fail
off-GPU. This module keeps them in one place so the experiment stays reproducible:

  1. get_dsp.extract_words_dsp calls the CREPE F0 extractor with device='cuda'.
  2. MMSFA_Aligner defaults to cuda:0 (it already falls back to cpu).
  3. model weights are loaded with map_location tied to the same device choice.

Nothing here changes the upstream repository on disk.
"""
from __future__ import annotations

import sys
from pathlib import Path


def prepare(repo: Path, device: str = "cpu"):
    """Import upstream modules, build the two globals eval() expects, return the module."""
    repo = repo.resolve()
    for path in (
        repo,
        repo / "CosyVoice",
        repo / "CosyVoice" / "third_party" / "Matcha-TTS",
        repo / "xxh_tools",
    ):
        if not path.is_dir():
            raise SystemExit("missing WordVoice path: %s" % path)
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))

    import get_dsp
    import wordvoice_infer as wv
    from cosyvoice.cli.cosyvoice import WordVoice
    from get_timestamp_mmsfa import MMSFA_Aligner

    checkpoints = repo / "checkpoints"
    base = checkpoints / "Fun-CosyVoice3-0.5B"
    weights = checkpoints / "WordVoice-base-0.5B"
    if not (weights / "wordvoice_fm.pt").is_file():
        raise SystemExit("WordVoice weights missing: %s" % weights)

    wv.Aligner_Model = MMSFA_Aligner(model_path=str(checkpoints / "mms_fa"), device=device)
    wv.wordvoice = WordVoice(
        model_dir=str(base),
        llm_path=str(weights / "wordvoice_llm_zh.pt"),
        flow_path=str(weights / "wordvoice_fm.pt"),
        hyper_yaml_path=str(repo / "config" / "wordvoice.yaml"),
        fp16=False,
        load_trt=False,
    )

    def cpu_extract_words_dsp(wav_path, words):
        result = get_dsp.extract_f0_energy_crepe_words(
            wav_path, words, log_f0=True, log_energy=True, device=device
        )
        return (
            result["f0_words"].tolist(),
            result["energy_words"].tolist(),
            result["tone_words"].tolist(),
            result["boundary_words"].tolist(),
        )

    wv.extract_words_dsp = cpu_extract_words_dsp
    return wv
