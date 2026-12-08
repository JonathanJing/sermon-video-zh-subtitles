# 运行报告：20261207 Cohere Transcribe 2 Layer 1 实测

生成时间：2026-12-07（报告由本机 agent 手写脱敏；本轮产物未走导出器，因为它只识别已注册的产物名）

## 结论先行

- **交付类型**：研究/基准实验，不是 `four_layer_release`、`dual_pdf` 或 `live_session`。
- **目的**：回答“Cohere Transcribe 2 的文本和词级时间戳，能否在本仓库的 Layer 1 链路里用”。
- **最终状态**：`experiment_only_no_production_change`。时间戳有竞争力（P95 0.144 秒，参照 WhisperX），文本明显落后于 `gpt-transcribe`（生产归一化 5.818% vs 0.895%，但后者有参考口径偏置）。
- **证据边界**：单期、双人播客音频；时间参照是 WhisperX（模型，不是人工 Gold）；没有发布、没有改默认值、没有付费 API 调用。

## 输入

| 项 | 值 |
|---|---|
| 来源 | 2026-12-02 播客证道 `if-i-had-more-time-jesus-will-begin-a-better-beginning` |
| 媒体 | 批准窗口 4.32–2,319.6 秒；ASR 源 `layer1/source-64k.mp3` |
| 本次音频 | 16 kHz 单声道，2,318.164 秒，SHA-256 `1a61790511258f3a…` |
| Layer 1 清单 | 582 单元 / 7,544 词 / 7,597 token，人工审核稿 |
| 说话人 | John Thomas 388 单元，Christine Caine 194 单元 |

## 环境与模型

| 组件 | 身份 |
|---|---|
| 模型 | `CohereLabs/cohere-transcribe-2.0`，revision `48365bd792a8542f8a833ee468c261106a9dc80d`，Apache 2.0 |
| 权重 | `model.safetensors` 4,294,823,566 字节 |
| transformers | `5.28.0.dev0`（git `4d3c8dcf…`） |
| torch / torchaudio | `2.15.0` / `2.11.1` |
| Python | `3.11.16`，uv 隔离 runtime |
| 平台 | Apple M1 Max 64 GB，MPS，float32 |
| WhisperX 参照 | `3.8.6` + `WAV2VEC2_ASR_BASE_960H`，CPU |

## 运行阶段与耗时

| 阶段 | 入口 | 耗时 | 说明 |
|---|---|---|---|
| 环境安装 | `uv pip install 'transformers[torch,audio] @ git+…'` | 约 4 分钟 | 首次，含 torch 2.15.0 |
| 权重下载 | 首次 `from_pretrained` | 约 45 秒 | 4.29 GB |
| WhisperX 参照对齐 | `tools/ops/whisperx_align_runtime.py` | 82.4 秒 | 582 分块精确对齐，7,544 词，0 失配 |
| Cohere 转写 verbatim | `cohere_asr.py --mode asr` | 77.0 秒 | 2,318.164 秒音频，30.1× |
| Cohere 转写 clean | 同上 `--transcript-mode clean` | 54.2 秒 | 42.8× |
| Cohere 强制对齐 | `cohere_fa.py` | 137.8 秒 | 582 单元，0 未对齐词 |
| 评分 | `score.py` + `variants.py` | 约 2 分钟 | 含两档归一化 WER 的 DP |

## 结果

| 臂 | WER（严格 / 生产归一化） | 词中点 P50 / P95（vs WhisperX） |
|---|---|---|
| `gpt-transcribe` 原始 | 0.895% / 0.895% | — |
| `whisper-1` 原始 | 4.765% / 4.752% | — |
| 生产时间轴 `whisper-1` | —（即批准文本） | 0.040 / 0.306 秒 |
| Cohere 强制对齐 | —（即批准文本） | 0.031 / **0.144** 秒 |
| Cohere verbatim | 7.437% / 5.818% | 0.034 / 0.189 秒 |
| Cohere clean | 6.187% / 6.147% | — |

## 失败与修复

- 第一次整片转写只保留了每段第一个内部 chunk 的文本（`processor.decode` 对多 chunk 输入返回列表），WER 一度算成 86%。已改为 `" ".join`，重跑 verbatim/clean 两档；词时间戳未受影响（对齐按 `audio_chunk_index` 合并）。
- 初版评分按空白切词，遇到 `listened—I` 这类带破折号的词会算错 token 数（43 个单元）。已改为“词内再切 token、沿用该词的时间跨度”。

## 未做与下一步

1. Nano（450M）同口径对比。
2. Cohere 强制对齐 vs WhisperX 在 2026-11-08（有 MFA 参照）上的三方对比。
3. 人工听读抽查 Cohere 文本的替换/插入点。
