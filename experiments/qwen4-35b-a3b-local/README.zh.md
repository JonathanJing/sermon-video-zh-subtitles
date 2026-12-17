# Qwen4-35B-A3B 本地能力实验

状态：`capability_probe_no_production_change`  
日期：2026-12-11  
机器：MacBook Pro 16（M1 Max，64 GB），macOS 27.2.1

## 这是什么

回答“Qwen4-35B-A3B 在这台 MacBook 上，对这个项目能做什么”。前半是 Layer 2 翻译的正式 A/B（239 段冻结英文，与四个 Ollama 基线同一语料），后半是这个模型作为独立审核员的能力探针。

翻译 A/B 的完整证据在：

- `data/benchmarks/live-sermon-translation-v1/runs/macbook-text-baselines/qwen4-35b-a3b-4bit-text-mlx-chat-full-20261211/`
- 报告：该目录的 `report.md`
- 汇总：`docs/reports/runs/20261211-qwen4-35b-a3b-mlx/INDEX.md`

本目录只放审核员探针：`cases.json` 是 30 个案例（15 个注入单类严重错误、15 个 Sol 审核过的干净候选），`reviewer_probe.py` 是只依赖标准库的探针，`results-qwen4.jsonl` / `.summary.json` 是原始结果。

## 方法

- 案例语料：`data/benchmarks/live-sermon-translation-v1/reference/*/segments.zh.sol-reviewed.jsonl` 的 30 段；不是人工 Gold，是 Sol 审核过、经过音频抽查的参考。
- 注入五类：omission（删最后一句）、addition（追加英文没有的句子）、negation（删“不是/没有/并不”等单字否定）、number（改数字或章节号）、entity（换人名/宗派名）。
- 提示词要求只输出 JSON：`{"verdict":"pass"|"fail","errorType":...,"evidence":...}`；temperature 0、seed 42、关闭 reasoning。
- 指标：注入错误检出率、干净候选误报率、错误类型命中、JSON 可解析率、单案例耗时。

## 结果（Qwen4-35B-A3B 4-bit，MLX）

| 指标 | 值 |
|---|---:|
| 案例 | 30 |
| JSON 可解析 | 28 / 30 |
| 注入错误检出（严格） | 8 / 15（53.3%） |
| 语义检出（含 2 个正确但 JSON 坏） | 10 / 15（66.7%） |
| 干净候选误报 | 0 / 15 |
| 分类型 | number 3/3、addition 2/3、entity 2/3、omission 1/3、negation 0/3 |
| 平均耗时 | 1.953 s/案例（最长 2.584 s） |

## 读法与边界

- 单轮直接找错，精度好（0 误报）、召回一般；否定翻转 3/3 漏检，说明这类审核必须用“回译 + 对比”的多步协议，不能只看一次判断。
- 2 个 JSON 解析失败是模型在字符串里用了中文引号导致 JSON 不合法；按语义它们判对了。不要把严格检出率当成模型能力上限。
- 30 个案例不是生产门禁，也没有第二模型对照；它只回答“这个模型单独做审核时大概什么水平”。
- 语言：中文；错误注入脚本在会话中没有入库，案例和结果已入库，可用同一提示词复现。

## 复现

```bash
python3 experiments/qwen4-35b-a3b-local/reviewer_probe.py \
  --cases experiments/qwen4-35b-a3b-local/cases.json \
  --model ~/models/qwen4-35b-a3b-4bit-text \
  --output /tmp/results-qwen4.jsonl
```

需要同目录的 MLX server（见翻译 run 的 `report.md` 复现段）。
