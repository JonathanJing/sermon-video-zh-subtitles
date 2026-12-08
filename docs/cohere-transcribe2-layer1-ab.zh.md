# Layer 1 实测：Cohere Transcribe 2 的 WER 与词级时间戳

状态：`experiment_only_no_production_change`。机器对比完成；文本与时间轴的默认路径均未改动，没有付费调用。

完整方法、四臂定义、复现命令与产物哈希见[实验 README](../experiments/cohere-transcribe2-ab/README.zh.md)，运行记录见[2026-12-07 运行报告](reports/runs/20261207-cohere-transcribe2-ab/INDEX.md)。

## 为什么测

Cohere Transcribe 2（2B，Apache 2.0）是 2026-12-04 放出的开源权重 ASR，宣称在 Open ASR Leaderboard 上是最准的开源模型，并把词级时间戳和强制对齐做成内置能力。它同时覆盖 Layer 1 的三种现有组件：`gpt-transcribe`（文本）、`whisper-1`（历史时间轴）、WhisperX（强制对齐）。这次用最近一期真实音频和已人工批准的英文表直接对打。

## 结论

1. **时间戳可以进候选，文本还不行。** 以 WhisperX 为模型参照，词中点误差 P50/P95：生产 `whisper-1` 时间轴 0.040/0.306 秒，Cohere 强制对齐 0.031/**0.144** 秒，Cohere 自出转写时间戳 0.034/0.189 秒；句首 P50 从 0.149 秒降到 0.061 秒。
2. **文本比 `gpt-transcribe` 差一大截，但分数被参考口径放大。** 对人工批准英文的 WER：`gpt-transcribe` 0.895%、`whisper-1` 4.765%、Cohere verbatim 7.437%、clean 6.187%；生产归一化后 Cohere verbatim 5.818%。批准稿是在 `gpt-transcribe` 输出上改的（仅 0.9% token 变化），所以 0.895% 不是跨系统公平分数；可比基线是 `whisper-1` 的 4.7%，Cohere 落后约 1 个百分点。
3. **clean 模式不适合这条链路。** 人工稿保留 “I mean” 这类话语标记、删掉 `um`/`uh`；clean 模式连话语标记一起删，净效果更差。
4. **本地成本可忽略。** M1 Max / MPS / float32：整片转写 30.1× 实时、强制对齐 16.8× 实时，权重 4.29 GB，无 API 费用。同机 WhisperX 对齐为 28.1×（CPU）。

## 建议

- **文本链路不动。** 继续 `gpt-transcribe` + 人工校正；若要评估 Cohere 文本，先做人工听读抽查，而不是换 WER 数字。
- **时间轴做 shadow，不动默认。** 把 Cohere 强制对齐与 WhisperX 并行跑 2 期，人工抽查争议词；通过后再谈默认切换。时间轴变更会让 Layer 1 身份变化、使所有 locale 下游失效，必须走新 run。
- **先补 Nano 对比。** 450M 的 Nano 更可能是听写/低配场景的赢家，成本更低，值得同口径先测。

## 不变式与边界

- 参考文本是人工批准的 `sourceUnits[].english`，不是新的人工 Gold；WhisperX 是模型参照，自身对 MFA 的 P95 为 0.092 秒，Cohere 的真实误差可能更大。
- 未测多堂点远场、音乐、PA 回声；未测 Nano；未产生任何发布、HTTP 或设备侧证据。
- 本次没有复用或改写任何生产 run；`artifacts/podcasts/...` 只读。
