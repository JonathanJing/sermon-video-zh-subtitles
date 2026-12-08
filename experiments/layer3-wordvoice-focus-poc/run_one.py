#!/usr/bin/env python3
"""Ad-hoc single synthesis for diagnosing WordVoice behaviour (not a POC arm)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from wordvoice_local import prepare


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wordvoice-repo", type=Path, required=True)
    parser.add_argument("--prompt-audio", type=Path, required=True)
    parser.add_argument("--prompt-text", required=True)
    parser.add_argument("--text", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lang", default="zh")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args(argv)

    wv = prepare(args.wordvoice_repo, device=args.device)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    wv.eval(
        args.prompt_text,
        str(args.prompt_audio),
        args.text,
        {},
        str(args.out),
        args.lang,
    )
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
