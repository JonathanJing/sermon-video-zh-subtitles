# 运行报告：20261211 Gemini-only Layer 1 演练

生成时间：2026-12-11（本机 agent 手写；演练产物在忽略目录，不进 Git）。

## 结论先行

- **交付类型**：研究/演练，不是 `four_layer_release`、`dual_pdf` 或 `live_session`；未发布、未部署、未改生产默认值。
- **做了什么**：在 2026-11-08 证道（批准窗口 0–2147.051 秒）上，只用 `gemini-transcribe-1` 生成 Layer 1 英文表与逐句审核页：文本、词时间、句子边界全部来自同一次响应；句尾用 10 ms 能量门裁剪。没有 `gpt-transcribe`、没有第二遍识别、没有 Cohere/WhisperX/MFA。
- **结果**：474 句 / 6,208 词 / 2,147.051 秒；平均 13.11 词每句；句尾裁剪中位 0.03 秒、P95 1.32 秒，19.2% 的句子裁掉超过 0.5 秒——与 12-10 实测的“词尾填到下一个词起点”一致。审核页标记：边界可疑 56、数字/经文 52、超过 12 秒 8。
- **状态**：审核页以**演练**打开（`labels.rehearsal=true`、`humanApproval=false`），页面提交的决定只进本机审核存储，不生成生产收据，也不改变任何 Layer 1 状态。

## 输入与产物

| 项 | 值 |
|---|---|
| 音频 | `artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav`，2,147.051 秒，SHA-256 `27946c1f…` |
| Gemini 结果 | `artifacts/gemini-transcribe1-ab/episode-11-08/result.json`（12-10 的整期转写） |
| 运行目录 | `artifacts/sentence-first-agent/20261211-gemini-l1/`：`sentences.jsonl`、`slices/`（474 个）、`anchor-manifest.json`、`english-source.json`、`clip.json`、`setup.json`、`run.md` |
| 英文来源包 | `sermon-english-source-package-v1`，`status=draft_ai_candidate`，`translationEligible=false`，四项 checks 全 `pending` |
| 审核门 | `artifacts/weekly-auto/20261211-gemini-l1/gates/l1.english-review/`（`revision=1`，474 行数据，音频在 `media/l1.english-review/slices/`） |

## 页面

```
.venv/bin/python tools/ops/review_gate_server.py serve --work-root . --port 8460 --no-apply
http://127.0.0.1:8460/english.html?production=20261211-gemini-l1&gate=l1.english-review
```

页面顶部显示「演练 · 需要审核」；逐句原声可播（实测 `s0002` 播放 1.54 秒，无错误）；筛选与标记可用。页面不承诺人工批准，也不写生产收据。

## 耗时对比（2026-12-11 补）

同一条 2,147 秒音频，折到"到可审页面"的口径：

| 阶段 | 目前生产（gpt-transcribe + 本地 Cohere） | Gemini-only |
|---|---:|---:|
| 付费文本 | 约 196 秒（12-05 实测 1,951 秒→178 秒外推） | — |
| 词级时间 | Cohere 识别约 71 秒 + 强制对齐约 128 秒（12-07 A/B 外推） | 同一次响应，0 秒 |
| 切句/锚点/页面数据 | 约 1 秒 | 0.70 秒 |
| 合计 | 约 6 分 36 秒（11.1 秒/音频分钟） | **约 17 秒（0.47 秒/音频分钟）** |
| 机器成本 | 约 $1.96/期（12-05） | **$0.126/期**（11-08） |

实测锚点：12-05 周更（whisper-1 + gpt-4o + WhisperX）`l1.transcribe` 178 秒、`l1.whisperx` 53 秒、rows 1 秒，source→rows 4 分 16 秒；12-10 Gemini 16.09 秒（133×，含上传）+ 构建 0.70 秒；12-07 Cohere A/B 2,318 秒音频识别 77.0 秒、强制对齐 137.8 秒。

限制：生产实测是 12-05 的 WhisperX 路径，Cohere 默认自 12-07 起尚未跑正式周更，上表那两段是外推；Gemini 的 17 秒不含源下载（复用已有 16k WAV）；人工听审两边相同，12-05 从 rows 完成到用户改完重跑 rows 是 42 分钟。Gemini 快 23 倍、便宜 15 倍，但同一期文本 WER 3.105% 对 0.455%（有锚定偏置），句尾 P95 要裁 1.32 秒——时间是优势，不是替换理由。

## 边界与未做

- 这是**非生产环境**的本机演练。仓库没有名为 beta 的 Layer 1 环境：只有 `dev_review` 与 `production_page` 两个发布意图；`beta/*` 分支是 iOS 构建。
- 没有接入 `sfa_review.py register`、没有生成任何收据、没有改 `config/weekly-sermon-auto.json`。
- 未做中英对照、未翻译、未配音、未发布；`artifacts/podcasts/...` 与 `artifacts/sentence-first-agent/20261108-sermon-source/` 只读。
