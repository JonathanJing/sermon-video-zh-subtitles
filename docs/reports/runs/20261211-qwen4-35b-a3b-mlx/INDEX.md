# 运行报告：20261211 Qwen4-35B-A3B 本地能力 A/B

生成时间：2026-12-11（报告由本机 agent 手写脱敏；不属于生产发布，不改任何默认模型或门禁）。

## 结论先行

- **交付类型**：研究/基准实验，不是 `four_layer_release`、`dual_pdf` 或 `live_session`。
- **目的**：回答“Qwen4-35B-A3B 4-bit MLX 在这台 MacBook Pro 16（M1 Max 64 GB）上、在本项目里能做什么”，并用同一 239 段冻结英文做 Layer 2 翻译 A/B。
- **最终状态**：`experiment_only_no_production_change`。它能在本机完成 239/239 段翻译且比 9B BF16 快 36.6%，但自动质量一升一降（BLEU -1.82、chrF2 +1.60），不构成对 A0-9B 质量参照的替代。
- **还能做什么**：单轮“找错”审核精度好（0/15 误报）但召回一般（严格 8/15），否定翻转 0/3；不能替代回译对比型机器质检。实时字幕、ASR、视觉海报都不在本轮证据内。
- **证据边界**：chat 包装 + 4-bit + MLX 与四个 Ollama BF16 基线不同；中文参考是 Sol 审核参考，不是人工 Gold；没有 ASR 共存、完整证道 replay 或 50–60 分钟 soak。

## 输入

| 项 | 值 |
|---|---|
| 语料 | `data/benchmarks/live-sermon-translation-v1` 的 5 篇证道、239 段冻结英文 |
| 生成输入 | 只读 `segments.en.reference.jsonl`；中文参考只在生成结束后评分 |
| 中文参考 | `segments.zh.sol-reviewed.jsonl`（Sol 审核、音频抽查；非人工 Gold） |
| 评分器 | `tools/benchmarks/score_sermon_text_benchmark.py`，sacreBLEU 2.5.1 |
| runner | `experiments/macbook-text-benchmark/run_macbook_sermon_text_benchmark.py` |

## 环境与模型

| 组件 | 身份 |
|---|---|
| 模型 | `Qwen/Qwen4-35B-A3B@c93e56b88723044caa5fb44d752795e41f7a0cc8`（2026-12-03 发布，MoE 35B 总参 / 3B 激活） |
| MLX artifact | `mlx-community/Qwen4-35B-A3B-4bit-text@a273992c21ffb7ce7fdfd67c360a6497d5bb364f`，31.29 GB，树哈希 `3feaf339…` |
| 运行时 | MLX 0.32.5，mlx-lm 0.32.3.dev27+g7b35ab571（PR #2140 head），Python 3.13.16 |
| 推理 | `mlx_lm.server`，OpenAI 兼容 `/v1/chat/completions`，`enable_thinking=false` |
| 解码 | temperature 0、top-p 1、top-k 1、seed 42、max_tokens 1024 |
| 提示词 | `sermon-a0` chat v1，SHA-256 `be944631…`（与 A0 相同的指令文本，chat 包装） |

## 运行阶段与耗时

| 阶段 | 耗时 | 说明 |
|---|---:|---|
| 下载 31.29 GB | 157 秒 | HF 约 92 MB/s |
| 冷加载 | 约 14 秒 | 生成探针墙钟减 prefill 与生成 |
| 10 段 smoke | 约 60 秒 | 10/10 非空中文、0 错误 |
| 239 段正式运行 | 1,016.7 秒（16 分 57 秒） | 串行，0 错误、全部自然 stop |
| 评分 | 约 5 秒 | sacreBLEU |
| 审核员 probe | 30 案例，平均 1.95 秒 | 同一 server |

## 结果：Layer 2 翻译 A/B

| 模型 | 格式／后端 | BLEU | chrF2 | 术语命中 | decode tok/s | 平均每段 | p95 | 峰值内存 | swap |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Hy-MT2-1.8B | Q8_0 / Ollama | 31.17 | 28.85 | 69.58% | 106.25 | 1.138 s | 1.627 s | 6.44 GiB | 0 |
| MiLMMT-46-4B | Q8_0 / Ollama | 35.36 | 33.47 | 68.13% | 54.75 | 2.736 s | 3.981 s | 13.13 GiB | 0 |
| Qwen3.5-4B-Base | BF16 / Ollama | 35.81 | 34.79 | 72.29% | 26.17 | 5.428 s | 15.971 s | 17.71 GiB | 0 |
| Qwen3.5-9B-Base | BF16 / Ollama | **43.25** | 37.46 | 73.75% | 17.11 | 6.708 s | 9.945 s | 25.34 GiB | 0 |
| **Qwen4-35B-A3B** | **4-bit / MLX chat** | 41.44 | **39.05** | **74.58%** | **35.55–38.39** | **4.254 s** | **6.816 s** | **31.67 GB（物理）** | 无增长 |

分篇 BLEU：Qwen4 在 5 篇中的 4 篇低于 9B（-2.00～-3.06），1 篇高 +0.67；chrF2 5 篇全部高于 9B（+0.61～+3.72）。输出平均长度是参考的 1.153 倍。

解读：

- 不是“更强”，是“更快、更宽、更啰嗦”。BLEU 对长度和措辞更敏感，chrF2 更看字符覆盖，两个指标方向相反正好对应这一风格差异。
- 术语命中略高，但分篇里 8u9B8u_5ISI 反而从 62.86% 降到 59.05%，说明不是全面更准。
- 31.67 GB 驻留让系统空闲内存最低到 21%（9B 是 28%）；本轮没有新增 swap，但余量更紧，ASR 共存和 soak 必须另测。

## 自动质量的结构性观察

- 12/239 段残留至少 3 个连续英文词：5 段专名/宗派名、1 段称号、3 段经文短语、3 段散文片段（`VERY early on`、`became a Christian`、`he asks God`）。
- 现行 zh-Hans 确定性插件（`script_problems` + `untranslated_problems`）在这 239 段上 0 命中。拉丁字母占比 >0.30 的阈值拦不住这些短残留，这是一个可复现的规则盲区。
- 239 段全部自然 stop，无截断、无 runaway。

## 审核员能力 probe

30 案例（15 注入错误 / 15 干净），单轮找错：

| 指标 | 值 |
|---|---:|
| JSON 可解析 | 28 / 30 |
| 严格检出 | 8 / 15（53.3%） |
| 语义检出（含 2 个正确但 JSON 坏） | 10 / 15（66.7%） |
| 干净误报 | 0 / 15 |
| number / addition / entity / omission / negation | 3/3 / 2/3 / 2/3 / 1/3 / **0/3** |

否定翻转全部漏检。单轮判断不能作为 Layer 2 独立审核的唯一证据；生产里应走“回译 + 对比”的多步协议。

## 能用来做什么（按证据）

| 角色 | 判断 | 依据 |
|---|---|---|
| Layer 2 离线批量翻译候选 | 有条件可用：本机跑得动、比 9B 快、指标接近但不超越 | 239 段 A/B |
| Layer 2 独立审核（单轮找错） | 不够：精度好、召回差，否定必漏 | 30 案例 probe |
| 实时字幕／同传 | 不建议：单段均值 4.25 s、31.7 GB 驻留，余量不足 | 运行期资源 |
| ASR | 不适用：这是纯文本转换 | artifact 说明 |
| 视觉／海报检查 | 未测：本轮只装纯文本转换，原生 checkpoint 的视觉能力未验证 | — |
| 编码代理／仓库维护 | 未测：不在本轮范围 | — |

## 尚未完成

- Sol High 全量语义评分、严重错误分类与人工抽检；
- ASR 共存、1.0× 完整证道 replay、50–60 分钟内存/热 soak；
- A0 completion prompt 第二臂，用来排除 chat 包装的影响；
- 与原生（视觉 + MTP）checkpoint 的对照。

## 复现与证据

- 运行目录：`data/benchmarks/live-sermon-translation-v1/runs/macbook-text-baselines/qwen4-35b-a3b-4bit-text-mlx-chat-full-20261211/`（`report.md`、`predictions.jsonl`、`automatic-reference-metrics.json`、`resource-metrics.json`、`artifact-manifest.json`、`run-identity.json`、`resource-samples.jsonl`）。
- 审核探针：`experiments/qwen4-35b-a3b-local/`（`README.zh.md`、`cases.json`、`reviewer_probe.py`、结果）。
- 命令与版本见运行目录的 `report.md` 复现段。
