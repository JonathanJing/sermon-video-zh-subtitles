#!/usr/bin/env python3
"""Build a blind listening page from a rendered WordVoice focus run directory."""
from __future__ import annotations

import argparse
import html
import json
import random
from pathlib import Path

QUESTIONS = [
    ("focus", "重音落在哪个词上？（可多选一次）"),
    ("natural", "自然度 1-5 分（1 = 明显机械/一顿一顿，5 = 像真人）"),
    ("speaker", "这是不是同一位讲员？（是 / 否 / 不确定）"),
]


def load_run(run_dir: Path) -> tuple[dict, list[dict]]:
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    arms = manifest.get("arms") or []
    if not arms:
        raise SystemExit("manifest has no arms; run render_wordvoice.py --execute first")
    for arm in arms:
        path = Path(arm["audioPath"])
        if not path.is_file():
            raise SystemExit("missing audio for %s: %s" % (arm["armId"], path))
    return manifest, arms


def build(run_dir: Path) -> Path:
    manifest, arms = load_run(run_dir)
    order = [arm["armId"] for arm in arms]
    random.Random(manifest.get("planSha256") or "seed").shuffle(order)
    by_id = {arm["armId"]: arm for arm in arms}

    rows = []
    for position, arm_id in enumerate(order, start=1):
        arm = by_id[arm_id]
        controls = json.dumps(arm.get("controlDict") or {}, ensure_ascii=False, sort_keys=True)
        rows.append(
            "<section class=card><h2>候选 %d</h2>"
            "<audio controls preload=none src=%s></audio>"
            "<p class=meta>时长 %ss · %s</p>%s"
            "<details><summary>作答</summary>%s</details></section>"
            % (
                position,
                html.escape(Path(arm["audioPath"]).name),
                arm.get("durationSeconds", "?"),
                html.escape(arm_id) if manifest.get("reveal") else "候选 %d" % position,
                "<p class=meta>控制：<code>%s</code></p>" % html.escape(controls)
                if manifest.get("reveal")
                else "",
                "".join(
                    "<div class=q><label>%s</label><input name=%s value=%d>"
                    "<input name=%s value=%d placeholder=备注></div>"
                    % (html.escape(text), key, position, key + "-note", position)
                    for key, text in QUESTIONS
                ),
            )
        )

    reveal = "".join(
        "<li>候选 %d → %s（%s）</li>"
        % (position, html.escape(arm_id), html.escape(by_id[arm_id].get("label", "")))
        for position, arm_id in enumerate(order, start=1)
    )
    page = """<!doctype html><html lang=zh-Hans><meta charset=utf-8>
<title>WordVoice 焦点盲听 · %s</title>
<style>
body{font-family:system-ui,-apple-system,"PingFang SC",sans-serif;margin:2rem auto;max-width:52rem;line-height:1.6}
.card{border:1px solid #d0d7de;border-radius:10px;padding:1rem 1.25rem;margin:1rem 0}
h1{font-size:1.3rem}h2{font-size:1rem;margin:.2rem 0 .6rem}
.meta{color:#57606a;font-size:.85rem}
code{background:#f6f8fa;padding:.1rem .3rem;border-radius:4px;font-size:.85rem}
details{margin-top:.8rem}.q{display:flex;gap:.5rem;align-items:center;margin:.3rem 0}
.q label{min-width:18rem}.q input[type=number]{width:5rem}
.warn{background:#fff8c5;border:1px solid #d4a72c;border-radius:8px;padding:.75rem 1rem}
</style>
<h1>WordVoice 单句焦点盲听</h1>
<p class=warn>本页是 shadow POC：音频为机器生成，未经人工听审、不可发布。顺序已按 plan 哈希固定打乱，
页面不显示候选身份；听完再展开页尾对照。</p>
%s
<h2>对照答案</h2><details><summary>展开</summary><ol>%s</ol></details>
""" % (
        html.escape(manifest.get("planSha256", "")[:12]),
        "\n".join(rows),
        reveal,
    )
    out = run_dir / "listen.html"
    out.write_text(page, encoding="utf-8")
    print("wrote %s (%d candidates)" % (out, len(order)))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    build(parser.parse_args(argv).run_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
