#!/usr/bin/env python3
"""Build a blind listening page for a rendered focus run directory.

The page is static but, when served by serve_review.py, posts each judgement to
/api/answers so several people on the LAN can rate from their own devices.
"""
from __future__ import annotations

import argparse
import html
import json
import random
from pathlib import Path


def load_run(run_dir: Path) -> tuple[dict, list[dict]]:
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit("manifest.json missing; render some arms first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    arms = manifest.get("arms") or []
    if not arms:
        raise SystemExit("manifest has no arms; run render_wordvoice.py --execute first")
    for arm in arms:
        if not Path(arm["audioPath"]).is_file():
            raise SystemExit("missing audio for %s: %s" % (arm["armId"], arm["audioPath"]))
    return manifest, arms


def build(run_dir: Path) -> Path:
    manifest, arms = load_run(run_dir)
    order = [arm["armId"] for arm in arms]
    random.Random(manifest.get("planSha256") or "seed").shuffle(order)
    by_id = {arm["armId"]: arm for arm in arms}

    (run_dir / "blind-order.json").write_text(
        json.dumps({"order": order, "note": "position 1..n maps to armId"}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    cards = []
    for position, arm_id in enumerate(order, start=1):
        arm = by_id[arm_id]
        cards.append(
            "<section class=card data-pos=%d>"
            "<div class=row><h2>候选 %d</h2><span class=meta>时长 %ss</span></div>"
            "<audio controls preload=metadata src=%s></audio>"
            "<div class=q><label>重音落在哪个字或词上</label>"
            "<input id=q-focus-%d data-q=focus placeholder='例如 压倒了 / 撒但 / 听不出'></div>"
            "<div class=q><label>自然度 1-5 分（1 = 明显机械或一顿一顿，5 = 像真人）</label>"
            "<input id=q-natural-%d data-q=natural type=number min=1 max=5 step=1 inputmode=numeric></div>"
            "<div class=q><label>这是不是同一位讲员？</label>"
            "<select id=q-speaker-%d data-q=speaker><option value=''>未选择</option>"
            "<option>是</option><option>否</option><option>不确定</option></select></div>"
            "<button onclick=submitOne(%d)>提交这条</button> <span class=status id=status-%d></span>"
            "</section>"
            % (
                position,
                position,
                arm.get("durationSeconds", "?"),
                html.escape(Path(arm["audioPath"]).name),
                position,
                position,
                position,
                position,
                position,
            )
        )

    reveal = "".join(
        "<li>候选 %d → %s（%s）</li>"
        % (position, html.escape(arm_id), html.escape(by_id[arm_id].get("label", "")))
        for position, arm_id in enumerate(order, start=1)
    )
    controls_dump = "".join(
        "<li>%s：<code>%s</code></li>"
        % (html.escape(arm_id), html.escape(json.dumps(arm.get("controlDict") or {}, ensure_ascii=False, sort_keys=True)))
        for arm_id, arm in by_id.items()
    )

    script = """
const DEVICE_KEY = "wv-review-device";
const deviceInput = document.getElementById("device");
deviceInput.value = localStorage.getItem(DEVICE_KEY) || "";
deviceInput.addEventListener("change", function () {
  localStorage.setItem(DEVICE_KEY, deviceInput.value.trim());
});

async function submitOne(position) {
  const card = document.querySelector('section.card[data-pos="' + position + '"]');
  const status = document.getElementById("status-" + position);
  const payload = {
    planSha256: PLAN_SHA,
    candidate: position,
    device: deviceInput.value.trim() || "unknown",
    focus: card.querySelector("[data-q=focus]").value.trim(),
    natural: card.querySelector("[data-q=natural]").value.trim(),
    speaker: card.querySelector("[data-q=speaker]").value
  };
  if (!payload.focus && !payload.natural && !payload.speaker) {
    status.textContent = "先回答至少一项";
    return;
  }
  try {
    const response = await fetch("/api/answers", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload)
    });
    if (!response.ok) { throw new Error("HTTP " + response.status); }
    status.textContent = "已提交";
    card.querySelector("button").disabled = true;
  } catch (error) {
    status.textContent = "提交失败（" + error.message + "），可先把答案记在备注里";
  }
}
""".replace("PLAN_SHA", json.dumps(manifest.get("planSha256", "")))

    page = """<!doctype html><html lang=zh-Hans><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>WordVoice 焦点盲听</title>
<style>
:root{color-scheme:light dark}
body{font-family:system-ui,-apple-system,"PingFang SC",sans-serif;margin:0 auto;padding:1rem;max-width:52rem;line-height:1.6}
.card{border:1px solid #d0d7de;border-radius:10px;padding:1rem 1.25rem;margin:1rem 0}
h1{font-size:1.25rem}h2{font-size:1rem;margin:0}
.row{display:flex;justify-content:space-between;align-items:baseline;gap:.5rem}
.meta{color:#57606a;font-size:.85rem}
audio{width:100%;margin:.6rem 0}
code{background:rgba(127,127,127,.15);padding:.1rem .3rem;border-radius:4px;font-size:.85rem}
details{margin-top:.8rem}
.q{display:flex;flex-direction:column;margin:.5rem 0}
.q input,.q select{padding:.4rem;font-size:1rem;border-radius:6px;border:1px solid #8c959f;background:transparent;color:inherit}
button{padding:.5rem .9rem;font-size:.95rem;border-radius:8px;border:1px solid #8c959f;background:rgba(127,127,127,.12);color:inherit}
button:disabled{opacity:.5}
.status{font-size:.85rem;color:#57606a}
.warn{background:rgba(212,167,44,.18);border:1px solid #d4a72c;border-radius:8px;padding:.75rem 1rem}
.device{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;margin:.6rem 0 1rem}
.device input{padding:.4rem;border-radius:6px;border:1px solid #8c959f;background:transparent;color:inherit}
</style>
<h1>WordVoice 单句焦点盲听</h1>
<p class=warn>shadow POC：机器生成、未经人工听审、不可发布。顺序按 plan hash 固定打乱，页面不显示候选身份。
同一页可多台设备同时作答，答案写入服务器 answers.jsonl。</p>
<div class=device>
  <label for=device>你的设备/称呼</label>
  <input id=device placeholder='例如 iPhone-客厅' autocomplete=off>
  <span class=meta>只需填一次，保存在本机</span>
</div>
__CARDS__
<h2>对照答案</h2>
<details><summary>听完再展开</summary><ol>__REVEAL__</ol><p class=meta>各臂控制：</p><ul>__CONTROLS__</ul></details>
<script>__SCRIPT__</script>
"""
    page = (
        page.replace("__CARDS__", "\n".join(cards))
        .replace("__REVEAL__", reveal)
        .replace("__CONTROLS__", controls_dump)
        .replace("__SCRIPT__", script)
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
