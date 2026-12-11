# Gemini Transcribe 1 测试报告（2026-12-10 ~ 2026-12-11）

状态：`experiment_only_no_production_change`。四轮测试：可用性与凭据、文本 A/B、词级时间与断句、Gemini-only Layer 1 演练与耗时。没有改生产默认值，没有发布、HTTP 或设备证据；共 4 次付费整期请求约 $0.55，另有约 $0.01 冒烟调用。

## 0. 结论摘要

| 测试 | 问题 | 结果 |
|---|---|---|
| T1 可用性 | 能不能用、有没有 key | 能用；`.env` 有 `GOOGLE_API_KEY`（39 字符，`AIza` 前缀）；`gemini-transcribe-1` 对这把 key 可见；30 秒英文讲道 1.0–2.1 秒返回，逐字准确 |
| T2 文本 A/B | 文本比现行链路如何 | 差一个量级：12-02 双人播客 WER 9.083% / 生产归一化 7.621%（Cohere 7.437% / 5.818%、`whisper-1` 4.765%、`gpt-transcribe` 0.895%）；11-08 单口证道 3.105% / 2.709%（同期 `gpt-4o-transcribe` 0.455%，有锚定偏置） |
| T3 词级时间 | 时间准不准 | 对 MFA 词中点 0.050 / 0.225 秒，与生产 `whisper-1` 时间轴（0.055 / 0.235）同级，落后 WhisperX（0.033 / 0.103）与 Cohere 强制对齐（0.010 / 0.055） |
| T4 断句 | 自带标点能不能用 | 句粒度最接近人工表（13.54 / 13.11 词，人工表 13.05 / 13.34），标点句尾精确率 84.4% / 89.3%（独立基线 `whisper-1` 79.4%），约 16% 的句尾切错 |
| T5 Gemini-only Layer 1 | 只用它能否产出 Layer 1 与审核页 | 能：474 句 / 6,208 词 / 2,147 秒，构建 0.70 秒，审核页可打开；约 17 秒对生产约 6 分 36 秒、$0.126 对约 $1.96 |

**建议**：不进 Layer 1 主链路；保留为无本地算力时的备援与快速草稿；若要拿它的时间轴，必须补结尾裁剪（它的词尾会填到下一个词起点）。

## 1. 环境与模型身份

| 组件 | 身份 |
|---|---|
| 模型 | `gemini-transcribe-1`（displayName "Gemini Transcribe 1"，version `gemini-transcribe-1`） |
| 元数据 | 1,048,576 input token / 262,144 output token；`generateContent`、`countTokens`；温度默认 1（请求用 0） |
| 接口 | `v1beta/models/gemini-transcribe-1:generateContent`，Files API 原始上传 |
| 请求配置 | `generationConfig.temperature=0`；`generationConfig.audioTranscriptionConfig.wordTimestamp=true`；pinned 臂加 `languageCodes=["en-US"]`；请求只含音频、无文本 prompt |
| 凭据 | 仓库根 `.env` 的 `GOOGLE_API_KEY`；只进请求头，不写入任何产物；`.env` 被 `.gitignore` 第 7 条忽略、未被 Git 跟踪，`git grep 'AIzaSy'` 为空 |
| 客户端 | `experiments/gemini-transcribe1-ab/gemini_asr.py`（标准库 urllib，无 SDK 依赖） |
| 价格 | 输入 $1.25 / 1M audio token（$0.0019/分钟），输出 $7.50 / 1M text token（$0.0013/分钟）；响应 `serviceTier: standard` |
| 日期 | 2026-12-10 至 2026-12-11，America/Los_Angeles |

模型列表用这把 key 返回 HTTP 200、70 个模型，包含 `gemini-transcribe-1`、`gemini-3.5-transcribe`、`gemini-transcribe-live-1`、`gemini-3.5-transcribe-live`。

## 2. T1 可用性

- 30 秒英文讲道（`excerpt-300-360.wav` 切 30 秒）：HTTP 200，1.0–2.1 秒返回，750 audio token（25 token/秒），自动识别语言 `en`。
- 摘要："…been a family of six is now a family of four, and we sense the pain and the agony in the room. We look at the father across the table and he's got scars all over his arms."
- 词级时间戳必须走 `generationConfig.audioTranscriptionConfig.wordTimestamp=true`；只写 prompt 会得到纯文本。返回结构为每个 part 的 `audioTranscription`：`{"word":"been","startOffset":"0.080s","endOffset":"0.200s"}`。
- JSON mode 不支持：`responseMimeType: application/json` 返回 400 "JSON mode is not enabled for this model"。
- 自动语言识别在短段上很吵：12-02 出现 `en/ko/pt/ga/sq` 五种标签（非 `en` 段合计 33 词），11-08 出现 11 种（合计 58 词），把 "So this is Aaron O'Pag and his wife Krista." 标成 `hi`。固定 `en-US` 后不再返回逐段语言标签。
- 付费层无法从 API 断定：`serviceTier: standard` 只说明走标准层；免费层条款会用数据改进产品，长期送证道音频前须确认 AI Studio 项目的计费设置。

## 3. T2 文本 A/B

| 项 | 2026-12-02 双人播客 | 2026-11-08 单口证道 |
|---|---|---|
| 音频 | `artifacts/cohere-transcribe2-ab/audio/episode-16k.wav`，2,318.164 秒 | `artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav`，2,147.051 秒 |
| SHA-256 | `1a61790511258f3a…` | `27946c1ffe33387c…` |
| 参考 | 人工批准 `sourceUnits[].english`，582 单元 / 7,597 token | 人工批准 `sourceUnits[].english`，460 单元 / 6,152 token |

2026-12-02（严格 / 生产归一化）：

| 臂 | WER 严格 | WER 生产归一化 | 编辑距离 |
|---|---:|---:|---:|
| OpenAI `gpt-transcribe` 原始 | **0.895%** | **0.895%** | 68 |
| OpenAI `whisper-1` 原始 | 4.765% | 4.752% | 362 |
| Cohere Transcribe 2 verbatim | 7.437% | 5.818% | 565 |
| Cohere Transcribe 2 clean | 6.187% | 6.147% | 470 |
| **Gemini 自动语言** | **9.083%** | **7.621%** | 690 |
| Gemini `en-US` 固定 | 9.543% | 8.135% | 725 |

2026-11-08：`gpt-4o-transcribe` 原始 0.455%，Gemini 3.105% / 2.709%，Gemini pinned 2.942% / 2.547%。

机理：它是逐字的。12-02 比参考多出 493 个 token（Cohere 425、`whisper-1` 90、`gpt-transcribe` 34），主要是语气词（115 个 `um/uh`）和被人工作者删掉的现场插话；生产归一化只能去掉语气词。参考稿由 `gpt-transcribe` 输出改来（仅 0.9% token 变化），所以 0.895% 有锚定偏置，可比基线是 `whisper-1` 的 4.765%。

## 4. T3 词级时间

2026-12-02 对 WhisperX（7,597 词）：

| 臂 | P50 | P90 | P95 | ≤0.1 秒 | ≤0.2 秒 | 相邻重叠 |
|---|---:|---:|---:|---:|---:|---:|
| 生产 `whisper-1` 时间轴 | 0.040 | 0.203 | 0.306 | 75.3% | 89.8% | 420 |
| Cohere 强制对齐 | 0.031 | 0.080 | **0.144** | 92.3% | 96.6% | 163 |
| Cohere 自出转写 | 0.034 | 0.084 | 0.189 | 91.7% | 95.2% | 2 |
| **Gemini** | **0.026** | 0.227 | 0.365 | 81.5% | 88.6% | 1 |

句级边界（12-02，对 WhisperX）：

| 臂 | 句首 P50 / P95 / ≤0.2 秒 | 句尾 P50 / P95 / ≤0.2 秒 |
|---|---|---|
| 生产 `whisper-1` | 0.149 / 0.392 / 61.7% | 0.051 / 0.360 / 85.9% |
| Cohere 强制对齐 | 0.060 / 0.410 / 80.2% | 0.037 / 0.426 / 87.6% |
| **Gemini** | 0.051 / 0.661 / 77.5% | **0.148 / 0.963 / 58.2%** |

2026-11-08 对 MFA（5,080 可比较词，0.75 秒分块边缘保护）：

| 臂 | 词数 | P50 | P90 | P95 | ≤0.1 秒 | ≤0.2 秒 | 有符号均值 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A 生产 `whisper-1` | 5,080 | 0.055 | 0.190 | 0.235 | 72.3% | 91.4% | +0.036 |
| B WhisperX | 5,080 | 0.033 | 0.073 | 0.103 | 94.6% | 98.1% | +0.026 |
| **C Cohere 强制对齐** | 5,080 | **0.010** | **0.030** | **0.055** | **97.9%** | **99.3%** | +0.005 |
| **D Gemini** | 4,998 | 0.050 | 0.155 | 0.225 | 79.8% | 94.0% | **+0.066（词尾 +0.087）** |

同一批词逐词比较：Gemini 对生产时间轴 mid 2,498 对 2,133（略胜）、对 WhisperX 1,705 对 3,269、对 Cohere 561 对 4,210。句级（206 个双端可比单元）：Gemini 句首 0.030 / 0.180 秒（96.6% 在 0.2 秒内），句尾 0.190 / 0.993 秒（**51.5%** 在 0.2 秒内；Cohere 句尾 0.010 / 0.160 秒、95.8%）。

机制：词时间几乎连续——相邻词间隙 97.7% 小于 5 毫秒（WhisperX 是 40 毫秒中位数），整片词时长覆盖音频的 95.7%（WhisperX 62.1%、生产 `whisper-1` 85.7%），单个词尾最多吃掉约 1.6 秒停顿。所以词中点还行、句尾不能用。

## 5. T4 断句

它不单独"识别句子"：转写自带 `. ! ?`，句子要自己按标点切；一次请求返回的 `parts`（12-02 是 17 段、11-08 是 22 段）是长段，不是句子。

2026-12-02（批准 582 单元 / 13.05 词每句）：

| 系统 | 句数 | 平均词/句 | 可对齐句尾 | 落在批准句尾 | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|
| `gpt-transcribe` | 514 | 14.78 | 510 | 508 | **99.6%** | 88.0% |
| `whisper-1`（独立基线） | 634 | 11.79 | 603 | 479 | 79.4% | **87.2%** |
| **Gemini** | **590** | **13.54** | 537 | 453 | 84.4% | 82.4% |

2026-11-08（批准 460 单元 / 13.34 词每句）：`gpt-4o-transcribe` 443 句 / 13.89 词 / 精确率 99.1% / 召回率 95.2%；Gemini 474 句 / 13.11 词 / **89.3% / 91.3%**。

Gemini 用自带词时间给标点句标时：12-02 句首 498/582（85.6%）、句尾 499/582（85.7%）落在批准句边 ±1 秒内，句尾误差 P50/P95 0.14 / 0.68 秒；11-08 句首 417/460（90.6%）、句尾 383/460（83.3%），0.19 / 0.78 秒。

读法：句粒度确实最接近人工表，但 `gpt-transcribe` 的 99% 是"批准稿由它改出"的父本偏置；可比的是独立基线 `whisper-1` 的 79.4%，Gemini 84.4% 略好，约 16% 的句尾仍切错，所以不能按现状当分段来源。

## 6. T5 Gemini-only Layer 1 演练

2026-11-08 证道（批准窗口 0–2,147.051 秒），**不接任何其他模型**：文本、词时间、句子边界全部来自同一次 `gemini-transcribe-1` 响应；句子按模型标点切；句尾用 10 ms 能量门裁到最后一个有声帧（信号处理，不是第二个模型）。

| 项 | 值 |
|---|---|
| 运行目录 | `artifacts/sentence-first-agent/20261211-gemini-l1/` |
| 句子表 | `sentences.jsonl` 474 句 / 6,208 词；`slices/` 474 个 WAV |
| 来源包 | `english-source.json`：`status=draft_ai_candidate`、`translationEligible=false`、四项 checks 全 `pending`、`humanApproval=false` |
| 句尾裁剪 | 中位 0.03 秒、P95 1.32 秒、19.2% 的句子裁掉 >0.5 秒 |
| 页面标记 | 边界可疑 56 句、数字/经文 52 句、超过 12 秒 8 句 |
| 审核页 | production `20261211-gemini-l1`，门 `l1.english-review`，**演练**（`labels.rehearsal=true`） |
| 页面地址 | `http://127.0.0.1:8460/english.html?production=20261211-gemini-l1&gate=l1.english-review`（本地回环，`review_gate_server serve --no-apply`） |

耗时（同一条 2,147 秒音频，算到审核页可打开）：

| 阶段 | 目前生产（`gpt-transcribe` + 本地 Cohere） | Gemini-only |
|---|---:|---:|
| 付费文本转写 | 约 196 秒（12-05 实测 1,951 秒音频 178 秒外推） | — |
| 词级时间 | Cohere 识别约 71 秒 + 强制对齐约 128 秒（12-07 A/B 实测 2,318 秒 77.0 + 137.8 秒外推） | 同一次响应，0 秒 |
| 切句 / 锚点 / 页面数据 | 约 1 秒 | **0.70 秒** |
| **合计** | **约 6 分 36 秒**（11.1 秒/音频分钟） | **约 17 秒**（0.47 秒/音频分钟） |
| 机器成本 | 约 $1.96/期（12-05） | **$0.126/期**（11-08） |

实测锚点：12-05 周更（1,951 秒音频，`whisper-1` + `gpt-4o` + WhisperX）`l1.transcribe` 178 秒、`l1.whisperx` 53 秒、anchor/rows 1 秒，`source.accept`→rows 4 分 16 秒；12-10 Gemini 16.09 秒（133×，含上传 2.57 秒）+ 构建 0.70 秒；12-07 Cohere A/B 2,318 秒音频识别 77.0 秒（30.1×）、强制对齐 137.8 秒（16.8×）。

口径：生产实测是 12-05 的 WhisperX 路径；12-07 起的 Cohere 默认还没跑过正式周更，表中 Cohere 两段是外推。Gemini 的 17 秒不含源下载（复用已有 16k WAV）。人工听审时间两边相同：12-05 从 rows 完成到用户改完、重跑 rows 是 42 分钟。

## 7. 成本

| 调用 | 音频 token | 输出 token | 费用 |
|---|---:|---:|---:|
| 12-02 自动 | 57,955 | 10,296 | $0.1497 |
| 12-02 pinned | 57,955 | 10,338 | $0.1500 |
| 11-08 自动 | 53,677 | 7,798 | $0.1256 |
| 11-08 pinned | 53,677 | 7,776 | $0.1254 |
| 冒烟调用（约 5 次 30 秒） | — | — | 约 $0.01 |
| **合计** | — | — | **约 $0.56** |

折算：$0.0035–0.0039/音频分钟；一场 40 分钟证道约 $0.15；生产付费 ASR 约 $0.006/音频分钟（12-05 实测 $1.96 / 1,951 秒）。

## 8. 失败与修复

1. **纯 Python Levenshtein 太慢**：7,597×8,000、六系统、两档归一化，单次评分超过 12 分钟未结束。改为在 `artifacts/gemini-transcribe1-ab/pydeps` 本地安装 rapidfuzz（不动共享环境），保持同一编辑距离定义；用 11-08 已知结果校验（`gpt-4o` 0.4551% / 距离 28、Gemini 3.1047% / 距离 191）逐项一致。
2. **四方定标误用候选清单当 A 臂**：第一次用 `candidate-1108/anchor-manifest.json` 得到 0.010/0.070 秒的"生产时间轴"；那是候选构建产物（词时间来自 Cohere）。换回 `sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json` 后 A 臂回到 0.055/0.235，与已公布数字一致。
3. **JSON mode 400**：`responseMimeType` 不可用，结构化只能走 `audioTranscriptionConfig`。
4. **prompt 要时间戳无效**：只写 prompt 得到纯文本；必须开 `wordTimestamp`。
5. **语言标签噪声**：短段自动识别会乱标；pinned 不返回逐段标签，文本有时略好有时略差。

## 9. 局限与未做

- 两期音频（一期双人播客、一期单口证道），同一系列、同一批录音条件；未覆盖音乐/合唱、远场、多堂点 PA 回声。
- 时间参照是 WhisperX 与 MFA（都是模型估计，不是人工 Gold）；WER 参考由 `gpt-transcribe` 改出且是编辑过的口语，对逐字系统不利。
- 未测 SMART 模式、`gemini-transcribe-live-1` 流式、说话人区分（文档写实验性、≤15 分钟）、自定义词表、异步 Interactions API。
- 审核页只是本地演练：提交的决定不算人工批准、不生成生产收据；Layer 1 包是 `draft_ai_candidate`，四项 checks 未批准。
- 没有任何发布、HTTP 或设备侧证据；没有改 `config/weekly-sermon-auto.json` 或生产默认值。
- 付费层未确认；`serviceTier: standard` 不等于项目在付费层。

## 10. 复现

```bash
# 依赖（只用于把 WER 的 DP 降到秒级，装在忽略目录）
.venv/bin/python -m pip install --target artifacts/gemini-transcribe1-ab/pydeps rapidfuzz

# 整期转写
.venv/bin/python experiments/gemini-transcribe1-ab/gemini_asr.py \
  --audio artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav \
  --out artifacts/gemini-transcribe1-ab/episode-11-08/result.json

# 文本 WER
.venv/bin/python experiments/gemini-transcribe1-ab/wer_text.py \
  --manifest artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --system gemini_asr=artifacts/gemini-transcribe1-ab/episode-11-08/result.json \
  --out artifacts/gemini-transcribe1-ab/episode-11-08/wer.json

# 词级时间：12-02 对 WhisperX；11-08 对 MFA 四方定标
.venv/bin/python experiments/gemini-transcribe1-ab/three_way_gemini.py \
  --manifest artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --whisperx artifacts/cohere-transcribe2-ab/calib-1108/whisperx-result.json \
  --cohere artifacts/cohere-transcribe2-ab/calib-1108/cohere-fa.json \
  --gemini artifacts/gemini-transcribe1-ab/episode-11-08/result.json \
  --mfa artifacts/whisperx-timeline-ab/mfa-all-v3/mfa-aligned.json \
  --out artifacts/gemini-transcribe1-ab/episode-11-08/four-way.json

# 断句吻合
.venv/bin/python experiments/gemini-transcribe1-ab/sentence_breaks.py \
  --manifest artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --system gemini=artifacts/gemini-transcribe1-ab/episode-11-08/result.json \
  --out artifacts/gemini-transcribe1-ab/episode-11-08/sentence-breaks.json

# 只用 Gemini 的 Layer 1 + 审核页（演练）
.venv/bin/python experiments/gemini-transcribe1-ab/gemini_layer1.py \
  --result artifacts/gemini-transcribe1-ab/episode-11-08/result.json \
  --media artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav \
  --run artifacts/sentence-first-agent/20261211-gemini-l1 \
  --production 20261211-gemini-l1 \
  --episode-title "Jesus is just and will bring sin to its end（启 15–16）" \
  --episode-speaker "Eric Geiger" --episode-date 2026-11-08
.venv/bin/python tools/ops/review_gate_server.py serve --work-root . --port 8460 --no-apply
```

## 11. 产物与提交

| 类型 | 位置 |
|---|---|
| 实验说明 | `experiments/gemini-transcribe1-ab/README.zh.md` |
| 结论页 | `docs/gemini-transcribe1-layer1-ab.zh.md` |
| 12-10 运行报告 | `docs/reports/runs/20261210-gemini-transcribe1-ab/INDEX.md` |
| 12-11 演练报告 | `docs/reports/runs/20261211-gemini-l1-rehearsal/INDEX.md` |
| 本报告 | `docs/reports/runs/20261211-gemini-transcribe1-test-suite/INDEX.md` |
| 机器可读摘要 | `docs/reports/runs/20261211-gemini-transcribe1-test-suite/summary.json` |
| 忽略目录产物 | `artifacts/gemini-transcribe1-ab/`、`artifacts/sentence-first-agent/20261211-gemini-l1/`、`artifacts/weekly-auto/20261211-gemini-l1/` |

已推送的提交（dev）：`a6cd71fd8` 实验、`ebea1c6bb` 运行报告、`0107735b7` 计数修正、`be9bca699` 断句对比、`bdc65aa82` Gemini-only Layer 1 演练、`85bc4544b` 耗时对比。
