# 运行报告：20261210 Gemini Transcribe 1 Layer 1 实测

生成时间：2026-12-10（报告由本机 agent 手写脱敏；本轮产物未走导出器，因为它只识别已注册的产物名）。

## 结论先行

- **交付类型**：研究/基准实验，不是 `four_layer_release`、`dual_pdf` 或 `live_session`。
- **目的**：回答“Gemini Transcribe 1 的文本和词级时间戳，能不能在 Layer 1 链路里用、值不值得换”。
- **最终状态**：`experiment_only_no_production_change`。文本和时间轴都不如现行组合：对人工批准英文的 WER 9.083%（Cohere 7.437%、`whisper-1` 4.765%、`gpt-transcribe` 0.895%）；对 MFA 的词中点 P50/P95 0.050/0.225 秒（Cohere 0.010/0.055、WhisperX 0.033/0.103、生产 `whisper-1` 0.055/0.235）。唯一优势是速度与部署：整期一次请求、121–133× 实时、$0.0035–0.0039/分钟、无本地权重。
- **证据边界**：两期音频（双人播客 + 单口证道），时间参照是 WhisperX/MFA 模型估计而非人工 Gold；没有发布、没有改默认值。

## 输入

| 项 | 2026-12-02 | 2026-11-08 |
|---|---|---|
| 音频 | `artifacts/cohere-transcribe2-ab/audio/episode-16k.wav` | `artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav` |
| 时长 / SHA-256 | 2,318.164 秒 / `1a61790511258f3a…` | 2,147.051 秒 / `27946c1ffe33387c…` |
| Layer 1 清单 | 582 单元 / 7,544 词 / 7,597 token | 460 单元 / 6,136 词 / 6,152 token |
| 文本参考 | 人工批准 `sourceUnits[].english` | 同左 |

两期音频与参考文本与 2026-12-07 Cohere 实测所用完全一致（哈希相同），可直接接到已公布的 Cohere 数字上。

## 环境与模型

| 组件 | 身份 |
|---|---|
| 模型 | `gemini-transcribe-1`（Gemini Transcribe 1），1,048,576 input / 262,144 output token |
| 接口 | `v1beta/models/gemini-transcribe-1:generateContent` + Files API 上传 |
| 配置 | `temperature=0`、`audioTranscriptionConfig.wordTimestamp=true`；pinned 臂加 `languageCodes=["en-US"]`；请求只含音频 |
| 客户端 | `experiments/gemini-transcribe1-ab/gemini_asr.py`（urllib，无 SDK） |
| 评分 | `score_gemini.py` / `three_way_gemini.py` / `wer_text.py` + rapidfuzz 后端（`fastwer.py`） |
| 凭据 | `.env` 的 `GOOGLE_API_KEY`，未写入任何产物 |

## 运行阶段与耗时

| 阶段 | 入口 | 耗时 | 说明 |
|---|---|---|---|
| 12-02 整期转写（自动语言） | `gemini_asr.py` | 19.1 秒 | 2,318 秒音频，121× 实时，17 个 part，7,990 词 |
| 12-02 整期转写（en-US） | 同上 `--language-codes en-US` | 18.8 秒 | 123× 实时，1 个 part，8,019 词 |
| 11-08 整期转写（自动语言） | 同上 | 16.1 秒 | 2,147 秒音频，133× 实时，22 个 part，6,205 词 |
| 11-08 整期转写（en-US） | 同上 | 20.0 秒 | 107× 实时，1 个 part，6,207 词 |
| 12-02 文本 + 时间轴评分 | `score_gemini.py` | 约 35 秒 | 五臂；WER 已换 rapidfuzz 后端 |
| 11-08 四方定标 | `three_way_gemini.py` | 约 20 秒 | 4 臂对 MFA，5,080 可比较词 |
| 文本 WER（各臂） | `wer_text.py` | 每臂约 10 秒 | 两档归一化 |

## 结果

| 臂 | WER 严格 / 生产归一化（12-02） | WER（11-08） | 对 MFA 词中点 P50/P95（11-08） | 句尾 ≤0.2 秒（11-08） |
|---|---|---|---|---|
| `gpt-transcribe` / `gpt-4o-transcribe` 原始 | 0.895% / 0.895% | 0.455% | — | — |
| `whisper-1` 原始 | 4.765% / 4.752% | — | — | — |
| 生产 `whisper-1` 时间轴 | — | — | 0.055 / 0.235 | 90.7%（12-02 口径 85.9%） |
| WhisperX | — | — | 0.033 / 0.103 | 84.7% |
| Cohere 强制对齐 | — | — | **0.010 / 0.055** | **95.8%** |
| Cohere verbatim | 7.437% / 5.818% | — | — | — |
| **Gemini Transcribe 1** | **9.083% / 7.621%** | **3.105% / 2.709%** | **0.050 / 0.225** | **51.5%** |
| Gemini Transcribe 1（en-US） | 9.543% / 8.135% | 2.942% / 2.547% | 0.050 / 0.225 | 51.5% |

12-02 对 WhisperX 的词中点：生产时间轴 0.040/0.306 秒，Cohere 强制对齐 0.031/0.144 秒，Gemini 0.026/0.365 秒；句尾 ≤0.2 秒 58.2%（生产 85.9%）。

## 断句吻合（补充分析）

| 期 | 系统 | 句数 | 平均词/句 | 句尾精确率 | 召回率 | 句级标时误差 P50/P95 |
|---|---|---:|---:|---:|---:|---:|
| 12-02 | `gpt-transcribe` | 514 | 14.78 | 99.6%（锚定） | 88.0% | — |
| 12-02 | `whisper-1` | 634 | 11.79 | 79.4% | 87.2% | — |
| 12-02 | Gemini | 590 | 13.54 | 84.4% | 82.4% | 0.14 / 0.68 秒 |
| 11-08 | `gpt-4o-transcribe` | 443 | 13.89 | 99.1%（锚定） | 95.2% | — |
| 11-08 | Gemini | 474 | 13.11 | 89.3% | 91.3% | 0.19 / 0.78 秒 |

批准句表：12-02 582 单元 / 13.05 词每句；11-08 460 单元 / 13.34 词每句。句级标时误差按"最近批准句尾 ±1 秒"宽松匹配统计；±1 秒外包住的批准句尾占 14–17%。

## 成本

| 调用 | 音频 token | 输出 token | 费用 |
|---|---:|---:|---:|
| 12-02 自动 | 57,955 | 10,296 | $0.1497 |
| 12-02 pinned | 57,955 | 10,338 | $0.1500 |
| 11-08 自动 | 53,677 | 7,798 | $0.1256 |
| 11-08 pinned | 53,677 | 7,776 | $0.1254 |
| 合计（含约 $0.01 冒烟调用） | — | — | **约 $0.56** |

单价：输入 $1.25/1M audio token（$0.0019/分钟），输出 $7.50/1M text token（$0.0013/分钟）。响应 `serviceTier: standard`；免费层条款会用数据改进产品，项目是否付费层未在 API 中确认。

## 失败与修复

- 第一次评分用仓库原有的纯 Python Levenshtein DP，在 7,597×8,000 上有六个系统、两档归一化，单次运行超过 12 分钟仍未结束。改为 `artifacts/` 下本地安装 rapidfuzz（不动共享环境）并保持同一编辑距离定义；用 11-08 已知结果校验（`gpt-4o` 0.4551% / 距离 28、Gemini 3.1047% / 距离 191）逐项一致。替换/删除/插入的拆分只在平局路径上可能不同，报告中因此只引用 WER 和编辑距离。
- 第一次四方定标误用 `candidate-1108/anchor-manifest.json` 当 A 臂，得到 0.010/0.070 秒的“生产时间轴”。该清单是候选构建产物（词时间来自 Cohere），不是生产 `whisper-1` 时间轴；换回 `sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json` 后 A 臂回到 0.055/0.235，与已公布数字一致。
- 时间戳必须走 `generationConfig.audioTranscriptionConfig.wordTimestamp`；只用 prompt 要时间戳会得到纯文本。该模型也不支持 JSON mode（`responseMimeType` 返回 400 “JSON mode is not enabled for this model”）。

## 未做与下一步

1. SMART 模式同口径对比（去语气词、解自纠，可能缩小与人工稿的差距）。
2. `gemini-transcribe-live-1` 的流式能力（周日常播字幕）与 `gemini-3.5-live-translate-preview` 的对照。
3. 结尾裁剪方案：用下一个词起点或能量 VAD 收尾后再算句级误差。
4. 多堂点远场、音乐/合唱、说话人区分（实验性、≤15 分钟）。
5. 12-02 的人工听读抽查：确认 197 个未匹配 token 是漏词还是写法差异。
