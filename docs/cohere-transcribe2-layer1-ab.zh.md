# Layer 1 实测：Cohere Transcribe 2 的 WER 与词级时间戳

状态：`experiment_only_no_production_change`。机器对比完成；文本与时间轴的默认路径均未改动，没有付费调用。

完整方法、四臂定义、复现命令与产物哈希见[实验 README](../experiments/cohere-transcribe2-ab/README.zh.md)，运行记录见[2026-12-07 运行报告](reports/runs/20261207-cohere-transcribe2-ab/INDEX.md)。

## 为什么测

Cohere Transcribe 2（2B，Apache 2.0）是 2026-12-04 放出的开源权重 ASR，宣称在 Open ASR Leaderboard 上是最准的开源模型，并把词级时间戳和强制对齐做成内置能力。它同时覆盖 Layer 1 的三种现有组件：`gpt-transcribe`（文本）、`whisper-1`（历史时间轴）、WhisperX（强制对齐）。这次用最近一期真实音频和已人工批准的英文表直接对打。

## 结论

1. **时间戳可以进候选，文本还不行。** 以 WhisperX 为模型参照，词中点误差 P50/P95：生产 `whisper-1` 时间轴 0.040/0.306 秒，Cohere 强制对齐 0.031/**0.144** 秒，Cohere 自出转写时间戳 0.034/0.189 秒；句首 P50 从 0.149 秒降到 0.061 秒。
2. **三方定标（2026-11-08，MFA 参照）确认排序且差距更大。** 词中点误差 P50/P95：Cohere 强制对齐 **0.010/0.055** 秒、WhisperX 0.033/0.103 秒、生产时间轴 0.055/0.235 秒；5,080 个可比较词里 Cohere 更接近 MFA 的有 3,802 个（75%），WhisperX 712，生产 566。句首误差 P50/P95 也从生产的 0.100/0.463 秒降到 0.020/0.233 秒。参照无关的静音校验同向：整词落在静音里的比例 Cohere 0.37%、WhisperX 1.48%、生产 1.71%。
3. **文本比 `gpt-transcribe` 差一大截，但分数被参考口径放大。** 对人工批准英文的 WER：`gpt-transcribe` 0.895%、`whisper-1` 4.765%、Cohere verbatim 7.437%、clean 6.187%；生产归一化后 Cohere verbatim 5.818%。批准稿是在 `gpt-transcribe` 输出上改的（仅 0.9% token 变化），所以 0.895% 不是跨系统公平分数；可比基线是 `whisper-1` 的 4.7%，Cohere 落后约 1 个百分点。
4. **clean 模式不适合这条链路。** 人工稿保留 “I mean” 这类话语标记、删掉 `um`/`uh`；clean 模式连话语标记一起删，净效果更差。
5. **本地成本可忽略。** M1 Max / MPS / float32：整片转写 30.1× 实时、强制对齐 16.8× 实时，权重 4.29 GB，无 API 费用。同机 WhisperX 对齐为 28.1×（CPU）。

## 建议

- **文本链路不动。** 继续 `gpt-transcribe` + 人工校正；若要评估 Cohere 文本，先做人工听读抽查，而不是换 WER 数字。
- **时间轴直接做候选生产者。** 三方定标已把 Cohere 强制对齐排在 WhisperX 之前（对 MFA 的 P95 0.055 对 0.103 秒），不必先做两期 shadow：在 `source.whisperx_timeline` 上加 aligner 后端，产出候选包（`translationEligible=false`），走既有听审批准后再切默认。时间轴变更会让 Layer 1 身份变化、所有 locale 下游失效，必须走新 run。
- **配套改边界与切片。** 只有约 24% 的句界附近有 ≥0.15 秒静音，其余是语流中切分：能吸附的吸附到静音中点，不能的保留首词 `start`；切片 pad 从 0.08 秒提到 0.25–0.30 秒。
- **先补 Nano 对比。** 450M 的 Nano 更可能是听写/低配场景的赢家，成本更低，值得同口径先测。

## 不变式与边界

- 参考文本是人工批准的 `sourceUnits[].english`，不是新的人工 Gold。三方定标里 MFA 也只是第三方模型估计；一致性不等于正确性，但两个独立对齐器在 5,080 个词上中位数差 10 毫秒，更可能解释为都贴近真实发声时刻。
- 11-08 的清单里 `u0021` 有一处文本不一致：`english` 写 "Ophaug"，`words[].text` 写 "Opaag"（时间与词数相同），不影响本次打分，但值得修。
- 未测多堂点远场、音乐、PA 回声；未测 Nano；未产生任何发布、HTTP 或设备侧证据。
- 本次没有复用或改写任何生产 run；`artifacts/podcasts/...` 只读。
