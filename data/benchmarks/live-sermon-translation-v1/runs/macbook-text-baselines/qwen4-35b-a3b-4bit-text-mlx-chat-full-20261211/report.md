# Qwen4-35B-A3B 4-bit MLX MacBook 本地翻译 Benchmark

运行日期：2026-12-11  
状态：`translation_only_completed_replay_and_semantic_review_pending`

## 结论

`mlx-community/Qwen4-35B-A3B-4bit-text`（纯文本 4-bit 转换）在 MacBook Pro M1 Max 64 GB 上，经 MLX + OpenAI 兼容 server、使用与 A0 相同的指令文本（chat 包装、关闭 reasoning），完成 239/239 段冻结英文段的 translation-only 运行：0 请求错误、0 空输出、全部自然 stop。

相对当前本地质量最高的 Qwen3.5-9B-Base BF16（Ollama）：

- BLEU 41.4383 对 43.2540（低 1.82）；
- chrF2 39.0530 对 37.4552（高 1.60）；
- 严格术语命中 74.58% 对 73.75%（高 0.83 个百分点）；
- 平均每段 4.254 秒对 6.708 秒（快 36.6%），p95 6.816 秒对 9.945 秒；
- decode 35.55–38.39 tok/s 对 17.110 tok/s；
- 峰值物理内存 31.666 GB 对 25.344 GiB 进程树 RSS；
- 采样期间 swap 没有增长（同期 swap 用量从 28.54 GiB 降到 23.59 GiB）。

这不是一次明确的质量超越：自动指标一升一降，5 篇证道里 BLEU 有 4 篇低于 9B、chrF2 5 篇全部高于 9B。输出平均比参考长 15.3%，更啰嗦但覆盖面更宽。因此它不能凭本结果替换 A0-9B 的质量参照；可以作为“更快、更宽、但更啰嗦”的离线候选，进入语义审核与共存测试。

## 质量、速度与资源

| 指标 | Qwen4-35B-A3B 4-bit / MLX chat | Qwen3.5-9B-Base BF16 / Ollama |
|---|---:|---:|
| 完成段数 | 239 / 239 | 239 / 239 |
| BLEU | 41.4383 | 43.2540 |
| chrF2 | 39.0530 | 37.4552 |
| 严格术语命中 | 74.58% | 73.75% |
| decode tok/s | 35.553（第二次 38.393） | 17.110 |
| 端到端 tok/s（含 prefill） | 28.90 | — |
| 平均每段 | 4.254 s | 6.708 s |
| p50 / p90 / p95 | 4.140 / 6.023 / 6.816 s | — / — / 9.945 s |
| 最长 | 10.425 s | 12.143 s |
| 峰值内存 | 31.666 GB 物理 footprint | 25.344 GiB 进程树 RSS |
| 系统空闲内存最低 | 21% | 28% |
| swap 增长 | 0（-4.95 GiB） | 0 |
| 输出/参考长度比 | 1.153 | 未记录 |

分篇自动指标（BLEU / chrF2）：

| 证道 | 段数 | 9B BLEU | Qwen4 BLEU | 差 | 9B chrF2 | Qwen4 chrF2 | 差 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 8u9B8u_5ISI | 49 | 44.99 | 43.00 | -2.00 | 38.73 | 40.45 | +1.71 |
| hAWaaBVaMzY | 56 | 42.04 | 42.70 | +0.67 | 36.27 | 39.98 | +3.72 |
| hoeJTwl-EJg | 57 | 41.28 | 39.03 | -2.25 | 35.85 | 36.62 | +0.77 |
| qvImKpmvgaM | 39 | 44.70 | 42.11 | -2.59 | 38.82 | 39.92 | +1.10 |
| z_UoOx-6mz4 | 38 | 43.39 | 40.33 | -3.06 | 37.80 | 38.41 | +0.61 |

## 与基线的可比性

- 质量分数可比的前提是：同一批 239 段冻结英文、同一份中文参考、同一段指令文本；本轮实际满足，且生成阶段没有读取中文参考。
- 不可直接比较的部分：本轮用 chat 包装（`sermon-a0` profile），四个基线用 completion 包装（`sermon-a0-completion`）；本轮是 4-bit 量化，Qwen 基线是 BF16；本轮是 MLX 后端，基线是 Ollama。跨后端的速度与内存不换算。
- 因此“比 9B 快/省内存”这类说法只能限定在本实验的运行时组合内，不能外推到其他量化或 Ollama 上的同模型。

## 自动质量的结构性观察

- 12/239 段残留至少 3 个连续英文词。按类型：5 段是专名或宗派名（Kaser El Dara、Assemblies of God、Church of God in Christ、Martin Lloyd Jones ×2），1 段是称号（our Lord Christ Jesus），3 段是经文短语（bearing with one another、given by one shepherd、came to fulfill the law），3 段是散文片段（VERY early on、became a Christian、he asks God）。
- 用现行 zh-Hans 确定性插件（`script_problems`、`untranslated_problems`）跑这 239 段：0 命中。拉丁字母占比阈值（>0.30）拦不住这些短残留，说明现有确定性规则存在一个已证实的盲区。
- 239 段全部自然 stop，没有触到 1024 token 上限；输出最长的段 359 字，没有 runaway。

## 审核角色 probe（同一模型，非正式门禁）

用 30 个案例（15 个注入单类严重错误、15 个 Sol 审核过的干净候选）测试单轮“找错”审核：

| 指标 | 值 |
|---|---:|
| JSON 可解析 | 28 / 30 |
| 注入错误检出（严格） | 8 / 15（53.3%） |
| 正确但 JSON 坏 | 2 个（addition、entity），按语义算可达 10 / 15 |
| 干净候选误报 | 0 / 15 |
| 分类型检出 | number 3/3、addition 2/3、entity 2/3、omission 1/3、negation 0/3 |
| 平均耗时 | 1.953 s/案例 |

否定翻转 3 个全部漏检（删掉“不是/没有/并不”这类单字否定后判 pass），这是最危险的一类。结论：单轮直接找错的审核精度好、召回不足，不能替代回译对比型的机器质检。

## 固定身份

- 上游：`Qwen/Qwen4-35B-A3B@c93e56b88723044caa5fb44d752795e41f7a0cc8`；
- MLX artifact：`mlx-community/Qwen4-35B-A3B-4bit-text@a273992c21ffb7ce7fdfd67c360a6497d5bb364f`，31.29 GB，48 个文件，树哈希 `3feaf33990caf4d55569ab8181b32b707c200288d56fa3988ea500b74be5efa6`（对 sorted(relpath + per-file sha256) 序列化后取 sha256，方法记录在 `artifact-manifest.json`）；
- runtime：MLX 0.32.5，mlx-lm 0.32.3.dev27+g7b35ab571（PR #2140 head），Python 3.13.16；
- prompt：`sermon-a0` chat v1，SHA-256 `be94463120a3b7affdee2afae398ef7183877834581c221b6fd563f8a8645d1e`；
- 解码：temperature 0、top-p 1、top-k 1、seed 42、max_tokens 1024、`enable_thinking=false`；
- 冷加载：约 14 秒（generate 探针 21.2 秒墙钟减 prefill 5.6 秒与生成 1.2 秒的估算），模型驻留 31 GB。

## 尚未完成

- Sol High 全量语义评分与人工抽检；
- ASR 共存 replay、1.0× 完整证道 replay、50–60 分钟内存与热 soak；
- 与 A0 completion prompt 的第二臂对照，用来排除 chat 包装带来的风格影响；
- 只测了纯文本转换；带视觉与 MTP 的原生 checkpoint 未测。

## 复现

```bash
uv venv /tmp/mlxq4 --python 3.13
uv pip install --python /tmp/mlxq4/bin/python \
  'git+https://github.com/ml-explore/mlx-lm.git@refs/pull/2140/head'
hf download mlx-community/Qwen4-35B-A3B-4bit-text \
  --revision a273992c21ffb7ce7fdfd67c360a6497d5bb364f \
  --local-dir ~/models/qwen4-35b-a3b-4bit-text
/tmp/mlxq4/bin/python -m mlx_lm.server \
  --model ~/models/qwen4-35b-a3b-4bit-text \
  --host 127.0.0.1 --port 8080 --max-tokens 1024 --temp 0 --top-k 1 \
  --chat-template-args '{"enable_thinking": false}'
# 然后按 experiments/macbook-text-benchmark 的 runner 用 --backend openai-chat 运行
```
