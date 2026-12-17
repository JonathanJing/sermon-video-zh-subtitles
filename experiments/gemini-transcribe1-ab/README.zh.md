# Gemini Transcribe 1 在 Layer 1 的实测：文本 WER 与词级时间戳

状态：`experiment_only_no_production_change`。机器对比完成；未改任何生产默认值，没有发布、HTTP 或设备证据，本轮有付费 API 调用。

多讲员的后续测试见[讲员与换人时间核查](multi-speaker.zh.md)。本页两期整段请求未开启讲员区分，旧缓存可评估文本与换人处的断句。

## 结论

在 2026-12-02 双人播客（2,318.164 秒，582 单元 / 7,544 词）与 2026-11-08 单口证道（2,147.051 秒，460 单元 / 6,136 词）上，用同一份已人工批准的英文表对打：

1. **能用、快、便宜，但不是时间轴或文本的升级。**
   - 词中点对 MFA（11-08，5,080 可比较词）：Gemini P50/P95 **0.050 / 0.225 秒**，与现行生产 `whisper-1` 时间轴的 0.055 / 0.235 秒同级且略好；落后 WhisperX（0.033 / 0.103）与 Cohere 强制对齐（0.010 / 0.055）。
   - 对 WhisperX（12-02，7,597 词）：Gemini 0.026 / **0.365** 秒，生产时间轴 0.040 / 0.306 秒。中位数更好，尾部更差。
2. **句尾会被填到下一个词，不能直接当句级时间轴。** 它的词时间几乎连续：相邻词间隙 97.7% 小于 5 毫秒，整片词时长覆盖 2,218 / 2,318 秒（95.7%），所以每个词的结尾都吃掉后面的静音（最长约 1.6 秒）。结果是句首很好、句尾很差：11-08 句首 0.030 / 0.180 秒（96.6% 在 0.2 秒内），句尾 0.190 / **0.993** 秒（只有 51.5% 在 0.2 秒内）；12-02 句首 77.5% 在 0.2 秒内，句尾 58.2%（生产时间轴 85.9%）。要拿它的时间轴，必须补一个结尾裁剪。
3. **文本落后于现行链路。** 对人工批准的英文表，12-02 的 WER（严格 / 生产归一化）：`gpt-transcribe` 0.895% / 0.895%，`whisper-1` 4.765% / 4.752%，Cohere verbatim 7.437% / **5.818%**，Gemini 9.083% / 7.621%。11-08 单口证道：Gemini 3.105% / 2.709%，同期 `gpt-4o-transcribe` 原始文本 0.455%（该期参考文本就是在它的输出上改的，有锚定偏置）。
   机理：它确实是逐字的。12-02 它比参考多出 493 个 token（Cohere 425、`whisper-1` 90、`gpt-transcribe` 34），主要是语气词和被人工作者删掉的现场插话；生产归一化只能去掉语气词。
4. **语言参数不值得依赖。** 不固定语言时自动识别在短段上很吵：12-02 出现 `en/ko/pt/ga/sq`，11-08 出现 11 种（把 “So this is Aaron O'Pag and his wife Krista.” 标成 `hi`）。固定 `languageCodes=["en-US"]` 后：时间戳不变（0.050 / 0.225），文本 11-08 略好（2.942% 对 3.105%）、12-02 略差（9.543% 对 9.083%），且不再返回逐段 `languageCode`。两边都不能拿语言标签当路由依据。
5. **断句比 `whisper-1` 更像人工句表，但不如父本 `gpt-transcribe` 整齐。** 它的平均句长 13.54 / 13.11 词接近批准表（13.05 / 13.34，582 / 460 句）；标点句尾精确率 84.4% / 89.3%，独立的 `whisper-1` 是 79.4%，而 `gpt-transcribe` 的 99%+ 被"批准稿由它改出"的锚定偏置抬高。它自带词时间，句子可以直接标时，但句尾偏晚（P95 0.68–0.78 秒）。
6. **速度与成本是它唯一明显领先的地方。** 整期一次请求：2,318 秒音频 19.1 秒（121× 实时），2,147 秒 16.1 秒（133×）；Files API 上传 2.3–2.8 秒。实测付费 $0.1497 / 2318 秒（$0.0039/分钟）与 $0.1256 / 2147 秒（$0.0035/分钟），四个整期调用合计 **$0.55**；无本地权重、无显存、无分块接缝。

## 建议

- **不进 Layer 1 主链路。** 文本和时间轴都不如现行组合（`gpt-transcribe` 文本 + Cohere 强制对齐时间轴），句尾还需要额外的裁剪层。
- **保留为备援与交叉核对候选。** 没有本地算力、或在别的机器上要快速拿到带词时间的英文稿时，它是目前测过的唯一“单请求 + 自带词时间 + 121–133× 实时”的选项；单请求上限 8 小时，不必像现行链路那样按 240 秒切块。
- **要句级时间轴就必须裁剪结尾。** 用它的下一个词起点、或独立能量 VAD 收尾；不能把词尾直接当句尾。
- **值得再测（未做）：** SMART 模式（去语气词、解自纠，可能缩小与人工稿的差距）；`gemini-transcribe-live-1` 流式（周日常播字幕）；远场、音乐/合唱、多堂点场景；说话人区分（文档写实验性、≤15 分钟）。

## 输入

| 项 | 2026-12-02 双人播客 | 2026-11-08 单口证道 |
|---|---|---|
| 来源 | `artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning` | `artifacts/sentence-first-agent/20261108-sermon-source` |
| 本次音频 | `artifacts/cohere-transcribe2-ab/audio/episode-16k.wav`，16 kHz 单声道 | `artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav`，16 kHz 单声道 |
| 时长 / SHA-256 | 2,318.164 秒 / `1a61790511258f3a…` | 2,147.051 秒 / `27946c1ffe33387c…` |
| Layer 1 清单 | `layer1/anchor-manifest.json`：582 单元 / 7,544 词 / 7,597 token | `layer1/anchor-manifest.json`：460 单元 / 6,136 词 / 6,152 token |
| 参考文本 | `sourceUnits[].english`（人工批准） | 同左 |

两期的音频与参考文本都和 Cohere 实测所用的一致，所以可以直接接到已公布的 Cohere 数字上。

## 臂

| 期 | 臂 | 文本来源 | 时间戳来源 |
|---|---|---|---|
| 12-02 | `openai_gpt_transcribe_raw` / `openai_whisper_1_raw` | 两个 OpenAI 原始文本 | — |
| 12-02 | `parent_whisper1` | 人工批准英文 | 生产清单里的 `whisper-1` 词时间 |
| 12-02 | `whisperx_reference` | 同一份批准英文 | WhisperX 3.8.6 强制对齐（时间参照） |
| 12-02 | `cohere_fa` | 同一份批准英文 | Cohere Transcribe 2 强制对齐 |
| 12-02 | `cohere_asr_verbatim` / `_clean` | Cohere 自己的转写 | Cohere 自己的词时间 |
| 12-02 | `gemini_asr` | Gemini 自己的转写（自动语言） | Gemini 自己的强制对齐词时间 |
| 12-02 | `gemini_asr_pinned` | 同上，`languageCodes=["en-US"]` | 同上 |
| 11-08 | A `production_whisper1` | 批准英文 | 生产清单 `whisper-1` |
| 11-08 | B `whisperx` | 批准英文 | WhisperX 强制对齐 |
| 11-08 | C `cohere_fa` | 批准英文 | Cohere 强制对齐 |
| 11-08 | D `gemini_asr` / pinned | Gemini 自己的转写 | Gemini 自己的词时间 |
| 11-08 | MFA 3.4.2 | — | 第三方对齐参照（0.75 秒分块边缘保护，5,080 可比较词） |

没有人工词级 Gold：时间戳误差是相对 WhisperX / MFA 的模型参照。

## 环境与模型身份

| 组件 | 身份 |
|---|---|
| 模型 | `gemini-transcribe-1`（displayName “Gemini Transcribe 1”，version `gemini-transcribe-1`） |
| 接口 | `v1beta/models/gemini-transcribe-1:generateContent`，Files API 原始上传 |
| 输入上限 | 1,048,576 input token / 262,144 output token（模型元数据） |
| 请求配置 | `temperature=0`，`generationConfig.audioTranscriptionConfig.wordTimestamp=true`；pinned 臂加 `languageCodes=["en-US"]`；请求只含音频、无文本 prompt |
| 付费层 | 响应 `serviceTier: standard`；输入 $1.25/1M audio token，输出 $7.50/1M text token |
| 客户端 | 本仓库 `gemini_asr.py`（urllib，无 SDK 依赖） |
| 凭据 | `.env` 的 `GOOGLE_API_KEY`，只从环境文件读入，不写入任何产物 |
| 运行日期 | 2026-12-10，America/Los_Angeles |

## 结果

### 文本：对人工批准英文的 WER

2026-12-02（7,597 token）：

| 臂 | 严格 | 生产归一化 | 编辑距离 |
|---|---:|---:|---:|
| OpenAI `gpt-transcribe` 原始 | 0.895% | 0.895% | 68 |
| OpenAI `whisper-1` 原始 | 4.765% | 4.752% | 362 |
| Cohere Transcribe 2 verbatim | 7.437% | **5.818%** | 565 |
| Cohere Transcribe 2 clean | 6.187% | 6.147% | 470 |
| **Gemini Transcribe 1（自动语言）** | 9.083% | 7.621% | 690 |
| Gemini Transcribe 1（en-US 固定） | 9.543% | 8.135% | 725 |

2026-11-08（6,152 token）：`gpt-4o-transcribe` 原始 0.455%，Gemini 3.105% / 2.709%，Gemini pinned 2.942% / 2.547%。

生产归一化 = 展开 `gonna/wanna/…`、从两侧剔除 `um/uh/…`（沿用 Cohere 实测的 `variants.py` 口径）。

### 时间戳：对 WhisperX 的词中点误差（12-02，7,597 词）

| 臂 | 匹配词 | P50 | P90 | P95 | 最大 | ≤0.1 秒 | ≤0.2 秒 | 相邻重叠 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `parent_whisper1` | 7,597 | 0.040 | 0.203 | 0.306 | 3.263 | 75.3% | 89.8% | 420 |
| `cohere_fa` | 7,597 | 0.031 | 0.080 | **0.144** | 1.978 | 92.3% | 96.6% | 163 |
| `cohere_asr_verbatim` | 7,456 | 0.034 | 0.084 | 0.189 | 3.266 | 91.7% | 95.2% | 2 |
| **`gemini_asr`** | 7,400 | **0.026** | 0.227 | 0.365 | 3.241 | 81.5% | 88.6% | 1 |
| `gemini_asr_pinned` | 7,391 | 0.026 | 0.231 | 0.389 | 3.422 | 81.4% | 88.3% | 1 |

### 句级边界（12-02，对 WhisperX）

| 臂 | 单元 | 句首 P50 / P95 / ≤0.2 秒 | 句尾 P50 / P95 / ≤0.2 秒 |
|---|---:|---|---|
| `parent_whisper1` | 582 | 0.149 / 0.392 / 61.7% | 0.051 / 0.360 / 85.9% |
| `cohere_fa` | 582 | 0.060 / 0.410 / 80.2% | 0.037 / 0.426 / 87.6% |
| **`gemini_asr`** | 538 | 0.051 / 0.661 / 77.5% | **0.148 / 0.963 / 58.2%** |

### 四方定标：对 MFA 的词中点误差（11-08，5,080 可比较词）

| 臂 | 词数 | P50 | P90 | P95 | 最大 | ≤0.1 秒 | ≤0.2 秒 | 有符号均值（正=晚） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A 生产 `whisper-1` | 5,080 | 0.055 | 0.190 | 0.235 | 2.581 | 72.3% | 91.4% | +0.036 |
| B WhisperX | 5,080 | 0.033 | 0.073 | 0.103 | 1.408 | 94.6% | 98.1% | +0.026 |
| **C Cohere 强制对齐** | 5,080 | **0.010** | **0.030** | **0.055** | 1.385 | **97.9%** | **99.3%** | +0.005 |
| **D Gemini（自动）** | 4,998 | 0.050 | 0.155 | 0.225 | 1.455 | 79.8% | 94.0% | **+0.066 / 词尾 +0.087** |
| D Gemini（en-US） | 5,004 | 0.050 | 0.150 | 0.225 | 1.455 | 79.8% | 94.1% | +0.065 / 词尾 +0.086 |

同一批词上 Gemini 与各基线逐词比较（更接近 MFA 的次数）：对生产时间轴 mid 2,498 对 2,133（Gemini 略胜）、对 WhisperX 1,705 对 3,269、对 Cohere 561 对 4,210。

句级（11-08，206 个双端可比单元）：句首 0.030 / 0.180 秒、96.6% 在 0.2 秒内；句尾 0.190 / 0.993 秒、**51.5%** 在 0.2 秒内（Cohere 句尾 0.010 / 0.160 秒、95.8%）。

### 断句：自带标点与人工句表的吻合

它并不"识别句子"：转写文本自带 `. ! ?`，句子是按标点自己切的；一次请求返回的 `parts`（12-02 是 17 段、11-08 是 22 段）是长段，不是句子。下表把各系统的标点句尾对齐到批准句表，看它自己的句尾有多少正好落在人工句尾上（精确率），以及人工句尾有多少被它覆盖（召回率）。

2026-12-02（批准 582 单元 / 13.05 词每句）：

| 系统 | 句数 | 平均词/句 | 可对齐句尾 | 落在批准句尾 | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|
| `gpt-transcribe` | 514 | 14.78 | 510 | 508 | **99.6%** | 88.0% |
| `whisper-1`（独立基线） | 634 | 11.79 | 603 | 479 | 79.4% | **87.2%** |
| **Gemini** | **590** | **13.54** | 537 | 453 | 84.4% | 82.4% |

2026-11-08（批准 460 单元 / 13.34 词每句）：

| 系统 | 句数 | 平均词/句 | 可对齐句尾 | 落在批准句尾 | 精确率 | 召回率 |
|---|---:|---:|---:|---:|---:|---:|
| `gpt-4o-transcribe` | 443 | 13.89 | 442 | 438 | **99.1%** | 95.2% |
| **Gemini** | **474** | **13.11** | 457 | 408 | 89.3% | 91.3% |

Gemini 自带的词时间可以把这些标点句直接标时（不需要额外对齐器）：

| 期 | 句数 | 句首对上批准句首（±1 秒） | 句尾对上批准句尾（±1 秒） | 对上句尾的误差 P50 / P95 |
|---|---:|---|---|---|
| 12-02 | 590 | 498/582（85.6%） | 499/582（85.7%） | 0.14 / 0.68 秒 |
| 11-08 | 474 | 417/460（90.6%） | 383/460（83.3%） | 0.19 / 0.78 秒 |

读法：

- **粒度更像人工句表。** Gemini 的平均句长（13.54 / 13.11 词）比 `whisper-1` 的 11.79 更接近批准表的 13.05 / 13.34，句数也接近（590 对 582、474 对 460）。
- **精确率不能和 `gpt-transcribe` 直接比。** 批准稿就是在 `gpt-transcribe` 输出上改的，它的标点天然是父本，99% 是被口径抬高的；可比的是独立的 `whisper-1`（79.4%），Gemini 84.4% 略好，但约 16% 的句尾会切在人工句子的中间或把两句并成一句。
- **能标时，但句尾偏晚。** 词时间连续，句尾继承词尾填充，即使按"最近批准句尾"宽松匹配，仍有约 14–17% 的批准句尾在 ±1 秒内找不到对应，误差 P95 是 0.68–0.78 秒。

## 只用 Gemini 的 Layer 1 演练（2026-12-11）

用 2026-11-08 证道（批准窗口 0–2147.051 秒）跑了一条**不接任何其他模型**的 Layer 1：句子文本、词时间、句子边界全部来自同一次 `gemini-transcribe-1` 响应，句尾用 10 ms 能量门裁到最后一个有声帧（信号处理，不是第二个模型）。结果落在 `artifacts/sentence-first-agent/20261211-gemini-l1/`：`sentences.jsonl`、`slices/`、`anchor-manifest.json`、`english-source.json`（`draft_ai_candidate`、`translationEligible=false`、四项 checks 全 `pending`）。

| 项 | 值 |
|---|---|
| 句子 | 474 句（已批准表是 460 句），6,208 词，2,147.051 秒 |
| 句长 | 平均 13.11 词/句，13.25 句/分钟 |
| 句尾裁剪 | 中位 0.03 秒，P95 1.32 秒，19.2% 的句子裁掉超过 0.5 秒（就是词尾填充） |
| 页面标记 | 边界可疑 56 句、数字/经文 52 句、超过 12 秒 8 句 |

审核页用本地审核服务打开，production 记为演练（`rehearsal=true`，页面显示「演练」，提交的决定不算人工批准、不产生生产收据）：

```bash
.venv/bin/python experiments/gemini-transcribe1-ab/gemini_layer1.py \
  --result artifacts/gemini-transcribe1-ab/episode-11-08/result.json \
  --media artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav \
  --run artifacts/sentence-first-agent/20261211-gemini-l1 \
  --production 20261211-gemini-l1 \
  --episode-title "Jesus is just and will bring sin to its end（启 15–16）" \
  --episode-speaker "Eric Geiger" --episode-date 2026-11-08
.venv/bin/python tools/ops/review_gate_server.py serve --work-root . --port 8460 --no-apply
# http://127.0.0.1:8460/english.html?production=20261211-gemini-l1&gate=l1.english-review
```

## 耗时：Gemini-only 与目前生产流程

同一条 2,147 秒的证道（2026-11-08）折到同一口径，时间只算到"审核页可打开"：

| 阶段 | 目前生产（`gpt-transcribe` 文本 + 本地 Cohere） | Gemini-only |
|---|---:|---:|
| 付费文本转写 | 约 196 秒（12-05 实测 1,951 秒音频 178 秒外推） | — |
| 词级时间 | 本地 Cohere 识别约 71 秒 + 强制对齐约 128 秒（12-07 A/B 实测 2,318 秒 77.0 + 137.8 秒外推） | 同一次响应，0 秒 |
| 切句／锚点／审核数据 | 约 1 秒（`l1.anchor`+`l1.rows`） | **0.70 秒**（474 句切片 + 包 + 页面数据） |
| **合计到可审页面** | **约 6 分 36 秒** | **约 17 秒** |
| 折算 | 约 11.1 秒/音频分钟 | **约 0.47 秒/音频分钟** |
| 机器成本 | 约 $1.96/期（12-05 实测付费 ASR） | **$0.126/期**（11-08 实测） |

实测锚点：

- 2026-12-05 周更（1,951 秒音频，whisper-1 + gpt-4o + WhisperX）：`l1.transcribe` 178 秒、`l1.whisperx` 53 秒、`l1.anchor`/`l1.rows` 1 秒；`source.accept`→`l1.rows` 完成 4 分 16 秒（含下载、衍生 17 秒）。
- 2026-12-10 Gemini 实测：2,147 秒音频 16.09 秒（133×，含 2.57 秒上传）；本次构建 0.70 秒。
- 2026-12-07 Cohere A/B：2,318 秒音频识别 77.0 秒（30.1×）、强制对齐 137.8 秒（16.8×）。

口径与限制：

- 生产实测来自 12-05 的 WhisperX 路径；12-07 起的 Cohere 默认还没有跑过正式周更，上表的 Cohere 两段是按 A/B 实测外推，不是生产日志。
- Gemini 的 17 秒不含下载源视频（复用了已有的 16k WAV）；生产的 4 分 16 秒含下载/衍生 17 秒。
- 时间只算到可审页面。人工听审与改字两边的页面和流程相同；12-05 从 `l1.rows` 完成到用户改完、重跑 rows 是 42 分钟，这段不受模型影响。
- Gemini 快，但文本更差、句尾需要裁剪：同一期的 WER 是 3.105%（生产 gpt-4o 0.455%，锚定偏置），句尾 P95 需要能量门裁掉 1.32 秒。时间优势不能单独当作替换理由。

## 机制：为什么会这样

- **词尾 = 下一个词起点。** 相邻词间隙 P50 = 0.000 秒、97.7% 小于 5 毫秒（WhisperX 是 40 毫秒中位数、仅 0.2% 小于 5 毫秒）；整片词时长合计 2,218 秒，占 2,318 秒音频的 95.7%（WhisperX 62.1%，生产 `whisper-1` 85.7%）。词被拉长到填满停顿，句尾自然被推后。
- **起点仍然准。** 11-08 的句首 96.6% 在 0.2 秒内，说明错的是“结束”而不是“开始”。
- **逐字转写放大 WER。** 493 个多出来的 token 里，最多的是语气词（115 个 `um/uh/…`）和现场插话（例如 “I'm going to get a tear in my eye, yeah.”、“I didn't want to distract you, come on.”），这些在人工作者删掉的批准稿里本来就不存在。
- **自动语言识别在短段上不可靠**，但文本本身仍是英文（12-02 的 8 个非 `en` 段合计 33 个词；11-08 的 11 个非 `en` 段合计 58 个词）。

## 口径与局限

- **WER 参照有偏。** 批准稿是在 `gpt-transcribe` 输出上改的（12-02 仅 0.9% token 变化），所以 0.895% 不是跨系统公平分数；同时批准稿是“编辑过的口语”，任何逐字系统都会被插入罚分。12-02 的可比基线是 `whisper-1` 的 4.765%，Gemini 落后约 2.9 个百分点（生产归一化约 2.9 个百分点）；11-08 的可比基线只有 `gpt-4o-transcribe` 的 0.455%，同样有锚定偏置。
- **时间参照是模型，不是真值。** WhisperX 自身对 MFA 的 P95 是 0.103 秒，MFA 也是第三方估计；排序稳定，绝对误差不可当准确率。
- **只有两期音频**（一期双人播客、一期单口证道），都来自同一系列、同一批录音条件；未覆盖音乐/合唱、远场、多堂点 PA 回声。
- **词-句映射靠 token 序列匹配。** 12-02 有 197 个批准 token、11-08 有 104 个批准词在 Gemini 转写里没有对应，未参与时间统计；匹配机制会让“漏词”表现为“时间缺失”而不是“时间错误”。
- **未测** SMART 模式、`gemini-transcribe-live-1`、说话人区分、`custom_vocabulary`、异步 Interactions API。
- **响应 `serviceTier: standard`** 不能证明项目在付费层；免费层条款会用数据改进产品。若要把证道音频长期送进这个 key，需要先确认 AI Studio 项目的计费设置。

## 复现

```bash
# 1) 依赖：rapidfuzz 只用于把 WER 的 DP 从分钟级降到秒级，装在忽略目录
.venv/bin/python -m pip install --target artifacts/gemini-transcribe1-ab/pydeps rapidfuzz

# 2) 2026-12-02：整期转写（自动语言 / 固定 en-US）
.venv/bin/python experiments/gemini-transcribe1-ab/gemini_asr.py \
  --audio artifacts/cohere-transcribe2-ab/audio/episode-16k.wav \
  --out artifacts/gemini-transcribe1-ab/episode-12-02/result.json
.venv/bin/python experiments/gemini-transcribe1-ab/gemini_asr.py \
  --audio artifacts/cohere-transcribe2-ab/audio/episode-16k.wav --language-codes en-US \
  --out artifacts/gemini-transcribe1-ab/episode-12-02-pinned/result.json

# 3) 2026-11-08：整期转写
.venv/bin/python experiments/gemini-transcribe1-ab/gemini_asr.py \
  --audio artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav \
  --out artifacts/gemini-transcribe1-ab/episode-11-08/result.json

# 4) 打分：12-02 文本 + 时间轴（可加 --wer off 只算时间轴）
.venv/bin/python experiments/gemini-transcribe1-ab/score_gemini.py \
  --manifest artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/anchor-manifest.json \
  --layer1 artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1 \
  --whisperx artifacts/cohere-transcribe2-ab/whisperx/full-result.json \
  --cohere-fa artifacts/cohere-transcribe2-ab/fa/full.json \
  --cohere-asr artifacts/cohere-transcribe2-ab/asr/full-verbatim-mps.json \
  --gemini artifacts/gemini-transcribe1-ab/episode-12-02/result.json \
  --out artifacts/gemini-transcribe1-ab/episode-12-02/score.json

# 5) 打分：11-08 对齐 MFA 的四方定标
.venv/bin/python experiments/gemini-transcribe1-ab/three_way_gemini.py \
  --manifest artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --whisperx artifacts/cohere-transcribe2-ab/calib-1108/whisperx-result.json \
  --cohere artifacts/cohere-transcribe2-ab/calib-1108/cohere-fa.json \
  --gemini artifacts/gemini-transcribe1-ab/episode-11-08/result.json \
  --mfa artifacts/whisperx-timeline-ab/mfa-all-v3/mfa-aligned.json \
  --out artifacts/gemini-transcribe1-ab/episode-11-08/four-way.json

# 6) 断句：标点句尾与人工句表的吻合
.venv/bin/python experiments/gemini-transcribe1-ab/sentence_breaks.py \
  --manifest artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/anchor-manifest.json \
  --system gpt_transcribe=artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/raw-gpt-transcribe.txt \
  --system gemini=artifacts/gemini-transcribe1-ab/episode-12-02/result.json \
  --out artifacts/gemini-transcribe1-ab/episode-12-02/sentence-breaks.json
```

## 产物与脚本

| 文件 | 内容 |
|---|---|
| `experiments/gemini-transcribe1-ab/gemini_asr.py` | Files API 上传 + 单次 `generateContent` + 词时间解析 |
| `experiments/gemini-transcribe1-ab/score_gemini.py` | 12-02 文本 WER、对 WhisperX 的词/句时间误差 |
| `experiments/gemini-transcribe1-ab/three_way_gemini.py` | Cohere 三方定标脚本 + Gemini 臂（对 MFA） |
| `experiments/gemini-transcribe1-ab/wer_text.py` | 通用文本 WER（两档归一化） |
| `experiments/gemini-transcribe1-ab/sentence_breaks.py` | 标点句尾与人工句表的精确率/召回率、句级标时误差 |
| `experiments/gemini-transcribe1-ab/fastwer.py` | rapidfuzz 后端的同一 Levenshtein 定义 |
| `artifacts/gemini-transcribe1-ab/episode-12-02/` | `result.json` 与原始响应、`score.json`/`score.md` |
| `artifacts/gemini-transcribe1-ab/episode-12-02-pinned/` | pinned 臂结果、`score-timing.md`、`wer.md` |
| `artifacts/gemini-transcribe1-ab/episode-11-08/` | 结果、`four-way.md`、`wer.md` |
| `artifacts/gemini-transcribe1-ab/episode-11-08-pinned/` | pinned 臂结果与 `four-way.md` |

产物绑定在 `result.json` 的 `audio.sha256` 与请求配置上；原始响应（`.raw.json`）保留以便复核。运行记录见[2026-12-10 运行报告](../../docs/reports/runs/20261210-gemini-transcribe1-ab/INDEX.md)。
